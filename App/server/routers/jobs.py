"""Jobs API: trigger batch scoring and stress analytics on demand."""

import logging
import os

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from services.data_service import _host as _raw_host, _token

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/jobs", tags=["jobs"])

# Injected via app.yaml `valueFrom` job resources declared in databricks.yml;
# 0 means not configured (the trigger endpoints answer 503 instead of crashing).
BATCH_SCORING_JOB_ID = int(os.getenv("BATCH_SCORING_JOB_ID", "0"))
QUANT_ANALYTICS_JOB_ID = int(os.getenv("QUANT_ANALYTICS_JOB_ID", "0"))

# A quarter label such as 'Q1 2026', or ALL for every quarter.
QUARTER_PATTERN = r"^(Q[1-4] \d{4}|ALL)$"


class RunJobRequest(BaseModel):
    quarter: str = Field(default="Q1 2026", pattern=QUARTER_PATTERN)


def _host() -> str:
    h = _raw_host()
    return f"https://{h}" if h else ""


def _log_upstream_failure(action: str, exc: Exception) -> None:
    if isinstance(exc, httpx.HTTPStatusError):
        logger.error(f"{action}: HTTP {exc.response.status_code}: {exc.response.text[:500]}")
    else:
        logger.exception(f"{action}: {exc}")


async def _trigger_job(job_id: int, quarter: str) -> dict:
    if not job_id:
        logger.error("Job trigger requested but no job id is configured; deploy via the bundle so app.yaml receives the job resource.")
        raise HTTPException(status_code=503, detail="This job is not configured for the app.")
    payload = {
        "job_id": job_id,
        "job_parameters": {"quarter": quarter},
    }
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"{_host()}/api/2.2/jobs/run-now",
                headers={
                    "Authorization": f"Bearer {_token()}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            resp.raise_for_status()
            run_id = resp.json().get("run_id")
    except Exception as e:
        _log_upstream_failure(f"Failed to trigger job {job_id}", e)
        raise HTTPException(status_code=502, detail="The job could not be started.")
    if run_id is None:
        logger.error(f"Job {job_id} run-now response had no run_id")
        raise HTTPException(status_code=502, detail="The job could not be started.")
    return {"run_id": run_id}


@router.post("/batch-scoring")
async def run_batch_scoring(request: RunJobRequest):
    return await _trigger_job(BATCH_SCORING_JOB_ID, request.quarter)


@router.post("/quant-analytics")
async def run_quant_analytics(request: RunJobRequest):
    return await _trigger_job(QUANT_ANALYTICS_JOB_ID, request.quarter)


@router.get("/run-status/{run_id}")
async def run_status(run_id: int):
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                f"{_host()}/api/2.1/jobs/runs/get",
                params={"run_id": run_id},
                headers={"Authorization": f"Bearer {_token()}"},
            )
            resp.raise_for_status()
            data = resp.json()
    except Exception as e:
        _log_upstream_failure(f"Failed to get status of run {run_id}", e)
        raise HTTPException(status_code=502, detail="The run status could not be retrieved.")
    return data.get("state", {})
