"""Total credit exposure endpoints (public + private, reconciled, as known at any date)."""

import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from services import exposure_service as svc

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/exposure", tags=["exposure"])


def _safe(fn, *args):
    try:
        return fn(*args)
    except Exception:  # the detail goes to the app log; the page shows a plain message
        logger.exception(f"exposure {fn.__name__} failed")
        return JSONResponse(status_code=502, content={"detail": "Exposure data is unavailable right now."})


@router.get("/summary")
def summary(as_of: str | None = None):
    return _safe(svc.summary, as_of)


@router.get("/borrowers")
def borrowers(as_of: str | None = None):
    return _safe(svc.by_borrower, as_of)


@router.get("/sponsors")
def sponsors(as_of: str | None = None):
    return _safe(svc.by_sponsor, as_of)


@router.get("/borrowers/{entity_id}")
def borrower(entity_id: str, as_of: str | None = None):
    return _safe(svc.borrower_detail, entity_id, as_of)


@router.get("/recon-breaks")
def recon_breaks(as_of: str | None = None):
    return _safe(svc.recon_breaks, as_of)


@router.get("/match-review")
def match_review():
    return _safe(svc.match_review)


@router.get("/reports")
def reports():
    return _safe(svc.report_register)


@router.get("/reports/{report_id}/reproduce")
def reproduce(report_id: str):
    return _safe(svc.reproduce, report_id)


@router.get("/as-known")
def as_known(as_of: str | None = None, known_at: str | None = None):
    return _safe(svc.as_known, as_of, known_at)
