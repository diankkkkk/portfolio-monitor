SELECT CAST(quarter_end_date AS STRING) AS quarter_end_date, quarter, 'Breached' AS result, MEASURE(breached_tests) AS tests
FROM gold_covenant_metrics GROUP BY gold_covenant_metrics.quarter_end_date, quarter
UNION ALL
SELECT CAST(quarter_end_date AS STRING) AS quarter_end_date, quarter, 'Watch: under 10% headroom' AS result, MEASURE(watch_tests) AS tests
FROM gold_covenant_metrics GROUP BY gold_covenant_metrics.quarter_end_date, quarter
ORDER BY 1, result
