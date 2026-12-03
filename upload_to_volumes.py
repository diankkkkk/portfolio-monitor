#!/usr/bin/env python3
"""
Mirror the generated files into the demo's Unity Catalog volumes.

Usage:
    python upload_to_volumes.py [--profile ironshore-capital] [--data] [--pdfs] [--all]

Each target folder is emptied before it is filled, so a rerun leaves exactly the current files
(feeds that were retired and documents that were renamed do not linger).

Targets (CATALOG env, default bank_pmt):
    /Volumes/<catalog>/portfolio_monitor/bronze_landing/<feed>/            source feeds (Auto Loader)
    /Volumes/<catalog>/portfolio_monitor/legacy_staging/                   legacy fund performance extract
    /Volumes/<catalog>/portfolio_monitor/doc_intel_quarterly_packages/     lender package PDFs
"""

import argparse
import os
import subprocess
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "generated_data")
EXPOSURE_DIR = os.path.join(BASE_DIR, "exposure", "generated")
DOCS_DIR = os.path.join(BASE_DIR, "generated_docs")

CATALOG = os.getenv("CATALOG", "bank_pmt")
VOLUMES = f"/Volumes/{CATALOG}/portfolio_monitor"
LANDING_VOL = f"{VOLUMES}/bronze_landing"
LEGACY_VOL = f"{VOLUMES}/legacy_staging"
DOC_VOL = f"{VOLUMES}/doc_intel_quarterly_packages"

# generate_data.py and generate_lender_packages.py output -> landing folder
PARQUET_MAP = {
    "01_state_street_abor.parquet": "state_street_abor",
    "02_bloomberg_reference.parquet": "bloomberg_reference",
    "04_edm_security_master.parquet": "edm_security_master",
    "05_edm_private_issuers.parquet": "edm_private_issuers",
    "06_charles_river_positions.parquet": "charles_river_positions",
    "07_charles_river_orders.parquet": "charles_river_orders",
    "08_charles_river_compliance.parquet": "charles_river_compliance",
    "09_extracted_financials.parquet": "extracted_financials",
    "10_extracted_covenants.parquet": "extracted_covenants",
    "11_extracted_commentary.parquet": "extracted_commentary",
    "12_document_ingestion_log.parquet": "document_ingestion_log",
    "13_quarterly_documents.parquet": "quarterly_documents",
    "15_workday_workers.parquet": "workday_workers",
}
# Feeds the pipeline no longer reads. Their landing folders are removed.
RETIRED_FEEDS = ["sei_fund_accounting", "addepar_portfolios", "goldensource_securities", "salesforce_deals", "seismic_content"]
# Loaded by SQL (setup_legacy_snapshot.sql), not by the pipeline. The client accounts file is not
# uploaded here: it holds unmasked identifiers, so setup/setup.sh stages it, loads the governed
# table and deletes it in one step.
LEGACY_MAP = {"18_legacy_dw1_historical_fund_performance.parquet": "historical_fund_performance.parquet"}
PDF_DIRS = ["compliance_certificates", "credit_agreements", "financial_statements", "management_letters"]
RETIRED_PDF_DIRS = ["investment_memos"]


def fs(profile: str, *args: str, check: bool = True) -> bool:
    result = subprocess.run(["databricks", "--profile", profile, "fs", *args], capture_output=True, text=True)
    if result.returncode != 0 and check:
        sys.exit(f"databricks fs {' '.join(args)} failed: {result.stderr.strip()}")
    return result.returncode == 0


def mirror(profile: str, local_dir: str, remote_dir: str) -> None:
    """Make remote_dir hold exactly the files in local_dir."""
    fs(profile, "rm", "-r", f"dbfs:{remote_dir}", check=False)  # absent on a first run
    fs(profile, "cp", "-r", "--overwrite", local_dir, f"dbfs:{remote_dir}")
    print(f"  {remote_dir}: {len(os.listdir(local_dir))} files")


def put(profile: str, local_path: str, remote_dir: str, name: str) -> None:
    """Make remote_dir hold exactly one file."""
    if not os.path.exists(local_path):
        sys.exit(f"{local_path} not found. Run the generators first.")
    fs(profile, "rm", "-r", f"dbfs:{remote_dir}", check=False)
    fs(profile, "mkdir", f"dbfs:{remote_dir}")
    fs(profile, "cp", "--overwrite", local_path, f"dbfs:{remote_dir}/{name}")
    print(f"  {remote_dir}/{name}")


def upload_data(profile: str) -> None:
    print("\nSource feeds to the landing volume")
    for filename, feed in PARQUET_MAP.items():
        put(profile, os.path.join(DATA_DIR, filename), f"{LANDING_VOL}/{feed}", filename)
    for feed in sorted(os.listdir(EXPOSURE_DIR)):
        mirror(profile, os.path.join(EXPOSURE_DIR, feed), f"{LANDING_VOL}/{feed}")
    for feed in RETIRED_FEEDS:
        fs(profile, "rm", "-r", f"dbfs:{LANDING_VOL}/{feed}", check=False)

    print("\nLegacy snapshot file to the staging volume")
    fs(profile, "mkdir", f"dbfs:{LEGACY_VOL}")
    for filename, name in LEGACY_MAP.items():
        fs(profile, "cp", "--overwrite", os.path.join(DATA_DIR, filename), f"dbfs:{LEGACY_VOL}/{name}")
        print(f"  {LEGACY_VOL}/{name}")


def upload_pdfs(profile: str) -> None:
    print("\nLender packages to the document volume")
    for doc_type in PDF_DIRS:
        mirror(profile, os.path.join(DOCS_DIR, doc_type), f"{DOC_VOL}/{doc_type}")
    for doc_type in RETIRED_PDF_DIRS:
        fs(profile, "rm", "-r", f"dbfs:{DOC_VOL}/{doc_type}", check=False)


def main() -> None:
    parser = argparse.ArgumentParser(description="Mirror generated demo files into Unity Catalog volumes")
    parser.add_argument("--profile", default="ironshore-capital", help="Databricks CLI profile")
    parser.add_argument("--data", action="store_true", help="Source feeds and legacy files only")
    parser.add_argument("--pdfs", action="store_true", help="PDFs only")
    parser.add_argument("--all", action="store_true", help="Everything (default)")
    args = parser.parse_args()
    everything = args.all or not (args.data or args.pdfs)
    if everything or args.data:
        upload_data(args.profile)
    if everything or args.pdfs:
        upload_pdfs(args.profile)


if __name__ == "__main__":
    main()
