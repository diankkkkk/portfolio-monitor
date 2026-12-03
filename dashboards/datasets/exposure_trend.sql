SELECT CAST(as_of_date AS STRING) AS as_of_date, book, ROUND(MEASURE(funded_exposure_usd_m), 1) AS funded_usd_m
FROM gold_exposure_metrics
GROUP BY gold_exposure_metrics.as_of_date, book
ORDER BY 1, book
