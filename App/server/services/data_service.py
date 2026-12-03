"""Data service: queries the Ironshore gold and ML tables through the SQL warehouse.

Every demo object lives in one Unity Catalog schema (bank_pmt.portfolio_monitor); the layer is a
table-name prefix (bronze_, silver_, gold_, ml_).

Portfolio pages read gold tables and the governed metric views (covenant_metrics,
portfolio_metrics, fund_metrics). Document pages read the same gold tables as the rest of
the app, so a figure in a document view always agrees with the figure on the Overview.
gold.client_accounts is queried per identity in routers/governance.py.
"""

import os
import json
import subprocess
import logging
import re
from pathlib import PurePosixPath
from contextlib import contextmanager
from functools import lru_cache
from typing import Any

from databricks import sql as dbsql

logger = logging.getLogger(__name__)

CATALOG = os.getenv("DATABRICKS_CATALOG", "bank_pmt")
SCHEMA = "portfolio_monitor"
CLI_PROFILE = os.getenv("DATABRICKS_CLI_PROFILE", "ironshore-capital")


def _host() -> str:
    raw = os.getenv("DATABRICKS_HOST", "")
    return raw.replace("https://", "").replace("http://", "").rstrip("/")


@lru_cache(maxsize=1)
def _sdk_config():
    """One SDK config per process; it caches and refreshes the OAuth token itself."""
    from databricks.sdk.core import Config
    return Config()


def _token() -> str:
    """Get auth token. Deployed apps use SDK default auth (SP OAuth); local dev uses CLI."""
    # 1. Explicit PAT from env (only for local dev if set)
    static = os.getenv("DATABRICKS_TOKEN", "")
    if static:
        return static

    # 2. Databricks SDK default auth (works for deployed apps with SP OAuth)
    try:
        header = _sdk_config().authenticate()
        auth_value = header.get("Authorization", "")
        if auth_value.startswith("Bearer "):
            return auth_value[7:]
    except Exception as e:
        logger.debug(f"SDK default auth failed: {e}")

    # 3. Local dev fallback: fresh token from CLI (auto-refreshes OAuth)
    try:
        result = subprocess.run(
            ["databricks", "auth", "token", "--profile", CLI_PROFILE],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode == 0:
            token = json.loads(result.stdout).get("access_token", "")
            if token:
                return token
    except Exception as e:
        logger.debug(f"CLI token refresh failed: {e}")

    return ""


def _warehouse_id() -> str:
    return os.getenv("SQL_WAREHOUSE_ID", "")


def _ingestion_name_to_volume_name(file_name: str) -> str:
    """Map ingestion log file_name to actual filename on disk in UC Volumes.

    Ingestion log uses longer names (compliance_certificate, management_letter)
    while generate_pdfs.py wrote shorter names (compliance_cert, mgmt_letter).
    Credit agreements in the volume have no quarter suffix.
    """
    import re
    name = (file_name
            .replace("compliance_certificate", "compliance_cert")
            .replace("management_letter", "mgmt_letter"))
    # Some generated PDFs use the singular form on disk.
    name = name.replace("financial_statements", "financial_statement")

    # Credit agreements on disk have no quarter suffix: Company_credit_agreement.pdf
    if "credit_agreement" in name.lower():
        name = re.sub(r"_credit_agreement_Q\d+_\d{4}\.pdf$", "_credit_agreement.pdf", name)
    return name


_DOC_ID = re.compile(r"[A-Za-z0-9_.-]+\.pdf")


def _sanitize_doc_id(doc_id: str | None) -> str | None:
    """A document id is a plain PDF file name. Anything else is rejected, so it is safe to use in SQL."""
    if not doc_id:
        return None
    name = PurePosixPath(doc_id).name
    return name if _DOC_ID.fullmatch(name) else None


def _document_file_candidates(file_name: str) -> list[str]:
    safe_name = PurePosixPath(file_name).name
    candidates = [safe_name]

    translated = _ingestion_name_to_volume_name(safe_name)
    if translated not in candidates:
        candidates.append(translated)

    if "credit_agreement" in safe_name.lower():
        credit_base = re.sub(r"_Q\d+_\d{4}\.pdf$", ".pdf", translated)
        if credit_base not in candidates:
            candidates.append(credit_base)

    return candidates


DOCUMENT_VOLUME = f"/Volumes/{CATALOG}/portfolio_monitor/doc_intel_quarterly_packages"


def _document_volume_dir(file_name: str) -> str:
    lower = file_name.lower()
    if "compliance_certificate" in lower or "compliance_cert" in lower:
        return "compliance_certificates"
    if "management_letter" in lower or "mgmt_letter" in lower:
        return "management_letters"
    if "credit_agreement" in lower:
        return "credit_agreements"
    if "investment_memo" in lower:
        return "investment_memos"
    return "financial_statements"


def get_document_volume_paths(file_name: str, quarter: str | None = None) -> list[str]:
    safe_doc = _sanitize_doc_id(file_name)
    if not safe_doc:
        return []

    candidates = _document_file_candidates(safe_doc)
    conditions = " OR ".join([f"file_name = '{name}'" for name in candidates])

    rows = query(f"""
        SELECT volume_path, file_name, quarter, document_type
        FROM {CATALOG}.portfolio_monitor.bronze_quarterly_documents
        WHERE {conditions}
        ORDER BY CASE
            WHEN file_name = '{safe_doc}' THEN 0
            WHEN file_name = '{candidates[1] if len(candidates) > 1 else safe_doc}' THEN 1
            ELSE 2
        END
    """)

    paths: list[str] = []
    for row in rows:
        path = row.get("volume_path")
        if not isinstance(path, str):
            continue

        if path not in paths:
            paths.append(path)

    # Fall back to the volume layout for documents the catalog does not list.
    doc_dir = _document_volume_dir(safe_doc)
    for name in candidates:
        candidate = f"{DOCUMENT_VOLUME}/{doc_dir}/{name}"
        if candidate not in paths:
            paths.append(candidate)
    return paths


def get_document_volume_path(file_name: str, quarter: str) -> str:
    paths = get_document_volume_paths(file_name, quarter)
    if not paths:
        raise FileNotFoundError(f"No volume path found for document: {file_name}")
    return paths[0]


@contextmanager
def _connection():
    connect_args = dict(
        server_hostname=_host(),
        http_path=f"/sql/1.0/warehouses/{_warehouse_id()}",
        catalog=CATALOG,
        schema=SCHEMA,
    )
    token = _token()
    if token:
        connect_args["access_token"] = token
    conn = dbsql.connect(**connect_args)
    try:
        yield conn
    finally:
        conn.close()


def _sanitize_value(v: Any) -> Any:
    """Convert Decimal, date, datetime etc. to JSON-safe primitives."""
    if v is None:
        return None
    import decimal, datetime
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, (datetime.datetime, datetime.date)):
        return v.isoformat()
    if isinstance(v, bytes):
        return v.decode("utf-8", errors="replace")
    return v


def query(sql: str) -> list[dict]:
    logger.debug(f"Executing SQL: {sql[:120]}...")
    with _connection() as conn:
        cursor = conn.cursor()
        try:
            cursor.execute(sql)
            if cursor.description is None:
                return []
            columns = [desc[0] for desc in cursor.description]
            rows = cursor.fetchall()
            return [
                {col: _sanitize_value(val) for col, val in zip(columns, row)}
                for row in rows
            ]
        finally:
            cursor.close()


def _latest_quarter_subquery(table: str, date_column: str) -> str:
    return f"(SELECT quarter FROM {table} ORDER BY {date_column} DESC, quarter DESC LIMIT 1)"


def _latest_quarter(table: str, date_column: str) -> str | None:
    rows = query(
        f"SELECT quarter FROM {table} ORDER BY {date_column} DESC, quarter DESC LIMIT 1",
    )
    return rows[0]["quarter"] if rows else None


# Portfolio Health

def _sanitize_quarter(q: str | None) -> str | None:
    """Validate quarter format to prevent SQL injection."""
    import re
    if q and re.match(r'^Q[1-4] \d{4}$', q):
        return q
    return None


def _sanitize_company_id(cid: str | None) -> str | None:
    """Validate company_id format to prevent SQL injection."""
    import re
    if cid and re.match(r'^PC-\d{3}$', cid):
        return cid
    return None


def get_scorecard(quarter: str | None = None) -> list[dict]:
    q = _sanitize_quarter(quarter)
    latest_quarter = q or _latest_quarter("gold_portfolio_kpis_quarterly", "quarter_end_date")
    where = f"WHERE quarter = '{latest_quarter}'" if latest_quarter else ""
    result = "CASE WHEN compliance_status = 'Breach' THEN 'Breach' WHEN severity = 'WATCH' THEN 'Watch' ELSE 'Pass' END"
    return query(f"""
        WITH tests AS (
            SELECT company_id, quarter,
                   MAX(CASE WHEN covenant_name = 'Maximum Total Leverage' THEN {result} END) AS leverage_test,
                   MAX(CASE WHEN covenant_name = 'Minimum Interest Coverage' THEN {result} END) AS coverage_test,
                   MAX(CASE WHEN covenant_name = 'Minimum Debt Service Coverage' THEN {result} END) AS dscr_test
            FROM gold_covenant_compliance
            GROUP BY company_id, quarter
        )
        SELECT s.company_id, s.company_name, s.sector, s.fund_name, s.quarter,
               s.composite_risk_score AS risk_score, s.status AS overall_status,
               s.covenant_status, s.revenue_ltm, s.ebitda_ltm, s.ebitda_margin,
               s.total_debt_ebitda AS leverage, s.interest_coverage, s.dscr,
               s.min_covenant_headroom, s.mgmt_sentiment, s.confidence_tier,
               t.leverage_test, t.coverage_test, t.dscr_test
        FROM gold_portfolio_health_scorecard s
        LEFT JOIN tests t ON t.company_id = s.company_id AND t.quarter = s.quarter
        {where.replace("quarter =", "s.quarter =")}
        ORDER BY s.composite_risk_score DESC
    """)


def get_company_profiles() -> list[dict]:
    """What each portfolio company does, who controls it and the deal terms. Amounts are USD millions."""
    return query("""
        SELECT company_id, company_name, description, sector, sub_sector, country, legal_name, lei, sponsor_name,
               fund_name, CAST(entry_date AS STRING) AS entry_date, entry_ev, equity_invested, deal_source,
               deal_team_lead, years_held, latest_headcount
        FROM gold_portfolio_companies
        WHERE company_id IS NOT NULL
        ORDER BY company_name
    """)


def get_portfolio_metrics(quarter: str | None = None) -> dict:
    """Portfolio KPIs for the Overview cards, from the governed metric views.

    Leverage and coverage are portfolio ratios (totals over totals), the same definition Genie
    and the AI/BI dashboard get from portfolio_metrics.
    """
    q = _sanitize_quarter(quarter)
    latest_quarter = q or _latest_quarter("gold_portfolio_kpis_quarterly", "quarter_end_date")
    if not latest_quarter:
        return {}
    rows = query(f"""
        SELECT quarter,
               MEASURE(companies)                   AS companies,
               MEASURE(revenue_ltm_usd_m)           AS revenue_ltm_usd_m,
               MEASURE(ebitda_ltm_usd_m)            AS ebitda_ltm_usd_m,
               MEASURE(total_debt_usd_m)            AS total_debt_usd_m,
               MEASURE(portfolio_leverage)          AS portfolio_leverage,
               MEASURE(portfolio_interest_coverage) AS portfolio_interest_coverage,
               MEASURE(companies_action_required)   AS companies_action_required,
               MEASURE(companies_watch_no_breach)   AS companies_watch_no_breach,
               MEASURE(companies_on_track)          AS companies_on_track
        FROM gold_portfolio_metrics
        WHERE quarter = '{latest_quarter}'
        GROUP BY quarter
    """)
    metrics = rows[0] if rows else {"quarter": latest_quarter}
    funds = query("""
        SELECT as_of_date,
               MEASURE(funds)                 AS funds,
               MEASURE(total_nav_usd_m)       AS total_nav_usd_m,
               MEASURE(pe_market_value_usd_m) AS pe_market_value_usd_m,
               MEASURE(pe_cost_basis_usd_m)   AS pe_cost_basis_usd_m,
               MEASURE(pe_moic)               AS pe_moic
        FROM gold_fund_metrics
        GROUP BY as_of_date
        ORDER BY as_of_date DESC
        LIMIT 1
    """)
    if funds:
        metrics.update({f"fund_{k}" if k in ("as_of_date", "funds") else k: v for k, v in funds[0].items()})
    return metrics


def get_kpis(quarter: str | None = None) -> list[dict]:
    q = _sanitize_quarter(quarter)
    latest_quarter = q or _latest_quarter("gold_portfolio_kpis_quarterly", "quarter_end_date")
    where = f"WHERE quarter = '{latest_quarter}'" if latest_quarter else ""
    return query(f"""
        SELECT company_id, company_name, quarter, revenue_ltm AS revenue,
               ebitda_ltm AS ebitda, leverage, dscr, interest_coverage,
               ebitda_margin, status, free_cash_flow,
               top_customer_concentration_pct, ebitda_vs_underwriting_pct,
               high_leverage_flag, low_coverage_flag, low_dscr_flag
        FROM gold_portfolio_kpis_quarterly
        {where}
        ORDER BY company_id
    """)


def get_kpi_trends(company_id: str | None = None) -> list[dict]:
    cid = _sanitize_company_id(company_id)
    where = f"WHERE company_id = '{cid}'" if cid else ""
    return query(f"""
        SELECT company_id, quarter, revenue_ltm AS revenue, ebitda_ltm AS ebitda,
               leverage, dscr, interest_coverage, ebitda_margin
        FROM gold_portfolio_kpis_quarterly
        {where}
        ORDER BY company_id,
               CAST(SUBSTRING(quarter, 4) AS INT),
               CAST(SUBSTRING(quarter, 2, 1) AS INT)
    """)


# Covenants

def get_covenants(quarter: str | None = None) -> list[dict]:
    q = _sanitize_quarter(quarter)
    latest_quarter = q or _latest_quarter("gold_covenant_compliance", "quarter_end_date")
    where = f"WHERE quarter = '{latest_quarter}'" if latest_quarter else ""
    return query(f"""
        WITH cur AS (
            SELECT company_id, company_name, quarter, covenant_name,
                   covenant_type, covenant_direction, threshold, tested_value AS actual_value,
                   headroom, headroom_pct, compliance_status AS status,
                   severity, headroom_category, cure_right_available,
                   source_document, extraction_confidence, extraction_method, cure_right_reference, notes,
                   LAG(headroom) OVER (
                       PARTITION BY company_id, covenant_name ORDER BY quarter_end_date
                   ) AS prior_headroom
            FROM gold_covenant_compliance
        )
        SELECT company_id, company_name, quarter, covenant_name,
               covenant_type, covenant_direction, threshold, actual_value,
               headroom, headroom_pct, status,
               severity, headroom_category, cure_right_available,
               source_document, extraction_confidence, extraction_method, cure_right_reference, notes,
               ROUND(headroom - prior_headroom, 4) AS headroom_qoq
        FROM cur
        {where}
        ORDER BY status DESC, headroom ASC
    """)


def get_covenant_summary(quarter: str | None = None) -> dict:
    """Governed covenant KPIs from the covenant_metrics metric view.

    The Portfolio Overview and Covenants pages both read breach counts from here,
    so the two views can never disagree.
    """
    q = _sanitize_quarter(quarter)
    latest_quarter = q or _latest_quarter("gold_covenant_compliance", "quarter_end_date")
    if not latest_quarter:
        return {}
    rows = query(f"""
        SELECT quarter,
               MEASURE(covenant_tests)      AS covenant_tests,
               MEASURE(breached_tests)      AS breached_tests,
               MEASURE(critical_breaches)   AS critical_breaches,
               MEASURE(watch_tests)         AS watch_tests,
               MEASURE(passing_tests)       AS passing_tests,
               MEASURE(companies_tested)    AS companies_tested,
               MEASURE(companies_in_breach) AS companies_in_breach,
               MEASURE(companies_on_watch)  AS companies_on_watch
        FROM gold_covenant_metrics
        WHERE quarter = '{latest_quarter}'
        GROUP BY quarter
    """)
    summary = rows[0] if rows else {"quarter": latest_quarter}
    breached = query(f"""
        SELECT company_id
        FROM gold_covenant_metrics
        WHERE quarter = '{latest_quarter}' AND compliance_status = 'Breach'
        GROUP BY company_id
        ORDER BY company_id
    """)
    summary["breached_company_ids"] = [r["company_id"] for r in breached]
    return summary


def get_covenant_history(company_id: str) -> list[dict]:
    cid = _sanitize_company_id(company_id)
    if not cid:
        return []
    return query(f"""
        SELECT company_id, quarter, covenant_name, covenant_type, threshold,
               tested_value AS actual_value, headroom, compliance_status AS status
        FROM gold_covenant_compliance
        WHERE company_id = '{cid}'
        ORDER BY CAST(SUBSTRING(quarter, 4) AS INT),
               CAST(SUBSTRING(quarter, 2, 1) AS INT),
               covenant_name
    """)


# Fund Performance

def get_fund_performance() -> list[dict]:
    return query("""
        SELECT ACCOUNT_ID AS fund_id, fund_name, AS_OF_DATE AS quarter,
               total_nav AS nav, pe_moic AS moic,
               num_positions, total_market_value, pe_allocation_pct,
               pe_market_value, pe_cost_basis, num_pe_holdings
        FROM gold_fund_performance
        ORDER BY ACCOUNT_ID, AS_OF_DATE
    """)


# Commentary Themes

def get_commentary(quarter: str | None = None) -> list[dict]:
    q = _sanitize_quarter(quarter)
    latest_quarter = q or _latest_quarter("gold_mgmt_commentary_themes", "quarter_end_date")
    where = f"WHERE quarter = '{latest_quarter}'" if latest_quarter else ""
    return query(f"""
        SELECT company_id, company_name, quarter, theme, sentiment,
               source_text_excerpt AS summary, theme_category, sentiment_score
        FROM gold_mgmt_commentary_themes
        {where}
        ORDER BY company_id
    """)


# Credit Risk Predictions

def get_predictions(quarter: str | None = None) -> list[dict]:
    q = _sanitize_quarter(quarter)
    latest_quarter = q or _latest_quarter("bank_pmt.portfolio_monitor.ml_credit_risk_predictions", "quarter_end_date")
    where = f"WHERE quarter = '{latest_quarter}'" if latest_quarter else ""
    return query(f"""
        SELECT company_id, company_name, quarter, risk_score AS risk_probability,
               risk_band, risk_rank, scored_at AS prediction_date, sector, fund_name,
               model_version, in_training_sample
        FROM bank_pmt.portfolio_monitor.ml_credit_risk_predictions
        {where}
        ORDER BY risk_score DESC
    """)


# Data Freshness

def get_data_freshness() -> dict:
    """Return latest quarter and approximate refresh timestamp from gold tables."""
    try:
        latest_quarter = _latest_quarter("gold_portfolio_kpis_quarterly", "quarter_end_date")
        if not latest_quarter:
            return {"latest_quarter": None, "company_count": 0}
        count_rows = query(f"""
            SELECT COUNT(DISTINCT company_id) AS company_count
            FROM gold_portfolio_health_scorecard
            WHERE quarter = '{latest_quarter}'
        """)
        company_count = count_rows[0]["company_count"] if count_rows else 0
        return {"latest_quarter": latest_quarter, "company_count": company_count}
    except Exception as e:
        logger.error(f"Data freshness query failed: {e}")
        return {"latest_quarter": None, "company_count": 0}


# Document Intelligence

def get_documents(quarter: str | None = None) -> list[dict]:
    """Return quarterly documents from ingestion log.

    Credit agreements are excluded from the quarterly browser, but documents are not filtered out
    just because a file path cannot currently be resolved.
    """
    q = _sanitize_quarter(quarter)
    latest_quarter = q or _latest_quarter("gold_document_ingestion_log", "ingestion_timestamp")
    where = ["UPPER(COALESCE(doc_type, '')) <> 'CREDIT AGREEMENT'"]
    if latest_quarter:
        where.append(f"quarter = '{latest_quarter}'")
    where_sql = f"WHERE {' AND '.join(where)}" if where else ""
    return query(f"""
        SELECT company_id, company_name, sector, fund_name,
               quarter, doc_type, file_name, file_size_bytes,
               ingestion_timestamp, classification_result,
               extraction_status, extraction_confidence, extraction_method,
               confidence_tier, processing_stage, kpis_extracted
        FROM gold_document_ingestion_log
        {where_sql}
        ORDER BY company_name, file_name
    """)


def _infer_extraction_doc_name(file_name: str) -> tuple[str, str]:
    """Map ingestion log file_name to extraction table source_document and doc category.

    Ingestion log uses: ``{Company}_financial_statement_{Q}.pdf``
    Extraction tables use: ``{Company}_financial_statement_{Q}.pdf`` (financials),
                           ``{Company}_compliance_cert_{Q}.pdf``  (covenants),
                           ``{Company}_mgmt_letter_{Q}.pdf``      (commentary).
    """
    lower = file_name.lower()
    if "compliance_cert" in lower:
        return file_name.replace("compliance_certificate", "compliance_cert"), "covenant"
    if "management_letter" in lower or "mgmt_letter" in lower:
        return file_name.replace("management_letter", "mgmt_letter"), "commentary"
    if "financial_statement" in lower:
        return file_name, "financial"
    if "credit_agreement" in lower:
        return file_name, "credit_agreement"
    return file_name, "financial"


def get_document_extractions(doc_id: str | None = None) -> list[dict]:
    """Return extracted fields for a document from available tables.

    Supports mismatched naming conventions by trying both ingestion and translated filenames.
    """
    if not doc_id:
        return []

    safe_ingestion_name = _sanitize_doc_id(doc_id)
    if not safe_ingestion_name:
        return []

    source_doc, doc_category = _infer_extraction_doc_name(safe_ingestion_name)
    candidates = []
    for name in [safe_ingestion_name, source_doc]:
        if name and name not in candidates:
            candidates.append(name)
    doc_filter = " OR ".join([f"source_document = '{name}'" for name in candidates])

    # Every field below comes from the gold tables the rest of the app reads. Severity, flags,
    # theme category and sentiment score are computed once, in the pipeline.
    if doc_category == "financial":
        return query(f"""
            SELECT company_id, quarter, source_page AS page,
                   extraction_confidence AS confidence, confidence_tier,
                   'financial' AS extraction_type,
                   revenue_ltm, revenue_qtr, revenue_growth_qoq,
                   ebitda_ltm, ebitda_qtr, ebitda_margin,
                   total_debt, net_debt, cash,
                   leverage AS total_debt_ebitda, net_leverage AS net_debt_ebitda,
                   interest_coverage, dscr,
                   operating_cash_flow, free_cash_flow, capex,
                   top_customer_concentration_pct,
                   high_leverage_flag, low_coverage_flag, low_dscr_flag,
                   concentration_risk_flag, margin_decline_flag
            FROM gold_portfolio_kpis_quarterly
            WHERE {doc_filter}
        """)

    if doc_category == "covenant":
        return query(f"""
            SELECT company_id, quarter, source_page AS page,
                   extraction_confidence AS confidence, extraction_method,
                   'covenant' AS extraction_type,
                   covenant_name, covenant_type, covenant_direction,
                   threshold, tested_value, headroom, headroom_pct,
                   compliance_status, step_down_schedule,
                   cure_right_available, cure_right_reference, notes,
                   severity, headroom_category
            FROM gold_covenant_compliance
            WHERE {doc_filter}
            ORDER BY covenant_name
        """)

    if doc_category == "commentary":
        return query(f"""
            SELECT company_id, quarter, source_page AS page,
                   confidence_score AS confidence,
                   'commentary' AS extraction_type,
                   theme, sentiment, source_text_excerpt,
                   theme_category, sentiment_score
            FROM gold_mgmt_commentary_themes
            WHERE {doc_filter}
            ORDER BY source_page, theme
        """)

    return []
