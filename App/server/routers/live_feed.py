"""Live intraday vendor ticks for the Vendor Data Feed page.

The stream is two parts, started and stopped together on demand:
  feed     job vendor_feeds/live_feed_job.py: simulated vendor feed handlers. Each message goes to Zerobus Ingest
           (Delta vf_bronze_intraday_raw, the record) and, enriched, straight to Lakebase live.ticks (the hot path,
           project ironshore-vendor-feeds-live, schema live). Postgres triggers keep live.quotes (latest quote per
           security and vendor) and live.breaches current.
  record   pipeline vendor_feeds/intraday_record_pipeline.py: bronze -> silver micro-batch, the enriched record.
           Triggered: the watchdog runs an update every RECORD_EVERY_S while the stream is live.
This router runs one shared poller against Lakebase and fans changes out to browsers over Server-Sent Events, so
N viewers cost one set of queries.

POST /live/start and /live/stop set the desired state; the watchdog reconciles every 5 s (starts a part that is not
up, e.g. a run that was still terminating) and stops both after IDLE_STOP_S without viewers or MAX_RUN_S of runtime.
The job is started with run-now and stopped by cancelling its runs. The record pipeline never runs a full refresh,
so Delta is never truncated; it resumes from its checkpoint on the bronze table.

live.quotes and live.breaches are never cleared, so they still hold rows from earlier sessions. Only rows committed
since the current feed run started are sent to browsers; older ones are not shown as current.
Delta is the governed record. Lakebase is a serving cache that can be rebuilt from it.
"""

import asyncio
import json
import logging
import os
import time
from contextlib import suppress
from pathlib import Path

import httpx
import psycopg
from psycopg.rows import dict_row
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from services.data_service import _host, _token

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/vendor-feeds/live", tags=["vendor-feeds-live"])

# setup/live_stream.py writes the stream's ids into runtime-ids.json ("live"). Without them the stream is not deployed.
try:
    _LIVE = json.loads((Path(__file__).resolve().parents[2] / "runtime-ids.json").read_text()).get("live") or {}
except (OSError, ValueError):
    _LIVE = {}
FEED_JOB_ID = os.getenv("LIVE_FEED_JOB_ID") or _LIVE.get("feed_job", "")
RECORD_PIPELINE_ID = os.getenv("RECORD_PIPELINE_ID") or _LIVE.get("intraday_record", "")
PARTS = ("feed", "record")
ACTIVE = ("QUEUED", "CREATED", "WAITING_FOR_RESOURCES", "INITIALIZING", "SETTING_UP_TABLES", "RESETTING", "RUNNING", "STOPPING")
RETRY_START_S = 60  # a part that will not stay up is retried at most this often
MAX_START_ATTEMPTS = 3  # then the stream is stopped and the page says why
PART_NAMES = {"feed": "Feed job", "record": "Record pipeline"}
DEAD = ("FAILED", "CANCELED")  # update states that mean a start did not hold
# Job run life cycle -> the pipeline-style update state the page shows.
RUN_STATE = {"QUEUED": "QUEUED", "BLOCKED": "QUEUED", "WAITING_FOR_RETRY": "QUEUED", "PENDING": "WAITING_FOR_RESOURCES",
             "RUNNING": "RUNNING", "TERMINATING": "STOPPING"}
RECORD_EVERY_S = 30  # the record pipeline is triggered: a completed update is healthy and is run again after this
START_GRACE_S = 180  # never auto-stop within this long of a Go live
LB_ENDPOINT = os.getenv("LAKEBASE_ENDPOINT") or _LIVE.get("lakebase_endpoint", "")
LB_HOST = os.getenv("PGHOST") or _LIVE.get("lakebase_host", "")
LB_DB = os.getenv("PGDATABASE", "databricks_postgres")


def _stream_deployed() -> bool:
    """False in a workspace with no Lakebase for the hot path (capabilities.live_stream in runtime-config.json)."""
    try:
        config = json.loads((Path(__file__).resolve().parents[2] / "runtime-config.json").read_text())
    except (OSError, ValueError):
        config = {}
    if not (FEED_JOB_ID and RECORD_PIPELINE_ID and LB_HOST):
        return False
    return config.get("capabilities", {}).get("live_stream") is not False


STREAM_DEPLOYED = _stream_deployed()


def _require_stream() -> None:
    if not STREAM_DEPLOYED:
        raise HTTPException(404, "The intraday stream is not deployed in this workspace.")
POLL_S = 0.4
IDLE_STOP_S = 600
MAX_RUN_S = 90 * 60

QUOTE_COLS = ("security_id, vendor, vendor_rank, display_ticker, liq_class, price, prev_price, eod_price, consensus, tolerance, breach, "
              "n_ticks, trade_size, side, odd_lot, extract(epoch from asof_ts)::float8 AS asof, "
              "extract(epoch from event_ts)::float8 AS pub, extract(epoch from ingested_at)::float8 AS ts")
BREACH_COLS = ("id, seq, security_id, vendor, display_ticker, price, consensus, tolerance, trade_size, "
               "extract(epoch from asof_ts)::float8 AS asof, "
               "extract(epoch from event_ts)::float8 AS event_ts, extract(epoch from ingested_at)::float8 AS ts")
# Per source over the last minute: update rate, source latency (as-of -> published) and pipeline latency (published -> Lakebase).
SOURCE_STATS_SQL = """
    SELECT vendor AS source, count(*)::int AS n,
           count(DISTINCT security_id)::int AS instruments,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch from event_ts - asof_ts)) AS src_p50_s,
           max(extract(epoch from event_ts - asof_ts))::float8 AS src_max_s,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch from ingested_at - event_ts)) * 1000 AS pipe_p50_ms,
           extract(epoch from now() - max(ingested_at))::float8 AS age_s,
           extract(epoch from max(asof_ts))::float8 AS last_asof
    FROM live.ticks WHERE ingested_at > now() - interval '60 seconds' AND asof_ts IS NOT NULL
    GROUP BY vendor"""


def _api(method: str, path: str, **kw) -> dict:
    r = httpx.request(method, f"https://{_host()}{path}", headers={"Authorization": f"Bearer {_token()}"}, timeout=20, **kw)
    if r.status_code >= 400:
        logger.warning(f"live feed: {method} {path} returned {r.status_code}: {r.text[:400]}")
        raise HTTPException(r.status_code, f"The Databricks API returned HTTP {r.status_code}.")
    return r.json() if r.content else {}


def _pg_user() -> str:
    if os.getenv("PGUSER"):
        return os.environ["PGUSER"]
    return os.getenv("DATABRICKS_CLIENT_ID") or _api("GET", "/api/2.0/preview/scim/v2/Me")["userName"]


async def _connect() -> psycopg.AsyncConnection:
    cred = await asyncio.to_thread(_api, "POST", "/api/2.0/postgres/credentials", json={"endpoint": LB_ENDPOINT})
    user = await asyncio.to_thread(_pg_user)
    return await psycopg.AsyncConnection.connect(
        host=LB_HOST, dbname=LB_DB, user=user, password=cred["token"], sslmode="require", autocommit=True,
        connect_timeout=15, row_factory=dict_row)


def _job_state() -> dict:
    """Latest run of the feed job, in the same shape as a pipeline: state, update_state, update_created (epoch s)."""
    runs = _api("GET", "/api/2.1/jobs/runs/list", params={"job_id": FEED_JOB_ID, "limit": 1}).get("runs") or []
    if not runs:
        return {"state": "IDLE", "update_state": None, "update_created": None}
    run, st = runs[0], runs[0].get("state") or {}
    created = (run.get("start_time") or 0) / 1000 or None
    life = st.get("life_cycle_state")
    if life in RUN_STATE:
        u = RUN_STATE[life]
        return {"state": u if u in ("RUNNING", "STOPPING") else "IDLE", "update_state": u, "update_created": created}
    result = st.get("result_state") or life
    u = "CANCELED" if result == "CANCELED" else "COMPLETED" if result == "SUCCESS" else "FAILED"
    return {"state": "IDLE", "update_state": u, "update_created": created, "message": str(st.get("state_message") or "")[:200]}


def _record_state() -> dict:
    p = _api("GET", f"/api/2.0/pipelines/{RECORD_PIPELINE_ID}")
    upd = (p.get("latest_updates") or [{}])[0]
    created = upd.get("creation_time")
    return {"state": p.get("state"), "update_state": upd.get("state"), "update_created": _epoch(created) if created else None}


def _part_state(k: str) -> dict:
    if k == "feed":
        return _job_state()
    try:  # the tape does not depend on silver: an unreadable record pipeline must not stop the feed
        return _record_state()
    except HTTPException as e:
        return {"state": "UNKNOWN", "update_state": f"HTTP_{e.status_code}", "update_created": None}


def _pipeline_state() -> dict:
    """Feed job state at the top level (what the UI keys on) plus both parts under `pipelines`."""
    all_ = {k: _part_state(k) for k in PARTS}
    return {**all_["feed"], "pipelines": all_}


def _start_part(k: str) -> None:
    if k == "feed":
        _api("POST", "/api/2.1/jobs/run-now", json={"job_id": int(FEED_JOB_ID)})
    else:  # never a full refresh: that would truncate the Delta record
        _api("POST", f"/api/2.0/pipelines/{RECORD_PIPELINE_ID}/updates", json={"full_refresh": False})


def _last_error(k: str, since: float, state: dict) -> str:
    """Why a start did not hold: the run's state message, or the newest pipeline ERROR event since `since`. Read-only."""
    if k == "feed":
        return state.get("message", "")
    with suppress(Exception):
        ev = _api("GET", f"/api/2.0/pipelines/{RECORD_PIPELINE_ID}/events", params={"max_results": 1, "filter": "level='ERROR'"}).get("events") or []
        if ev and _epoch(ev[0]["timestamp"]) >= since - 5:
            return str(ev[0].get("message") or "")[:200]
    return ""


def _stop_all():
    with suppress(HTTPException):
        _api("POST", "/api/2.1/jobs/runs/cancel-all", json={"job_id": int(FEED_JOB_ID)})
    with suppress(HTTPException):
        _api("POST", f"/api/2.0/pipelines/{RECORD_PIPELINE_ID}/stop")


class Hub:
    """Single Lakebase poller shared by every SSE subscriber."""

    def __init__(self):
        self.subs: set[asyncio.Queue] = set()
        self.last_viewer = time.time()
        self.quotes: dict[str, dict] = {}
        self.breaches: list[dict] = []
        self.stats: dict = {}
        self.pipeline: dict = {"state": "UNKNOWN"}
        # Desired state. None until the watchdog first sees the parts (an app restart adopts a running stream).
        self.want: bool | None = None
        self.started_at = 0.0
        self.last_start: dict[str, float] = {}
        self.attempts: dict[str, int] = {}
        self.reported: dict[str, int] = {}  # attempt number whose failure is already in `problems`
        self.problems: dict[str, str] = {}  # part key -> why a start failed or did not hold
        self.notice: str | None = None  # why the server stopped the stream by itself
        # Epoch when the current feed run started. None until the watchdog has read it.
        self.session_start: float | None = None
        self.snapshot_session: float | None = None  # session_start the last snapshot was published for
        self.error: str | None = None
        self._task: asyncio.Task | None = None
        self._watchdog: asyncio.Task | None = None

    def ensure_started(self):
        if not STREAM_DEPLOYED:  # no poller and no watchdog: nothing here may touch the job, the pipeline or Lakebase
            return
        if not self._task or self._task.done():
            self._task = asyncio.create_task(self._run())
        if not self._watchdog or self._watchdog.done():
            self._watchdog = asyncio.create_task(self._watch())

    def snapshot(self) -> dict:
        # Rows committed before the current session are left out, so an old quote is never shown as current.
        s = self.session_start
        quotes = [] if s is None else [q for q in self.quotes.values() if (q.get("ts") or 0) >= s]
        breaches = [] if s is None else [b for b in self.breaches[-60:] if (b.get("ts") or 0) >= s]
        return {"quotes": quotes, "breaches": breaches, "stats": self.stats, "pipeline": self.pipeline, "error": self.error}

    def _payload(self, state: dict) -> dict:
        rec = state["record"]
        if rec.get("update_state") == "COMPLETED" and time.time() - (rec.get("update_created") or 0) < 4 * RECORD_EVERY_S:
            state = {**state, "record": {**rec, "state": "RUNNING", "update_state": "RUNNING"}}  # between triggered updates
        return {**state["feed"], "pipelines": state, "want": self.want,
                "problem": " ".join(self.problems.values()) or None, "notice": self.notice}

    def _publish(self, kind: str, payload: dict):
        msg = f"event: {kind}\ndata: {json.dumps(payload, default=str)}\n\n"
        for q in list(self.subs):
            if q.qsize() > 50:  # slow client: drop it, EventSource reconnects and gets a fresh snapshot
                self.subs.discard(q)
                q.put_nowait(None)
            else:
                q.put_nowait(msg)

    async def _run(self):
        last_ts, last_breach, tick = 0.0, 0, 0
        while True:
            conn = None
            try:
                conn = await _connect()
                started = time.time()
                rows = await (await conn.execute(f"SELECT {QUOTE_COLS} FROM live.quotes")).fetchall()
                self.quotes = {f"{r['security_id']}|{r['vendor']}": r for r in rows}
                last_ts = max((r["ts"] for r in rows), default=0.0)
                self.breaches = list(reversed(await (await conn.execute(
                    f"SELECT {BREACH_COLS} FROM live.breaches ORDER BY id DESC LIMIT 60")).fetchall()))
                last_breach = self.breaches[-1]["id"] if self.breaches else 0
                self.error = None
                self._publish("snapshot", self.snapshot())  # viewers that connected before the first load
                while time.time() - started < 45 * 60:  # reconnect before the 1 h OAuth token expires
                    if self.subs:
                        q = await (await conn.execute(
                            f"SELECT {QUOTE_COLS} FROM live.quotes WHERE ingested_at >= to_timestamp(%s) ORDER BY ingested_at LIMIT 3000",
                            (last_ts - 0.001,))).fetchall()  # float epoch round-trip; re-sent rows are idempotent
                        b = await (await conn.execute(
                            f"SELECT {BREACH_COLS} FROM live.breaches WHERE id > %s ORDER BY id LIMIT 200", (last_breach,))).fetchall()
                        if q:
                            last_ts = q[-1]["ts"]
                            for r in q:
                                self.quotes[f"{r['security_id']}|{r['vendor']}"] = r
                        if b:
                            last_breach = b[-1]["id"]
                            self.breaches = (self.breaches + b)[-60:]
                        if tick % 5 == 0:
                            s = await (await conn.execute("""
                                SELECT count(*)::int AS n,
                                       percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch from ingested_at - event_ts)) * 1000 AS p50_ms,
                                       percentile_cont(0.99) WITHIN GROUP (ORDER BY extract(epoch from ingested_at - event_ts)) * 1000 AS p99_ms,
                                       extract(epoch from now() - max(ingested_at))::float8 AS age_s,
                                       (array_agg(rate_bp ORDER BY seq DESC))[1] AS rate_bp,
                                       (array_agg(spread_bp ORDER BY seq DESC))[1] AS spread_bp,
                                       max(seq) AS seq
                                FROM live.ticks WHERE ingested_at > now() - interval '5 seconds'""")).fetchone()
                            self.stats = {**s, "tps": round(s["n"] / 5, 1), "server_ts": time.time(), "sources": self.stats.get("sources", [])}
                        if tick % 5 == 0:
                            self.stats["sources"] = await (await conn.execute(SOURCE_STATS_SQL)).fetchall()
                        if q or b or tick % 5 == 0:
                            self._publish("delta", {"quotes": q, "breaches": b, "stats": self.stats, "pipeline": self.pipeline})
                        tick += 1
                    await asyncio.sleep(POLL_S)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # the page gets a plain message; the detail goes to the app log; retry with backoff
                logger.warning(f"live hub: {type(e).__name__}: {e}"[:400])
                self.error = "Lakebase connection lost, retrying."
                self.stats = {}  # no fresh telemetry, so the page must not show the stream as running
                self._publish("delta", {"quotes": [], "breaches": [], "stats": self.stats, "pipeline": self.pipeline, "error": self.error})
                await asyncio.sleep(5)
            finally:
                if conn is not None:
                    with suppress(Exception):
                        await conn.close()

    def _give_up(self, key: str):
        """The feed job would not start: stop asking, stop the record pipeline, and say so on the page."""
        logger.warning(f"live hub: giving up on the {key} part after {MAX_START_ATTEMPTS} attempts")
        self.want = False
        self.notice = (f"{PART_NAMES[key]} did not start after {MAX_START_ATTEMPTS} attempts, so the stream was stopped. "
                       "See the job run, then press Go live to try again.")
        self.problems.clear()
        _stop_all()

    def reconcile(self) -> dict:
        """Drive the feed job and the record pipeline to the desired state. Starting is idempotent: a part that is
        already active (including one still stopping from a previous Stop) is left alone and picked up on the next
        pass, so a quick Stop then Go live never starts a second feed run."""
        state = {k: _part_state(k) for k in PARTS}
        if self.want:
            for k in PARTS:
                s = state[k]
                if k == "record" and s.get("update_state") == "COMPLETED" and self.attempts.get(k):
                    # A triggered update that finished is a success: clear any failure and run the next one when due.
                    self.problems.pop(k, None)
                    self.attempts[k] = 0
                    self.reported.pop(k, None)
                if k == "record" and s.get("update_state") == "COMPLETED":
                    if time.time() - self.last_start.get(k, 0) > RECORD_EVERY_S:
                        self.last_start[k] = time.time()
                        with suppress(HTTPException):
                            _start_part(k)
                    continue
                active = s["state"] == "RUNNING" or s.get("update_state") in ACTIVE
                if active:
                    if s["state"] == "RUNNING" and s.get("update_state") == "RUNNING":
                        self.problems.pop(k, None)
                        self.attempts.pop(k, None)
                    continue
                if (k in self.last_start and time.time() - self.last_start[k] > 10 and (s.get("update_state") in DEAD or s["state"] == "FAILED")
                        and self.reported.get(k) != self.attempts.get(k)):
                    # A start from this Go live did not hold. Say so instead of retrying behind a spinner.
                    self.reported[k] = self.attempts.get(k, 1)
                    why = _last_error(k, self.last_start[k], s)  # logged, not shown: the text can carry internal detail
                    self.problems[k] = (f"{PART_NAMES[k]} did not start ({(s.get('update_state') or s['state'] or 'unknown').lower()}, "
                                        f"attempt {self.attempts.get(k, 1)} of {MAX_START_ATTEMPTS}). See the "
                                        + ("job run." if k == "feed" else "pipeline event log."))
                    if why:
                        logger.warning(f"live hub: {k}: {why}")
                    logger.warning(f"live hub: {self.problems[k]}")
                if self.attempts.get(k, 0) >= MAX_START_ATTEMPTS:
                    if time.time() - self.last_start.get(k, 0) > RETRY_START_S:  # the last attempt has had its chance
                        if k != "record":
                            self._give_up(k)
                            break
                        # The tape does not depend on silver: keep it up and stop retrying the pipeline. Bronze still lands.
                        self.problems[k] = (f"Record pipeline did not start after {MAX_START_ATTEMPTS} attempts. The stream continues "
                                            "and Zerobus still lands bronze, but silver is not updated. See the pipeline event log.")
                    continue
                if not self.want:  # Stop was pressed while this pass was running
                    break
                if time.time() - self.last_start.get(k, 0) > RETRY_START_S:
                    # Feed job: a new run continues seq from Lakebase. Record pipeline: resumes from its bronze checkpoint.
                    self.last_start[k] = time.time()
                    self.attempts[k] = self.attempts.get(k, 0) + 1
                    try:
                        _start_part(k)
                    except HTTPException as e:  # e.g. no permission, or a conflicting update: shown in the UI
                        self.problems[k] = (f"{PART_NAMES[k]} could not be started (HTTP {e.status_code}, "
                                            f"attempt {self.attempts[k]} of {MAX_START_ATTEMPTS}).")
                        logger.warning(f"live hub: {self.problems[k]}")
                        self.reported[k] = self.attempts[k]  # keep this message; the stale update state says less
                        continue
                    # An earlier failure message stays up until this part is running.
                    logger.info(f"live hub: started {k} (was {s['state']}/{s.get('update_state')})")
                    state[k] = _part_state(k)
        self.session_start = state["feed"].get("update_created")
        self.pipeline = self._payload(state)
        return self.pipeline

    async def _watch(self):
        while True:
            try:
                if self.subs:
                    self.last_viewer = time.time()
                if self.want is None:  # first pass after an app restart: adopt a stream that is already running
                    st = await asyncio.to_thread(_pipeline_state)
                    self.want = any(p.get("state") == "RUNNING" for p in st["pipelines"].values())
                    self.started_at = time.time()
                await asyncio.to_thread(self.reconcile)
                if self.session_start != self.snapshot_session:  # a new session began, or the first read: resend without older rows
                    self.snapshot_session = self.session_start
                    self._publish("snapshot", self.snapshot())
                # Runtime is the feed run's age: the record pipeline runs short triggered updates.
                feed = self.pipeline["pipelines"]["feed"]
                running = [p for p in self.pipeline["pipelines"].values() if p.get("state") == "RUNNING"]
                age = time.time() - feed["update_created"] if feed.get("state") == "RUNNING" and feed.get("update_created") else 0
                idle = time.time() - self.last_viewer
                if running and time.time() - self.started_at > START_GRACE_S and (idle > IDLE_STOP_S or age > MAX_RUN_S):
                    logger.info(f"live hub: stopping the stream (idle {idle:.0f}s, running {age:.0f}s)")
                    self.want = False
                    self.problems.clear()
                    self.notice = (f"Stream stopped automatically after {MAX_RUN_S // 60} minutes of runtime." if age > MAX_RUN_S
                                   else f"Stream stopped automatically after {IDLE_STOP_S // 60} minutes with no viewers.") + " Press Go live to restart."
                    await asyncio.to_thread(_stop_all)
                    self.pipeline = {**self.pipeline, "want": False, "problem": None, "notice": self.notice}
            except Exception as e:
                logger.warning(f"live watchdog: {e}")
            await asyncio.sleep(5 if (self.subs or self.want) else 30)


def _epoch(iso: str) -> float:
    from datetime import datetime
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


hub = Hub()


@router.get("/stream", dependencies=[Depends(_require_stream)])
async def stream(request: Request):
    hub.ensure_started()
    q: asyncio.Queue = asyncio.Queue()
    hub.subs.add(q)
    hub.last_viewer = time.time()

    async def gen():
        try:
            yield "retry: 3000\n\n"
            yield f"event: snapshot\ndata: {json.dumps(hub.snapshot(), default=str)}\n\n"
            while not await request.is_disconnected():
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                if msg is None:
                    break
                yield msg
        finally:
            hub.subs.discard(q)
            hub.last_viewer = time.time()

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/status", dependencies=[Depends(_require_stream)])
async def status():
    hub.ensure_started()
    return {**(await asyncio.to_thread(_pipeline_state)), "feed_job_id": FEED_JOB_ID, "record_pipeline_id": RECORD_PIPELINE_ID,
            "viewers": len(hub.subs), "stats": hub.stats, "error": hub.error}


@router.post("/start", dependencies=[Depends(_require_stream)])
async def start():
    hub.ensure_started()  # the watchdog must run even if nobody opens the stream
    return await asyncio.to_thread(_start)


def _start() -> dict:
    hub.want = True
    hub.started_at = hub.last_viewer = time.time()
    hub.last_start.clear()
    hub.attempts.clear()
    hub.reported.clear()
    hub.problems.clear()
    hub.notice = None
    return hub.reconcile()


@router.post("/stop", dependencies=[Depends(_require_stream)])
async def stop():
    return await asyncio.to_thread(_stop)


def _stop() -> dict:
    hub.want = False
    hub.problems.clear()
    hub.notice = None
    _stop_all()
    hub.pipeline = hub._payload(_pipeline_state()["pipelines"])
    return hub.pipeline


# ── record path (Delta) ──────────────────────────────────────────────────────────────────────────────────────

def _record() -> dict:
    """Delta record of the same stream: per-source volume and lag, plus a parity check against Lakebase."""
    from services.data_service import CATALOG, query

    bz, sv = f"{CATALOG}.portfolio_monitor.vf_bronze_", f"{CATALOG}.portfolio_monitor.vf_silver_"
    sources = query(f"""
        SELECT vendor AS source, count(*) AS rows_today, count(DISTINCT security_id) AS instruments,
               sum(CAST(breach AS INT)) AS breaches_today, max(event_ts) AS last_published,
               percentile(unix_millis(ingested_at) - unix_millis(event_ts), 0.5) / 1000.0 AS publish_to_delta_p50_s
        FROM {sv}intraday_ticks WHERE asof_date = to_date(to_utc_timestamp(current_timestamp(), current_timezone()))
        GROUP BY vendor ORDER BY vendor""")  # today in UTC whatever the warehouse time zone, as labelled in the UI
    # Two UTC days here on purpose: freshness must still resolve just after midnight UTC. raw_rows is not shown as "today".
    # Bronze is what Zerobus landed; freshness is the age of the newest published message there.
    raw = query(f"""
        SELECT count(*) AS raw_rows, min(published_ts) AS first_published_ts, max(published_ts) AS last_published_ts,
               (unix_millis(current_timestamp()) - unix_millis(max(published_ts))) / 1000.0 AS freshness_s
        FROM {bz}intraday_raw WHERE published_ts >= current_timestamp() - INTERVAL 2 DAYS""")
    # Parity: rows Delta holds for the seqs currently in the Lakebase ring buffer (last ~5 minutes), compared by value.
    recent = query(f"""
        SELECT seq, vendor, security_id, round(price, 4) AS price, round(consensus, 4) AS consensus, breach
        FROM {sv}intraday_ticks WHERE event_ts > current_timestamp() - INTERVAL 3 MINUTES
          AND event_ts < current_timestamp() - INTERVAL 30 SECONDS""")
    return {"sources": sources, "raw": raw[0] if raw else {}, "recent": recent}


@router.get("/record", dependencies=[Depends(_require_stream)])
async def record():
    rec = await asyncio.to_thread(_record)
    recent = rec.pop("recent")
    parity = {"compared": 0, "matched": 0, "missing_in_lakebase": 0}
    if recent:
        conn = await _connect()
        try:
            seqs = [r["seq"] for r in recent]
            rows = await (await conn.execute(
                "SELECT seq, vendor, security_id, round(price::numeric, 4)::float8 AS price, "
                "round(consensus::numeric, 4)::float8 AS consensus, breach FROM live.ticks WHERE seq = ANY(%s)", (seqs,))).fetchall()
        finally:
            await conn.close()
        lb = {r["seq"]: r for r in rows}
        for r in recent:
            o = lb.get(r["seq"])
            if o is None:
                parity["missing_in_lakebase"] += 1  # ring slot already overwritten
                continue
            parity["compared"] += 1
            if (o["vendor"], o["security_id"], o["breach"]) == (r["vendor"], r["security_id"], r["breach"]) \
                    and abs(o["price"] - r["price"]) < 1e-6 and abs(o["consensus"] - r["consensus"]) < 1e-6:
                parity["matched"] += 1
    return {**rec, "parity": parity}


@router.get("/record/{security_id}", dependencies=[Depends(_require_stream)])
async def record_security(security_id: str, minutes: int = 120):
    """Intraday history for one security from Delta (all sources), oldest first."""
    from services.data_service import CATALOG, query

    if not security_id.replace("_", "").isalnum() or len(security_id) > 30:
        raise HTTPException(400, "bad security id")
    minutes = max(5, min(minutes, 24 * 60))
    return await asyncio.to_thread(query, f"""
        SELECT vendor, price, consensus, tolerance, breach, trade_size, side, odd_lot,
               unix_millis(asof_ts) / 1000.0 AS asof, unix_millis(event_ts) / 1000.0 AS pub
        FROM {CATALOG}.portfolio_monitor.vf_silver_intraday_ticks
        WHERE security_id = '{security_id}' AND asof_ts > current_timestamp() - INTERVAL {minutes} MINUTES
        ORDER BY asof_ts LIMIT 5000""")
