"""Shared pieces of the intraday vendor-feed demo:

  live_feed_job.py             simulated vendor feed handlers. Each message goes to Zerobus Ingest (Delta bronze, the
                               record) and, enriched, to Lakebase live.ticks (hot path, tens of ms)
  intraday_record_pipeline.py  Delta bronze -> micro-batch -> silver, enriched again in Spark      (record path, seconds)

The job enriches in Python (enrich_row) and the record pipeline in Spark (enrich): the same formulas, so Lakebase
and Delta hold identical rows, which the app checks row by row on seq. Delta is the record; Lakebase is a
rebuildable serving copy.

Message contract (one row of vf_bronze_intraday_raw; feed names the vendor feed):
  mkt.factors    {seq, source:"MKT",   security_id, price, asof_ts, published_ts}            UST yield (%) or OAS (bp)
  exch.trades    {seq, source:"EXCH",  security_id, price, asof_ts, published_ts}
  ice.cep        {seq, source:"ICE",   security_id, price, asof_ts, published_ts}
  trace.prints   {seq, source:"TRACE", security_id, price, asof_ts, published_ts, trade_size, side}
  bval.snapshots {seq, source:"BVAL",  security_id, price, asof_ts, published_ts}
asof_ts = execution, evaluation or snapshot time; published_ts = source release time (both UTC).
"""

import math
from decimal import ROUND_HALF_UP, Decimal

from pyspark.sql import Column, DataFrame, SparkSession
from pyspark.sql import functions as F

FEED = {"MKT": "mkt.factors", "EXCH": "exch.trades", "ICE": "ice.cep", "TRACE": "trace.prints", "BVAL": "bval.snapshots"}
SOURCES = list(FEED)
HALF_SPREAD = {"IG": 0.15, "HY": 0.35, "DISTRESSED": 1.0}


def universe(spark: SparkSession, catalog: str | None = None) -> DataFrame:
    """Reference data from the latest EOD golden copy: one row per (security, intraday source).

    The feed job collects it to decide what each vendor covers, where to anchor prices and how to enrich the Lakebase
    row; the record pipeline broadcast-joins it to enrich bronze into silver with tolerance, rank and duration.
    """
    C = catalog or spark.conf.get("ironshore.live.catalog", "bank_pmt")
    rows = spark.sql(f"""
        WITH d AS (SELECT MAX(as_of_date) d FROM {C}.portfolio_monitor.vf_gold_golden_prices),
        g AS (SELECT g.*, m.display_ticker, m.liq_class, m.vendor_hierarchy,
                     CAST(COALESCE(m.dur_rate, 0) AS DOUBLE) dur_rate, CAST(COALESCE(m.dur_spread, 0) AS DOUBLE) dur_spread
              FROM {C}.portfolio_monitor.vf_gold_golden_prices g
              JOIN {C}.portfolio_monitor.vf_silver_security_master m USING (security_id)
              WHERE g.as_of_date = (SELECT d FROM d) AND g.consensus_price IS NOT NULL),
        v AS (SELECT g.*, v.vendor, CAST(v.price AS DOUBLE) AS eod_price
              FROM g JOIN {C}.portfolio_monitor.vf_silver_vendor_prices v ON v.security_id = g.security_id AND v.as_of_date = g.as_of_date
              WHERE v.price IS NOT NULL),
        curve AS (SELECT * FROM {C}.portfolio_monitor.vf_bronze_treasury_par_curve
                  WHERE date = (SELECT MAX(date) FROM {C}.portfolio_monitor.vf_bronze_treasury_par_curve) AND tenor_years IN (2, 5, 10, 30)),
        oas AS (SELECT series_id, MAX_BY(value, date) value FROM {C}.portfolio_monitor.vf_bronze_fred_ice_bofa
                WHERE series_id IN ('BAMLC0A0CM', 'BAMLH0A0HYM2') AND value IS NOT NULL GROUP BY series_id),
        u AS (
          SELECT CONCAT('MKT_UST', CAST(tenor_years AS INT), 'Y') security_id, 'MKT' vendor, 0 vendor_rank,
                 CONCAT('UST ', CAST(tenor_years AS INT), 'Y') display_ticker, 'MARKET' liq_class,
                 CAST(yield_pct AS DOUBLE) eod_price, CAST(yield_pct AS DOUBLE) eod_consensus, CAST(NULL AS DOUBLE) tolerance,
                 0D dur_rate, 0D dur_spread, 1D m_rate, 0D m_spread, 0D half_spread
          FROM curve
          UNION ALL
          SELECT CONCAT('MKT_', series_id), 'MKT', 0, IF(series_id = 'BAMLC0A0CM', 'IG OAS', 'HY OAS'), 'MARKET',
                 value * 100, value * 100, NULL, 0, 0, 0, IF(series_id = 'BAMLC0A0CM', 1, 3), 0
          FROM oas
          UNION ALL
          SELECT security_id, vendor, CAST(COALESCE(array_position(split(vendor_hierarchy, '>'), vendor), 9) AS INT),
                 display_ticker, liq_class, eod_price, CAST(consensus_price AS DOUBLE), CAST(tolerance AS DOUBLE),
                 dur_rate, dur_spread, 0, 0, 0
          FROM v
          WHERE (vendor = 'EXCH' AND liq_class = 'EQUITY')
             OR (vendor IN ('ICE', 'BVAL') AND liq_class IN ('IG', 'HY', 'DISTRESSED', 'SECURITIZED'))
          UNION ALL
          SELECT security_id, 'TRACE', 50, display_ticker, liq_class,
                 CAST(consensus_price AS DOUBLE), CAST(consensus_price AS DOUBLE), CAST(tolerance AS DOUBLE), dur_rate, dur_spread, 0, 0,
                 CASE liq_class WHEN 'IG' THEN {HALF_SPREAD['IG']} WHEN 'HY' THEN {HALF_SPREAD['HY']} ELSE {HALF_SPREAD['DISTRESSED']} END
          FROM g WHERE liq_class IN ('IG', 'HY', 'DISTRESSED')
        )
        SELECT * FROM u ORDER BY vendor, security_id
    """).collect()
    schema = ("idx LONG, security_id STRING, vendor STRING, vendor_rank INT, display_ticker STRING, liq_class STRING, "
              "eod_price DOUBLE, eod_consensus DOUBLE, tolerance DOUBLE, dur_rate DOUBLE, dur_spread DOUBLE, "
              "m_rate DOUBLE, m_spread DOUBLE, half_spread DOUBLE")
    return spark.createDataFrame([(i, *r) for i, r in enumerate(rows)], schema)


def _map(d: dict) -> Column:
    return F.create_map(*[F.lit(x) for kv in d.items() for x in kv])


SPREAD_BETA = _map({"IG": 1.0, "HY": 3.0, "DISTRESSED": 7.0, "SECURITIZED": 0.8, "EQUITY": 0.0, "MARKET": 0.0})
NOISE_PCT = _map({"IG": 0.012, "HY": 0.03, "DISTRESSED": 0.09, "SECURITIZED": 0.015, "EQUITY": 0.04, "MARKET": 0.0})


# Intraday market factors: smooth functions of time (seconds), so every source and both paths agree on them.
# Each has a Spark form (Column) and a Python form (float, suffix _f) that must stay identical.
def rate_bp(t: Column) -> Column:
    return 2.4 * F.sin(t / 211) + 1.3 * F.sin(t / 47 + 1.1) + 0.6 * F.sin(t / 11.3 + 2.0)


def spread_bp(t: Column) -> Column:
    return 1.8 * F.sin(t / 173 + 0.4) + 0.9 * F.sin(t / 37 + 2.7) + 0.4 * F.sin(t / 9.1)


def equity_bp(t: Column) -> Column:
    return 22 * F.sin(t / 157 + 0.9) + 11 * F.sin(t / 29 + 0.3) + 5 * F.sin(t / 6.7)


def move(t: Column) -> Column:
    """Duration-model price change since the EOD anchor at as-of time t."""
    beta = F.coalesce(SPREAD_BETA[F.col("liq_class")], F.lit(1.0))
    return (F.when(F.col("liq_class") == "EQUITY", F.col("eod_price") * equity_bp(t) / 1e4)
            .otherwise(-(F.col("dur_rate") * rate_bp(t) + F.col("dur_spread") * spread_bp(t) * beta) / 100))


def epoch(c: str) -> Column:
    return F.unix_micros(F.col(c)) / 1e6


def enrich(msgs: DataFrame, ref: DataFrame) -> DataFrame:
    """Messages (bronze rows) + reference data -> serving rows (model fair value, tolerance check). Deterministic, and
    the same formulas as enrich_row(), so silver rows equal the Lakebase rows the feed job wrote for the same seq."""
    v = F.col("vendor")
    ta = epoch("asof_ts")
    tp = epoch("published_ts")
    odd = (v == "TRACE") & (F.col("trade_size") < 100_000)
    fair = F.col("eod_consensus") + move(ta)
    consensus = F.when(v == "MKT", F.col("price")).when(v == "EXCH", F.col("eod_price") + move(ta)).otherwise(fair)
    return (
        msgs.withColumnRenamed("source", "vendor")
        .join(F.broadcast(ref.drop("idx", "m_rate", "m_spread", "half_spread")), ["security_id", "vendor"])
        .withColumn("odd_lot", F.coalesce(odd, F.lit(False)))
        .withColumn("consensus", F.round(consensus, 4))
        .withColumn("breach", F.coalesce(
            v.isin("ICE", "BVAL", "TRACE") & ~F.col("odd_lot") & (F.abs(F.col("price") - F.col("consensus")) > F.col("tolerance")),
            F.lit(False)))
        .select(
            "seq", F.col("published_ts").alias("event_ts"), "asof_ts", "feed",
            "security_id", "vendor", "vendor_rank", "display_ticker", "liq_class",
            "price", "eod_price", "consensus", "tolerance",
            F.round(rate_bp(tp), 3).alias("rate_bp"), F.round(spread_bp(tp), 3).alias("spread_bp"),
            "breach", "trade_size", "side", "odd_lot",
        )
    )


# ── Python forms, used by live_feed_job.py for the Lakebase row ─────────────────────────────────────────────────────

SPREAD_BETA_F = {"IG": 1.0, "HY": 3.0, "DISTRESSED": 7.0, "SECURITIZED": 0.8, "EQUITY": 0.0, "MARKET": 0.0}
NOISE_PCT_F = {"IG": 0.012, "HY": 0.03, "DISTRESSED": 0.09, "SECURITIZED": 0.015, "EQUITY": 0.04, "MARKET": 0.0}


def rate_bp_f(t: float) -> float:
    return 2.4 * math.sin(t / 211) + 1.3 * math.sin(t / 47 + 1.1) + 0.6 * math.sin(t / 11.3 + 2.0)


def spread_bp_f(t: float) -> float:
    return 1.8 * math.sin(t / 173 + 0.4) + 0.9 * math.sin(t / 37 + 2.7) + 0.4 * math.sin(t / 9.1)


def equity_bp_f(t: float) -> float:
    return 22 * math.sin(t / 157 + 0.9) + 11 * math.sin(t / 29 + 0.3) + 5 * math.sin(t / 6.7)


def move_f(r: dict, t: float) -> float:
    if r["liq_class"] == "EQUITY":
        return r["eod_price"] * equity_bp_f(t) / 1e4
    beta = SPREAD_BETA_F.get(r["liq_class"], 1.0)
    return -(r["dur_rate"] * rate_bp_f(t) + r["dur_spread"] * spread_bp_f(t) * beta) / 100


def round_half_up(x: float | None, digits: int) -> float | None:
    """Spark's round() on a double: half up on the decimal form of the value (Python's round() is half even)."""
    if x is None or math.isnan(x) or math.isinf(x):
        return x
    return float(Decimal(repr(x)).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP))


def enrich_row(msg: dict, ref: dict) -> dict:
    """One message + its reference row -> the Lakebase live.ticks row. Same rules as enrich().
    msg: seq, feed, source, security_id, price, asof_ts, published_ts (epoch micros), trade_size, side."""
    v = msg["source"]
    ta, tp = msg["asof_ts"] / 1e6, msg["published_ts"] / 1e6
    price = msg["price"]
    odd = v == "TRACE" and msg["trade_size"] is not None and msg["trade_size"] < 100_000
    if v == "MKT":
        consensus = price
    elif v == "EXCH":
        consensus = ref["eod_price"] + move_f(ref, ta)
    else:
        consensus = ref["eod_consensus"] + move_f(ref, ta)
    consensus = round_half_up(consensus, 4)
    tol = ref["tolerance"]
    breach = bool(v in ("ICE", "BVAL", "TRACE") and not odd and tol is not None and abs(price - consensus) > tol)
    return {
        "seq": msg["seq"], "event_ts": msg["published_ts"], "asof_ts": msg["asof_ts"],
        "security_id": msg["security_id"], "vendor": v, "vendor_rank": ref["vendor_rank"],
        "display_ticker": ref["display_ticker"], "liq_class": ref["liq_class"],
        "price": price, "eod_price": ref["eod_price"], "consensus": consensus, "tolerance": tol,
        "rate_bp": round_half_up(rate_bp_f(tp), 3), "spread_bp": round_half_up(spread_bp_f(tp), 3),
        "breach": breach, "trade_size": msg["trade_size"], "side": msg["side"], "odd_lot": odd,
    }
