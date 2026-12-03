WITH exposure AS (
  SELECT as_of_date, sponsor_name,
         MEASURE(funded_exposure_usd_m) AS funded_usd_m,
         MEASURE(borrowers)             AS borrowers
  FROM gold_exposure_metrics
  WHERE as_of_date = (SELECT MAX(as_of_date) FROM gold_credit_exposure) AND sponsor_name IS NOT NULL
  GROUP BY as_of_date, sponsor_name
)
SELECT e.sponsor_name, e.borrowers,
       ROUND(e.funded_usd_m, 1)               AS funded_usd_m,
       l.limit_usd_m,
       ROUND(e.funded_usd_m - l.limit_usd_m, 1) AS over_limit_usd_m,
       CASE WHEN e.funded_usd_m > l.limit_usd_m THEN 'Over limit'
            WHEN e.funded_usd_m > l.limit_usd_m * l.warning_pct THEN 'Near limit'
            ELSE 'Within limit' END           AS limit_status
FROM exposure e
CROSS JOIN (SELECT limit_usd_m, warning_pct FROM gold_concentration_limits WHERE scope = 'SPONSOR') l
ORDER BY e.funded_usd_m DESC
