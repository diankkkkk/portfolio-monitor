"""Security Master endpoints: the governed record of every security, field by field.

Tables are written by demo/vendor-feeds/vendor_feeds_job.py:
  silver.security_master             one row per security (the list)
  gold.security_master_fields        one row per security and field: value, source, status, source date, last change
  gold.security_master_dictionary    every field: group, label, the logic that fills it
  gold.security_master_history       audit trail
  silver.security_master_sources     each source's value for the attributes settled by a precedence rule
  gold.security_master_attributes, gold.security_master_rules    the outcome of those rules and the rules themselves
  gold.index_constituents, gold.funds    benchmark constituents (proxy) and the funds in the book
  gold.issuer_master, gold.issuer_master_fields, gold.issuer_master_dictionary, gold.issuer_master_history,
  gold.issuer_exposure               the issuer master: one record per issuer, field by field, with exposure per fund
"""

import functools
import logging
import re
from concurrent.futures import ThreadPoolExecutor

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from services.data_service import CATALOG, query

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/security-master", tags=["security-master"])

B, S, G = (f"{CATALOG}.portfolio_monitor.vf_{x}_" for x in ("bronze", "silver", "gold"))
_ID = re.compile(r"^[A-Za-z0-9]{6,20}$")  # security ids and issuer ids (LEI or XI + hash) alike

# Each source's value for one attribute, in precedence order: "GLEIF: ACME CORP | SEC N-PORT: Acme Corp"
_SOURCE_VALUES = ("ARRAY_JOIN(TRANSFORM(ARRAY_SORT(COLLECT_LIST(STRUCT(s.precedence, s.source, s.value))), "
                  "x -> CONCAT(x.source, ': ', x.value)), ' | ')")


def _safe(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except HTTPException:
            raise
        except Exception:  # the detail goes to the app log; the page shows a plain message
            logger.exception(f"security-master {fn.__name__} failed")
            return JSONResponse(status_code=502, content={"detail": "The security master is unavailable right now."})
    return wrapper


def _together(**sql: str) -> dict[str, list[dict]]:
    """Run independent queries at the same time (each opens its own warehouse connection)."""
    with ThreadPoolExecutor(max_workers=len(sql)) as pool:
        futures = {name: pool.submit(query, text) for name, text in sql.items()}
        return {name: f.result() for name, f in futures.items()}


@router.get("/summary")
@_safe
def summary():
    """Size, completeness and open work of the master, and the funds it covers."""
    got = _together(
        totals=f"""
            SELECT COUNT(DISTINCT security_id) AS securities, COUNT(*) AS field_values,
                   COUNT_IF(value IS NOT NULL) AS populated, COUNT_IF(status IN ('NOT_REPORTED', 'MISSING')) AS gaps,
                   COUNT_IF(status = 'REVIEW') AS fields_to_review, COUNT_IF(status = 'RESOLVED') AS resolved_by_rule,
                   COUNT_IF(source_type = 'SIM') AS simulated_values,
                   (SELECT COUNT(*) FROM {G}security_master_dictionary) AS fields_defined,
                   (SELECT COUNT_IF(record_status = 'Needs review') FROM {S}security_master) AS securities_to_review,
                   (SELECT COUNT_IF(record_status = 'Incomplete setup') FROM {S}security_master) AS incomplete_setup,
                   (SELECT COUNT(*) FROM {G}security_master_history WHERE changed_on >= DATE_SUB(CURRENT_DATE(), 30)) AS changes_30d,
                   (SELECT COUNT_IF(origin = 'SETUP') FROM {G}security_master_history WHERE changed_on >= DATE_SUB(CURRENT_DATE(), 30)) AS set_up_30d,
                   DATE_SUB(CURRENT_DATE(), 30) AS changes_since,
                   (SELECT MAX(run_ts) FROM {B}ingest_runs) AS last_build_ts
            FROM {G}security_master_fields""",
        funds=f"SELECT * FROM {G}funds ORDER BY sort",
    )
    return {**got["totals"][0], "funds": got["funds"]}


@router.get("/securities")
@_safe
def securities():
    """The list: one row per security with what is needed to find it and to see its state."""
    return query(f"""
        SELECT m.security_id, m.display_ticker, m.title, m.issuer_name, m.cusip, m.isin, m.figi, m.funds, m.liq_class, m.currency,
               a.golden_value AS asset_class, m.record_status, m.fields_to_review, m.first_reported, m.reference_last_changed,
               m.nport_value_usd, m.index_membership, m.issuer_id
        FROM {S}security_master m
        LEFT JOIN {G}security_master_attributes a ON a.security_id = m.security_id AND a.attribute = 'asset_class'
        ORDER BY m.nport_value_usd DESC""")


@router.get("/securities/{security_id}")
@_safe
def security(security_id: str):
    """One record: every field with its logic, source, status and dates; the sources behind ruled fields; the audit trail."""
    if not _ID.fullmatch(security_id):
        raise HTTPException(400, "bad security id")
    got = _together(
        header=f"""SELECT security_id, display_ticker, title, issuer_name, cusip, isin, figi, funds, fund_name, liq_class, record_status,
                          fields_to_review, first_reported, reference_last_changed, nport_value_usd, issuer_id
                   FROM {S}security_master WHERE security_id = '{security_id}'""",
        fields=f"""SELECT f.field, d.field_group, d.label, d.logic, d.simulated, d.tracked, f.value, f.source, f.source_type, f.status,
                          f.as_of, f.last_changed, a.note
                   FROM {G}security_master_fields f JOIN {G}security_master_dictionary d USING (field)
                   LEFT JOIN {G}security_master_attributes a ON a.security_id = f.security_id AND a.attribute = f.field
                   WHERE f.security_id = '{security_id}' ORDER BY d.sort""",
        sources=f"""SELECT attribute AS field, source, value, precedence, source_type FROM {S}security_master_sources
                    WHERE security_id = '{security_id}' ORDER BY attribute, precedence""",
        history=f"""SELECT field, label, old_value, new_value, changed_on, source, cause, origin, simulated FROM {G}security_master_history
                    WHERE security_id = '{security_id}' ORDER BY changed_on DESC, label""",
    )
    if not got["header"]:
        raise HTTPException(404, "not found")
    return {"header": got["header"][0], "fields": got["fields"], "sources": got["sources"], "history": got["history"]}


@router.get("/rules")
@_safe
def rules():
    """Source precedence per attribute, how often the sources agreed, and the attributes where they did not."""
    got = _together(
        rules=f"""
            SELECT r.attribute, r.label, r.precedence, r.comparison, r.rationale, r.simulated,
                   COUNT_IF(a.status = 'AGREED') AS agreed, COUNT_IF(a.status = 'RESOLVED') AS resolved,
                   COUNT_IF(a.status = 'REVIEW') AS review, COUNT_IF(a.status = 'SINGLE_SOURCE') AS single_source
            FROM {G}security_master_rules r LEFT JOIN {G}security_master_attributes a USING (attribute)
            GROUP BY r.attribute, r.label, r.precedence, r.comparison, r.rationale, r.simulated, r.sort ORDER BY r.sort""",
        conflicts=f"""
            SELECT a.security_id, m.display_ticker, m.issuer_name, m.funds, a.attribute, r.label, r.simulated, a.golden_value, a.golden_source,
                   a.status, a.note, {_SOURCE_VALUES} AS source_values, m.nport_value_usd
            FROM {G}security_master_attributes a JOIN {G}security_master_rules r USING (attribute)
            JOIN {S}security_master m USING (security_id)
            JOIN {S}security_master_sources s ON s.security_id = a.security_id AND s.attribute = a.attribute
            WHERE a.status IN ('RESOLVED', 'REVIEW')
            GROUP BY a.security_id, m.display_ticker, m.issuer_name, m.funds, a.attribute, r.label, r.simulated, r.sort, a.golden_value,
                     a.golden_source, a.status, a.note, m.nport_value_usd
            ORDER BY CASE a.status WHEN 'REVIEW' THEN 0 ELSE 1 END, r.sort, m.nport_value_usd DESC""",
    )
    return got


@router.get("/dictionary")
@_safe
def dictionary():
    """Every field of the master with its logic and how well it is filled."""
    return query(f"""
        SELECT d.field, d.field_group, d.label, d.logic, d.tracked, d.simulated,
               COUNT(f.security_id) AS securities, COUNT(f.value) AS populated,
               COUNT_IF(f.status IN ('NOT_REPORTED', 'MISSING')) AS gaps, COUNT_IF(f.status = 'REVIEW') AS to_review,
               ARRAY_JOIN(ARRAY_SORT(COLLECT_SET(f.source)), ', ') AS sources, MAX(f.last_changed) AS last_changed
        FROM {G}security_master_dictionary d LEFT JOIN {G}security_master_fields f USING (field)
        GROUP BY d.field, d.field_group, d.label, d.logic, d.tracked, d.simulated, d.sort ORDER BY d.sort""")


@router.get("/changes")
@_safe
def changes():
    """Audit trail across the master, newest first."""
    return query(f"""
        SELECT h.security_id, m.display_ticker, m.funds, h.label, h.old_value, h.new_value, h.changed_on, h.source, h.cause, h.origin, h.simulated
        FROM {G}security_master_history h JOIN {S}security_master m USING (security_id)
        ORDER BY h.changed_on DESC, m.nport_value_usd DESC LIMIT 1000""")


@router.get("/benchmark")
@_safe
def benchmark():
    """Benchmark constituents (proxy) against the fund measured against them."""
    return query(f"SELECT * FROM {G}index_constituents ORDER BY index_weight_pct DESC")


@router.get("/issuers")
@_safe
def issuers():
    """The issuer list: one row per issuer with its identity, group, holdings and state, plus the summary."""
    got = _together(
        issuers=f"""SELECT issuer_id, lei, legal_name, name_filed, issuer_category, country, registration_status, group_id, group_name,
                           group_issuers, securities, funds, market_value_usd, record_status
                    FROM {G}issuer_master ORDER BY market_value_usd DESC""",
        totals=f"""
            SELECT COUNT(*) AS issuers, COUNT(lei) AS with_lei, COUNT_IF(record_status = 'Needs review') AS to_review,
                   COUNT_IF(registration_status IS NOT NULL AND registration_status <> 'ISSUED') AS lei_not_issued,
                   COUNT(ultimate_parent_lei) AS with_parent, COUNT_IF(group_issuers > 1) AS in_shared_group,
                   COUNT(DISTINCT group_id) AS groups, COUNT_IF(rating_split) AS rating_split,
                   (SELECT COUNT(*) FROM {G}issuer_master_dictionary) AS fields_defined,
                   (SELECT COUNT(*) FROM {G}issuer_master_fields) AS field_values
            FROM {G}issuer_master""",
    )
    return {"summary": got["totals"][0], "issuers": got["issuers"]}


@router.get("/issuers/{issuer_id}")
@_safe
def issuer(issuer_id: str):
    """One issuer: every field with its logic, source, status and dates; its securities; exposure by fund; the rest of its group."""
    if not _ID.fullmatch(issuer_id):
        raise HTTPException(400, "bad issuer id")
    got = _together(
        header=f"SELECT * FROM {G}issuer_master WHERE issuer_id = '{issuer_id}'",
        fields=f"""SELECT f.field, d.field_group, d.label, d.logic, d.simulated, d.tracked, f.value, f.source, f.source_type, f.status,
                          f.as_of, f.last_changed, f.note
                   FROM {G}issuer_master_fields f JOIN {G}issuer_master_dictionary d USING (field)
                   WHERE f.issuer_id = '{issuer_id}' ORDER BY d.sort""",
        securities=f"""SELECT m.security_id, m.display_ticker, m.title, m.funds, a.golden_value AS asset_class, m.coupon, m.maturity_date,
                              m.sp_rating, m.record_status, m.nport_value_usd
                       FROM {S}security_master m
                       LEFT JOIN {G}security_master_attributes a ON a.security_id = m.security_id AND a.attribute = 'asset_class'
                       WHERE m.issuer_id = '{issuer_id}' ORDER BY m.nport_value_usd DESC""",
        exposure=f"""SELECT e.*, f.fund_name, f.net_assets_usd FROM {G}issuer_exposure e JOIN {G}funds f USING (fund_ticker)
                     WHERE e.issuer_id = '{issuer_id}' ORDER BY f.sort""",
        group=f"""SELECT issuer_id, legal_name, lei, securities, market_value_usd, record_status FROM {G}issuer_master
                  WHERE group_id = (SELECT group_id FROM {G}issuer_master WHERE issuer_id = '{issuer_id}') AND issuer_id <> '{issuer_id}'
                  ORDER BY market_value_usd DESC""",
        history=f"""SELECT field, label, old_value, new_value, changed_on, source, cause, simulated FROM {G}issuer_master_history
                    WHERE issuer_id = '{issuer_id}' ORDER BY changed_on DESC, label""",
    )
    if not got["header"]:
        raise HTTPException(404, "not found")
    return {**got, "header": got["header"][0]}


@router.get("/issuer-dictionary")
@_safe
def issuer_dictionary():
    """Every field of the issuer master with its logic and how well it is filled."""
    return query(f"""
        SELECT d.field, d.field_group, d.label, d.logic, d.tracked, d.simulated,
               COUNT(f.issuer_id) AS securities, COUNT(f.value) AS populated,
               COUNT_IF(f.status IN ('NOT_REPORTED', 'MISSING')) AS gaps, COUNT_IF(f.status = 'REVIEW') AS to_review,
               ARRAY_JOIN(ARRAY_SORT(COLLECT_SET(f.source)), ', ') AS sources, MAX(f.last_changed) AS last_changed
        FROM {G}issuer_master_dictionary d LEFT JOIN {G}issuer_master_fields f USING (field)
        GROUP BY d.field, d.field_group, d.label, d.logic, d.tracked, d.simulated, d.sort ORDER BY d.sort""")
