SELECT as_of_date,
       MEASURE(funded_exposure_usd_m) * 1000000     AS funded_usd,
       MEASURE(undrawn_commitments_usd_m) * 1000000 AS undrawn_usd,
       ROUND(MEASURE(funded_exposure_usd_m), 1)     AS funded_usd_m,
       ROUND(MEASURE(undrawn_commitments_usd_m), 1) AS undrawn_usd_m,
       ROUND(MEASURE(public_exposure_usd_m), 1)     AS public_usd_m,
       ROUND(MEASURE(private_exposure_usd_m), 1)    AS private_usd_m,
       MEASURE(borrowers)                           AS borrowers,
       MEASURE(open_recon_breaks)                   AS open_recon_breaks
FROM gold_exposure_metrics
WHERE as_of_date = (SELECT MAX(as_of_date) FROM gold_credit_exposure)
GROUP BY as_of_date
