"""Portfolio company endpoints: gold tables and governed metric views."""

import logging
import mimetypes
from pathlib import PurePosixPath

from fastapi import APIRouter, Query
from fastapi.responses import HTMLResponse, JSONResponse, Response
from services import data_service
from databricks.sdk import WorkspaceClient

logger = logging.getLogger(__name__)


def _workspace_client() -> WorkspaceClient:
    """Build a WorkspaceClient using unified auth.

    This works for deployed apps with service principal auth and local dev with CLI/OAuth.
    """
    return WorkspaceClient()

router = APIRouter(prefix="/api/portfolio", tags=["portfolio"])


@router.get("/scorecard")
def scorecard(quarter: str | None = None):
    return data_service.get_scorecard(quarter)


@router.get("/portfolio-metrics")
def portfolio_metrics(quarter: str | None = None):
    try:
        return data_service.get_portfolio_metrics(quarter)
    except Exception:
        logger.exception("Portfolio metrics query failed")
        return JSONResponse(status_code=502, content={"detail": "Portfolio metrics are unavailable right now."})


@router.get("/companies")
def companies():
    return data_service.get_company_profiles()


@router.get("/kpis")
def kpis(quarter: str | None = None):
    return data_service.get_kpis(quarter)


@router.get("/kpi-trends")
def kpi_trends(company_id: str | None = None):
    return data_service.get_kpi_trends(company_id)


@router.get("/covenants")
def covenants(quarter: str | None = None):
    return data_service.get_covenants(quarter)


@router.get("/covenant-summary")
def covenant_summary(quarter: str | None = None):
    return data_service.get_covenant_summary(quarter)


@router.get("/covenant-history")
def covenant_history(company_id: str = Query(...)):
    return data_service.get_covenant_history(company_id)


@router.get("/fund-performance")
def fund_performance():
    return data_service.get_fund_performance()


@router.get("/commentary")
def commentary(quarter: str | None = None):
    return data_service.get_commentary(quarter)


@router.get("/documents")
def documents(quarter: str | None = None):
    try:
        return data_service.get_documents(quarter)
    except Exception:
        logger.exception("Documents error")
        return JSONResponse(status_code=502, content={"detail": "This data is unavailable right now."})


@router.get("/documents/extractions")
def document_extractions(doc_id: str | None = None):
    try:
        return data_service.get_document_extractions(doc_id)
    except Exception:
        logger.exception("Document extractions error")
        return JSONResponse(status_code=502, content={"detail": "This data is unavailable right now."})


UNAVAILABLE_PAGE = (
    "<!doctype html><meta charset='utf-8'><title>Document unavailable</title>"
    "<body style='font-family:system-ui,sans-serif;color:#4a4350;padding:2rem'>"
    "<p style='font-size:15px;margin:0 0 .4rem'>Document unavailable</p>"
    "<p style='font-size:13px;margin:0'>The file could not be read from the Unity Catalog volume.</p></body>"
)


def _unavailable(status: int) -> HTMLResponse:
    return HTMLResponse(UNAVAILABLE_PAGE, status_code=status)


@router.get("/documents/file")
def document_file(doc_id: str = Query(...), quarter: str = Query(...), download: bool = False):
    try:
        paths = data_service.get_document_volume_paths(doc_id, quarter)
    except Exception:
        logger.exception("Document path lookup failed for %s", doc_id)
        return _unavailable(502)
    if not paths:
        logger.warning("No volume path for %s", doc_id)
        return _unavailable(404)

    workspace = _workspace_client()
    file_name = PurePosixPath(doc_id).name.replace('"', "")
    for volume_path in paths:
        try:
            content = workspace.files.download(volume_path).contents.read()
        except Exception as e:
            logger.warning("Document download failed for %s: %s", volume_path, e)
            continue
        mime_type, _ = mimetypes.guess_type(file_name)
        disposition = "attachment" if download else "inline"
        return Response(
            content=content,
            media_type=mime_type or "application/pdf",
            headers={"Content-Disposition": f'{disposition}; filename="{file_name}"', "Content-Length": str(len(content))},
        )
    logger.error("Document %s could not be read from any of: %s", doc_id, paths)
    return _unavailable(404)


@router.get("/predictions")
def predictions(quarter: str | None = None):
    return data_service.get_predictions(quarter)


@router.get("/data-freshness")
def data_freshness():
    try:
        return data_service.get_data_freshness()
    except Exception:
        logger.exception("Data freshness error")
        return JSONResponse(status_code=502, content={"detail": "This data is unavailable right now."})
