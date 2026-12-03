WITH latest AS (SELECT MAX(quarter_end_date) AS quarter_end_date FROM gold_portfolio_kpis_quarterly),
portfolio AS (
  SELECT quarter,
         MEASURE(companies)                          AS companies,
         ROUND(MEASURE(ebitda_ltm_usd_m), 1)         AS ebitda_ltm_usd_m,
         MEASURE(ebitda_ltm_usd_m) * 1000000         AS ebitda_ltm_usd,
         ROUND(MEASURE(portfolio_leverage), 2)       AS portfolio_leverage,
         ROUND(MEASURE(portfolio_interest_coverage), 2) AS portfolio_interest_coverage,
         MEASURE(companies_action_required)          AS companies_action_required,
         MEASURE(companies_watch_no_breach)          AS companies_watch_no_breach
  FROM gold_portfolio_metrics
  WHERE quarter_end_date = (SELECT quarter_end_date FROM latest)
  GROUP BY quarter
),
covenants AS (
  SELECT quarter, MEASURE(breached_tests) AS breached_tests, MEASURE(watch_tests) AS watch_tests,
         MEASURE(covenant_tests) AS covenant_tests
  FROM gold_covenant_metrics
  WHERE quarter_end_date = (SELECT quarter_end_date FROM latest)
  GROUP BY quarter
),
funds AS (
  SELECT ROUND(MEASURE(total_nav_usd_m), 1) AS total_nav_usd_m, MEASURE(total_nav_usd_m) * 1000000 AS total_nav_usd, ROUND(MEASURE(pe_moic), 2) AS pe_moic
  FROM gold_fund_metrics
)
SELECT p.*, c.breached_tests, c.watch_tests, c.covenant_tests, f.total_nav_usd_m, f.total_nav_usd, f.pe_moic
FROM portfolio p JOIN covenants c ON c.quarter = p.quarter CROSS JOIN funds f
