# Source systems: what each feed stands for

All feeds are synthetic. They are named after the kind of system a private credit manager runs, so the
pipeline reads like a real one.

| System | Bronze table (`bank_pmt.portfolio_monitor`) | Generator |
|---|---|---|
| Charles River OMS: IBOR positions, orders, compliance | `bronze_charles_river_positions`, `bronze_charles_river_orders`, `bronze_charles_river_compliance` | `generate_data.py` |
| State Street: custody and accounting book of record (ABOR), daily file | `bronze_state_street_abor` | `generate_data.py` |
| Bloomberg: reference data and pricing | `bronze_bloomberg_reference` | `generate_data.py` |
| In-house EDM: security master golden copy | `bronze_edm_security_master` | `generate_data.py` |
| In-house EDM: private issuer and transaction reference (sector, fund, entry terms, thesis) | `bronze_edm_private_issuers` | `generate_data.py` |
| Workday: deal team leads (no compensation or benefits data) | `bronze_workday_workers` | `generate_data.py` |
| Quarterly lender packages and their extraction fixture | `bronze_quarterly_documents`, `bronze_extracted_*`, `bronze_document_ingestion_log` | `generate_lender_packages.py` |
| EDM legal-entity master and sponsor relationships | `bronze_edm_legal_entities`, `bronze_edm_entity_relationships` | `exposure/generate_exposure_feeds.py` |
| Charles River credit IBOR (public bonds, syndicated loans, private facilities) and concentration rules | `bronze_charles_river_credit_positions`, `bronze_charles_river_concentration_limits` | `exposure/generate_exposure_feeds.py` |
| State Street loan administration: private facility balances, every delivery including restatements | `bronze_state_street_loan_admin` | `exposure/generate_exposure_feeds.py` |
| Investment Operations break log: owner, status and resolution per IBOR vs ABOR break | `bronze_ops_recon_break_reviews` | `exposure/generate_exposure_feeds.py` |
| EDM steward decisions on entity matches made without an LEI | `bronze_edm_entity_match_decisions` | `exposure/generate_exposure_feeds.py` |
| Published exposure reports, figures as issued; executed credit agreement amendments | `bronze_reporting_report_register`, `bronze_edm_credit_agreement_amendments` | `exposure/generate_exposure_feeds.py` |
| Legacy data warehouse: historical fund performance | `legacy_historical_fund_performance` (a Delta snapshot, no connection) | `generate_data.py` |

## Market data and vendor feeds (`vendor_feeds/`)

Real public data, fetched by the vendor feeds job every run, with simulated vendor feeds around it. Everything
simulated is marked SIM on the pages.

| Source | Real or simulated | Tables (`vf_<layer>_`) |
|---|---|---|
| SEC EDGAR N-PORT: holdings of American High-Income Trust (`AHITX`, high yield), Fidelity Municipal Income (`FHIGX`, tax-exempt municipals) and American Mutual (`AMRMX`, equity, against the S&P 500). Stand-in books, not Ironshore funds | Real | `vf_bronze_sec_nport_*`, `vf_gold_funds`, `vf_gold_fund_holdings` |
| S&P 500 constituents by proxy: the iShares Core S&P 500 ETF's own N-PORT filing (S&P's file is licensed) | Real | `vf_gold_index_constituents` |
| US Treasury par curve, ICE BofA OAS and total return (FRED), NAVs and `^GSPC` (Yahoo), GLEIF with Level 2 parents, OpenFIGI | Real | `vf_bronze_*` |
| ICE, BVAL, LSEG, PricingDirect, Markit, LPC, broker quotes; S&P, Moody's, Fitch | Simulated | `vf_silver_vendor_prices`, `vf_gold_golden_prices`, `vf_gold_rating_actions` |
| AAA municipal scale (an illustrative ratio to the real Treasury curve) | Simulated | `vf_silver_muni_aaa_scale` |
| Security master and issuer master: every field with source, logic, status and last change | Built from the above | `vf_gold_security_master_*`, `vf_gold_issuer_master*` |
| Charles River IBOR vs State Street custody: trades, fails, paydowns, calls, coupons, dividends, fees | Simulated activity on the real book | `vf_gold_recon_*` |
| Intraday (optional, Go live): market factors, exchange trades, ICE continuous pricing, TRACE, hourly BVAL | Simulated | Lakebase `live.*`, `vf_bronze_intraday_raw`, `vf_silver_intraday_ticks` |

## History

Until November 2026 the demo used SEI (fund accounting), GoldenSource (security master), Salesforce
(deals), Addepar and Seismic. They were replaced so the story is one credit manager's own estate:

- Fund ids `SEI-00n` became `SS-00n`; security master ids `GS-*` became `EDM-*`.
- The deal reference that Salesforce supplied is investment data, so it now comes from the EDM
  private-issuer record. The deal team lead comes from the Workday worker record.
- Addepar (wealth households) and Seismic (sales content) had no role in a credit manager and were dropped.
- `generate_data.py` keeps the original generators in their original order, then
  `align_to_source_systems()` renames the output. That keeps the random stream, and so every number in
  the PDFs and gold tables, identical.
