"""Simulated vendor feed handlers for the intraday stream (Go live on the Vendor Data Feed page).

In production this box is the vendors' own delivery (Bloomberg B-PIPE, ICE CEP API, FINRA BTDS via a market data
vendor, BVAL Data License snapshots, a consolidated equity tape). Here one serverless job plays all five vendors,
each at an illustrative cadence and latency, and writes every message two ways:

  record  Zerobus Ingest -> Delta vf_bronze_intraday_raw (append-only; durable in ~150 ms, in the table in ~5 s).
          The record pipeline (intraday_record_pipeline.py) enriches it into vf_silver_intraday_ticks.
  hot     enrich_row() -> Lakebase live.ticks (20,000-slot ring buffer, batched every 50 ms, tens of ms).
          Postgres triggers keep live.quotes and live.breaches (live_ticks.sql).

No message bus: the job is the producer and Zerobus is the managed ingest into Delta. Both paths carry the same seq
and the same formulas (vendor_feed_common.py), so the app compares Lakebase with Delta row by row.

  feed            source  cadence (default 60 rows/s drawn)    source latency (as of -> published)
  mkt.factors     MKT     ~1 update/s per instrument           sub-second
  exch.trades     EXCH    ~0.5 updates/s per name              sub-second
  ice.cep         ICE     each bond re-evaluated ~every 65 s   sub-second
  trace.prints    TRACE   ~0.25 prints/s across the book       exponential, mean ~80 s, capped at the 15-minute rule
  bval.snapshots  BVAL    hourly as of :00, sent :15 to :20    15 to 20 min
LSEG, PricingDirect, Markit and LPC loans are end of day only and never publish intraday.

The app starts this job from Go live and cancels it on Stop; it also ends itself after --max-minutes.
Zerobus authenticates as a service principal whose OAuth client id and secret are in --secret-scope
(zerobus-client-id, zerobus-client-secret; setup/live_stream.py creates them). Lakebase is written as the run-as user.

Parameters: --catalog --secret-scope --lakebase-endpoint --rows-per-second --max-minutes
"""

import argparse
import datetime as dt
import hashlib
import logging
import math
import os
import random
import sys
import time

# vendor_feed_common.py sits next to this file in the bundle.
sys.path.insert(0, os.path.dirname(os.path.abspath(globals().get("__file__") or sys.argv[0])))

import psycopg  # noqa: E402
from databricks.sdk import WorkspaceClient  # noqa: E402
from pyspark.sql import SparkSession  # noqa: E402
from zerobus.sdk.shared import AckCallback, StreamConfigurationOptions, TableProperties  # noqa: E402
from zerobus.sdk.sync import ZerobusSdk  # noqa: E402

from vendor_feed_common import (FEED, NOISE_PCT_F, SOURCES, enrich_row, move_f, rate_bp_f, round_half_up,  # noqa: E402
                                spread_bp_f, universe)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("live_feed")

RING = 20_000
BATCH_S = 0.05
# Share of drawn rows per source (the rest are not sent). BVAL rows are only kept inside the :15-:20 delivery window.
SHARE = [("MKT", 0.10), ("EXCH", 0.35), ("ICE", 0.20), ("TRACE", 0.004), ("BVAL", 0.055)]
TICK_COLS = ("slot", "seq", "event_ts", "asof_ts", "security_id", "vendor", "vendor_rank", "display_ticker", "liq_class",
             "price", "eod_price", "consensus", "tolerance", "rate_bp", "spread_bp", "breach", "trade_size", "side", "odd_lot")
UPSERT = (f"INSERT INTO live.ticks ({', '.join(TICK_COLS)}) VALUES ({', '.join(['%s'] * len(TICK_COLS))}) "
          f"ON CONFLICT (slot) DO UPDATE SET {', '.join(f'{c} = EXCLUDED.{c}' for c in TICK_COLS if c != 'slot')}")


def _hour_uniform(security_id: str, hour: int, salt: int) -> float:
    """Uniform [0, 1) from the security and the hour, so BVAL re-sends the same hourly snapshot."""
    h = hashlib.blake2b(f"{security_id}|{hour}|{salt}".encode(), digest_size=8).digest()
    return int.from_bytes(h, "big") / 2**64


class Simulator:
    """Draws messages like the five vendors would send them. Only what a vendor sends: id, price, times, size, side."""

    def __init__(self, ref: list[dict], seed: int):
        self.by_source = {s: [r for r in ref if r["vendor"] == s] for s in SOURCES}
        self.rng = random.Random(seed)

    def draw(self, seq: int, now_us: int) -> dict | None:
        rng = self.rng
        u0, lo, src = rng.random(), 0.0, None
        for s, share in SHARE:
            if lo <= u0 < lo + share:
                src = s
                break
            lo += share
        minute = time.gmtime(now_us // 1_000_000).tm_min
        if src is None or not self.by_source[src] or (src == "BVAL" and not 15 <= minute <= 19):
            return None
        r = rng.choice(self.by_source[src])
        hour = now_us // 3_600_000_000
        if src == "BVAL":
            u, u2 = _hour_uniform(r["security_id"], hour, 1), _hour_uniform(r["security_id"], hour, 2)
        else:
            u, u2 = rng.random(), rng.random()
        u3, u4 = rng.random(), rng.random()

        if src == "TRACE":  # report lag after execution: exponential, mean ~80 s, capped at the 15-minute rule
            lag_s = min(900.0, 5.0 - math.log(max(u3, 1e-9)) * 75)
            asof_us = now_us - int(lag_s * 1e6)
        elif src == "BVAL":
            asof_us = hour * 3_600_000_000
        else:
            asof_us = now_us
        ta = asof_us / 1e6

        size = side = None
        if src == "TRACE":
            if u4 < 0.40:
                size = round_half_up(10_000 + u * 85_000, -3)
            elif u4 < 0.80:
                size = round_half_up(100_000 + u * 875_000, -3)
            elif u4 < 0.97:
                size = round_half_up(1_000_000 + u * 3_900_000, -4)
            else:
                size = round_half_up(5_000_000 + u * 20_000_000, -5)
            side = "B" if u2 < 0.45 else "S" if u2 < 0.90 else "D"
        odd = size is not None and size < 100_000
        noise = (u2 - 0.5) * 2 * r["eod_price"] * NOISE_PCT_F.get(r["liq_class"], 0.02) / 100
        # about 1 in 1,000 ICE/TRACE updates (1 in 2,000 BVAL) is off-market by 2 to 3.5x tolerance
        shock = 0.0
        if (src in ("ICE", "TRACE") and u < 0.001) or (src == "BVAL" and u < 0.0005):
            shock = (-1.0 if u < 0.0004 else 1.0) * (r["tolerance"] or 0.0) * (2 + u * 1500)
        fair = r["eod_consensus"] + move_f(r, ta)
        if src == "MKT":
            price = r["eod_price"] + r["m_rate"] * rate_bp_f(ta) / 100 + r["m_spread"] * spread_bp_f(ta)
        elif src == "EXCH":
            price = r["eod_price"] + move_f(r, ta) + noise
        elif src == "TRACE":
            sign = 1.0 if side == "B" else -1.0 if side == "S" else 0.0
            price = fair + sign * r["half_spread"] * (2.5 if odd else 1.0) + noise * (3.0 if odd else 1.0) + shock
        else:
            price = r["eod_price"] + move_f(r, ta) + noise * 0.5 + shock
        return {"seq": seq, "feed": FEED[src], "source": src, "security_id": r["security_id"],
                "price": round_half_up(price, 4), "asof_ts": asof_us, "published_ts": now_us,
                "trade_size": size, "side": side}


class Acks(AckCallback):
    def __init__(self):
        super().__init__()
        self.durable = -1
        self.errors = 0

    def on_ack(self, offset: int):
        self.durable = offset

    def on_error(self, offset: int, error_message: str):
        self.errors += 1
        if self.errors <= 5 or self.errors % 1000 == 0:
            log.warning(f"zerobus: record at offset {offset} not ingested ({self.errors} so far): {error_message[:300]}")


def zerobus_endpoint(w: WorkspaceClient) -> str:
    """https://<workspace-id>.zerobus.<region>.<cloud domain>, from the workspace's metastore assignment and region."""
    workspace_id = w.get_workspace_id()
    region = w.metastores.summary().region
    host = w.config.host.rstrip("/")
    domain = ("azuredatabricks.net" if host.endswith(".azuredatabricks.net")
              else "gcp.databricks.com" if host.endswith(".gcp.databricks.com") else "cloud.databricks.com")
    return f"https://{workspace_id}.zerobus.{region}.{domain}"


def _utc(micros: int) -> dt.datetime:
    return dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(microseconds=micros)


class Lakebase:
    """live.ticks writer. Reconnects with a fresh OAuth credential before the 1 h token expires, or after an error."""

    def __init__(self, w: WorkspaceClient, endpoint: str):
        self.w, self.endpoint = w, endpoint
        self.host = w.api_client.do("GET", f"/api/2.0/postgres/{endpoint}")["status"]["hosts"]["host"]
        self.user = w.current_user.me().user_name
        self.conn: psycopg.Connection | None = None
        self.opened = 0.0

    def _connection(self) -> psycopg.Connection:
        if self.conn is None or self.conn.closed or time.time() - self.opened > 45 * 60:
            if self.conn is not None:
                self.conn.close()
            token = self.w.api_client.do("POST", "/api/2.0/postgres/credentials", body={"endpoint": self.endpoint})["token"]
            self.conn = psycopg.connect(host=self.host, dbname="databricks_postgres", user=self.user, password=token,
                                        sslmode="require", autocommit=True, connect_timeout=15)
            self.opened = time.time()
        return self.conn

    def max_seq(self) -> int:
        return self._connection().execute("SELECT COALESCE(MAX(seq), -1) FROM live.ticks").fetchone()[0]

    def write(self, rows: list[dict]) -> None:
        params = [tuple(_utc(r[c]) if c in ("event_ts", "asof_ts") else r[c] for c in TICK_COLS) for r in rows]
        try:
            with self._connection().cursor() as cur:
                cur.executemany(UPSERT, params)
        except psycopg.OperationalError as e:  # dropped connection: reconnect once; a second failure ends the run
            log.warning(f"lakebase: {e}; reconnecting")
            self.conn = None
            with self._connection().cursor() as cur:
                cur.executemany(UPSERT, params)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--catalog", default="bank_pmt")
    ap.add_argument("--secret-scope", default="ironshore-vendor-feeds")
    ap.add_argument("--lakebase-endpoint", required=True, help="projects/<p>/branches/production/endpoints/primary")
    ap.add_argument("--rows-per-second", type=float, default=60)
    ap.add_argument("--max-minutes", type=float, default=95)
    a = ap.parse_args()

    spark = SparkSession.builder.getOrCreate()
    ref = [r.asDict() for r in universe(spark, a.catalog).collect()]
    counts = {s: sum(r["vendor"] == s for r in ref) for s in SOURCES}
    log.info(f"reference rows: {len(ref)} {counts}")

    w = WorkspaceClient()
    client_id = w.dbutils.secrets.get(a.secret_scope, "zerobus-client-id")
    client_secret = w.dbutils.secrets.get(a.secret_scope, "zerobus-client-secret")
    table = f"{a.catalog}.portfolio_monitor.vf_bronze_intraday_raw"
    endpoint = zerobus_endpoint(w)
    acks = Acks()
    stream = ZerobusSdk(endpoint, w.config.host).create_stream(
        client_id, client_secret, TableProperties(table), StreamConfigurationOptions(ack_callback=acks))
    log.info(f"zerobus stream open: {endpoint} -> {table}")

    lakebase = Lakebase(w, a.lakebase_endpoint)
    # seq never repeats across runs: past the highest in Lakebase and in bronze (Zerobus may hold a few more rows
    # than Lakebase after a cancelled run, and Delta keeps every run even if the ring buffer is recreated).
    bronze_max = spark.sql(f"SELECT COALESCE(MAX(seq), -1) FROM {table}").collect()[0][0]
    seq = max(lakebase.max_seq(), bronze_max) + 1
    ref_of = {(r["security_id"], r["vendor"]): r for r in ref}
    sim = Simulator(ref, seed=seq)
    log.info(f"lakebase {lakebase.host}: starting at seq {seq}, {a.rows_per_second:g} rows/s drawn")

    start = time.time()
    drawn = sent = 0
    last_log = start
    try:
        while time.time() - start < a.max_minutes * 60:
            due = int((time.time() - start) * a.rows_per_second) - drawn
            batch = []
            for _ in range(max(due, 0)):
                drawn += 1
                msg = sim.draw(seq, time.time_ns() // 1000)
                if msg is None:
                    continue
                seq += 1
                stream.ingest_record_offset(msg)  # queues; the SDK sends, acks and retries in the background
                row = enrich_row(msg, ref_of[(msg["security_id"], msg["source"])])
                row["slot"] = row["seq"] % RING
                batch.append(row)
            if batch:
                lakebase.write(batch)
                sent += len(batch)
            if time.time() - last_log > 60:
                last_log = time.time()
                log.info(f"sent {sent} messages (seq {seq}); zerobus durable through offset {acks.durable}, {acks.errors} errors")
            time.sleep(BATCH_S)
    finally:
        log.info(f"stopping after {sent} messages; flushing Zerobus")
        try:
            stream.flush()
            stream.close()
        except Exception as e:  # do not hide an exception that ended the loop
            log.warning(f"zerobus flush or close failed: {e}")
    if acks.errors:
        sys.exit(f"{acks.errors} records were not ingested by Zerobus")


if __name__ == "__main__":
    main()
