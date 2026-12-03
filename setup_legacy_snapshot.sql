-- Ironshore Capital Partners: legacy data warehouse snapshot
-- A Delta snapshot of the historical fund performance extract. There is no connection behind it:
-- Lakehouse Federation is target state in this demo and the app says so.
-- Idempotent. Run by setup/setup.sh after the files are uploaded.

CREATE OR REPLACE TABLE bank_pmt.portfolio_monitor.legacy_historical_fund_performance
COMMENT 'Legacy data warehouse extract of historical fund performance (synthetic). A Delta snapshot, no live connection'
AS SELECT fund_id, fund_name, CAST(vintage_year AS INT) AS vintage_year, CAST(reporting_date AS DATE) AS reporting_date,
          total_nav, net_irr, moic, dpi, called_capital, distributions, last_modified_at
FROM read_files('/Volumes/bank_pmt/portfolio_monitor/legacy_staging/historical_fund_performance.parquet', format => 'parquet');
