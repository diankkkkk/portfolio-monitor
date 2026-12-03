-- Gold: AI-powered covenant extraction from compliance certificate PDFs
-- Uses ai_parse_document() → text extraction → ai_query() for structured extraction.
-- ai_query is needed here because covenant tests are a nested array (not flat fields).
--
-- Part of the AI Enrichment Pipeline (separate from core Lakehouse Pipeline).
-- Reads from: UC Volume PDFs via read_files() + gold.document_ingestion_log
-- Writes to:  gold.doc_covenant_extractions

CREATE OR REFRESH MATERIALIZED VIEW bank_pmt.portfolio_monitor.gold_doc_covenant_extractions
COMMENT 'AI-extracted covenant compliance data from PDF compliance certificates via ai_parse_document + ai_query'
CLUSTER BY (quarter, company_id)
AS
WITH parsed_docs AS (
  SELECT
    regexp_extract(path, '([^/]+)$', 1) AS volume_file_name,
    ai_parse_document(content) AS parsed
  FROM read_files(
    '/Volumes/bank_pmt/portfolio_monitor/doc_intel_quarterly_packages/compliance_certificates/',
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
    ON REPLACE(dl.file_name, 'compliance_certificate', 'compliance_cert') = dt.volume_file_name
  WHERE dl.doc_type = 'Compliance Certificate'
    AND dt.full_text IS NOT NULL
    AND LENGTH(dt.full_text) > 50
),

-- Use ai_query for complex nested extraction (covenant arrays)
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
        'Extract ALL covenant tests from this compliance certificate. ',
        'Return a JSON array of objects with fields: ',
        'covenant_name (string), covenant_type (Maintenance or Incurrence), ',
        'covenant_direction (max or min), threshold (number), tested_value (number), ',
        'compliance_status (Pass or Breach), source_page (integer), ',
        'cure_right_available (boolean), cure_right_reference (string or null), notes (string or null). ',
        'Return ONLY the JSON array, no other text.\n\nDocument:\n',
        LEFT(d.full_text, 10000)
      )
    ) AS ai_result
  FROM doc_with_meta d
),

-- Parse the JSON response into rows
covenant_rows AS (
  SELECT
    e.company_id,
    e.company_name,
    e.quarter,
    e.source_document,
    e.extraction_confidence,
    cov
  FROM extracted_json e
  LATERAL VIEW OUTER explode(
    from_json(
      e.ai_result,
      'ARRAY<STRUCT<
        covenant_name: STRING,
        covenant_type: STRING,
        covenant_direction: STRING,
        threshold: DOUBLE,
        tested_value: DOUBLE,
        compliance_status: STRING,
        source_page: INT,
        cure_right_available: BOOLEAN,
        cure_right_reference: STRING,
        notes: STRING
      >>'
    )
  ) AS cov
)

SELECT
  cr.company_id,
  cr.company_name,
  cr.quarter,
  cr.source_document,
  COALESCE(cr.cov.source_page, 1) AS source_page,
  cr.extraction_confidence,
  'covenant' AS extraction_type,

  cr.cov.covenant_name,
  cr.cov.covenant_type,
  cr.cov.covenant_direction,
  try_cast(cr.cov.threshold AS DECIMAL(8,2)) AS threshold,
  try_cast(cr.cov.tested_value AS DECIMAL(8,2)) AS tested_value,

  CAST(
    CASE
      WHEN cr.cov.covenant_direction = 'max'
        THEN try_cast(cr.cov.threshold AS DECIMAL(8,2)) - try_cast(cr.cov.tested_value AS DECIMAL(8,2))
      ELSE try_cast(cr.cov.tested_value AS DECIMAL(8,2)) - try_cast(cr.cov.threshold AS DECIMAL(8,2))
    END AS DECIMAL(8,2)
  ) AS headroom,

  CAST(
    CASE
      WHEN try_cast(cr.cov.threshold AS DECIMAL(8,2)) != 0 THEN
        ABS(
          CASE
            WHEN cr.cov.covenant_direction = 'max'
              THEN (try_cast(cr.cov.threshold AS DECIMAL(8,2)) - try_cast(cr.cov.tested_value AS DECIMAL(8,2))) / try_cast(cr.cov.threshold AS DECIMAL(8,2))
            ELSE (try_cast(cr.cov.tested_value AS DECIMAL(8,2)) - try_cast(cr.cov.threshold AS DECIMAL(8,2))) / try_cast(cr.cov.threshold AS DECIMAL(8,2))
          END
        )
      ELSE 0
    END AS DECIMAL(8,4)
  ) AS headroom_pct,

  cr.cov.compliance_status,
  CAST(NULL AS STRING) AS step_down_schedule,
  cr.cov.cure_right_available,
  cr.cov.cure_right_reference,
  cr.cov.notes,

  CASE
    WHEN cr.cov.compliance_status = 'Breach' AND NOT COALESCE(cr.cov.cure_right_available, false) THEN 'CRITICAL'
    WHEN cr.cov.compliance_status = 'Breach' AND COALESCE(cr.cov.cure_right_available, false) THEN 'WARNING'
    WHEN cr.cov.threshold != 0 AND ABS(
      CASE
        WHEN cr.cov.covenant_direction = 'max'
          THEN (cr.cov.threshold - cr.cov.tested_value) / cr.cov.threshold
        ELSE (cr.cov.tested_value - cr.cov.threshold) / cr.cov.threshold
      END
    ) < 0.10 THEN 'WATCH'
    ELSE 'OK'
  END AS severity,

  CASE
    WHEN cr.cov.threshold != 0 AND ABS(
      CASE
        WHEN cr.cov.covenant_direction = 'max'
          THEN (cr.cov.threshold - cr.cov.tested_value) / cr.cov.threshold
        ELSE (cr.cov.tested_value - cr.cov.threshold) / cr.cov.threshold
      END
    ) < 0.10 THEN 'Tight'
    WHEN cr.cov.threshold != 0 AND ABS(
      CASE
        WHEN cr.cov.covenant_direction = 'max'
          THEN (cr.cov.threshold - cr.cov.tested_value) / cr.cov.threshold
        ELSE (cr.cov.tested_value - cr.cov.threshold) / cr.cov.threshold
      END
    ) < 0.25 THEN 'Adequate'
    ELSE 'Comfortable'
  END AS headroom_category,

  current_timestamp() AS extracted_at

FROM covenant_rows cr
WHERE cr.cov IS NOT NULL;
