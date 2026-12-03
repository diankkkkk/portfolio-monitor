-- Total credit exposure: governed SQL layer on top of the pipeline tables (exposure/exposure_pipeline.py).
-- Run after the pipeline update (setup/setup.sh does). Idempotent. The app reads through its schema-level grant.

-- 1. Reproducible history: total credit exposure exactly as Ironshore knew it at `known_at`.
--    Bitemporal rule: for each facility take the latest State Street delivery with business date <= as_of
--    and delivered <= known_at (prior quarter carried forward and flagged stale when the current one had not arrived).
--    Public positions come from the Charles River IBOR snapshot for the as-of date.
CREATE OR REPLACE FUNCTION bank_pmt.portfolio_monitor.gold_credit_exposure_as_known(as_of DATE, known_at TIMESTAMP)
RETURNS TABLE (
  book STRING, entity_id STRING, borrower_name STRING, sponsor_name STRING, sector STRING, account_name STRING,
  instrument_type STRING, exposure_ref STRING, business_date DATE, delivered_at TIMESTAMP, record_version BIGINT,
  is_stale BOOLEAN, funded_exposure_usd_m DOUBLE, undrawn_usd_m DOUBLE
)
COMMENT 'Total credit exposure as known at a point in time. Reproduces any published report: pass its as_of_date and published_at.'
RETURN
  WITH adm AS (
    SELECT h.*, ROW_NUMBER() OVER (PARTITION BY h.facility_id ORDER BY h.as_of_date DESC, h.known_from DESC) AS rn
    FROM bank_pmt.portfolio_monitor.silver_loan_admin_history h
    WHERE h.as_of_date <= gold_credit_exposure_as_known.as_of AND h.known_from <= gold_credit_exposure_as_known.known_at
  ),
  er AS (SELECT DISTINCT source_system, source_ref, entity_id FROM bank_pmt.portfolio_monitor.silver_entity_resolution),
  sponsor AS (
    SELECT r.child_entity_id, s.short_name AS sponsor_name
    FROM bank_pmt.portfolio_monitor.silver_entity_relationships r
    JOIN bank_pmt.portfolio_monitor.silver_legal_entities s ON s.entity_id = r.parent_entity_id
    WHERE r.relationship_type = 'SPONSOR_CONTROL' AND r.valid_from <= gold_credit_exposure_as_known.as_of
      AND (r.valid_to IS NULL OR r.valid_to >= gold_credit_exposure_as_known.as_of)
  ),
  rows AS (
    SELECT 'Private' AS book, er.entity_id, a.fund_name AS account_name, a.facility_type AS instrument_type,
           a.facility_id AS exposure_ref, a.as_of_date AS business_date, a.known_from AS delivered_at, a.record_version,
           a.as_of_date < gold_credit_exposure_as_known.as_of AS is_stale, a.funded_usd_m AS funded_exposure_usd_m, a.undrawn_usd_m
    FROM adm a JOIN er ON er.source_system = 'State Street loan admin' AND er.source_ref = a.admin_borrower_id
    WHERE a.rn = 1
    UNION ALL
    SELECT 'Public', er.entity_id, p.account_name, p.instrument_type, COALESCE(p.cusip, p.loanx_id), p.as_of_date,
           CAST(NULL AS TIMESTAMP), CAST(1 AS BIGINT), false, p.market_value_usd_m, 0.0
    FROM bank_pmt.portfolio_monitor.silver_credit_positions p
    JOIN er ON er.source_system = 'Charles River IBOR' AND er.source_ref = COALESCE(p.cusip, p.loanx_id, p.facility_id)
    WHERE p.book = 'Public' AND p.as_of_date = gold_credit_exposure_as_known.as_of
  )
  SELECT r.book, r.entity_id, e.short_name, sp.sponsor_name, e.sector, r.account_name, r.instrument_type, r.exposure_ref,
         r.business_date, r.delivered_at, r.record_version, r.is_stale, r.funded_exposure_usd_m, r.undrawn_usd_m
  FROM rows r
  JOIN bank_pmt.portfolio_monitor.silver_legal_entities e ON e.entity_id = r.entity_id
  LEFT JOIN sponsor sp ON sp.child_entity_id = r.entity_id;

-- 2. Governed exposure metrics: the same definitions for the app, Genie One and AI/BI.
--    Every aggregate on the Total Exposure page (KPI tiles, sponsor chart, borrower table, limit banner) is a
--    MEASURE() on this view. The break log is joined many-to-one (one row per facility per as-of date) so that
--    "open breaks" is a governed measure too.
CREATE OR REPLACE VIEW bank_pmt.portfolio_monitor.gold_exposure_metrics
WITH METRICS
LANGUAGE YAML
AS $$
version: 1.1
source: bank_pmt.portfolio_monitor.gold_credit_exposure
comment: "Governed total credit exposure across public and private books. Funded exposure = market value for public positions plus administrator funded balance for private facilities. Undrawn commitments are reported separately and are never added to funded exposure. Always filter or group by as_of_date; summing across dates double counts."
joins:
  - name: break_log
    source: bank_pmt.portfolio_monitor.gold_exposure_recon_breaks
    'on': source.facility_id = break_log.facility_id AND source.as_of_date = break_log.as_of_date
dimensions:
  - name: as_of_date
    expr: source.as_of_date
    comment: "Business date of the exposure snapshot (quarter end)"
  - name: book
    expr: source.book
    comment: "Public (bonds and syndicated loans in public funds) or Private (direct lending facilities)"
  - name: entity_id
    expr: source.entity_id
    comment: "EDM legal entity id of the borrower or issuer (LE-nnn). Stable key; use it to group by borrower"
  - name: borrower_name
    expr: source.borrower_name
    synonyms: ["issuer", "company", "obligor"]
  - name: legal_name
    expr: source.legal_name
    comment: "Registered legal name of the borrower or issuer from EDM"
  - name: entity_type
    expr: source.entity_type
    comment: "Borrower (sponsor-backed private credit borrower) or Issuer (public issuer without a private facility)"
  - name: sponsor_name
    expr: source.sponsor_name
    comment: "Private equity sponsor in control on the as-of date (effective dated)"
    synonyms: ["sponsor", "PE sponsor", "owner"]
  - name: sector
    expr: source.sector
  - name: account_name
    expr: source.account_name
    synonyms: ["fund", "portfolio"]
  - name: instrument_type
    expr: source.instrument_type
  - name: seniority
    expr: source.seniority
  - name: recon_status
    expr: source.recon_status
    comment: "IBOR vs loan administrator: Matched, Timing difference, Break, Missing in IBOR, or Not applicable (public)"
  - name: break_review_status
    expr: break_log.review_status
    comment: "Operations review status of the IBOR vs administrator break (In review, Resolved). Null when there is no break"
measures:
  - name: funded_exposure_usd_m
    expr: SUM(source.funded_exposure_usd_m)
    comment: "Funded exposure in USD millions"
    synonyms: ["exposure", "total exposure", "funded exposure"]
  - name: undrawn_commitments_usd_m
    expr: SUM(source.undrawn_usd_m)
    comment: "Undrawn commitments in USD millions (private facilities only)"
    synonyms: ["undrawn", "unfunded commitments"]
  - name: total_commitment_exposure_usd_m
    expr: SUM(source.funded_exposure_usd_m + source.undrawn_usd_m)
    comment: "Funded plus undrawn in USD millions: maximum exposure if every commitment is drawn"
  - name: public_exposure_usd_m
    expr: SUM(source.funded_exposure_usd_m) FILTER (WHERE source.book = 'Public')
  - name: private_exposure_usd_m
    expr: SUM(source.funded_exposure_usd_m) FILTER (WHERE source.book = 'Private')
  - name: borrowers
    expr: COUNT(DISTINCT source.entity_id)
  - name: positions
    expr: COUNT(1)
    comment: "Number of public positions and private facilities"
    synonyms: ["holdings", "facilities"]
  - name: books
    expr: COUNT(DISTINCT source.book)
    comment: "Number of books (Public, Private) holding the exposure. 2 means the borrower is held in both"
  - name: recon_breaks
    expr: COUNT(1) FILTER (WHERE source.recon_status IN ('Break', 'Missing in IBOR', 'Timing difference'))
    comment: "Private facilities where Charles River and State Street disagree"
  - name: open_recon_breaks
    expr: COUNT(1) FILTER (WHERE source.recon_status IN ('Break', 'Missing in IBOR', 'Timing difference') AND COALESCE(break_log.review_status, '') <> 'Resolved')
    comment: "Breaks that Operations has not yet resolved"
  - name: recon_break_usd_m
    expr: SUM(ABS(source.recon_break_usd_m))
    comment: "Absolute IBOR minus administrator funded balance, USD millions"
$$;
