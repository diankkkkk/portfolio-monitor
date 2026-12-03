-- Governed fund KPIs (NAV and private-holdings multiple) from State Street ABOR fund accounting.
CREATE OR REPLACE VIEW bank_pmt.portfolio_monitor.gold_fund_metrics
WITH METRICS
LANGUAGE YAML
AS $$
version: 1.1
source: bank_pmt.portfolio_monitor.gold_fund_performance
comment: "Governed fund KPIs from State Street ABOR fund accounting. Amounts are USD millions. MOIC is market value of private holdings divided by their cost basis, computed on the totals of the selected funds."
dimensions:
  - name: fund_id
    expr: ACCOUNT_ID
    comment: "State Street fund accounting code"
  - name: fund_name
    expr: fund_name
  - name: as_of_date
    expr: AS_OF_DATE
measures:
  - name: funds
    expr: COUNT(DISTINCT ACCOUNT_ID)
  - name: total_nav_usd_m
    expr: SUM(total_nav) / 1000000
    comment: "Net asset value, USD millions"
    synonyms: ["nav", "net asset value"]
  - name: pe_market_value_usd_m
    expr: SUM(pe_market_value) / 1000000
    comment: "Market value of private holdings, USD millions"
  - name: pe_cost_basis_usd_m
    expr: SUM(pe_cost_basis) / 1000000
    comment: "Cost basis of private holdings, USD millions"
  - name: pe_moic
    expr: SUM(pe_market_value) / SUM(pe_cost_basis)
    comment: "Multiple on invested capital for private holdings: market value divided by cost basis"
    synonyms: ["moic", "multiple"]
$$;
