"""Stress analytics endpoints: governed stress results and the credit risk model card."""

import logging

from fastapi import APIRouter, HTTPException

from services import quant_service as svc

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/quant", tags=["quant"])


def _safe(fn, *args, detail: str):
    try:
        return fn(*args)
    except svc.InvalidRequest as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception:
        logger.exception(f"quant {fn.__name__} failed")
        raise HTTPException(status_code=500, detail=detail)


@router.get("/stress")
def stress(quarter: str | None = None, scenario: str | None = None):
    return _safe(svc.stress, quarter, scenario, detail="Stress results could not be loaded.")


@router.get("/model-card")
def model_card():
    return _safe(svc.model_card, detail="The model card could not be loaded.")
