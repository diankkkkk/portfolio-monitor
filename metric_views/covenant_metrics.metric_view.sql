-- Governed covenant KPIs. One definition of breach and watch counts for the Portfolio Overview
-- and Covenants pages, Genie and the AI/BI dashboard.
--   Breached Tests       = covenant tests with compliance_status = 'Breach'
--   Companies in Breach  = distinct companies with at least one breached test
--   Watch Tests          = passing tests with < 10% headroom (severity = 'WATCH')
CREATE OR REPLACE VIEW bank_pmt.portfolio_monitor.gold_covenant_metrics
WITH METRICS
LANGUAGE YAML
AS $$
version: 1.1
source: bank_pmt.portfolio_monitor.gold_covenant_compliance
comment: "Governed covenant compliance KPIs. Use Breached Tests for covenant-test counts and Companies in Breach for company counts. A company is in breach when any of its covenant tests is in breach for the quarter. Watch = passing test with headroom under 10 percent."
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
  - name: covenant_name
    expr: covenant_name
  - name: covenant_type
    expr: covenant_type
  - name: compliance_status
    expr: compliance_status
    comment: "Contractual test result: Pass or Breach"
  - name: severity
    expr: severity
    comment: "CRITICAL = breach without cure right, WARNING = breach with cure right, WATCH = pass with headroom under 10 percent, OK otherwise"
  - name: cure_right_available
    expr: cure_right_available
  - name: extraction_method
    expr: extraction_method
    comment: "How threshold and tested ratio were read from the compliance certificate: ai_extract (from the PDF, latest quarter) or fixture (generated with the document)"
  - name: company_status
    expr: company_status
    comment: "Monitoring status of the company for the quarter, derived from its covenant tests: Action Required = a breached test, Watch = no breach and a passing test under 10 percent headroom, On Track otherwise"
measures:
  - name: covenant_tests
    expr: COUNT(1)
    comment: "Number of covenant tests"
    synonyms: ["total tested", "tests"]
  - name: breached_tests
    expr: COUNT(1) FILTER (WHERE compliance_status = 'Breach')
    comment: "Covenant tests in breach (one company can have several)"
    synonyms: ["active breaches", "covenant breaches", "breaches"]
  - name: critical_breaches
    expr: COUNT(1) FILTER (WHERE severity = 'CRITICAL')
    comment: "Breached tests with no cure right available"
  - name: watch_tests
    expr: COUNT(1) FILTER (WHERE compliance_status = 'Pass' AND severity = 'WATCH')
    comment: "Passing tests with headroom under 10 percent"
    synonyms: ["watch", "tight headroom"]
  - name: passing_tests
    expr: COUNT(1) FILTER (WHERE compliance_status = 'Pass' AND severity <> 'WATCH')
    comment: "Passing tests with at least 10 percent headroom"
  - name: companies_tested
    expr: COUNT(DISTINCT company_id)
  - name: companies_in_breach
    expr: COUNT(DISTINCT company_id) FILTER (WHERE compliance_status = 'Breach')
    comment: "Distinct portfolio companies with at least one breached covenant test"
    synonyms: ["companies in breach", "breached companies"]
  - name: companies_on_watch
    expr: COUNT(DISTINCT company_id) FILTER (WHERE company_status = 'Watch')
    comment: "Distinct companies whose status is Watch: no breached test and at least one passing test under 10 percent headroom. A company with a breach is counted in companies_in_breach, not here. Same rule as portfolio_metrics.companies_watch_no_breach"
    synonyms: ["watch list", "companies on watch"]
  - name: min_headroom_pct
    expr: MIN(headroom_pct)
    comment: "Tightest covenant headroom as a fraction of threshold"
$$;
