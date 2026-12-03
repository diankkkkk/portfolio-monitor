-- Unity Catalog functions over the security master and fund analytics data product.
-- Databricks managed MCP serves every function in a schema as a tool:
--   https://<workspace>/api/2.0/mcp/functions/bank_pmt/portfolio_monitor
-- Agents (Claude, Cursor, Agent Bricks, an app) call them with the caller's own Unity Catalog grants.
-- Read-only. Holdings are PUBLIC (SEC N-PORT); durations and yields are DERIVED; ratings and the muni scale are SIMULATED.
-- Run with deploy/run_sql.py after the vendor feed job has written the tables.

CREATE OR REPLACE FUNCTION bank_pmt.portfolio_monitor.vf_gold_get_fund_analytics(
  fund STRING DEFAULT NULL COMMENT 'Fund ticker (AHITX, FHIGX, AMRMX) or part of the fund name. NULL for all funds'
)
RETURNS TABLE (
  fund_ticker STRING, fund_name STRING, period_date DATE, net_assets_usd_m DOUBLE, holdings BIGINT,
  rate_duration DOUBLE, spread_duration DOUBLE, yield_estimate_pct DOUBLE, avg_years_to_maturity DOUBLE,
  avg_coupon_pct DOUBLE, investment_grade_pct DOUBLE, high_yield_pct DOUBLE, floating_rate_pct DOUBLE, data_label STRING
)
COMMENT 'Fund duration, spread duration, yield estimate, maturity, coupon and credit mix per fund, value-weighted over the fixed income holdings of the latest SEC N-PORT filing. DERIVED by the demo, not the figures the fund publishes. Duration is empty for an equity fund.'
RETURN
  SELECT fund_ticker, fund_name, period_date, ROUND(net_assets_usd / 1e6, 1), CAST(holdings AS BIGINT),
         rate_duration, spread_duration, yield_estimate_pct, avg_years_to_maturity,
         avg_coupon_pct, investment_grade_pct, high_yield_pct, floating_rate_pct, data_label
  FROM bank_pmt.portfolio_monitor.vf_gold_fund_analytics
  WHERE vf_gold_get_fund_analytics.fund IS NULL
     OR upper(fund_ticker) = upper(vf_gold_get_fund_analytics.fund)
     OR lower(fund_name) LIKE '%' || lower(vf_gold_get_fund_analytics.fund) || '%';

CREATE OR REPLACE FUNCTION bank_pmt.portfolio_monitor.vf_gold_lookup_security(
  identifier STRING COMMENT 'CUSIP, ISIN, FIGI, the short name (for example FNCL 5.5 8/11), or part of the issuer name or title'
)
RETURNS TABLE (
  security_id STRING, display_ticker STRING, title STRING, issuer_name STRING, cusip STRING, isin STRING, figi STRING, lei STRING,
  funds STRING, asset_cat STRING, coupon_kind STRING, coupon DOUBLE, maturity_date STRING, years_to_mat DOUBLE,
  yield_estimate_pct DOUBLE, rate_duration DOUBLE, spread_duration DOUBLE,
  sp_rating STRING, moodys_rating STRING, fitch_rating STRING, record_status STRING, nport_value_usd_m DOUBLE
)
COMMENT 'Security master record for one security or a short list of matches: identifiers, the funds that hold it, coupon, maturity, yield estimate, rate and spread duration (DERIVED), simulated agency ratings and record status. Exact identifier matches come first. At most 20 rows.'
RETURN
  SELECT security_id, display_ticker, title, issuer_name, cusip, isin, figi, lei,
         funds, asset_cat, coupon_kind, coupon, maturity_date, ROUND(years_to_mat, 2),
         ytm_est, ROUND(dur_rate, 2), ROUND(dur_spread, 2),
         sp_rating, moodys_rating, fitch_rating, record_status, ROUND(nport_value_usd / 1e6, 1)
  FROM bank_pmt.portfolio_monitor.vf_silver_security_master
  WHERE upper(cusip) = upper(vf_gold_lookup_security.identifier)
     OR upper(isin) = upper(vf_gold_lookup_security.identifier)
     OR upper(figi) = upper(vf_gold_lookup_security.identifier)
     OR upper(display_ticker) = upper(vf_gold_lookup_security.identifier)
     OR lower(issuer_name) LIKE '%' || lower(vf_gold_lookup_security.identifier) || '%'
     OR lower(title) LIKE '%' || lower(vf_gold_lookup_security.identifier) || '%'
  ORDER BY CASE WHEN upper(vf_gold_lookup_security.identifier) IN (upper(cusip), upper(isin), upper(figi), upper(display_ticker)) THEN 0 ELSE 1 END,
           nport_value_usd DESC
  LIMIT 20;

CREATE OR REPLACE FUNCTION bank_pmt.portfolio_monitor.vf_gold_fund_duration_breakdown(
  fund STRING COMMENT 'Fund ticker: AHITX or FHIGX',
  group_by STRING DEFAULT 'asset_class' COMMENT 'One of asset_class, composite_rating, maturity_bucket'
)
RETURNS TABLE (bucket STRING, holdings BIGINT, value_usd_m DOUBLE, pct_of_fixed_income DOUBLE, rate_duration DOUBLE, contribution_to_fund_duration DOUBLE)
COMMENT 'Where the duration of a fund comes from: fixed income holdings grouped by asset class, composite rating or maturity bucket, with the value-weighted duration of each group and its contribution to the fund duration (contributions add up to the fund duration). DERIVED.'
RETURN
  WITH h AS (
    SELECT CASE lower(vf_gold_fund_duration_breakdown.group_by)
             WHEN 'composite_rating' THEN coalesce(composite_rating, 'Not rated')
             WHEN 'maturity_bucket' THEN CASE WHEN years_to_mat < 1 THEN '0-1y' WHEN years_to_mat < 3 THEN '1-3y' WHEN years_to_mat < 5 THEN '3-5y'
                                              WHEN years_to_mat < 10 THEN '5-10y' WHEN years_to_mat < 20 THEN '10-20y' ELSE '20y+' END
             ELSE coalesce(asset_class, 'Other') END AS bucket,
           value_usd, rate_duration
    FROM bank_pmt.portfolio_monitor.vf_gold_fund_holdings
    WHERE upper(fund_ticker) = upper(vf_gold_fund_duration_breakdown.fund) AND NOT is_equity
  )
  SELECT bucket, COUNT(*), ROUND(SUM(value_usd) / 1e6, 1),
         ROUND(100 * SUM(value_usd) / SUM(SUM(value_usd)) OVER (), 1),
         ROUND(SUM(rate_duration * value_usd) / SUM(value_usd), 2),
         ROUND(SUM(rate_duration * value_usd) / SUM(SUM(value_usd)) OVER (), 2)
  FROM h GROUP BY bucket ORDER BY 6 DESC;

CREATE OR REPLACE FUNCTION bank_pmt.portfolio_monitor.vf_gold_security_field_lineage(
  identifier STRING COMMENT 'CUSIP, ISIN or the short name of one security'
)
RETURNS TABLE (field STRING, value STRING, source STRING, source_type STRING, status STRING, as_of STRING, last_changed STRING)
COMMENT 'Every field of one security master record with the source it came from, whether that source is PUBLIC, SIMULATED or DERIVED, its status (agreed, resolved, review, single source) and when it last changed. Use it to explain where a value comes from. Precedence rules are illustrative, not Ironshore policy.'
RETURN
  SELECT f.field, CAST(f.value AS STRING), f.source, f.source_type, f.status, CAST(f.as_of AS STRING), CAST(f.last_changed AS STRING)
  FROM bank_pmt.portfolio_monitor.vf_gold_security_master_fields f
  WHERE f.security_id = (
    SELECT security_id FROM bank_pmt.portfolio_monitor.vf_silver_security_master s
    WHERE upper(vf_gold_security_field_lineage.identifier) IN (upper(s.cusip), upper(s.isin), upper(s.display_ticker))
    ORDER BY s.nport_value_usd DESC LIMIT 1);
