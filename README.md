# Portfolio Monitor: private credit on Databricks

A portfolio monitoring platform for a private credit manager: a medallion lakehouse, governed
metric views shared by every consumer, total public plus private credit exposure, a covenant
pressure model, a vendor data feed with an intraday stream, a field-level security and issuer
master, and Genie One chat, in one Databricks App with a light and a dark theme.

> **Fictional names.** "Ironshore Capital Partners" is a made-up firm. It is not affiliated with
> any real company of a similar name (including Ironshore Inc., the specialty insurer). The
> borrowers, sponsors and funds are fictional and all data is synthetic.

## The business problem

A mid-market private credit firm lends to 14 sponsor-backed companies across 3 funds and also holds
public bonds and syndicated loans of some of the same borrowers.

- **Covenant pressure is found late.** Each quarter every borrower sends financial statements, a
  compliance certificate and a management letter as PDFs. Analysts re-key them into spreadsheets, so
  a leverage covenant drifting toward its limit is seen at the quarterly review, not when it lands.
- **Nobody sees total exposure.** Public positions sit in the order management system, private
  facilities with the loan administrator. A sponsor limit that is breached only when both books are
  added together shows up in neither system.
- **Every tool has its own number.** The app, the dashboard, the chat assistant and the alert each
  compute "breaches" or "leverage" their own way, and the numbers disagree in front of the committee.
- **Published reports cannot be rebuilt.** When the administrator restates a balance, last quarter's
  report no longer reproduces.

**What the demo shows, with its own numbers:** 672 covenant tests across 16 quarters, tied out to
686 PDFs; in Q1 2026, 5 tests in breach across 3 companies, the same count in the app, the dashboard,
Genie and the SQL alert because all four read one metric view; $556.1M of funded exposure with a
sponsor at $241.2M against a $230M limit that neither book shows alone; and a Q4 2025 report rebuilt
to the figure that was published, after the administrator restated a balance.

## What is real and what is prepared

| Area | What runs | What is prepared |
|---|---|---|
| Pipeline | Lakeflow Spark Declarative Pipeline, serverless: Auto Loader to bronze, expectations in silver, materialized views in gold | Source feeds are generated files shaped like Charles River, State Street, Bloomberg, an in-house EDM and Workday (`SOURCE_SYSTEMS.md`) |
| Metrics | Four Unity Catalog metric views. The app, Genie, the SQL alerts and the AI/BI dashboard query them with `MEASURE()` | |
| Documents | 686 PDFs in a Unity Catalog volume, served by the app through the Files API. The pipeline parses every PDF (`doc_intel_document_pages`, which Genie One reads) and reads the latest quarter's compliance certificates with `ai_extract` | Earlier quarters, the financial statements and the letters use a generated fixture that ties out to the PDFs; each covenant test carries `extraction_method` |
| Document AI | A separate pipeline runs `ai_parse_document`, `ai_extract` and `ai_gen` on the latest quarter's PDFs and commentary | It feeds its own gold tables, not the Documents page |
| Model | Logistic regression trained with MLflow, registered in Unity Catalog, served by Model Serving, scored in batch by a job | Trained on synthetic data with few positive labels. A workflow demonstration, not a validated credit model; the model card on the Credit Risk page states its numbers |
| Governance | Column masks and a row filter on the client accounts table, driven by an entitlement table; the "You" view and Genie One run as the signed-in user. A Data catalog tab lists every asset by domain, data product and lifecycle status from Unity Catalog tags | Two identities are compared: you and the app's service principal |
| Vendor Data Feed | A job fetches the SEC N-PORT holdings of three public funds (high yield, municipal, equity) and of an S&P 500 ETF, GLEIF with Level 2 parents, OpenFIGI, US Treasury, FRED and fund NAVs, and builds a security master and an issuer master field by field | Vendor prices, ratings, the AAA municipal scale and the reconciliation activity are simulated around those public anchors and marked SIM |
| Intraday stream | Optional (Go live): a feed job simulates five vendors and writes each message to Lakebase for the live tape and through Zerobus Ingest to Delta for the record; no message bus | Ticks are simulated around the end-of-day golden copy. Needs Zerobus Ingest and Lakebase in the region (`setup/README.md`) |
| Federation | Not built | Shown as target state on the Architecture page. The legacy warehouse table is a Delta snapshot |

## What it uses

| Source (simulated) | Data | Lands in (`bank_pmt.portfolio_monitor`) |
|---|---|---|
| Charles River OMS | IBOR positions, orders, compliance checks, credit positions, concentration limits | `bronze_charles_river_*` |
| State Street | Fund accounting (ABOR); loan administration, every delivery including restatements | `bronze_state_street_abor`, `bronze_state_street_loan_admin` |
| Bloomberg | Security reference and pricing | `bronze_bloomberg_reference` |
| In-house EDM | Security master, private issuers, legal entities, sponsor relationships, amendments | `bronze_edm_*` |
| Workday | Deal team leads | `bronze_workday_workers` |
| Quarterly lender packages | 686 PDFs and their extraction fixture | volume `doc_intel_quarterly_packages`, `bronze_extracted_*` |
| Public market data (real) | SEC N-PORT holdings of three public funds (American High-Income Trust `AHITX`, Fidelity Municipal Income `FHIGX`, American Mutual `AMRMX`) and of the iShares Core S&P 500 ETF, Treasury curve, ICE BofA indices via FRED, GLEIF with parents, OpenFIGI, NAVs and index levels | `vf_bronze_*` |
| Simulated vendors | ICE, BVAL, LSEG, PricingDirect, Markit, LPC and broker prices; S&P, Moody's, Fitch ratings; AAA municipal scale; IBOR vs custody activity | `vf_silver_*`, `vf_gold_*` |
| Intraday (optional, simulated) | Market factors, exchange trades, ICE continuous pricing, TRACE prints, hourly BVAL | Lakebase `live.*`, `vf_bronze_intraday_raw`, `vf_silver_intraday_ticks` |

## Architecture

```
Systems of record (synthetic feeds)        Databricks                                   Consumers
┌───────────────────────────────┐   ┌──────────────────────────────────────────┐   ┌─────────────────────┐
│ Charles River · State Street  │   │ Auto Loader → bronze → silver → gold     │   │ Portfolio Monitor   │
│ Bloomberg · EDM · Workday     ├──▶│   (one Lakeflow pipeline, expectations)  │   │ app (React, FastAPI)│
├───────────────────────────────┤   │ Metric views: covenant, portfolio, fund, ├──▶│ Genie One and space │
│ Quarterly lender packages     ├──▶│   exposure  ·  point-in-time function    │   │ AI/BI dashboard     │
│ (686 PDFs)                    │   │ AI enrichment pipeline (AI Functions)    │   │ SQL alerts          │
├───────────────────────────────┤   │ MLflow model → Model Serving, batch job  │   └─────────────────────┘
│ Public market data (real)     ├──▶│ Vendor feeds job → golden copy, security │
├───────────────────────────────┤   │   and issuer master, reconciliation      │
│ Intraday ticks (simulated,    ├──▶│ Feed job → Lakebase · Zerobus → Delta    │
│ optional)                     │   │ Unity Catalog: masks, row filter, tags   │
└───────────────────────────────┘   └──────────────────────────────────────────┘
```

Every table, view, volume, function and model lives in one schema, `bank_pmt.portfolio_monitor`.
The layer is a prefix on the name: `bronze_`, `silver_`, `gold_`, `ml_`, `vf_` (vendor feeds),
`gov_` (entitlements), `legacy_`.

## Prerequisites

- A Databricks workspace on AWS with Unity Catalog, serverless compute, a SQL warehouse, Databricks
  Apps and Model Serving. Genie One for the chat page.
- `CREATE TABLE`, `CREATE FUNCTION`, `CREATE VOLUME` and `CREATE MODEL` on the schema, and permission
  to create pipelines, jobs, alerts, dashboards, serving endpoints and apps.
- [Databricks CLI](https://docs.databricks.com/dev-tools/cli/) 0.281 or later, signed in:
  `databricks auth login --host https://<your-workspace> --profile ironshore-capital`
- Node 20 or later with npm, Python 3.10 or later, and `pdftotext` (poppler) on PATH.

## Deploy

```bash
git clone https://github.com/databricks-field-eng/portfoliomonitordemo.git
cd portfoliomonitordemo
pip install -r requirements.txt

./setup/setup.sh        # idempotent; the thirteen steps are listed at the top of the script
```

Environment: `DATABRICKS_PROFILE`, `BUNDLE_TARGET`, `CATALOG`, `WAREHOUSE_ID`, `PYTHON`. For the FINS
demo workspace: `DATABRICKS_PROFILE=fins-demo-guild-dev BUNDLE_TARGET=fins-dev ./setup/setup.sh`.

Teardown mirrors setup: `./setup/teardown.sh` (see `setup/README.md`). Everything deploys from the
bundle or from a script; `MANUAL_DEPLOY.md` lists which.

The app needs no per-user setup. The bundle gives its service principal the warehouse, the serving
endpoint and the two jobs it can run; `setup.sh` grants it the schema. Genie One and the "You" view
on Platform & Data run as the signed-in user, who is asked for consent on first use.

## Demo flow (about 40 minutes)

1. **Portfolio Overview.** Portfolio leverage and coverage are totals over totals from a metric view.
   Status is derived in the pipeline from covenant tests, so it agrees with the Covenants page.
2. **Total Exposure.** A sponsor over its limit only when public and private are added; click a borrower
   for entity resolution, the open reconciliation break and the amendment. Then **As known on**: rebuild
   a published report exactly.
3. **Covenants and Documents.** A breached test, then the certificate PDF it came from, page and figure.
4. **Covenant stress and Credit Risk.** Covenant re-tests under an EBITDA haircut on the Covenants page;
   batch scores, on-demand scoring from the governed feature table and the model card with its honest
   validation on Credit Risk.
5. **Vendor Data Feed.** Which feeds arrived, which prices failed tolerance, how the golden copy chose,
   and the IBOR vs custody reconciliation. Where the stream is deployed, **Go live** shows ticks arrive
   in Lakebase in tens of milliseconds and the same rows land in Delta.
6. **Security Master.** Every field of a security or issuer with its source, logic, status and last
   change; the precedence rules and the conflicts they settled; the S&P 500 benchmark by proxy.
7. **Genie One.** "Which sponsors are over their concentration limit as of Q1 2026, and by how much?"
   The SQL uses `MEASURE()` on the same view as the page. Result tables open as a chart (Chart / Data),
   and an answer still running when the page reloads is picked up again.
8. **Platform & Data and Architecture.** The data catalog by domain and product; the same SELECT as you
   and as the app; what is live and what is target state.

## Change data or the pipeline

```bash
python generate_data.py                      # source feeds into generated_data/ (deterministic)
python generate_lender_packages.py           # PDFs into generated_docs/ and the extraction fixture
python tieout_lender_packages.py             # every figure in every PDF against the fixture: expect "errors 0"
python exposure/generate_exposure_feeds.py   # exposure feeds into exposure/generated/
python upload_to_volumes.py --profile <profile> --data    # add --pdfs if the PDFs changed
```

- Run `generate_lender_packages.py` after `generate_data.py`: the first writes placeholder document
  files that the second replaces.
- Auto Loader does not re-read a file it has seen. After changing a landing file, fully refresh that
  file's bronze table (`databricks bundle run ironshore_lakehouse_pipeline --full-refresh <table>`).
- Company status is derived in the pipeline from covenant tests. Do not set it in the generator.
- After a change to features or labels: run training, then batch scoring and stress analytics with
  `quarter=ALL`, then redeploy with the new champion version (`setup.sh --skip-data` does all of it).
- Only add measures and dimensions to a metric view. The app, the dashboard, the Genie space and the
  alerts read them by name. A metric view cannot be joined: aggregate with `MEASURE()` in a CTE first.

## Data collection

To measure this demo's adoption, the app reports a usage event when a page is opened, through
[dbdemos-tracker](https://github.com/databricks-field-eng/dbdemos-tracker): the page, the workspace id
and, for @databricks.com users only, a SHA-256 hash of the email; nothing else. It shows who uses it by
team on its go/buildpad page, and is used for that only, not for marketing. To disable it, set the
environment variable `DBDEMOS_TRACKER_DISABLED=1` in the app's environment.

## Repo map

| Path | What |
|---|---|
| `databricks.yml`, `resources/` | The bundle: 2 pipelines (plus 3 optional stream pipelines), 5 jobs, serving endpoint, 4 SQL alerts, dashboard, app |
| `setup/` | Idempotent setup and teardown, the two Genie space definitions, the SQL runner, the stream setup |
| `ironshore_lakehouse_pipeline.py` | Pipeline source: bronze, silver, gold and the ML feature table |
| `exposure/` | Total credit exposure: second pipeline source, feed generator, metric view, point-in-time function |
| `metric_views/` | `gold_covenant_metrics`, `gold_portfolio_metrics`, `gold_fund_metrics` |
| `ai_enrichment/` | AI Functions over the PDFs and commentary (its own pipeline) |
| `governance/` | Entitlement table, mask and row filter functions, the governed client accounts table; domain, product and lifecycle tags (`build_catalog_metadata.py` writes `catalog_metadata.sql`) |
| `notebooks/` | Model training, batch scoring, stress analytics |
| `vendor_feeds/` | Vendor Data Feed job, the three intraday stream pipelines, the Lakebase DDL, the MCP functions |
| `dashboards/` | AI/BI dashboard built from `MEASURE()` datasets |
| `App/` | FastAPI backend (`server/`) and React client (`client/`). Theme tokens (light and dark) in `client/public/brand/ironshore-theme.css` |
| `generate_data.py`, `generate_lender_packages.py`, `tieout_lender_packages.py` | Generators and the PDF tie-out check |
| `SOURCE_SYSTEMS.md` | Which feed stands for which system |
| `MANUAL_DEPLOY.md` | What the bundle deploys and what the scripts create |

## Ownership

- **Owner:** George Theodosopoulos (`george.theodosopoulos@databricks.com`), Field Engineering
- **Repo:** https://github.com/databricks-field-eng/portfoliomonitordemo
- **Issues and questions:** open a GitHub issue or reach out on Slack (`@George Theodosopoulos`)
