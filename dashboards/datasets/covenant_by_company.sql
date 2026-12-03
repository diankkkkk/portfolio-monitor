SELECT company_name, fund_name,
       MEASURE(covenant_tests)                AS covenant_tests,
       MEASURE(breached_tests)                AS breached_tests,
       MEASURE(watch_tests)                   AS watch_tests,
       ROUND(MEASURE(min_headroom_pct) * 100, 1) AS tightest_headroom_pct
FROM gold_covenant_metrics
WHERE quarter_end_date = (SELECT MAX(quarter_end_date) FROM gold_covenant_compliance)
GROUP BY company_name, fund_name
ORDER BY tightest_headroom_pct
