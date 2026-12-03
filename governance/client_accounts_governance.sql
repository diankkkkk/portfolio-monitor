-- ============================================================================
-- Ironshore Portfolio Monitor: column masks and a row filter on gold_client_accounts
-- ============================================================================
-- Who sees what is decided by Unity Catalog, not the app:
--   * gov_persona_entitlements holds one attribute row per principal, keyed on
--     current_user(). The '*' row is the default for anyone not listed. The table
--     stands in for group membership (identity provider groups in production).
--   * Four SQL functions read the caller's attributes and return the full value,
--     a partial value or a redaction; one of them filters rows by advisor.
--   * SET MASK and SET ROW FILTER attach the functions to gold_client_accounts.
-- The functions run with their owner's rights, so callers never need SELECT on
-- the entitlement table.
--
-- Run as the owner of gold_client_accounts (setup/setup.sh does, straight after the upload).
-- Re-runnable while the staged file exists. setup.sh adds the row for the app's service
-- principal once the app exists.
-- The app's Apply / Remove buttons only attach and detach the functions (SET / DROP MASK, SET / DROP ROW FILTER).
--
-- The table is created with the masks and the row filter already attached, then
-- loaded from the staged parquet file, so the rows are never readable unmasked.
-- setup/setup.sh stages the file for this script only and deletes it afterwards:
-- the governed table is the only copy of the client data.
-- ============================================================================

-- ── 1. Entitlement table: principal -> attributes ──────────────────────────
CREATE TABLE IF NOT EXISTS bank_pmt.portfolio_monitor.gov_persona_entitlements (
  principal        STRING NOT NULL COMMENT 'current_user(): user email or service principal application id; * = default',
  persona          STRING NOT NULL,
  role_title       STRING NOT NULL,
  id_access        STRING NOT NULL COMMENT 'full | last4 | none  (SSN, Tax ID)',
  name_access      STRING NOT NULL COMMENT 'clear | pseudonym  (client name)',
  financial_access STRING NOT NULL COMMENT 'exact | banded  (AUM, commitments, flows)',
  advisor_scope    ARRAY<STRING>   COMMENT 'advisor_ids whose clients are visible; NULL = all clients'
) COMMENT 'One attribute row per principal. Read by the mask and row filter functions on gold_client_accounts.';

-- The steward (whoever runs this) and the default. A rerun keeps the other rows, such as the app's.
MERGE INTO bank_pmt.portfolio_monitor.gov_persona_entitlements t
USING (
  SELECT current_user() AS principal, 'steward' AS persona, 'Data steward (table owner)' AS role_title,
         'full' AS id_access, 'clear' AS name_access, 'exact' AS financial_access, CAST(NULL AS ARRAY<STRING>) AS advisor_scope
  UNION ALL SELECT '*', 'default', 'Relationship manager (default for other users)', 'last4', 'clear', 'banded', ARRAY('ADV-001', 'ADV-003', 'ADV-015')
) s ON t.persona = s.persona
WHEN MATCHED THEN UPDATE SET *
WHEN NOT MATCHED THEN INSERT *;

-- ── 2. Mask and row filter functions ───────────────────────────────────────
-- Each function reads the caller's own row, or the '*' row when the caller is not listed.
CREATE OR REPLACE FUNCTION bank_pmt.portfolio_monitor.mask_government_id(v STRING)
RETURNS STRING
COMMENT 'Column mask for SSN and Tax ID: full, last 4 digits, or redacted'
RETURN CASE COALESCE((SELECT FIRST(e.id_access) FROM bank_pmt.portfolio_monitor.gov_persona_entitlements e WHERE e.principal = COALESCE((SELECT MAX(p.principal) FROM bank_pmt.portfolio_monitor.gov_persona_entitlements p WHERE p.principal = current_user()), '*')), 'none')
  WHEN 'full'  THEN v
  WHEN 'last4' THEN CONCAT(regexp_replace(LEFT(v, LENGTH(v) - 4), '[0-9]', '*'), RIGHT(v, 4))
  ELSE '[REDACTED]'
END;

CREATE OR REPLACE FUNCTION bank_pmt.portfolio_monitor.mask_client_name(v STRING)
RETURNS STRING
COMMENT 'Column mask for client name: clear text or a stable pseudonym (still joinable)'
RETURN CASE COALESCE((SELECT FIRST(e.name_access) FROM bank_pmt.portfolio_monitor.gov_persona_entitlements e WHERE e.principal = COALESCE((SELECT MAX(p.principal) FROM bank_pmt.portfolio_monitor.gov_persona_entitlements p WHERE p.principal = current_user()), '*')), 'pseudonym')
  WHEN 'clear' THEN v
  ELSE CONCAT('Client-', UPPER(LEFT(sha2(v, 256), 6)))
END;

CREATE OR REPLACE FUNCTION bank_pmt.portfolio_monitor.mask_financial(v DOUBLE)
RETURNS DOUBLE
COMMENT 'Column mask for AUM and flows: exact or rounded to the nearest 10M'
RETURN CASE COALESCE((SELECT FIRST(e.financial_access) FROM bank_pmt.portfolio_monitor.gov_persona_entitlements e WHERE e.principal = COALESCE((SELECT MAX(p.principal) FROM bank_pmt.portfolio_monitor.gov_persona_entitlements p WHERE p.principal = current_user()), '*')), 'banded')
  WHEN 'exact' THEN v
  ELSE ROUND(v, -7)
END;

CREATE OR REPLACE FUNCTION bank_pmt.portfolio_monitor.filter_book_of_business(advisor_id STRING)
RETURNS BOOLEAN
COMMENT 'Row filter: all clients, or only the advisors in the caller''s advisor_scope'
RETURN EXISTS (
  SELECT 1 FROM bank_pmt.portfolio_monitor.gov_persona_entitlements e
  WHERE e.principal = COALESCE((SELECT MAX(p.principal) FROM bank_pmt.portfolio_monitor.gov_persona_entitlements p WHERE p.principal = current_user()), '*')
    AND (e.advisor_scope IS NULL OR array_contains(e.advisor_scope, advisor_id))
);

-- ── 3. The governed table, masks and row filter attached from the start ────
CREATE OR REPLACE TABLE bank_pmt.portfolio_monitor.gold_client_accounts (
  client_id              STRING,
  client_name            STRING MASK bank_pmt.portfolio_monitor.mask_client_name,
  client_type            STRING,
  fund_id                STRING,
  commitment_amount      DOUBLE MASK bank_pmt.portfolio_monitor.mask_financial,
  funded_amount          DOUBLE MASK bank_pmt.portfolio_monitor.mask_financial,
  distributions_received DOUBLE MASK bank_pmt.portfolio_monitor.mask_financial,
  aum                    DOUBLE MASK bank_pmt.portfolio_monitor.mask_financial,
  strategy               STRING,
  advisor_id             STRING,
  advisor_name           STRING,
  onboarding_date        DATE,
  status                 STRING,
  ssn                    STRING MASK bank_pmt.portfolio_monitor.mask_government_id,
  tax_id                 STRING MASK bank_pmt.portfolio_monitor.mask_government_id,
  last_modified_at       TIMESTAMP
)
WITH ROW FILTER bank_pmt.portfolio_monitor.filter_book_of_business ON (advisor_id)
COMMENT 'Client accounts (synthetic). Column masks and a row filter are attached; see governance/client_accounts_governance.sql';

INSERT INTO bank_pmt.portfolio_monitor.gold_client_accounts
SELECT client_id, client_name, client_type, fund_id,
       CAST(commitment_amount AS DOUBLE), CAST(funded_amount AS DOUBLE), CAST(distributions_received AS DOUBLE), CAST(aum AS DOUBLE),
       strategy, advisor_id, advisor_name, CAST(onboarding_date AS DATE), status, ssn, tax_id, last_modified_at
FROM read_files('/Volumes/bank_pmt/portfolio_monitor/legacy_staging/client_accounts.parquet', format => 'parquet');

-- ── 4. Retire the older setup ──────────────────────────────────────────────
-- The unmasked staging copy and the two functions of the earlier SET MASK demo.
DROP TABLE IF EXISTS bank_pmt.portfolio_monitor.legacy_client_accounts;
DROP FUNCTION IF EXISTS bank_pmt.portfolio_monitor.mask_ssn;
DROP FUNCTION IF EXISTS bank_pmt.portfolio_monitor.mask_tax_id;
