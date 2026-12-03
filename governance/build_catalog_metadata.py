#!/usr/bin/env python3
"""Domains, data products and lifecycle status for the demo assets, as Unity Catalog tags.

This file is the source of truth. It writes catalog_metadata.sql next to it; setup/setup.sh runs
it with setup/run_sql.py.
The Platform & Data page of the app reads these tags back from information_schema, so changing
a tag in Unity Catalog changes the page.

Tags (keys are plain tags: the account has no governed tag slots left, see README):
  ironshore_demo_domain    business domain that owns the asset
  ironshore_demo_product   data product the asset belongs to
  ironshore_demo_owner     owning team (fictional)
  ironshore_demo_source    system of record, on landed (bronze) assets
  system.certification_status   certified | deprecated (Databricks system tag); no tag = uncertified

Certified = a published output of a product, or a master every product joins to.
Deprecated = retired: kept for reference, not for new work.
Statements only add or overwrite tags. To move an asset back to uncertified, unset the system tag by hand.

Usage: python build_catalog_metadata.py
"""
from pathlib import Path

CATALOG = "bank_pmt"
SCHEMA = "portfolio_monitor"
NS = f"{CATALOG}.{SCHEMA}"

OWNERS = {
    "Credit Risk": "Credit Risk Data",
    "Private Markets": "Private Markets Analytics",
    "Fund Accounting": "Fund Accounting Operations",
    "Investment Operations": "Investment Operations",
    "Market Data": "Market Data Services",
    "Reference & Entity Data": "Enterprise Data Management",
    "Client": "Client Data Office",
}

CERTIFIED, DEPRECATED = "certified", "deprecated"

# (domain, product): [(schema, object, kind, status, source)]   kind: TABLE | VIEW | FUNCTION | VOLUME
# Metric views take ALTER VIEW; registered models take ALTER FUNCTION.
ASSETS = {
    ("Credit Risk", "Total Credit Exposure"): [
        ("bronze_charles_river_credit_positions", "TABLE", None, "Charles River"),
        ("bronze_charles_river_concentration_limits", "TABLE", None, "Charles River"),
        ("bronze_reporting_report_register", "TABLE", None, "Credit Risk Reporting"),
        ("silver_credit_positions", "TABLE", None, None),
        ("gold_credit_exposure", "TABLE", CERTIFIED, None),
        ("gold_exposure_metrics", "VIEW", CERTIFIED, None),
        ("gold_concentration_limits", "TABLE", CERTIFIED, None),
        ("gold_exposure_recon_breaks", "TABLE", CERTIFIED, None),
        ("gold_exposure_report_register", "TABLE", CERTIFIED, None),
        ("gold_credit_exposure_as_known", "FUNCTION", CERTIFIED, None),
    ],
    ("Credit Risk", "Covenant Monitoring"): [
        ("bronze_edm_credit_agreement_amendments", "TABLE", None, "EDM"),
        ("silver_covenant_definitions", "TABLE", None, None),
        ("gold_covenant_compliance", "TABLE", CERTIFIED, None),
        ("gold_covenant_metrics", "VIEW", CERTIFIED, None),
        ("gold_credit_agreement_amendments", "TABLE", CERTIFIED, None),
    ],
    ("Credit Risk", "Covenant Pressure Model"): [
        ("ml_credit_risk_features", "TABLE", None, None),
        ("ml_credit_risk_predictions", "TABLE", None, None),
        ("ml_credit_risk_model_metrics", "TABLE", None, None),
        ("ml_credit_risk_feature_importance", "TABLE", None, None),
        ("ml_covenant_pressure_model", "FUNCTION", None, None),
        ("ml_credit_risk_early_warning", "FUNCTION", DEPRECATED, None),
    ],
    ("Credit Risk", "Stress Analysis"): [
        ("ml_stress_test_results", "TABLE", None, None),
        ("ml_quant_analytics_summary", "TABLE", None, None),
    ],
    ("Private Markets", "Portfolio Company Monitoring"): [
        ("bronze_edm_private_issuers", "TABLE", None, "EDM"),
        ("silver_private_issuers", "TABLE", None, None),
        ("silver_portfolio_companies_cdc_clean", "TABLE", None, None),
        ("silver_portfolio_companies", "TABLE", None, None),
        ("silver_portfolio_kpis", "TABLE", None, None),
        ("gold_portfolio_companies", "TABLE", CERTIFIED, None),
        ("gold_portfolio_kpis_quarterly", "TABLE", CERTIFIED, None),
        ("gold_portfolio_health_scorecard", "TABLE", CERTIFIED, None),
        ("gold_portfolio_metrics", "VIEW", CERTIFIED, None),
    ],
    ("Private Markets", "Lender Packages"): [
        ("doc_intel_quarterly_packages", "VOLUME", None, "Lender packages"),
        ("bronze_quarterly_documents", "TABLE", None, "Lender packages"),
        ("bronze_document_ingestion_log", "TABLE", None, "Lender packages"),
        ("bronze_extracted_financials", "TABLE", None, "Lender packages"),
        ("bronze_extracted_covenants", "TABLE", None, "Lender packages"),
        ("bronze_extracted_covenants_ai", "TABLE", None, "Lender packages"),
        ("doc_intel_parsed_documents", "TABLE", None, None),
        ("doc_intel_document_pages", "TABLE", CERTIFIED, None),
        ("bronze_extracted_commentary", "TABLE", None, "Lender packages"),
        ("silver_mgmt_commentary", "TABLE", None, None),
        ("gold_document_ingestion_log", "TABLE", None, None),
        ("gold_mgmt_commentary_themes", "TABLE", None, None),
    ],
    ("Fund Accounting", "Fund Performance"): [
        ("bronze_state_street_abor", "TABLE", None, "State Street"),
        ("silver_fund_accounting", "TABLE", None, None),
        ("gold_fund_performance", "TABLE", CERTIFIED, None),
        ("gold_fund_metrics", "VIEW", CERTIFIED, None),
        ("legacy_historical_fund_performance", "TABLE", DEPRECATED, "Legacy warehouse"),
    ],
    ("Fund Accounting", "Loan Administration"): [
        ("bronze_state_street_loan_admin", "TABLE", None, "State Street"),
        ("silver_loan_admin_history", "TABLE", None, None),
    ],
    ("Investment Operations", "Orders and Positions"): [
        ("bronze_charles_river_positions", "TABLE", None, "Charles River"),
        ("bronze_charles_river_orders", "TABLE", None, "Charles River"),
        ("silver_positions", "TABLE", None, None),
        ("silver_orders", "TABLE", None, None),
        ("gold_position_intelligence", "TABLE", None, None),
    ],
    ("Investment Operations", "Trade Compliance"): [
        ("bronze_charles_river_compliance", "TABLE", None, "Charles River"),
        ("silver_compliance_checks", "TABLE", None, None),
    ],
    ("Investment Operations", "Reconciliation Reviews"): [
        ("bronze_ops_recon_break_reviews", "TABLE", None, "Investment Operations"),
        ("vf_gold_recon_positions", "TABLE", None, None),
        ("vf_gold_recon_cash_activity", "TABLE", None, None),
        ("vf_gold_recon_cash", "TABLE", None, None),
    ],
    ("Market Data", "Reference Pricing"): [
        ("bronze_bloomberg_reference", "TABLE", None, "Bloomberg"),
        ("silver_reference_pricing", "TABLE", None, None),
    ],
    ("Market Data", "Vendor Pricing"): [
        ("vf_silver_vendor_prices", "TABLE", None, None),
        ("vf_gold_golden_prices", "TABLE", CERTIFIED, None),
        ("vf_gold_price_exceptions", "TABLE", None, None),
        ("vf_gold_price_challenges", "TABLE", None, None),
        ("vf_gold_rating_actions", "TABLE", None, None),
        ("vf_gold_model_fidelity", "TABLE", None, None),
        ("vf_silver_muni_aaa_scale", "TABLE", None, "Simulated municipal scale"),
        ("vf_gold_funds", "TABLE", None, "SEC EDGAR"),
        ("vf_gold_index_constituents", "TABLE", None, "SEC EDGAR"),
    ],
    ("Market Data", "Fund Analytics"): [
        ("vf_gold_fund_holdings", "TABLE", None, "SEC EDGAR"),
        ("vf_gold_fund_analytics", "TABLE", None, "SEC EDGAR"),
        ("vf_gold_get_fund_analytics", "FUNCTION", None, None),
        ("vf_gold_lookup_security", "FUNCTION", None, None),
        ("vf_gold_fund_duration_breakdown", "FUNCTION", None, None),
        ("vf_gold_security_field_lineage", "FUNCTION", None, None),
    ],
    ("Market Data", "Feed Operations"): [
        ("vf_bronze_ingest_runs", "TABLE", None, None),
        ("vf_gold_feed_catalog", "TABLE", None, None),
        ("vf_gold_feed_deliveries", "TABLE", None, None),
        ("vf_gold_feed_events", "TABLE", None, None),
        ("vf_gold_dq_checks", "TABLE", None, None),
    ],
    ("Market Data", "Public Market Sources"): [
        ("vf_bronze_sec_nport_filings", "TABLE", None, "SEC EDGAR"),
        ("vf_bronze_sec_nport_holdings", "TABLE", None, "SEC EDGAR"),
        ("vf_bronze_treasury_par_curve", "TABLE", None, "US Treasury"),
        ("vf_bronze_fred_ice_bofa", "TABLE", None, "FRED"),
        ("vf_bronze_yahoo_prices", "TABLE", None, "Yahoo"),
        ("vf_bronze_gleif_lei_records", "TABLE", None, "GLEIF"),
        ("vf_bronze_openfigi_mapping", "TABLE", None, "OpenFIGI"),
    ],
    ("Market Data", "Intraday Pricing"): [
        ("vf_bronze_intraday_raw", "TABLE", None, "Simulated feed handlers"),
        ("vf_silver_intraday_ticks", "TABLE", None, None),
    ],
    ("Reference & Entity Data", "Security Master"): [
        ("bronze_edm_security_master", "TABLE", None, "EDM"),
        ("silver_securities_master", "TABLE", CERTIFIED, None),
        ("vf_silver_security_master", "TABLE", None, "SEC EDGAR"),
        ("vf_silver_security_master_sources", "TABLE", None, None),
        ("vf_gold_security_master_attributes", "TABLE", None, None),
        ("vf_gold_security_master_rules", "TABLE", None, None),
        ("vf_gold_security_master_fields", "TABLE", None, None),
        ("vf_gold_security_master_dictionary", "TABLE", None, None),
        ("vf_gold_security_master_history", "TABLE", None, None),
    ],
    ("Reference & Entity Data", "Issuer Master"): [
        ("vf_gold_issuer_master", "TABLE", None, "GLEIF"),
        ("vf_gold_issuer_master_fields", "TABLE", None, None),
        ("vf_gold_issuer_master_dictionary", "TABLE", None, None),
        ("vf_gold_issuer_master_history", "TABLE", None, None),
        ("vf_gold_issuer_exposure", "TABLE", None, "SEC EDGAR"),
    ],
    ("Reference & Entity Data", "Legal Entity Master"): [
        ("bronze_edm_legal_entities", "TABLE", None, "EDM"),
        ("bronze_edm_entity_relationships", "TABLE", None, "EDM"),
        ("bronze_edm_entity_match_decisions", "TABLE", None, "EDM"),
        ("silver_legal_entities", "TABLE", CERTIFIED, None),
        ("silver_entity_relationships", "TABLE", CERTIFIED, None),
        ("silver_entity_resolution", "TABLE", None, None),
        ("silver_entity_match_review", "TABLE", None, None),
    ],
    ("Reference & Entity Data", "Workforce Reference"): [
        ("bronze_workday_workers", "TABLE", None, "Workday"),
        ("silver_workers", "TABLE", None, None),
    ],
    ("Client", "Client Accounts"): [
        ("gold_client_accounts", "TABLE", CERTIFIED, "Legacy warehouse"),
        ("gov_persona_entitlements", "TABLE", CERTIFIED, None),
        ("mask_government_id", "FUNCTION", None, None),
        ("mask_client_name", "FUNCTION", None, None),
        ("mask_financial", "FUNCTION", None, None),
        ("filter_book_of_business", "FUNCTION", None, None),
    ],
}

# Descriptions for assets that no pipeline or job describes. Pipeline tables keep the comment set in their code.
# Tables only: COMMENT ON FUNCTION is not supported, so the retired functions carry the deprecated tag alone.
COMMENTS = {
    ("gold_client_accounts", "TABLE"): "Client accounts with identifiers, advisor and assets under management. Column masks and a row filter attached to the table mask and filter it per identity. Demonstration data: every client, SSN and tax ID is synthetic.",
    ("legacy_historical_fund_performance", "TABLE"): "Retired. Quarterly fund performance snapshot copied from the legacy warehouse (NAV, net IRR, MOIC, DPI). Not refreshed. Use gold_fund_performance and the gold_fund_metrics metric view for new work. Demonstration data.",
    ("vf_bronze_sec_nport_filings", "TABLE"): "SEC EDGAR N-PORT filings of the three stand-in public funds (American High-Income Trust, Fidelity Municipal Income, American Mutual) and of the S&P 500 proxy ETF: one row per filing with period, filing date and net assets. Public data, demonstration use only.",
    ("vf_bronze_sec_nport_holdings", "TABLE"): "Holdings reported in each SEC N-PORT filing: identifiers, coupon, maturity, value and share of net assets. Public data, demonstration use only.",
    ("vf_bronze_treasury_par_curve", "TABLE"): "US Treasury daily par yield curve by tenor, from home.treasury.gov. Public data.",
    ("vf_bronze_fred_ice_bofa", "TABLE"): "ICE BofA option-adjusted spread and total return index series, from FRED. Public data, demonstration use only.",
    ("vf_bronze_yahoo_prices", "TABLE"): "Fund NAVs and US equity closes from the Yahoo chart API. Unofficial source, demonstration use only.",
    ("vf_bronze_gleif_lei_records", "TABLE"): "GLEIF legal entity identifier records for the issuers the funds hold (role held, with their direct and ultimate accounting consolidation parent or the reason none is reported) and for those parents (role parent): legal name, status, addresses, legal form and renewal. Public data.",
    ("vf_bronze_openfigi_mapping", "TABLE"): "OpenFIGI identifier mapping for the fund holdings, cached per security. Public data.",
    ("vf_bronze_ingest_runs", "TABLE"): "One row per feed fetch by the vendor feed job: URL, HTTP status, bytes, seconds and any error.",
    ("vf_gold_feed_catalog", "TABLE"): "The feeds on the Vendor Data Feed page: vendor, category, cadence, delivery method and whether the feed is real public data or simulated. SLA hours and Marketplace alternatives are illustrative.",
    ("vf_gold_feed_events", "TABLE"): "Event tape for the feeds: deliveries, late files, tolerance breaks, stale prices, challenges and rating actions. Events on simulated feeds are simulated.",
    ("vf_gold_dq_checks", "TABLE"): "Data quality checks on the holdings and the security master per run: check name, rows tested, rows failed and a sample.",
    ("vf_gold_price_exceptions", "TABLE"): "Vendor prices that fell outside tolerance, went stale or were missing, per security and day. Vendor prices are simulated.",
    ("vf_gold_price_challenges", "TABLE"): "Price challenges raised with a vendor on a tolerance breach, with the vendor response and outcome. Simulated.",
    ("vf_gold_rating_actions", "TABLE"): "Agency rating actions per issuer. Simulated: ratings are inferred from spreads, not taken from an agency feed.",
    ("vf_gold_model_fidelity", "TABLE"): "Model check: the holdings valued daily at the golden copy price compared with the real fund NAV.",
}

ALTER = {"TABLE": "TABLE", "VIEW": "VIEW", "FUNCTION": "FUNCTION", "VOLUME": "VOLUME"}


def lit(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def build() -> str:
    seen, out = set(), [
        "-- Domains, data products, owners, sources and lifecycle status for the demo assets, as Unity Catalog tags.",
        "-- Generated by build_catalog_metadata.py: edit that file, not this one.",
        f"-- Written for catalog {CATALOG}, schema {SCHEMA} (every object in one schema; the layer is a name prefix).",
        "-- Needs APPLY TAG on the objects and ASSIGN on the system.certification_status governed tag.",
        "",
    ]
    for (domain, product), assets in ASSETS.items():
        out.append(f"-- {domain} / {product}")
        for name, kind, status, source in assets:
            key = (name, kind)
            if key in seen:
                raise SystemExit(f"{name} is listed twice")
            seen.add(key)
            tags = {"ironshore_demo_domain": domain, "ironshore_demo_product": product, "ironshore_demo_owner": OWNERS[domain]}
            if source:
                tags["ironshore_demo_source"] = source
            if status:
                tags["system.certification_status"] = status
            pairs = ", ".join(f"{lit(k)} = {lit(v)}" for k, v in tags.items())
            out.append(f"ALTER {ALTER[kind]} {NS}.{name} SET TAGS ({pairs});")
        out.append("")
    missing = [k for k in COMMENTS if k not in seen]
    if missing:
        raise SystemExit(f"comment for an asset that is not tagged: {missing}")
    out.append("-- Descriptions for assets that no pipeline or job describes")
    for (name, kind), text in COMMENTS.items():
        out.append(f"COMMENT ON {kind} {NS}.{name} IS {lit(text)};")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    target = Path(__file__).with_name("catalog_metadata.sql")
    target.write_text(build())
    print(f"wrote {target.name}: {sum(len(a) for a in ASSETS.values())} assets, {len(COMMENTS)} descriptions")
