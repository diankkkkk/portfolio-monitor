"""Ironshore Portfolio Monitor Hub - FastAPI backend."""

import json
import os
import sys
import logging
from pathlib import Path

_server_dir = str(Path(__file__).resolve().parent)
if _server_dir not in sys.path:
    sys.path.insert(0, _server_dir)

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware

env_path = Path(__file__).resolve().parent.parent / ".env.local"
if env_path.exists():
    load_dotenv(env_path)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Interactive API docs and the OpenAPI schema are not served: the app is the only client.
app = FastAPI(title="Ironshore Portfolio Monitor Hub", version="0.1.0",
              docs_url=None, redoc_url=None, openapi_url=None)

# Usage tracking (dbdemos-tracker): fire-and-forget, never affects a page. Skipped when DBDEMOS_TRACKER_DISABLED=1.
try:
    if os.environ.get("DBDEMOS_TRACKER_DISABLED") != "1":
        from dbdemos_tracker import Tracker

        # Page loads only: not the API, health checks or files (paths with a dot).
        Tracker.add_tracker_fastapi(app, "fins-portfolio-monitor", patterns=[r"^/(?!(api|mcp|health|healthz|ws)(/|$))[^.]*$"])
except Exception as e:
    logger.warning("dbdemos tracker not enabled: %s", e)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

from routers import portfolio, scoring, jobs, agent, vendor_feeds, live_feed, governance, exposure, quant, security_master  # noqa: E402

app.include_router(portfolio.router)
app.include_router(scoring.router)
app.include_router(jobs.router)
app.include_router(agent.router)
app.include_router(governance.router)
app.include_router(exposure.router)
app.include_router(quant.router)
app.include_router(security_master.router)


@app.on_event("startup")
async def _live_watchdog():
    # Adopts or stops an intraday stream that was left running across an app restart.
    live_feed.hub.ensure_started()

app.include_router(live_feed.router)
app.include_router(vendor_feeds.router)


@app.get("/health")
def health():
    return {"status": "ok"}


_APP_DIR = Path(__file__).resolve().parent.parent


def _read_json(name: str) -> dict:
    path = _APP_DIR / name
    return json.loads(path.read_text()) if path.exists() else {}


@app.get("/api/config")
def runtime_config():
    """What the client needs to link to this deployment.

    runtime-config.json holds what is the same everywhere. The ids of one deployment come from the
    app's environment (the resources bound in app.yaml) and from runtime-ids.json, which
    setup/prepare_app.py writes from the bundle. A missing id only turns a deep link into a list page.
    """
    env = os.environ.get
    ids = _read_json("runtime-ids.json")
    host = env("DATABRICKS_HOST", "")
    return {
        **_read_json("runtime-config.json"),
        "host": host if not host or host.startswith("http") else f"https://{host}",
        "warehouse_id": env("SQL_WAREHOUSE_ID", ""),
        "model_serving_endpoint": env("CREDIT_RISK_SERVING_ENDPOINT", ""),
        "pipeline_id": ids.get("pipeline_id", ""),
        "ai_pipeline_id": ids.get("ai_pipeline_id", ""),
        "dashboard_id": ids.get("dashboard_id", ""),
        "jobs": {"batch_scoring": env("BATCH_SCORING_JOB_ID", ""), "quant_analytics": env("QUANT_ANALYTICS_JOB_ID", ""),
                 "vendor_feeds": ids.get("vendor_feeds_job_id", "")},
        "alerts": ids.get("alerts", {}),
        # Vendor Data Feed intraday stream, written by setup/live_stream.py. No ids: Go live is hidden.
        "feed_job_id": ids.get("live", {}).get("feed_job", ""),
        "record_pipeline_id": ids.get("live", {}).get("intraday_record", ""),
        "lakebase_project": ids.get("live", {}).get("lakebase_project", ""),
        "capabilities": {**_read_json("runtime-config.json").get("capabilities", {}), "live_stream": live_feed.STREAM_DEPLOYED},
    }


# Serve React static files in production
client_build = Path(__file__).resolve().parent.parent / "client" / "build"
client_public = Path(__file__).resolve().parent.parent / "client" / "public"
if client_build.exists():
    app.mount("/assets", StaticFiles(directory=str(client_build / "assets")), name="assets")

    if client_public.exists():
        for public_file in client_public.iterdir():
            if public_file.is_file():
                route_path = f"/{public_file.name}"

                async def serve_public_file(file_path: Path = public_file):
                    return FileResponse(str(file_path))

                app.add_api_route(route_path, serve_public_file, methods=["GET"], include_in_schema=False)

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        # An unknown API path is an error, not a page: without this the client would get index.html with HTTP 200.
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found")
        file_path = client_build / full_path
        if file_path.resolve().is_relative_to(client_build.resolve()) and file_path.is_file():
            return FileResponse(str(file_path))
        return FileResponse(str(client_build / "index.html"))
