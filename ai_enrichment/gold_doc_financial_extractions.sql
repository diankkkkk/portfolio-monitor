-- Gold: AI-powered financial KPI extraction from quarterly PDF packages
-- Uses ai_parse_document() → ai_extract() (VARIANT passthrough, no text flattening needed).
--
-- Part of the AI Enrichment Pipeline (separate from core Lakehouse Pipeline).
-- Reads from: UC Volume PDFs via read_files() + gold.document_ingestion_log for metadata
-- Writes to:  gold.doc_financial_extractions

CREATE OR REFRESH MATERIALIZED VIEW bank_pmt.portfolio_monitor.gold_doc_financial_extractions
COMMENT 'AI-extracted financial KPIs from quarterly PDF packages via ai_parse_document + ai_extract'
CLUSTER BY (quarter, company_id)
AS
WITH parsed_docs AS (
  SELECT
    regexp_extract(path, '([^/]+)$', 1) AS volume_file_name,
    ai_parse_document(content) AS parsed
  FROM read_files(
    '/Volumes/bank_pmt/portfolio_monitor/doc_intel_quarterly_packages/financial_statements/',
    format => 'binaryFile',
    pathGlobFilter => '*_${ai_quarter}.pdf'
  )
),

-- Join with ingestion log to get company metadata
doc_with_meta AS (
  SELECT
    p.parsed,
    dl.company_id,
    dl.company_name,
    dl.quarter,
    dl.file_name,
    dl.extraction_confidence
  FROM parsed_docs p
  JOIN bank_pmt.portfolio_monitor.gold_document_ingestion_log dl
    ON dl.file_name = p.volume_file_name
       OR REPLACE(dl.file_name, 'financial_statement', 'financial_statement') = p.volume_file_name
  WHERE p.parsed:error IS NULL
    AND dl.doc_type = 'Financial Statement'
),

-- Pass parsed VARIANT directly to ai_extract (accepts VARIANT from ai_parse_document)
extracted AS (
  SELECT
    d.company_id,
    d.company_name,
    d.quarter,
    d.file_name AS source_document,
    d.extraction_confidence,
    ai_extract(
      d.parsed,
      '{
        "revenue_ltm":     {"type": "number", "description": "Last twelve months revenue in millions"},
        "revenue_qtr":     {"type": "number", "description": "Quarterly revenue in millions"},
        "ebitda_ltm":      {"type": "number", "description": "Last twelve months EBITDA in millions"},
        "ebitda_margin":   {"type": "number", "description": "EBITDA margin as decimal e.g. 0.25 for 25 percent"},
        "total_debt":      {"type": "number", "description": "Total debt outstanding in millions"},
        "net_debt":        {"type": "number", "description": "Net debt total debt minus cash in millions"},
        "cash":            {"type": "number", "description": "Cash and cash equivalents in millions"},
        "total_debt_ebitda":    {"type": "number", "description": "Total debt to EBITDA leverage ratio"},
        "net_debt_ebitda":      {"type": "number", "description": "Net debt to EBITDA leverage ratio"},
        "interest_coverage":    {"type": "number", "description": "Interest coverage ratio EBITDA divided by interest expense"},
        "dscr":                 {"type": "number", "description": "Debt service coverage ratio"},
        "operating_cash_flow":  {"type": "number", "description": "Operating cash flow in millions"},
        "free_cash_flow":       {"type": "number", "description": "Free cash flow in millions"},
        "capex":                {"type": "number", "description": "Capital expenditures in millions"},
        "top_customer_concentration_pct": {"type": "number", "description": "Top customer revenue concentration as decimal"},
        "revenue_growth_qoq":  {"type": "number", "description": "Quarter over quarter revenue growth as decimal"}
      }',
      MAP('instructions', 'Extract financial KPIs from this quarterly financial statement for a private equity portfolio company. All monetary values are in millions USD.')
    ) AS kpis
  FROM doc_with_meta d
)

SELECT
  e.company_id,
  e.company_name,
  e.quarter,
  e.source_document,
  1 AS source_page,
  e.extraction_confidence,
  CASE
    WHEN e.extraction_confidence >= 0.95 THEN 'High'
    WHEN e.extraction_confidence >= 0.85 THEN 'Medium'
    ELSE 'Low - Review Required'
  END AS confidence_tier,
  'financial' AS extraction_type,

  COALESCE(
    try_variant_get(e.kpis:response.revenue_ltm, '$.value', 'DECIMAL(18,2)'),
    try_cast(e.kpis:response.revenue_ltm AS DECIMAL(18,2))
  ) AS revenue_ltm,
  COALESCE(
    try_variant_get(e.kpis:response.revenue_qtr, '$.value', 'DECIMAL(18,2)'),
    try_cast(e.kpis:response.revenue_qtr AS DECIMAL(18,2))
  ) AS revenue_qtr,
  COALESCE(
    try_variant_get(e.kpis:response.revenue_growth_qoq, '$.value', 'DECIMAL(8,4)'),
    try_cast(e.kpis:response.revenue_growth_qoq AS DECIMAL(8,4))
  ) AS revenue_growth_qoq,
  COALESCE(
    try_variant_get(e.kpis:response.ebitda_ltm, '$.value', 'DECIMAL(18,2)'),
    try_cast(e.kpis:response.ebitda_ltm AS DECIMAL(18,2))
  ) AS ebitda_ltm,
  COALESCE(
    try_variant_get(e.kpis:response.ebitda_margin, '$.value', 'DECIMAL(8,4)'),
    try_cast(e.kpis:response.ebitda_margin AS DECIMAL(8,4))
  ) AS ebitda_margin,
  COALESCE(
    try_variant_get(e.kpis:response.total_debt, '$.value', 'DECIMAL(18,2)'),
    try_cast(e.kpis:response.total_debt AS DECIMAL(18,2))
  ) AS total_debt,
  COALESCE(
    try_variant_get(e.kpis:response.net_debt, '$.value', 'DECIMAL(18,2)'),
    try_cast(e.kpis:response.net_debt AS DECIMAL(18,2))
  ) AS net_debt,
  COALESCE(
    try_variant_get(e.kpis:response.cash, '$.value', 'DECIMAL(18,2)'),
    try_cast(e.kpis:response.cash AS DECIMAL(18,2))
  ) AS cash,
  COALESCE(
    try_variant_get(e.kpis:response.total_debt_ebitda, '$.value', 'DECIMAL(8,2)'),
    try_cast(e.kpis:response.total_debt_ebitda AS DECIMAL(8,2))
  ) AS total_debt_ebitda,
  COALESCE(
    try_variant_get(e.kpis:response.net_debt_ebitda, '$.value', 'DECIMAL(8,2)'),
    try_cast(e.kpis:response.net_debt_ebitda AS DECIMAL(8,2))
  ) AS net_debt_ebitda,
  COALESCE(
    try_variant_get(e.kpis:response.interest_coverage, '$.value', 'DECIMAL(8,2)'),
    try_cast(e.kpis:response.interest_coverage AS DECIMAL(8,2))
  ) AS interest_coverage,
  COALESCE(
    try_variant_get(e.kpis:response.dscr, '$.value', 'DECIMAL(8,2)'),
    try_cast(e.kpis:response.dscr AS DECIMAL(8,2))
  ) AS dscr,
  COALESCE(
    try_variant_get(e.kpis:response.operating_cash_flow, '$.value', 'DECIMAL(18,2)'),
    try_cast(e.kpis:response.operating_cash_flow AS DECIMAL(18,2))
  ) AS operating_cash_flow,
  COALESCE(
    try_variant_get(e.kpis:response.free_cash_flow, '$.value', 'DECIMAL(18,2)'),
    try_cast(e.kpis:response.free_cash_flow AS DECIMAL(18,2))
  ) AS free_cash_flow,
  COALESCE(
    try_variant_get(e.kpis:response.capex, '$.value', 'DECIMAL(18,2)'),
    try_cast(e.kpis:response.capex AS DECIMAL(18,2))
  ) AS capex,
  COALESCE(
    try_variant_get(e.kpis:response.top_customer_concentration_pct, '$.value', 'DECIMAL(8,4)'),
    try_cast(e.kpis:response.top_customer_concentration_pct AS DECIMAL(8,4))
  ) AS top_customer_concentration_pct,

  CASE WHEN COALESCE(
    try_variant_get(e.kpis:response.total_debt_ebitda, '$.value', 'DECIMAL(8,2)'),
    try_cast(e.kpis:response.total_debt_ebitda AS DECIMAL(8,2))
  ) > 4.5 THEN true ELSE false END AS high_leverage_flag,
  CASE WHEN COALESCE(
    try_variant_get(e.kpis:response.interest_coverage, '$.value', 'DECIMAL(8,2)'),
    try_cast(e.kpis:response.interest_coverage AS DECIMAL(8,2))
  ) < 2.5 THEN true ELSE false END AS low_coverage_flag,
  CASE WHEN COALESCE(
    try_variant_get(e.kpis:response.dscr, '$.value', 'DECIMAL(8,2)'),
    try_cast(e.kpis:response.dscr AS DECIMAL(8,2))
  ) < 1.25 THEN true ELSE false END AS low_dscr_flag,
  CASE WHEN COALESCE(
    try_variant_get(e.kpis:response.top_customer_concentration_pct, '$.value', 'DECIMAL(8,4)'),
    try_cast(e.kpis:response.top_customer_concentration_pct AS DECIMAL(8,4))
  ) > 0.30 THEN true ELSE false END AS concentration_risk_flag,
  false AS margin_decline_flag,

  current_timestamp() AS extracted_at

FROM extracted e
WHERE is_variant_null(e.kpis:error_message) OR e.kpis:error_message IS NULL;
