WITH exposure AS (
  SELECT as_of_date, entity_id, borrower_name, sponsor_name,
         MEASURE(funded_exposure_usd_m)  AS funded_usd_m,
         MEASURE(public_exposure_usd_m)  AS public_usd_m,
         MEASURE(private_exposure_usd_m) AS private_usd_m,
         MEASURE(undrawn_commitments_usd_m) AS undrawn_usd_m
  FROM gold_exposure_metrics
  WHERE as_of_date = (SELECT MAX(as_of_date) FROM gold_credit_exposure)
  GROUP BY as_of_date, entity_id, borrower_name, sponsor_name
)
SELECT e.borrower_name, e.sponsor_name,
       ROUND(COALESCE(e.public_usd_m, 0), 1)  AS public_usd_m,
       ROUND(COALESCE(e.private_usd_m, 0), 1) AS private_usd_m,
       ROUND(e.funded_usd_m, 1)               AS funded_usd_m,
       ROUND(e.undrawn_usd_m, 1)              AS undrawn_usd_m,
       l.limit_usd_m,
       ROUND(e.funded_usd_m - l.limit_usd_m, 1) AS over_limit_usd_m,
       CASE WHEN e.funded_usd_m > l.limit_usd_m THEN 'Over limit'
            WHEN e.funded_usd_m > l.limit_usd_m * l.warning_pct THEN 'Near limit'
            ELSE 'Within limit' END           AS limit_status
FROM exposure e
CROSS JOIN (SELECT limit_usd_m, warning_pct FROM gold_concentration_limits WHERE scope = 'BORROWER') l
ORDER BY e.funded_usd_m DESC
