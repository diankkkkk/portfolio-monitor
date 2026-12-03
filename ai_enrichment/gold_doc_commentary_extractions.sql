-- Gold: AI-powered theme & sentiment extraction from management letter PDFs
-- Uses ai_parse_document() → text extraction → ai_query() for structured extraction.
-- ai_query is needed here because themes are a nested array (not flat fields).
--
-- Part of the AI Enrichment Pipeline (separate from core Lakehouse Pipeline).
-- Reads from: UC Volume PDFs via read_files() + gold.document_ingestion_log
-- Writes to:  gold.doc_commentary_extractions

CREATE OR REFRESH MATERIALIZED VIEW bank_pmt.portfolio_monitor.gold_doc_commentary_extractions
COMMENT 'AI-extracted themes and sentiment from management letter PDFs via ai_parse_document + ai_query'
CLUSTER BY (quarter, company_id)
AS
WITH parsed_docs AS (
  SELECT
    regexp_extract(path, '([^/]+)$', 1) AS volume_file_name,
    ai_parse_document(content) AS parsed
  FROM read_files(
    '/Volumes/bank_pmt/portfolio_monitor/doc_intel_quarterly_packages/management_letters/',
    format => 'binaryFile',
    pathGlobFilter => '*_${ai_quarter}.pdf'
  )
),

-- Extract clean text content from the parsed VARIANT
doc_text AS (
  SELECT
    p.volume_file_name,
    concat_ws('\n', transform(
      from_json(CAST(p.parsed:document.elements AS STRING), 'ARRAY<STRUCT<content:STRING>>'),
      x -> x.content
    )) AS full_text
  FROM parsed_docs p
  WHERE p.parsed:error IS NULL OR is_variant_null(p.parsed:error)
),

doc_with_meta AS (
  SELECT
    dt.full_text,
    dl.company_id,
    dl.company_name,
    dl.quarter,
    dl.file_name,
    dl.extraction_confidence
  FROM doc_text dt
  JOIN bank_pmt.portfolio_monitor.gold_document_ingestion_log dl
    ON REPLACE(dl.file_name, 'management_letter', 'mgmt_letter') = dt.volume_file_name
  WHERE dl.doc_type = 'Management Letter'
    AND dt.full_text IS NOT NULL
    AND LENGTH(dt.full_text) > 50
),

-- Use ai_query for structured theme extraction (array output)
extracted_json AS (
  SELECT
    d.company_id,
    d.company_name,
    d.quarter,
    d.file_name AS source_document,
    d.extraction_confidence,
    ai_query(
      'databricks-meta-llama-3-3-70b-instruct',
      CONCAT(
        'You are a PE credit analyst. Extract the key themes from this management letter. ',
        'For each theme provide: theme (one of: Revenue Growth, New Contract Win, Margin Expansion, ',
        'Market Share Gain, Operational Efficiency, Customer Concentration, Supply Chain Risk, ',
        'One-Time Charges, Competitive Pressure, Capex Acceleration, Management Transition, ',
        'Regulatory Update, Margin Compression), sentiment (Positive, Neutral, Concerning, or Negative), ',
        'source_text_excerpt (a direct 1-2 sentence quote from the document), source_page (integer), ',
        'confidence_score (0.0 to 1.0). ',
        'Return ONLY a JSON array of objects, no other text.\n\nDocument:\n',
        LEFT(d.full_text, 10000)
      )
    ) AS ai_result
  FROM doc_with_meta d
),

-- Parse JSON response into rows
theme_rows AS (
  SELECT
    e.company_id,
    e.company_name,
    e.quarter,
    e.source_document,
    e.extraction_confidence,
    t
  FROM extracted_json e
  LATERAL VIEW OUTER explode(
    from_json(
      e.ai_result,
      'ARRAY<STRUCT<
        theme: STRING,
        sentiment: STRING,
        source_text_excerpt: STRING,
        source_page: INT,
        confidence_score: DOUBLE
      >>'
    )
  ) AS t
)

SELECT
  tr.company_id,
  tr.company_name,
  tr.quarter,
  tr.source_document,
  COALESCE(tr.t.source_page, 1) AS source_page,
  COALESCE(tr.t.confidence_score, tr.extraction_confidence) AS confidence,
  'commentary' AS extraction_type,

  tr.t.theme AS theme,
  tr.t.sentiment AS sentiment,
  tr.t.source_text_excerpt,

  CASE
    WHEN tr.t.theme IN ('Revenue Growth', 'New Contract Win', 'Margin Expansion', 'Market Share Gain') THEN 'Growth'
    WHEN tr.t.theme IN ('Operational Efficiency', 'Margin Compression') THEN 'Profitability'
    WHEN tr.t.theme IN ('Customer Concentration', 'Supply Chain Risk', 'One-Time Charges', 'Competitive Pressure') THEN 'Risk'
    WHEN tr.t.theme IN ('Capex Acceleration') THEN 'Investment'
    WHEN tr.t.theme IN ('Management Transition', 'Regulatory Update') THEN 'Governance'
    ELSE 'Other'
  END AS theme_category,

  CASE
    WHEN tr.t.sentiment = 'Positive' THEN 1
    WHEN tr.t.sentiment = 'Neutral' THEN 0
    WHEN tr.t.sentiment = 'Concerning' THEN -1
    WHEN tr.t.sentiment = 'Negative' THEN -2
    ELSE 0
  END AS sentiment_score,

  current_timestamp() AS extracted_at

FROM theme_rows tr
WHERE tr.t IS NOT NULL;
