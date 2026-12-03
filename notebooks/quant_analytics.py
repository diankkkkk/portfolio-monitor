# Databricks notebook source
# MAGIC %md
# MAGIC # Portfolio stress analytics
# MAGIC
# MAGIC Writes governed stress results for every quarter and every scenario, so the Stress Analysis page reads tables instead of doing arithmetic in the browser.
# MAGIC
# MAGIC **Outputs**
# MAGIC - `bank_pmt.portfolio_monitor.ml_stress_test_results`: one row per quarter, scenario and company.
# MAGIC - `bank_pmt.portfolio_monitor.ml_quant_analytics_summary`: one row per quarter and scenario.
# MAGIC
# MAGIC **Parameter**
# MAGIC - `quarter`: `ALL` (or blank) processes every quarter. A label such as `Q1 2026` processes that quarter only. Re-running replaces the rows for the quarters processed. The first run after a layout change processes every quarter.
# MAGIC
# MAGIC **Scenarios**: a uniform EBITDA haircut of 5, 10 and 20 percent, applied to every company.
# MAGIC
# MAGIC **Assumptions**
# MAGIC - Debt, interest expense and debt service are held fixed.
# MAGIC - Stressed leverage = total debt / (LTM EBITDA x (1 - shock)).
# MAGIC - Stressed interest coverage = LTM EBITDA x (1 - shock) / LTM interest expense.
# MAGIC - Stressed DSCR = (operating cash flow - LTM EBITDA x shock) / total debt service. The EBITDA decline reduces operating cash flow dollar for dollar.
# MAGIC - Each covenant is re-tested against the company's own threshold for that quarter. A 'max' test fails when the value is above the threshold, a 'min' test fails when it is below.
# MAGIC - Stressed ratios are stored and tested unrounded, so a value that displays as equal to its threshold can still fail the test.
# MAGIC - A stressed ratio that cannot be computed (no positive LTM EBITDA, or a zero denominator) is null, and that test keeps its reported status.
# MAGIC - This is a sensitivity, not a forecast. It makes no statement about how likely any scenario is.

# COMMAND ----------

# DBTITLE 1,Parameters and setup
import re

dbutils.widgets.text("quarter", "ALL", "Quarter (ALL or e.g. Q1 2026)")
quarter_param = dbutils.widgets.get("quarter").strip()

ALL_QUARTERS = quarter_param == "" or quarter_param.upper() == "ALL"
if not ALL_QUARTERS and not re.match(r"^Q[1-4] \d{4}$", quarter_param):
    raise ValueError(f"quarter must be ALL or look like 'Q1 2026', got '{quarter_param}'")

CATALOG = "bank_pmt"
KPIS_TABLE = f"{CATALOG}.portfolio_monitor.gold_portfolio_kpis_quarterly"
COVENANT_TABLE = f"{CATALOG}.portfolio_monitor.gold_covenant_compliance"
PREDICTIONS_TABLE = f"{CATALOG}.portfolio_monitor.ml_credit_risk_predictions"
RESULTS_TABLE = f"{CATALOG}.portfolio_monitor.ml_stress_test_results"
SUMMARY_TABLE = f"{CATALOG}.portfolio_monitor.ml_quant_analytics_summary"

# (scenario key, label, EBITDA haircut in percent)
SCENARIOS = [
    ("EBITDA_DOWN_5", "EBITDA down 5%", 5.0),
    ("EBITDA_DOWN_10", "EBITDA down 10%", 10.0),
    ("EBITDA_DOWN_20", "EBITDA down 20%", 20.0),
]
SCENARIO_VALUES = ", ".join(f"('{key}', '{label}', {pct})" for key, label, pct in SCENARIOS)
HHI_BASIS = "Share of portfolio LTM EBITDA"

RESULTS_COLUMNS = [
    ("quarter", "STRING"),
    ("quarter_end_date", "DATE"),
    ("scenario", "STRING"),
    ("scenario_label", "STRING"),
    ("ebitda_shock_pct", "DOUBLE"),
    ("company_id", "STRING"),
    ("company_name", "STRING"),
    ("sector", "STRING"),
    ("leverage", "DOUBLE"),
    ("stressed_leverage", "DOUBLE"),
    ("interest_coverage", "DOUBLE"),
    ("stressed_interest_coverage", "DOUBLE"),
    ("dscr", "DOUBLE"),
    ("stressed_dscr", "DOUBLE"),
    ("covenant_tests", "INT"),
    ("tests_failing_base", "INT"),
    ("tests_failing_stressed", "INT"),
    ("new_failures", "INT"),
    ("new_failing_covenants", "STRING"),
    ("analysis_ts", "TIMESTAMP"),
]

SUMMARY_COLUMNS = [
    ("quarter", "STRING"),
    ("analysis_date", "STRING"),
    ("total_companies", "INT"),
    ("red_count", "INT"),
    ("yellow_count", "INT"),
    ("green_count", "INT"),
    ("avg_risk_score", "DOUBLE"),
    ("highest_risk_company", "STRING"),
    ("highest_risk_score", "DOUBLE"),
    ("hhi_index", "DOUBLE"),
    ("portfolio_median_leverage", "DOUBLE"),
    ("stress_scenario", "STRING"),
    ("stress_new_breaches", "INT"),
    ("stress_breach_companies", "STRING"),
    ("prev_quarter", "STRING"),
    ("qoq_band_changes", "INT"),
    ("scenario", "STRING"),
    ("scenario_label", "STRING"),
    ("ebitda_shock_pct", "DOUBLE"),
    ("hhi_basis", "STRING"),
    ("stress_tests_failing_base", "INT"),
    ("stress_tests_failing_stressed", "INT"),
    ("stress_companies_with_new_failures", "INT"),
]



def table_is_current(table: str, columns: list) -> bool:
    return spark.catalog.tableExists(table) and spark.table(table).columns == [name for name, _ in columns]


# A table that is missing or still has an earlier layout is recreated below, which empties it.
# In that case every quarter is processed, whatever the parameter says, so no quarter is left without rows.
if not ALL_QUARTERS and not (
    table_is_current(RESULTS_TABLE, RESULTS_COLUMNS) and table_is_current(SUMMARY_TABLE, SUMMARY_COLUMNS)
):
    print(f"Output tables are missing or have an earlier layout: processing all quarters instead of {quarter_param}")
    ALL_QUARTERS = True

# Safe to interpolate: the value is either the literal below or has passed the pattern check above.
QUARTER_PREDICATE = "1 = 1" if ALL_QUARTERS else f"quarter = '{quarter_param}'"
# Same filter for queries that alias the KPI table as k.
KPI_QUARTER_PREDICATE = "1 = 1" if ALL_QUARTERS else f"k.quarter = '{quarter_param}'"

quarters_in_scope = [
    r["quarter"]
    for r in spark.sql(
        f"SELECT quarter FROM {KPIS_TABLE} WHERE {QUARTER_PREDICATE} "
        "GROUP BY quarter ORDER BY MAX(quarter_end_date)"
    ).collect()
]
if not quarters_in_scope:
    raise ValueError(f"No rows in {KPIS_TABLE} for quarter '{quarter_param}'")

# The latest quarter in scope is the one shown in the display cells.
DISPLAY_QUARTER = quarters_in_scope[-1]
print(f"Quarters in scope: {len(quarters_in_scope)} ({quarters_in_scope[0]} to {DISPLAY_QUARTER})")
print(f"Scenarios: {', '.join(label for _, label, _ in SCENARIOS)}")

# COMMAND ----------

# MAGIC %md
# MAGIC ### Risk scores
# MAGIC Risk bands per quarter from the covenant pressure model. A quarter with no scores shows zero companies scored and no average.

# COMMAND ----------

# DBTITLE 1,Risk bands by quarter
display(spark.sql(f"""
    SELECT k.quarter,
           COUNT(p.company_id)                     AS companies_scored,
           COUNT_IF(p.risk_band = 'Red')           AS red_count,
           COUNT_IF(p.risk_band = 'Yellow')        AS yellow_count,
           COUNT_IF(p.risk_band = 'Green')         AS green_count,
           ROUND(AVG(p.risk_score), 4)             AS avg_risk_score,
           MAX_BY(p.company_name, p.risk_score)    AS highest_risk_company
    FROM {KPIS_TABLE} k
    LEFT JOIN {PREDICTIONS_TABLE} p
      ON p.company_id = k.company_id AND p.quarter = k.quarter
    WHERE {KPI_QUARTER_PREDICATE}
    GROUP BY k.quarter
    ORDER BY MAX(k.quarter_end_date) DESC
"""))

# COMMAND ----------

# MAGIC %md
# MAGIC ### Stress test
# MAGIC Every company, every scenario. Each covenant test is re-evaluated against the threshold in `covenant_compliance` for the same company and quarter.

# COMMAND ----------

# DBTITLE 1,Compute stressed ratios and re-test covenants
RESULTS_SQL = f"""
WITH scenarios AS (
    SELECT * FROM VALUES {SCENARIO_VALUES} AS s(scenario, scenario_label, ebitda_shock_pct)
),
stressed AS (
    SELECT k.quarter, k.quarter_end_date, s.scenario, s.scenario_label, s.ebitda_shock_pct,
           k.company_id, k.company_name, k.sector,
           k.leverage,
           CASE WHEN k.ebitda_ltm > 0 THEN
               k.total_debt / (k.ebitda_ltm * (1 - s.ebitda_shock_pct / 100))
           END AS stressed_leverage,
           k.interest_coverage,
           k.ebitda_ltm * (1 - s.ebitda_shock_pct / 100) / NULLIF(k.interest_expense_ltm, 0)
               AS stressed_interest_coverage,
           k.dscr,
           (k.operating_cash_flow - k.ebitda_ltm * s.ebitda_shock_pct / 100) / NULLIF(k.total_debt_service, 0)
               AS stressed_dscr
    FROM {KPIS_TABLE} k
    CROSS JOIN scenarios s
    WHERE {KPI_QUARTER_PREDICATE}
),
tests AS (
    SELECT s.quarter, s.scenario, s.company_id, c.covenant_name, c.covenant_direction, c.threshold,
           COALESCE(c.compliance_status = 'Breach', false) AS fails_base,
           CASE c.covenant_name
               WHEN 'Maximum Total Leverage' THEN s.stressed_leverage
               WHEN 'Minimum Interest Coverage' THEN s.stressed_interest_coverage
               WHEN 'Minimum Debt Service Coverage' THEN s.stressed_dscr
           END AS stressed_value
    FROM stressed s
    JOIN {COVENANT_TABLE} c
      ON c.company_id = s.company_id AND c.quarter = s.quarter
),
retested AS (
    SELECT *,
           CASE
               WHEN stressed_value IS NULL OR threshold IS NULL THEN fails_base
               WHEN covenant_direction = 'max' THEN stressed_value > threshold
               WHEN covenant_direction = 'min' THEN stressed_value < threshold
               ELSE fails_base
           END AS fails_stressed
    FROM tests
),
by_company AS (
    SELECT quarter, scenario, company_id,
           COUNT(*)                                  AS covenant_tests,
           COUNT_IF(fails_base)                      AS tests_failing_base,
           COUNT_IF(fails_stressed)                  AS tests_failing_stressed,
           COUNT_IF(fails_stressed AND NOT fails_base) AS new_failures,
           CONCAT_WS(', ', SORT_ARRAY(COLLECT_LIST(
               CASE WHEN fails_stressed AND NOT fails_base THEN covenant_name END
           )))                                       AS new_failing_covenants
    FROM retested
    GROUP BY quarter, scenario, company_id
)
SELECT s.quarter,
       CAST(s.quarter_end_date AS DATE)                AS quarter_end_date,
       s.scenario,
       s.scenario_label,
       CAST(s.ebitda_shock_pct AS DOUBLE)              AS ebitda_shock_pct,
       s.company_id,
       s.company_name,
       s.sector,
       CAST(s.leverage AS DOUBLE)                      AS leverage,
       CAST(s.stressed_leverage AS DOUBLE)             AS stressed_leverage,
       CAST(s.interest_coverage AS DOUBLE)             AS interest_coverage,
       CAST(s.stressed_interest_coverage AS DOUBLE)    AS stressed_interest_coverage,
       CAST(s.dscr AS DOUBLE)                          AS dscr,
       CAST(s.stressed_dscr AS DOUBLE)                 AS stressed_dscr,
       CAST(COALESCE(b.covenant_tests, 0) AS INT)          AS covenant_tests,
       CAST(COALESCE(b.tests_failing_base, 0) AS INT)      AS tests_failing_base,
       CAST(COALESCE(b.tests_failing_stressed, 0) AS INT)  AS tests_failing_stressed,
       CAST(COALESCE(b.new_failures, 0) AS INT)            AS new_failures,
       COALESCE(b.new_failing_covenants, '')           AS new_failing_covenants,
       current_timestamp()                             AS analysis_ts
FROM stressed s
LEFT JOIN by_company b
  ON b.quarter = s.quarter AND b.scenario = s.scenario AND b.company_id = s.company_id
"""

results_df = spark.sql(RESULTS_SQL)

# COMMAND ----------

# DBTITLE 1,Write stress_test_results
def ensure_table(table: str, columns: list, comment: str) -> None:
    """Create the table, or recreate it when its columns differ from the expected ones."""
    if table_is_current(table, columns):
        return
    ddl = ", ".join(f"{name} {dtype}" for name, dtype in columns)
    spark.sql(f"CREATE OR REPLACE TABLE {table} ({ddl}) COMMENT '{comment}'")
    print(f"Created {table} with the current schema")


def replace_quarters(df, table: str, columns: list) -> None:
    """Idempotent write: replace every row when all quarters run, else only the quarter processed."""
    writer = df.select(*[name for name, _ in columns]).write.mode("overwrite")
    if not ALL_QUARTERS:
        writer = writer.option("replaceWhere", QUARTER_PREDICATE)
    writer.saveAsTable(table)


RESULTS_COMMENT = (
    "Stress test results per quarter, scenario and company: reported and stressed leverage, interest coverage "
    "and DSCR under a uniform EBITDA haircut with debt, interest and debt service held fixed, and the covenant "
    "tests that fail against each company threshold. A sensitivity, not a forecast."
)
ensure_table(RESULTS_TABLE, RESULTS_COLUMNS, RESULTS_COMMENT)
replace_quarters(results_df, RESULTS_TABLE, RESULTS_COLUMNS)
spark.sql(f"COMMENT ON TABLE {RESULTS_TABLE} IS '{RESULTS_COMMENT}'")
print(f"Wrote {spark.table(RESULTS_TABLE).filter(QUARTER_PREDICATE).count()} rows to {RESULTS_TABLE}")

# COMMAND ----------

# DBTITLE 1,Stress results by scenario for the latest quarter in scope
display(spark.sql(f"""
    SELECT scenario_label,
           COUNT(*)                       AS companies,
           SUM(covenant_tests)            AS covenant_tests,
           SUM(tests_failing_base)        AS tests_failing_base,
           SUM(tests_failing_stressed)    AS tests_failing_stressed,
           SUM(new_failures)              AS new_failures,
           COUNT_IF(new_failures > 0)     AS companies_with_new_failures
    FROM {RESULTS_TABLE}
    WHERE quarter = '{DISPLAY_QUARTER}'
    GROUP BY scenario_label, ebitda_shock_pct
    ORDER BY ebitda_shock_pct
"""))

display(spark.sql(f"""
    SELECT scenario_label, company_name, sector,
           leverage, stressed_leverage,
           interest_coverage, stressed_interest_coverage,
           dscr, stressed_dscr,
           tests_failing_base, tests_failing_stressed, new_failing_covenants
    FROM {RESULTS_TABLE}
    WHERE quarter = '{DISPLAY_QUARTER}' AND new_failures > 0
    ORDER BY ebitda_shock_pct, stressed_leverage DESC
"""))

# COMMAND ----------

# MAGIC %md
# MAGIC ### Concentration and summary
# MAGIC The Herfindahl index is the sum of squared shares of portfolio LTM EBITDA: 1 / number of companies when every company is the same size, 1.0 when a single company is the whole portfolio. It is reported as a number with its basis, without a verdict.

# COMMAND ----------

# DBTITLE 1,Build and write quant_analytics_summary
SUMMARY_SQL = f"""
WITH stress AS (
    SELECT quarter, scenario, scenario_label, ebitda_shock_pct,
           CASE WHEN SUBSTR(quarter, 2, 1) = '1'
                THEN CONCAT('Q4 ', CAST(CAST(SUBSTR(quarter, 4, 4) AS INT) - 1 AS STRING))
                ELSE CONCAT('Q', CAST(CAST(SUBSTR(quarter, 2, 1) AS INT) - 1 AS STRING), SUBSTR(quarter, 3))
           END                                        AS prev_quarter,
           COUNT(*)                                   AS total_companies,
           SUM(tests_failing_base)                    AS stress_tests_failing_base,
           SUM(tests_failing_stressed)                AS stress_tests_failing_stressed,
           SUM(new_failures)                          AS stress_new_breaches,
           COUNT_IF(new_failures > 0)                 AS stress_companies_with_new_failures,
           CONCAT_WS(', ', SORT_ARRAY(COLLECT_LIST(
               CASE WHEN new_failures > 0 THEN company_name END
           )))                                        AS stress_breach_companies
    FROM {RESULTS_TABLE}
    WHERE {QUARTER_PREDICATE}
    GROUP BY quarter, scenario, scenario_label, ebitda_shock_pct
),
portfolio AS (
    SELECT quarter,
           ROUND(SUM(POWER(ebitda_ltm / portfolio_ebitda, 2)), 4) AS hhi_index,
           ROUND(MEDIAN(leverage), 2)                             AS portfolio_median_leverage
    FROM (
        SELECT quarter, ebitda_ltm, leverage,
               NULLIF(SUM(ebitda_ltm) OVER (PARTITION BY quarter), 0) AS portfolio_ebitda
        FROM {KPIS_TABLE}
        WHERE {QUARTER_PREDICATE}
    )
    GROUP BY quarter
),
scores AS (
    SELECT quarter,
           COUNT_IF(risk_band = 'Red')          AS red_count,
           COUNT_IF(risk_band = 'Yellow')       AS yellow_count,
           COUNT_IF(risk_band = 'Green')        AS green_count,
           ROUND(AVG(risk_score), 4)            AS avg_risk_score,
           MAX_BY(company_name, risk_score)     AS highest_risk_company,
           ROUND(MAX(risk_score), 4)            AS highest_risk_score
    FROM {PREDICTIONS_TABLE}
    GROUP BY quarter
),
band_changes AS (
    SELECT q.quarter,
           COUNT_IF(cur.risk_band <> prev.risk_band) AS qoq_band_changes
    FROM (SELECT DISTINCT quarter, prev_quarter FROM stress) q
    JOIN {PREDICTIONS_TABLE} cur
      ON cur.quarter = q.quarter
    JOIN {PREDICTIONS_TABLE} prev
      ON prev.quarter = q.prev_quarter AND prev.company_id = cur.company_id
    GROUP BY q.quarter
)
SELECT s.quarter,
       date_format(current_timestamp(), "yyyy-MM-dd'T'HH:mm:ss")  AS analysis_date,
       CAST(s.total_companies AS INT)                 AS total_companies,
       CAST(sc.red_count AS INT)                      AS red_count,
       CAST(sc.yellow_count AS INT)                   AS yellow_count,
       CAST(sc.green_count AS INT)                    AS green_count,
       sc.avg_risk_score,
       sc.highest_risk_company,
       sc.highest_risk_score,
       p.hhi_index,
       p.portfolio_median_leverage,
       s.scenario_label                               AS stress_scenario,
       CAST(s.stress_new_breaches AS INT)             AS stress_new_breaches,
       s.stress_breach_companies,
       s.prev_quarter,
       CAST(b.qoq_band_changes AS INT)                AS qoq_band_changes,
       s.scenario,
       s.scenario_label,
       s.ebitda_shock_pct,
       '{HHI_BASIS}'                                  AS hhi_basis,
       CAST(s.stress_tests_failing_base AS INT)       AS stress_tests_failing_base,
       CAST(s.stress_tests_failing_stressed AS INT)   AS stress_tests_failing_stressed,
       CAST(s.stress_companies_with_new_failures AS INT) AS stress_companies_with_new_failures
FROM stress s
LEFT JOIN portfolio p     ON p.quarter = s.quarter
LEFT JOIN scores sc       ON sc.quarter = s.quarter
LEFT JOIN band_changes b  ON b.quarter = s.quarter
"""

SUMMARY_COMMENT = (
    "Portfolio stress summary per quarter and scenario: risk band counts from the covenant pressure model, "
    "Herfindahl index of company shares of portfolio LTM EBITDA, median leverage, and covenant tests failing "
    "today and under a uniform EBITDA haircut. A sensitivity, not a forecast."
)
ensure_table(SUMMARY_TABLE, SUMMARY_COLUMNS, SUMMARY_COMMENT)
replace_quarters(spark.sql(SUMMARY_SQL), SUMMARY_TABLE, SUMMARY_COLUMNS)
spark.sql(f"COMMENT ON TABLE {SUMMARY_TABLE} IS '{SUMMARY_COMMENT}'")
print(f"Wrote {spark.table(SUMMARY_TABLE).filter(QUARTER_PREDICATE).count()} rows to {SUMMARY_TABLE}")

# COMMAND ----------

# DBTITLE 1,Concentration and summary for the latest quarter in scope
import plotly.express as px

display(
    spark.table(SUMMARY_TABLE)
    .filter(f"quarter = '{DISPLAY_QUARTER}'")
    .orderBy("ebitda_shock_pct")
)

shares = spark.sql(f"""
    SELECT company_name, sector,
           ROUND(100 * ebitda_ltm / SUM(ebitda_ltm) OVER (), 1) AS ebitda_share_pct
    FROM {KPIS_TABLE}
    WHERE quarter = '{DISPLAY_QUARTER}'
    ORDER BY ebitda_share_pct DESC
""").toPandas()

fig = px.bar(
    shares, x="company_name", y="ebitda_share_pct", color="sector",
    title=f"Share of portfolio LTM EBITDA, {DISPLAY_QUARTER}",
    labels={"company_name": "", "ebitda_share_pct": "Share of LTM EBITDA (%)", "sector": "Sector"},
)
fig.update_layout(height=420, xaxis={"categoryorder": "total descending"})
fig.show()
