"""Stress scenario reads for the Covenants page and the model card for the Credit Risk page.

Every number comes from governed tables written by notebooks:
  bank_pmt.portfolio_monitor.ml_stress_test_results       (notebooks/quant_analytics.py)
  bank_pmt.portfolio_monitor.ml_quant_analytics_summary   (notebooks/quant_analytics.py)
  bank_pmt.portfolio_monitor.ml_credit_risk_model_metrics (notebooks/credit_risk_training.py)
  bank_pmt.portfolio_monitor.ml_credit_risk_feature_importance
"""

import logging

from services.data_service import _sanitize_quarter, query

logger = logging.getLogger(__name__)

RESULTS_TABLE = "bank_pmt.portfolio_monitor.ml_stress_test_results"
SUMMARY_TABLE = "bank_pmt.portfolio_monitor.ml_quant_analytics_summary"
METRICS_TABLE = "bank_pmt.portfolio_monitor.ml_credit_risk_model_metrics"
IMPORTANCE_TABLE = "bank_pmt.portfolio_monitor.ml_credit_risk_feature_importance"

SCENARIOS = ("EBITDA_DOWN_5", "EBITDA_DOWN_10", "EBITDA_DOWN_20")
DEFAULT_SCENARIO = "EBITDA_DOWN_10"
TOP_FEATURES = 12

SUMMARY_COLUMNS = (
    "quarter, analysis_date, total_companies, red_count, yellow_count, green_count, "
    "avg_risk_score, highest_risk_company, highest_risk_score, hhi_index, hhi_basis, "
    "portfolio_median_leverage, stress_scenario, stress_new_breaches, stress_breach_companies, "
    "prev_quarter, qoq_band_changes, scenario, scenario_label, ebitda_shock_pct, "
    "stress_tests_failing_base, stress_tests_failing_stressed, stress_companies_with_new_failures"
)
RESULTS_COLUMNS = (
    "quarter, quarter_end_date, scenario, scenario_label, ebitda_shock_pct, "
    "company_id, company_name, sector, leverage, stressed_leverage, "
    "interest_coverage, stressed_interest_coverage, dscr, stressed_dscr, "
    "covenant_tests, tests_failing_base, tests_failing_stressed, new_failures, "
    "new_failing_covenants, analysis_ts"
)

# Quarter labels look like 'Q1 2026': order by year, then quarter number.
_LATEST_SUMMARY_QUARTER = (
    f"(SELECT quarter FROM {SUMMARY_TABLE} "
    "ORDER BY CAST(SUBSTR(quarter, 4) AS INT) DESC, SUBSTR(quarter, 2, 1) DESC LIMIT 1)"
)

# The tables are written by notebook jobs. Until those have run, the table is missing,
# or (for the summary) still has the earlier layout without the scenario columns.
_NOT_PUBLISHED_MARKERS = ("TABLE_OR_VIEW_NOT_FOUND", "UNRESOLVED_COLUMN")


class InvalidRequest(ValueError):
    """A query parameter failed validation; the router returns HTTP 400."""


def _not_published(exc: Exception) -> bool:
    message = str(exc)
    return any(marker in message for marker in _NOT_PUBLISHED_MARKERS)


def stress(quarter: str | None = None, scenario: str | None = None) -> dict:
    """Stress results for one quarter and scenario, read from the governed tables."""
    requested_quarter = None
    if quarter:
        requested_quarter = _sanitize_quarter(quarter)
        if requested_quarter is None:
            raise InvalidRequest("quarter must look like 'Q1 2026'")
    scenario = scenario or DEFAULT_SCENARIO
    if scenario not in SCENARIOS:
        raise InvalidRequest(f"scenario must be one of: {', '.join(SCENARIOS)}")

    quarter_filter = f"'{requested_quarter}'" if requested_quarter else _LATEST_SUMMARY_QUARTER
    empty = {
        "quarter": requested_quarter,
        "scenario": scenario,
        "scenarios": [],
        "summary": None,
        "companies": [],
    }
    try:
        summaries = query(
            f"""
            SELECT {SUMMARY_COLUMNS}
            FROM {SUMMARY_TABLE}
            WHERE quarter = {quarter_filter}
            ORDER BY ebitda_shock_pct
            """,
        )
        if not summaries:
            return empty
        resolved_quarter = summaries[0]["quarter"]
        companies = query(
            f"""
            SELECT {RESULTS_COLUMNS}
            FROM {RESULTS_TABLE}
            WHERE quarter = '{resolved_quarter}' AND scenario = '{scenario}'
            ORDER BY stressed_leverage DESC NULLS LAST, company_name
            """,
        )
    except Exception as e:
        if _not_published(e):
            logger.warning(f"Stress tables are not published yet: {str(e)[:200]}")
            return empty
        raise

    return {
        "quarter": resolved_quarter,
        "scenario": scenario,
        "scenarios": [
            {
                "scenario": row["scenario"],
                "scenario_label": row["scenario_label"],
                "ebitda_shock_pct": row["ebitda_shock_pct"],
            }
            for row in summaries
        ],
        "summary": next((row for row in summaries if row["scenario"] == scenario), None),
        "companies": companies,
    }


def model_card() -> dict:
    """Latest model card row and its top features."""
    empty = {"metrics": None, "features": []}
    try:
        # SELECT * on purpose: the card is passed through as published by the training notebook.
        metrics = query(
            f"SELECT * FROM {METRICS_TABLE} ORDER BY model_version DESC, trained_at DESC LIMIT 1",
        )
        if not metrics:
            return empty
        version = int(metrics[0]["model_version"])
        features = query(
            f"""
            SELECT model_version, feature, coefficient, mean_abs_contribution, importance_rank
            FROM {IMPORTANCE_TABLE}
            WHERE model_version = {version}
            ORDER BY importance_rank
            LIMIT {TOP_FEATURES}
            """,
        )
    except Exception as e:
        if _not_published(e):
            logger.warning(f"Model card tables are not published yet: {str(e)[:200]}")
            return empty
        raise

    return {"metrics": metrics[0], "features": features}
