"""On-demand scoring with the covenant pressure model.

The feature row for a borrower and quarter is read from the governed feature table
(portfolio_monitor.ml_credit_risk_features, the same table training and batch scoring read) and
sent to the Model Serving endpoint, which scores it. The endpoint scales to zero and a cold
start takes about 2 to 3 minutes; the page calls /warmup on load.
"""

import asyncio
import logging
import os

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from services.data_service import CATALOG, _host as _raw_host, _token, query

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/scoring", tags=["scoring"])

SERVING_ENDPOINT = os.getenv("CREDIT_RISK_SERVING_ENDPOINT", "")
# Stays below the Databricks Apps proxy limit, and above a typical scale-from-zero.
SCORING_TIMEOUT_S = float(os.getenv("CREDIT_RISK_TIMEOUT_S", "240"))
WARMUP_KEY = {"company_id": "PC-001", "quarter": "Q1 2026"}
FEATURE_TABLE = f"{CATALOG}.portfolio_monitor.ml_credit_risk_features"
# Everything else in the feature row is a model input. The model signature picks the columns it was trained on.
NOT_FEATURES = {
    "company_id", "quarter", "quarter_end_date", "company_name", "sector", "fund_name",
    "current_status", "covenant_pressure_next_quarter",
}

_warmup_task: asyncio.Task | None = None


class ScoreRequest(BaseModel):
    company_id: str = Field(pattern=r"^PC-\d{3}$")
    quarter: str = Field(default="Q1 2026", pattern=r"^Q[1-4] \d{4}$")


def _base_url() -> str:
    host = _raw_host()
    if not host or not SERVING_ENDPOINT:
        raise HTTPException(503, "Model Serving is not configured for this app.")
    return f"https://{host}"


async def _headers() -> dict[str, str]:
    token = await asyncio.to_thread(_token)
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def _feature_row(company_id: str, quarter: str) -> dict:
    """One row of the governed feature table as a numeric feature vector."""
    rows = query(
        f"SELECT * FROM {FEATURE_TABLE} WHERE company_id = '{company_id}' AND quarter = '{quarter}'",
    )
    if not rows:
        raise HTTPException(404, f"No feature row for {company_id} in {quarter}.")
    # A feature with no value (for example a first-quarter change) is omitted; the model treats it as no change.
    return {k: float(v) for k, v in rows[0].items() if k not in NOT_FEATURES and v is not None}


async def _score(company_id: str, quarter: str, timeout: float) -> dict:
    features = await asyncio.to_thread(_feature_row, company_id, quarter)
    prediction = await _invoke(features, timeout)
    return {"company_id": company_id, "quarter": quarter, **prediction}


async def _invoke(record: dict, timeout: float) -> dict:
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(
            f"{_base_url()}/serving-endpoints/{SERVING_ENDPOINT}/invocations",
            headers=await _headers(),
            json={"dataframe_records": [record]},
        )
    if resp.status_code >= 400:
        logger.error("Model Serving returned %s: %s", resp.status_code, resp.text[:1000])
        raise HTTPException(
            resp.status_code if resp.status_code in (401, 403, 404, 429) else 502,
            "The scoring endpoint did not return a score. Check the endpoint status and try again.",
        )
    predictions = resp.json().get("predictions", [])
    if not predictions:
        raise HTTPException(502, "Model Serving returned no prediction.")
    return predictions[0]


@router.get("/status")
async def endpoint_status():
    """Serving state, so the UI can say "warming up" instead of failing silently."""
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                f"{_base_url()}/api/2.0/serving-endpoints/{SERVING_ENDPOINT}", headers=await _headers()
            )
            resp.raise_for_status()
            data = resp.json()
        entities = data.get("served_entities") or data.get("config", {}).get("served_entities", [])
        deployment = (entities[0].get("state", {}) if entities else {})
        return {
            "endpoint": SERVING_ENDPOINT,
            "ready": data.get("state", {}).get("ready"),
            "deployment": deployment.get("deployment"),
            "message": deployment.get("deployment_state_message", ""),
            "warming": bool(_warmup_task and not _warmup_task.done()),
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.warning("Serving status lookup failed: %s", e)
        return {"endpoint": SERVING_ENDPOINT, "ready": None, "message": "Status unavailable"}


@router.post("/warmup")
async def warmup():
    """Fire one background invocation to wake a scaled-to-zero endpoint."""
    global _warmup_task
    _base_url()
    if _warmup_task is None or _warmup_task.done():
        async def _run():
            try:
                await _score(**WARMUP_KEY, timeout=SCORING_TIMEOUT_S)
                logger.info("Credit-risk endpoint warm")
            except Exception as e:
                logger.warning("Credit-risk warm-up failed: %s", e)

        _warmup_task = asyncio.create_task(_run())
    return {"warming": not _warmup_task.done()}


@router.post("/credit-risk")
async def score_credit_risk(request: ScoreRequest):
    try:
        return await _score(request.company_id, request.quarter, SCORING_TIMEOUT_S)
    except HTTPException:
        raise
    except httpx.TimeoutException as e:
        logger.error("Credit risk scoring timed out after %ss", SCORING_TIMEOUT_S)
        raise HTTPException(
            504, "The scoring endpoint is still scaling up from zero. Try again in about a minute."
        ) from e
    except Exception as e:
        logger.exception("Credit risk scoring error")
        raise HTTPException(502, "The scoring request failed. Try again in a moment.") from e
