"""Vendor Data Feed endpoints: feed observability plus market/reference data viewing.

Tables are written by vendor_feeds/vendor_feeds_job.py as bank_pmt.portfolio_monitor.vf_<layer>_<table>.
"""

import functools
import logging
import re

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from services.data_service import CATALOG, query

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/vendor-feeds", tags=["vendor-feeds"])

B, S, G = (f"{CATALOG}.portfolio_monitor.vf_{x}_" for x in ("bronze", "silver", "gold"))
_ID = re.compile(r"^[A-Za-z0-9]{6,20}$")
_INDEX_PREFIX = {"index_icebofa_const": "ICE BofA", "index_bbg_const": "Bloomberg US MBS", "index_bbg_muni": "Bloomberg Municipal"}


def _safe(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except HTTPException:
            raise
        except Exception:  # the detail goes to the app log; the page shows a plain message
            logger.exception(f"vendor-feeds {fn.__name__} failed")
            return JSONResponse(status_code=502, content={"detail": "Vendor feed data is unavailable right now."})
    return wrapper


@router.get("/feeds")
@_safe
def feeds():
    """Watchlist: one row per feed with latest delivery, 30-day history and open issues."""
    catalog = query(f"SELECT * FROM {G}feed_catalog")
    history = query(f"""
        SELECT feed_id, business_date, status, arrival_ts, expected_ts, minutes_vs_sla, row_count, expected_rows,
               schema_drift, detail, arrival_basis
        FROM {G}feed_deliveries
        QUALIFY ROW_NUMBER() OVER (PARTITION BY feed_id ORDER BY business_date DESC) <= 30
    """)
    issues = query(f"""
        WITH vend AS (SELECT * FROM VALUES ('ICE','vendor_ice'),('BVAL','vendor_bval'),('LSEG','vendor_lseg'),
             ('PDIR','vendor_pdir'),('MARKIT','vendor_markit'),('LPC','vendor_lpc'),('BROKER','vendor_broker'),
             ('EXCH','vendor_exch') AS v(vendor, feed_id)),
        latest AS (SELECT MAX(as_of_date) d FROM {G}price_exceptions),
        ex AS (SELECT vendor, COUNT(*) n FROM {G}price_exceptions
               WHERE exception_type NOT IN ('VENDOR_OUTLIER', 'LARGE_MOVE_CONFIRMED') AND as_of_date = (SELECT d FROM latest) GROUP BY vendor),
        ch AS (SELECT vendor, COUNT(*) n FROM {G}price_challenges WHERE status <> 'RESOLVED' GROUP BY vendor)
        SELECT v.feed_id, COALESCE(ex.n, 0) AS exceptions_today, COALESCE(ch.n, 0) AS open_challenges
        FROM vend v LEFT JOIN ex USING (vendor) LEFT JOIN ch USING (vendor)
    """)
    dq = query(f"SELECT feed_id, SUM(failed) AS dq_failed FROM {G}dq_checks WHERE severity IN ('HIGH','MEDIUM') GROUP BY feed_id")
    by_feed: dict[str, list] = {}
    for h in history:
        by_feed.setdefault(h["feed_id"], []).append(h)
    iss = {r["feed_id"]: r for r in issues}
    dqm = {r["feed_id"]: r["dq_failed"] for r in dq}
    out = []
    for c in catalog:
        hist = sorted(by_feed.get(c["feed_id"], []), key=lambda r: r["business_date"])
        due = [h for h in hist if h["status"] != "PENDING"]
        last = due[-1] if due else (hist[-1] if hist else None)
        on_time = sum(1 for h in due if h["status"] == "DELIVERED")
        out.append({**c, "latest": last, "next": hist[-1] if hist and hist[-1]["status"] == "PENDING" else None,
                    "history": hist, "on_time_pct": round(100 * on_time / len(due), 1) if due else None,
                    "exceptions_today": (iss.get(c["feed_id"]) or {}).get("exceptions_today", 0),
                    "open_challenges": (iss.get(c["feed_id"]) or {}).get("open_challenges", 0),
                    "dq_failed": dqm.get(c["feed_id"], 0)})
    return out


@router.get("/summary")
@_safe
def summary():
    rows = query(f"""
        WITH d AS (SELECT MAX(as_of_date) d FROM {G}golden_prices)
        SELECT (SELECT d FROM d) AS as_of_date,
               (SELECT COUNT(*) FROM {S}security_master) AS securities,
               (SELECT COUNT(*) FROM {G}golden_prices WHERE as_of_date = (SELECT d FROM d) AND golden_price IS NOT NULL) AS priced,
               (SELECT COUNT(*) FROM {G}golden_prices WHERE as_of_date = (SELECT d FROM d) AND status = 'EXCEPTION') AS exceptions,
               (SELECT COUNT(*) FROM {G}golden_prices WHERE as_of_date = (SELECT d FROM d) AND method = 'FAIR_VALUE_COMMITTEE') AS committee_priced,
               (SELECT COUNT(*) FROM {G}golden_prices WHERE as_of_date = (SELECT d FROM d) AND method IN ('FALLBACK_SECONDARY','PRIOR_DAY')) AS fallback_priced,
               (SELECT COUNT(*) FROM {G}price_challenges WHERE status <> 'RESOLVED') AS open_challenges,
               (SELECT ROUND(AVG(days_open), 1) FROM {G}price_challenges WHERE status = 'RESOLVED') AS avg_days_to_resolve,
               (SELECT COUNT(*) FROM {G}price_challenges WHERE status = 'RESOLVED' AND outcome = 'PRICE_CHANGED') AS challenges_won,
               (SELECT COUNT(*) FROM {G}price_challenges WHERE status = 'RESOLVED') AS challenges_resolved,
               (SELECT ARRAY_JOIN(TRANSFORM(ARRAY_SORT(COLLECT_LIST(STRUCT(sort, fund_name))), x -> x.fund_name), '|') FROM {G}funds) AS fund_names,
               (SELECT ARRAY_JOIN(ARRAY_SORT(COLLECT_SET(CAST(period_date AS STRING))), ' and ') FROM {G}funds) AS nport_period,
               (SELECT MAX(run_ts) FROM {B}ingest_runs) AS last_ingest_ts
    """)
    if not rows:
        return {}
    return {**rows[0], "fund_names": (rows[0]["fund_names"] or "").split("|")}


@router.get("/market")
@_safe
def market():
    """Market strip: Treasury curve (today vs 1M ago), ICE BofA OAS history, fund NAVs and index levels (real), AAA municipal scale (simulated)."""
    curve = query(f"""
        WITH d AS (SELECT DISTINCT date FROM {B}treasury_par_curve),
        pick AS (SELECT MAX(date) AS latest, (SELECT MAX(date) FROM d WHERE date <= DATE_SUB((SELECT MAX(date) FROM d), 30)) AS month_ago FROM d)
        SELECT c.date, c.tenor, c.tenor_years, c.yield_pct, CASE WHEN c.date = p.latest THEN 'latest' ELSE 'month_ago' END AS series
        FROM {B}treasury_par_curve c, pick p WHERE c.date IN (p.latest, p.month_ago) ORDER BY c.tenor_years
    """)
    oas = query(f"""
        SELECT date, series_id, value FROM {B}fred_ice_bofa
        WHERE series_id IN ('BAMLC0A0CM','BAMLH0A0HYM2','BAMLH0A3HYC','BAMLC0A4CBBB') AND date >= DATE_SUB(CURRENT_DATE(), 400)
        ORDER BY date
    """)
    tsy10 = query(f"""SELECT date, yield_pct AS value FROM {B}treasury_par_curve WHERE tenor = '10 Yr' AND date >= DATE_SUB(CURRENT_DATE(), 400) ORDER BY date""")
    navs = query(f"""
        SELECT ticker, name, date, close, kind FROM {B}yahoo_prices WHERE kind IN ('fund_nav', 'index_level')
        QUALIFY ROW_NUMBER() OVER (PARTITION BY ticker ORDER BY date DESC) <= 2
    """)
    muni = query(f"""
        SELECT date, tenor, tenor_years, yield_pct, ust_yield_pct, ratio_pct FROM {S}muni_aaa_scale
        WHERE tenor_years IN (10, 30) QUALIFY DENSE_RANK() OVER (ORDER BY date DESC) <= 2 ORDER BY date, tenor_years
    """)
    return {"curve": curve, "oas": oas, "tsy10": tsy10, "navs": navs, "muni": muni}


@router.get("/feeds/{feed_id}/data")
@_safe
def feed_data(feed_id: str):
    """Data viewer: latest rows of the selected feed, as landed."""
    if not re.match(r"^[a-z0-9_]{3,40}$", feed_id):
        raise HTTPException(400, "bad feed id")
    vendor = {"vendor_ice": "ICE", "vendor_bval": "BVAL", "vendor_lseg": "LSEG", "vendor_pdir": "PDIR", "vendor_markit": "MARKIT",
              "vendor_lpc": "LPC", "vendor_broker": "BROKER", "vendor_exch": "EXCH"}.get(feed_id)
    if vendor:
        sql = f"""SELECT v.as_of_date, m.display_ticker, v.security_id, m.liq_class, v.price, v.stale_days,
                         g.golden_price, ROUND(v.price - g.consensus_price, 4) AS diff_vs_consensus, g.tolerance
                  FROM {S}vendor_prices v JOIN {S}security_master m USING (security_id)
                  JOIN {G}golden_prices g ON g.security_id = v.security_id AND g.as_of_date = v.as_of_date
                  WHERE v.vendor = '{vendor}' AND v.as_of_date = (SELECT MAX(as_of_date) FROM {S}vendor_prices WHERE vendor = '{vendor}')
                  ORDER BY ABS(v.price - g.consensus_price) / g.tolerance DESC LIMIT 300"""
    elif feed_id.startswith("rating_"):
        col = {"rating_sp": "sp_rating", "rating_moodys": "moodys_rating", "rating_fitch": "fitch_rating"}[feed_id]
        sql = f"""SELECT display_ticker, issuer_name, {col} AS rating, sp_rating, moodys_rating, fitch_rating, split_ig_hy, nport_value_usd
                  FROM {S}security_master WHERE {col} IS NOT NULL ORDER BY split_ig_hy DESC, nport_value_usd DESC LIMIT 300"""
    elif feed_id == "index_sp500_const":
        sql = f"""SELECT issuer_name, cusip, display_ticker AS ticker, index_weight_pct, matched_on, fund_ticker AS fund, fund_weight_pct,
                         active_weight_pct, proxy_period, proxy_source, CASE WHEN in_book THEN security_id END AS security_id
                  FROM {G}index_constituents ORDER BY index_weight_pct DESC"""
    elif feed_id.startswith("index_"):
        if feed_id not in _INDEX_PREFIX:
            raise HTTPException(404, "unknown feed")
        flt = f"index_membership LIKE '{_INDEX_PREFIX[feed_id]}%'"
        sql = f"""SELECT index_membership, display_ticker, issuer_name, sp_rating, coupon, maturity_date, ROUND(dur_spread, 2) AS spread_duration
                  FROM {S}security_master WHERE {flt} ORDER BY index_membership, nport_value_usd DESC LIMIT 300"""
    elif feed_id == "muni_aaa_scale":
        sql = f"SELECT date, tenor, yield_pct, ust_yield_pct, ratio_pct FROM {S}muni_aaa_scale ORDER BY date DESC, tenor_years LIMIT 300"
    elif feed_id == "treasury_curve":
        sql = f"SELECT date, tenor, yield_pct FROM {B}treasury_par_curve ORDER BY date DESC, tenor_years LIMIT 280"
    elif feed_id == "fred_ice_bofa":
        sql = f"SELECT date, series_id, series_name, value FROM {B}fred_ice_bofa ORDER BY date DESC, series_id LIMIT 220"
    elif feed_id == "yahoo_prices":
        sql = f"SELECT date, ticker, name, close, adj_close FROM {B}yahoo_prices WHERE kind = 'fund_nav' ORDER BY date DESC, ticker LIMIT 220"
    elif feed_id == "sec_nport":
        sql = f"""SELECT period_date, fund_ticker AS fund, issuer_name, title, cusip, isin, lei, asset_cat, fair_value_level, balance, units,
                         value_usd, ROUND(pct_nav, 3) AS pct_nav, coupon, maturity_date, is_default
                  FROM {B}sec_nport_holdings WHERE period_date = (SELECT MAX(period_date) FROM {B}sec_nport_holdings)
                  ORDER BY value_usd DESC LIMIT 300"""
    elif feed_id == "gleif_lei":
        sql = f"SELECT lei, legal_name, entity_status, registration_status, next_renewal, legal_country FROM {B}gleif_lei_records ORDER BY registration_status DESC, legal_name LIMIT 300"
    elif feed_id == "openfigi":
        sql = f"SELECT security_id, id_type, matched, figi, figi_ticker, exch_code, security_type, market_sector, figi_name FROM {B}openfigi_mapping ORDER BY matched, security_id LIMIT 300"
    else:
        raise HTTPException(404, "unknown feed")
    return query(sql)


@router.get("/securities")
@_safe
def securities():
    """Security watchlist with today's golden price, day change and status."""
    return query(f"""
        WITH g AS (
          SELECT security_id, as_of_date, golden_price, golden_source, method, status, issues, n_vendors, dispersion, tolerance, consensus_price,
                 LAG(golden_price) OVER (PARTITION BY security_id ORDER BY as_of_date) AS prev_price,
                 ROW_NUMBER() OVER (PARTITION BY security_id ORDER BY as_of_date DESC) AS rn
          FROM {G}golden_prices)
        SELECT m.security_id, m.display_ticker, m.issuer_name, m.funds, m.asset_cat, m.liq_class, m.sp_rating, m.moodys_rating, m.fitch_rating,
               m.split_ig_hy, m.nport_value_usd, m.nport_pct_nav, m.fair_value_level, m.primary_vendor, m.index_membership,
               g.golden_price, g.prev_price, g.golden_source, g.method, g.status, g.issues, g.n_vendors, g.dispersion, g.tolerance,
               g.consensus_price, g.as_of_date, CAST(COALESCE(m.dur_rate, 0) AS DOUBLE) AS dur_rate, CAST(COALESCE(m.dur_spread, 0) AS DOUBLE) AS dur_spread,
               (SELECT COUNT(*) FROM {G}price_challenges c WHERE c.security_id = m.security_id AND c.status <> 'RESOLVED') AS open_challenges
        FROM {S}security_master m JOIN g ON g.security_id = m.security_id AND g.rn = 1
        ORDER BY m.nport_value_usd DESC
    """)


@router.get("/securities/{security_id}")
@_safe
def security_detail(security_id: str):
    if not _ID.fullmatch(security_id):
        raise HTTPException(400, "bad security id")
    master = query(f"SELECT * FROM {S}security_master WHERE security_id = '{security_id}'")
    if not master:
        raise HTTPException(404, "not found")
    prices = query(f"""
        SELECT v.as_of_date, v.vendor, v.price, v.stale_days FROM {S}vendor_prices v
        WHERE v.security_id = '{security_id}' ORDER BY v.as_of_date""")
    golden = query(f"SELECT * FROM {G}golden_prices WHERE security_id = '{security_id}' ORDER BY as_of_date")
    challenges = query(f"SELECT * FROM {G}price_challenges WHERE security_id = '{security_id}' ORDER BY opened_date DESC")
    exceptions = query(f"SELECT * FROM {G}price_exceptions WHERE security_id = '{security_id}' ORDER BY as_of_date DESC LIMIT 50")
    ratings = query(f"SELECT * FROM {G}rating_actions WHERE issuer_name = (SELECT issuer_name FROM {S}security_master WHERE security_id = '{security_id}')")
    return {"master": master[0], "prices": prices, "golden": golden, "challenges": challenges, "exceptions": exceptions, "rating_actions": ratings}


@router.get("/events")
@_safe
def events(limit: int = 200):
    limit = max(10, min(limit, 500))
    return query(f"""
        SELECT e.event_ts, e.business_date, e.feed_id, e.event_type, e.severity, e.security_id, e.message, c.vendor, c.feed_name, c.source_type
        FROM {G}feed_events e LEFT JOIN {G}feed_catalog c USING (feed_id)
        ORDER BY e.event_ts DESC LIMIT {limit}""")


@router.get("/challenges")
@_safe
def challenges():
    stats = query(f"""
        SELECT COUNT_IF(status <> 'RESOLVED') AS open, COUNT_IF(status <> 'RESOLVED' AND days_open >= 2) AS aged,
               COUNT_IF(outcome = 'PRICE_CHANGED') AS revised, COUNT_IF(outcome = 'PRICE_UPHELD') AS upheld,
               COUNT_IF(outcome = 'OVERRIDE_PVC') AS override, COUNT(*) AS total, ROUND(AVG(days_open), 1) AS avg_days
        FROM {G}price_challenges""")[0]
    return {"stats": stats, "rows": _challenge_rows()}


def _challenge_rows():
    return query(f"""
        SELECT c.*, m.display_ticker, m.issuer_name, m.liq_class FROM {G}price_challenges c
        JOIN {S}security_master m USING (security_id)
        ORDER BY CASE WHEN c.status = 'RESOLVED' THEN 1 ELSE 0 END, c.opened_date DESC LIMIT 300""")


@router.get("/exceptions")
@_safe
def exceptions():
    return query(f"""
        SELECT e.*, m.display_ticker, m.issuer_name, m.liq_class, m.nport_value_usd FROM {G}price_exceptions e
        JOIN {S}security_master m USING (security_id)
        WHERE e.as_of_date = (SELECT MAX(as_of_date) FROM {G}price_exceptions) AND e.exception_type NOT IN ('VENDOR_OUTLIER', 'LARGE_MOVE_CONFIRMED')
        ORDER BY CASE e.severity WHEN 'HIGH' THEN 0 ELSE 1 END, m.nport_value_usd DESC""")


@router.get("/ratings")
@_safe
def ratings():
    actions = query(f"SELECT * FROM {G}rating_actions ORDER BY action_date DESC")
    splits = query(f"""
        SELECT security_id, display_ticker, issuer_name, sp_rating, moodys_rating, fitch_rating, index_membership, nport_value_usd
        FROM {S}security_master WHERE split_ig_hy ORDER BY nport_value_usd DESC""")
    return {"actions": actions, "splits": splits}


@router.get("/dq")
@_safe
def dq():
    return query(f"""
        SELECT d.*, c.feed_name FROM {G}dq_checks d LEFT JOIN {G}feed_catalog c USING (feed_id)
        ORDER BY CASE d.severity WHEN 'HIGH' THEN 0 WHEN 'MEDIUM' THEN 1 WHEN 'LOW' THEN 2 ELSE 3 END, d.failed DESC""")


@router.get("/fidelity")
@_safe
def fidelity():
    return query(f"SELECT * FROM {G}model_fidelity ORDER BY fund_ticker, as_of_date")


@router.get("/recon")
@_safe
def reconciliation():
    """Position and cash reconciliation, Charles River IBOR vs State Street custody (simulated activity on the real N-PORT book)."""
    funds = query(f"""
        SELECT c.*, p.positions, p.position_breaks, p.aged_breaks, p.break_value_usd
        FROM {G}recon_cash c JOIN (
          SELECT fund_ticker, COUNT(*) AS positions, COUNT_IF(status = 'BREAK') AS position_breaks,
                 COUNT_IF(status = 'BREAK' AND age_days >= 2) AS aged_breaks,
                 SUM(CASE WHEN status = 'BREAK' THEN ABS(market_value_diff) END) AS break_value_usd
          FROM {G}recon_positions GROUP BY fund_ticker) p USING (fund_ticker)
        ORDER BY c.fund_ticker""")
    breaks = query(f"""
        SELECT * FROM {G}recon_positions WHERE status = 'BREAK'
        ORDER BY age_days DESC, ABS(market_value_diff) DESC""")
    cash = query(f"SELECT * FROM {G}recon_cash_activity ORDER BY CASE status WHEN 'BREAK' THEN 0 ELSE 1 END, value_date DESC, fund_ticker")
    return {"funds": funds, "position_breaks": breaks, "cash_activity": cash}
