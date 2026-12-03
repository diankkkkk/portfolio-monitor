"""Total credit exposure: public + private by borrower and sponsor, reconciled, as known at any date.

Reads the governed objects created by exposure/exposure_pipeline.py and exposure/setup_exposure.sql:
  gold.exposure_metrics                 metric view: every aggregate on the current-knowledge views (KPI tiles,
                                        sponsor chart, borrower table, limit banner) is a MEASURE() on it
  gold.credit_exposure                  one row per position / facility per as-of date (current knowledge)
  gold.credit_exposure_as_known(d, t)   bitemporal table function: exposure exactly as known at t
  gold.exposure_report_register         published reports with the figures as issued
  gold.concentration_limits             Charles River borrower / sponsor limits
  gold.credit_agreement_amendments      executed amendments (prospective)
  silver.entity_resolution              how each source issuer reference was matched
  silver.entity_match_review            review queue: non-LEI matches with the EDM steward decision
  silver.loan_admin_history             every State Street delivery (known_from / known_to)
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from services.data_service import CATALOG, query

G = f"{CATALOG}.portfolio_monitor.gold_"
S = f"{CATALOG}.portfolio_monitor.silver_"
MV = f"{G}exposure_metrics"
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TS = re.compile(r"^\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2})?)?$")
_ID = re.compile(r"^[A-Z]{2}-[0-9A-Z]{2,5}$")


def _date(v: str | None) -> str | None:
    return v if v and _DATE.match(v) else None


def _ts(v: str | None) -> str | None:
    return v.replace("T", " ") if v and _TS.match(v) else None


def _entity(v: str | None) -> str | None:
    return v if v and _ID.match(v) else None


def as_of_dates() -> list[str]:
    rows = query(f"SELECT DISTINCT CAST(as_of_date AS STRING) AS d FROM {G}credit_exposure ORDER BY d DESC")
    return [r["d"] for r in rows]


def _latest(as_of: str | None) -> str:
    return _date(as_of) or as_of_dates()[0]


def summary(as_of: str | None) -> dict:
    d = _latest(as_of)
    m = query(f"""
        SELECT MEASURE(funded_exposure_usd_m) AS funded, MEASURE(undrawn_commitments_usd_m) AS undrawn,
               MEASURE(public_exposure_usd_m) AS public, MEASURE(private_exposure_usd_m) AS private,
               MEASURE(borrowers) AS borrowers, MEASURE(recon_breaks) AS recon_breaks,
               MEASURE(recon_break_usd_m) AS recon_break_usd_m, MEASURE(open_recon_breaks) AS recon_breaks_open
        FROM {MV} WHERE as_of_date = DATE'{d}'
    """)[0]
    both = query(f"""
        SELECT COUNT(*) AS n FROM (
          SELECT entity_id, MEASURE(books) AS books FROM {MV}
          WHERE as_of_date = DATE'{d}' AND entity_type = 'Borrower' GROUP BY entity_id)
        WHERE books = 2
    """)[0]["n"]
    limits = {r["scope"]: r for r in query(f"SELECT scope, rule_id, description, limit_usd_m, warning_pct FROM {G}concentration_limits")}
    workflow = query(f"""
        SELECT COUNT(*) AS match_reviews_total,
               COUNT_IF(review_status IN ('Pending', 'Needs decision')) AS match_reviews_open
        FROM {S}entity_match_review
    """)[0]
    return {"as_of_date": d, **m, "borrowers_in_both_books": both, "limits": limits, "as_of_dates": as_of_dates(), **workflow}


def _limit(scope: str) -> str:
    """Charles River limit for a scope. Limits are reference data, joined to the governed measures, never re-aggregated."""
    return f"(SELECT limit_usd_m, warning_pct FROM {G}concentration_limits WHERE scope = '{scope}')"


def by_borrower(as_of: str | None) -> list[dict]:
    """Exposure per legal entity. Every figure is a MEASURE() on the governed metric view."""
    d = _latest(as_of)
    return query(f"""
        SELECT m.*, l.limit_usd_m, l.warning_pct
        FROM (
          SELECT entity_id, borrower_name, legal_name, entity_type, sector, sponsor_name,
                 ROUND(MEASURE(public_exposure_usd_m), 3) AS public_usd_m,
                 ROUND(MEASURE(private_exposure_usd_m), 3) AS private_usd_m,
                 ROUND(MEASURE(funded_exposure_usd_m), 3) AS funded_usd_m,
                 ROUND(MEASURE(undrawn_commitments_usd_m), 3) AS undrawn_usd_m,
                 MEASURE(positions) AS positions,
                 MEASURE(recon_breaks) AS recon_issues,
                 MEASURE(open_recon_breaks) AS recon_open
          FROM {MV} WHERE as_of_date = DATE'{d}'
          GROUP BY entity_id, borrower_name, legal_name, entity_type, sector, sponsor_name) m
        CROSS JOIN {_limit('BORROWER')} l
        ORDER BY m.funded_usd_m DESC
    """)


def by_sponsor(as_of: str | None) -> list[dict]:
    """Exposure per sponsor. Figures are MEASURE() on the governed metric view; borrower names are its dimension values."""
    d = _latest(as_of)
    return query(f"""
        WITH m AS (
          SELECT sponsor_name,
                 ROUND(MEASURE(funded_exposure_usd_m), 3) AS funded_usd_m,
                 ROUND(MEASURE(undrawn_commitments_usd_m), 3) AS undrawn_usd_m,
                 ROUND(MEASURE(public_exposure_usd_m), 3) AS public_usd_m,
                 ROUND(MEASURE(private_exposure_usd_m), 3) AS private_usd_m,
                 MEASURE(borrowers) AS borrowers
          FROM {MV} WHERE as_of_date = DATE'{d}' GROUP BY sponsor_name),
        names AS (
          SELECT sponsor_name, ARRAY_JOIN(ARRAY_SORT(COLLECT_LIST(borrower_name)), '; ') AS borrower_names
          FROM (SELECT sponsor_name, borrower_name FROM {MV} WHERE as_of_date = DATE'{d}' GROUP BY sponsor_name, borrower_name)
          GROUP BY sponsor_name)
        SELECT COALESCE(m.sponsor_name, 'No sponsor') AS sponsor_name, m.funded_usd_m, m.undrawn_usd_m, m.public_usd_m,
               m.private_usd_m, m.borrowers, n.borrower_names, l.limit_usd_m, l.warning_pct
        FROM m JOIN names n ON n.sponsor_name <=> m.sponsor_name
        CROSS JOIN {_limit('SPONSOR')} l
        ORDER BY m.funded_usd_m DESC
    """)


def borrower_detail(entity_id: str, as_of: str | None) -> dict:
    e, d = _entity(entity_id), _latest(as_of)
    if not e:
        return {"error": "invalid entity_id"}
    positions = query(f"""
        SELECT book, account_name, instrument_type, seniority, coupon_desc, CAST(maturity_date AS STRING) AS maturity_date,
               COALESCE(security_id, facility_id) AS ref, match_method, match_confidence, funded_exposure_usd_m,
               undrawn_usd_m, ibor_funded_usd_m, admin_funded_usd_m, recon_status, recon_break_usd_m,
               CAST(admin_delivered_at AS STRING) AS admin_delivered_at, admin_restated
        FROM {G}credit_exposure WHERE entity_id = '{e}' AND as_of_date = DATE'{d}'
        ORDER BY book DESC, funded_exposure_usd_m DESC
    """)
    resolution = query(f"""
        SELECT r.source_system, r.source_name, r.source_lei, r.source_cusip6, r.match_method, r.match_confidence, r.match_evidence,
               ARRAY_JOIN(r.similar_not_linked, '; ') AS similar_not_linked,
               v.review_status, v.reviewer, CAST(v.decided_at AS STRING) AS decided_at
        FROM {S}entity_resolution r
        LEFT JOIN {S}entity_match_review v ON v.source_system = r.source_system AND v.source_ref = r.source_ref
        WHERE r.entity_id = '{e}'
        GROUP BY ALL ORDER BY r.match_confidence, r.source_system, r.source_name
    """)
    sponsors = query(f"""
        SELECT s.short_name AS sponsor_name, CAST(r.valid_from AS STRING) AS valid_from, CAST(r.valid_to AS STRING) AS valid_to,
               r.ownership_pct
        FROM {S}entity_relationships r JOIN {S}legal_entities s ON s.entity_id = r.parent_entity_id
        WHERE r.child_entity_id = '{e}' ORDER BY r.valid_from
    """)
    entity = query(f"SELECT entity_id, legal_name, short_name, entity_type, lei, cusip6, sector, pm_company_id FROM {S}legal_entities WHERE entity_id = '{e}'")
    amendments = query(f"""
        SELECT amendment_name, CAST(executed_date AS STRING) AS executed_date,
               CAST(effective_for_periods_from AS STRING) AS effective_for_periods_from,
               covenant_name, old_threshold, new_threshold, summary
        FROM {G}credit_agreement_amendments WHERE entity_id = '{e}' ORDER BY executed_date
    """)
    return {"as_of_date": d, "entity": entity[0] if entity else None, "positions": positions, "resolution": resolution,
            "sponsor_history": sponsors, "amendments": amendments}


def recon_breaks(as_of: str | None) -> list[dict]:
    d = _latest(as_of)
    return query(f"""
        SELECT facility_id, borrower_name, sponsor_name, account_name, instrument_type, ibor_funded_usd_m, admin_funded_usd_m,
               recon_break_usd_m, recon_status, CAST(admin_delivered_at AS STRING) AS admin_delivered_at,
               break_id, CAST(opened_at AS STRING) AS opened_at, assigned_to, review_status, CAST(resolved_at AS STRING) AS resolved_at,
               resolution_note, DATEDIFF(COALESCE(CAST(resolved_at AS DATE), CURRENT_DATE()), CAST(opened_at AS DATE)) AS age_days
        FROM {G}exposure_recon_breaks WHERE as_of_date = DATE'{d}' ORDER BY ABS(recon_break_usd_m) DESC
    """)


def match_review() -> list[dict]:
    """Entity-resolution review queue: every non-LEI match with its evidence and the steward decision."""
    return query(f"""
        SELECT source_system, source_name, source_ref, source_lei, source_cusip6, entity_id, resolved_legal_name,
               match_method, match_confidence, match_evidence, ARRAY_JOIN(similar_not_linked, '; ') AS similar_not_linked,
               review_status, review_reason, decision_id, reviewer, CAST(decided_at AS STRING) AS decided_at, decision_note
        FROM {S}entity_match_review
        ORDER BY CASE review_status WHEN 'Needs decision' THEN 0 WHEN 'Pending' THEN 1 WHEN 'Rejected' THEN 2 ELSE 3 END,
                 match_confidence, source_system, source_name
    """)


def report_register() -> list[dict]:
    return query(f"""
        SELECT report_id, report_name, audience, CAST(as_of_date AS STRING) AS as_of_date,
               CAST(published_at AS STRING) AS published_at, published_by, public_mv_usd_m, private_funded_usd_m,
               private_undrawn_usd_m, total_funded_usd_m, stale_facilities
        FROM {G}exposure_report_register ORDER BY as_of_date DESC
    """)


def _as_known_totals(d: str, t: str) -> dict:
    return query(f"""
        SELECT ROUND(SUM(funded_exposure_usd_m), 3) AS total_funded_usd_m,
               ROUND(SUM(funded_exposure_usd_m) FILTER (WHERE book = 'Private'), 3) AS private_funded_usd_m,
               ROUND(SUM(funded_exposure_usd_m) FILTER (WHERE book = 'Public'), 3) AS public_mv_usd_m,
               ROUND(SUM(undrawn_usd_m), 3) AS private_undrawn_usd_m,
               COUNT_IF(is_stale) AS stale_facilities
        FROM {G}credit_exposure_as_known(DATE'{d}', TIMESTAMP'{t}')
    """)[0]


def as_known(as_of: str | None, known_at: str | None) -> dict:
    """Exposure as known at `known_at` vs as known today, with every facility that changed and why."""
    d = _latest(as_of)
    t = _ts(known_at) or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    sql = f"SELECT * FROM {G}credit_exposure_as_known(DATE'{d}', TIMESTAMP'{t}')"
    then_totals, now_totals = _as_known_totals(d, t), _as_known_totals(d, now)
    changes = query(f"""
        WITH th AS (SELECT * FROM {G}credit_exposure_as_known(DATE'{d}', TIMESTAMP'{t}') WHERE book = 'Private'),
             nw AS (SELECT * FROM {G}credit_exposure_as_known(DATE'{d}', TIMESTAMP'{now}') WHERE book = 'Private')
        SELECT nw.exposure_ref AS facility_id, nw.borrower_name, nw.instrument_type, nw.account_name,
               th.funded_exposure_usd_m AS then_funded_usd_m, nw.funded_exposure_usd_m AS now_funded_usd_m,
               ROUND(nw.funded_exposure_usd_m - COALESCE(th.funded_exposure_usd_m, 0), 3) AS change_usd_m,
               CAST(th.business_date AS STRING) AS then_business_date, CAST(nw.business_date AS STRING) AS now_business_date,
               CAST(th.delivered_at AS STRING) AS then_delivered_at, CAST(nw.delivered_at AS STRING) AS now_delivered_at,
               nw.record_version AS now_version,
               CASE WHEN th.exposure_ref IS NULL THEN 'Not yet delivered'
                    WHEN th.business_date < nw.business_date THEN 'Late delivery: prior quarter carried forward'
                    WHEN nw.record_version > th.record_version THEN 'Administrator restatement'
                    ELSE 'Changed' END AS reason,
               h.restatement_reason
        FROM nw LEFT JOIN th ON th.exposure_ref = nw.exposure_ref
        LEFT JOIN {S}loan_admin_history h
          ON h.facility_id = nw.exposure_ref AND h.as_of_date = nw.business_date AND h.record_version = nw.record_version
        WHERE th.exposure_ref IS NULL OR th.funded_exposure_usd_m <> nw.funded_exposure_usd_m OR th.business_date <> nw.business_date
        ORDER BY ABS(nw.funded_exposure_usd_m - COALESCE(th.funded_exposure_usd_m, 0)) DESC
    """)
    return {"as_of_date": d, "known_at": t, "now": now, "sql": sql, "then": then_totals, "current": now_totals, "changes": changes}


def reproduce(report_id: str) -> dict:
    if not re.match(r"^RPT-\d{4}Q[1-4]-[A-Z]+$", report_id or ""):
        return {"error": "invalid report_id"}
    rows = [r for r in report_register() if r["report_id"] == report_id]
    if not rows:
        return {"error": "report not found"}
    rep = rows[0]
    result = as_known(rep["as_of_date"], rep["published_at"][:19])
    reproduced = result["then"]
    result["report"] = rep
    result["matches_published"] = all(
        abs((reproduced.get(k) or 0) - (rep.get(k) or 0)) < 0.0005
        for k in ("total_funded_usd_m", "private_funded_usd_m", "public_mv_usd_m", "stale_facilities")
    )
    return result
