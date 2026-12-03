-- Governed portfolio KPIs for the Portfolio Overview page, Genie and the AI/BI dashboard.
-- Leverage and coverage are portfolio ratios (total debt over total EBITDA), not a mean of company ratios.
-- Status is derived in the pipeline from covenant tests:
--   Action Required = at least one breached test, Watch = no breach and a passing test under 10 percent headroom.
CREATE OR REPLACE VIEW bank_pmt.portfolio_monitor.gold_portfolio_metrics
WITH METRICS
LANGUAGE YAML
AS $$
version: 1.1
source: bank_pmt.portfolio_monitor.gold_portfolio_kpis_quarterly
comment: "Governed portfolio company KPIs. Amounts are USD millions, last twelve months. Portfolio leverage and interest coverage are computed on portfolio totals (debt weighted), not as an average of company ratios. Status comes from covenant tests: Action Required = a breached test, Watch = a passing test with headroom under 10 percent, On Track otherwise."
dimensions:
  - name: quarter
    expr: quarter
    comment: "Reporting quarter label, for example Q1 2026"
  - name: quarter_end_date
    expr: quarter_end_date
  - name: company_id
    expr: company_id
  - name: company_name
    expr: company_name
  - name: sector
    expr: sector
  - name: fund_name
    expr: fund_name
  - name: status
    expr: status
    comment: "Monitoring status derived from covenant tests: Action Required, Watch or On Track"
measures:
  - name: companies
    expr: COUNT(DISTINCT company_id)
    comment: "Portfolio companies reporting in the period"
  - name: revenue_ltm_usd_m
    expr: SUM(revenue_ltm)
    comment: "Total LTM revenue, USD millions"
    synonyms: ["portfolio revenue", "total revenue"]
  - name: ebitda_ltm_usd_m
    expr: SUM(ebitda_ltm)
    comment: "Total LTM EBITDA, USD millions"
    synonyms: ["portfolio ebitda", "total ebitda"]
  - name: total_debt_usd_m
    expr: SUM(total_debt)
    comment: "Total borrower debt, USD millions"
  - name: portfolio_leverage
    expr: SUM(total_debt) / SUM(ebitda_ltm)
    comment: "Total debt divided by total LTM EBITDA across the selected companies (debt weighted)"
    synonyms: ["leverage", "average leverage", "total debt to ebitda"]
  - name: portfolio_interest_coverage
    expr: SUM(ebitda_ltm) / SUM(interest_expense_ltm)
    comment: "Total LTM EBITDA divided by total LTM interest expense across the selected companies"
    synonyms: ["interest coverage", "average coverage"]
  - name: companies_action_required
    expr: COUNT(DISTINCT company_id) FILTER (WHERE status = 'Action Required')
    comment: "Companies with at least one breached covenant test"
    synonyms: ["action required"]
  - name: companies_watch_no_breach
    expr: COUNT(DISTINCT company_id) FILTER (WHERE status = 'Watch')
    comment: "Companies whose status is Watch: no breached test, and at least one passing test under 10 percent headroom. A company with a breach is counted under Action Required, not here"
    synonyms: ["watch status", "watch list"]
  - name: companies_on_track
    expr: COUNT(DISTINCT company_id) FILTER (WHERE status = 'On Track')
    comment: "Companies whose covenant tests all pass with 10 percent headroom or more"
    synonyms: ["on track"]
$$;
