-- Gold: AI-enriched management commentary using Databricks AI Functions
-- Replaces generic extracted text with contextual analyst-grade summaries
-- powered by ai_gen() referencing actual portfolio KPIs per company/quarter.
--
-- This is a SEPARATE pipeline from the core Lakehouse Pipeline so the
-- ai_gen() calls don't block the main Bronze→Silver→Gold refresh.
-- Reads from: gold.mgmt_commentary_themes + gold.portfolio_kpis_quarterly
-- Writes to:  gold.mgmt_commentary_ai_enriched (new table)

CREATE OR REFRESH MATERIALIZED VIEW bank_pmt.portfolio_monitor.gold_mgmt_commentary_ai_enriched
COMMENT 'AI-enriched management commentary: ai_gen() writes a one-sentence summary from the KPI context'
CLUSTER BY (quarter, company_id)
-- ai_gen() is not deterministic, so an incremental refresh of this view fails
-- (INVALID_NON_DETERMINISTIC_EXPRESSIONS). 159 rows: a full recompute is cheap.
REFRESH POLICY FULL
AS
SELECT
  c.company_id,
  c.company_name,
  c.sector,
  c.fund_name,
  c.deal_team_lead,
  c.quarter,
  c.quarter_end_date,
  c.theme,
  c.sentiment,
  c.confidence_score,
  c.source_document,
  c.source_page,
  c.theme_category,
  c.sentiment_score,

  -- AI-generated contextual summary using ai_gen()
  ai_gen(
    CONCAT(
      'You are a PE credit analyst at Ironshore Capital Partners. ',
      'Write one concise sentence (max 25 words) about "', c.theme, '" for ', c.company_name, '. ',
      'Sentiment: ', c.sentiment, '. ',
      'Context: EBITDA margin ', CAST(ROUND(k.ebitda_margin * 100, 1) AS STRING), '%, ',
      'leverage ', CAST(ROUND(k.leverage, 2) AS STRING), 'x, ',
      'interest coverage ', CAST(ROUND(k.interest_coverage, 2) AS STRING), 'x, ',
      'revenue $', CAST(ROUND(k.revenue_ltm, 0) AS STRING), 'M. ',
      'Be specific with numbers. No filler words.'
    )
  ) AS source_text_excerpt

FROM bank_pmt.portfolio_monitor.gold_mgmt_commentary_themes c
JOIN bank_pmt.portfolio_monitor.gold_portfolio_kpis_quarterly k
  ON c.company_id = k.company_id
  AND c.quarter = k.quarter;
