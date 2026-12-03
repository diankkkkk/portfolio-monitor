SELECT fund_name, as_of_date,
       ROUND(MEASURE(total_nav_usd_m), 1)       AS total_nav_usd_m,
       ROUND(MEASURE(pe_market_value_usd_m), 1) AS pe_market_value_usd_m,
       ROUND(MEASURE(pe_cost_basis_usd_m), 1)   AS pe_cost_basis_usd_m,
       ROUND(MEASURE(pe_moic), 2)               AS pe_moic
FROM gold_fund_metrics
GROUP BY fund_name, as_of_date
ORDER BY fund_name
