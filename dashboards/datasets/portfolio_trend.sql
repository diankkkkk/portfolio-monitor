SELECT CAST(quarter_end_date AS STRING) AS quarter_end_date, quarter,
       ROUND(MEASURE(portfolio_leverage), 2)          AS portfolio_leverage,
       ROUND(MEASURE(portfolio_interest_coverage), 2) AS portfolio_interest_coverage,
       ROUND(MEASURE(ebitda_ltm_usd_m), 1)            AS ebitda_ltm_usd_m
FROM gold_portfolio_metrics
GROUP BY gold_portfolio_metrics.quarter_end_date, quarter
ORDER BY 1
