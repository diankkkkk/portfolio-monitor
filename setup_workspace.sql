-- Ironshore Capital Partners: volumes
-- The bank_pmt.portfolio_monitor schema is created by the FINS Demo Gateway. Every demo object
-- (tables, views, volumes, functions, models) lives in this one schema; the layer is a prefix on
-- the object name (bronze_, silver_, gold_, ml_, vf_, gov_, legacy_).
-- Idempotent. Run by setup/setup.sh before the files are uploaded.

CREATE SCHEMA IF NOT EXISTS bank_pmt.portfolio_monitor
  COMMENT 'Portfolio Monitor demo: medallion tables, metric views, ML, volumes, functions';

CREATE VOLUME IF NOT EXISTS bank_pmt.portfolio_monitor.bronze_landing
  COMMENT 'Landing zone for the source system feeds. Auto Loader reads one folder per feed';

CREATE VOLUME IF NOT EXISTS bank_pmt.portfolio_monitor.doc_intel_quarterly_packages
  COMMENT 'Quarterly lender packages (PDF): financial statements, compliance certificates, management letters, credit agreements';

CREATE VOLUME IF NOT EXISTS bank_pmt.portfolio_monitor.legacy_staging
  COMMENT 'Staging for the legacy data warehouse extracts that are loaded once by SQL';
