# Setup and teardown

| Script | What it does |
|---|---|
| `setup.sh` | Builds the demo from zero or brings a deployment up to date. Thirteen steps, listed at the top of the script. |
| `teardown.sh` | `bundle destroy`, then the Genie space, then every table, view, volume and function in the schema, and the model. Never drops the schema or the catalog. |
| `genie_space.py` | Creates, updates or deletes a Genie space, found by title: `genie_space.json` (portfolio analytics) or, with `--space genie_space_fixed_income.json`, fund duration and yield over the vendor feed tables. |
| `run_sql.py` | Runs SQL files or one statement on the warehouse and stops at the first failure. |
| `prepare_app.py` | Writes the deployment's resource ids for the app, and applies the app's settings where `bundle deploy` may not (see the script). |
| `live_stream.py` | Intraday stream only: the Zerobus service principal and its secret, the bronze table Zerobus writes, the Lakebase project, the `live` schema (`vendor_feeds/live_ticks.sql`), the app role's grant and the stream ids for the app. Skips itself where the stream is not declared. |

## Usage

```bash
pip install -r requirements.txt            # pandas, pyarrow, Faker, reportlab; pdftotext on PATH

./setup/setup.sh                           # everything
./setup/setup.sh --skip-data               # keep the files in the volumes, no pipeline refresh
./setup/setup.sh --skip-data --skip-models # code, bundle resources, SQL objects and the app only

./setup/teardown.sh                        # everything
./setup/teardown.sh --keep-data            # bundle resources and the Genie space only
```

Environment: `DATABRICKS_PROFILE` (default `ironshore-capital`), `BUNDLE_TARGET` (`dev`), `CATALOG` (`bank_pmt`),
`WAREHOUSE_ID` (the target's `warehouse_id`), `PYTHON` (`python3`).
The pipeline sources, the notebooks and the vendor feeds job name the catalog `bank_pmt` directly. `CATALOG` only
redirects the SQL files and the uploads, so to use another catalog replace the name in those sources too.

For the FINS demo workspace: `DATABRICKS_PROFILE=fins-demo-guild-dev BUNDLE_TARGET=fins-dev ./setup/setup.sh`.

## Why a rerun is safe

- Volumes are `IF NOT EXISTS`. Uploads empty each target folder first, so the volume holds exactly the current files.
- The lakehouse pipeline is fully refreshed from the volumes, which hold every source file.
- Metric views, the exposure function and the legacy snapshot are `CREATE OR REPLACE`.
- The client accounts file holds unmasked identifiers. Setup stages it only for the load: the table is created
  with its masks and row filter attached, loaded, and the file is deleted. `upload_to_volumes.py` never uploads
  it, and `--skip-data` leaves the table alone.
- `bundle deploy` and the Genie space are create-or-update.

## Order that matters

- The serving endpoint needs a registered model, so pipelines and jobs are deployed first, the model is trained,
  and the full deploy follows with the champion version.
- `generate_lender_packages.py` runs after `generate_data.py`: the first writes placeholder document files that
  the second replaces with the fixture that ties out to the PDFs.
- Setup needs `CREATE TABLE`, `CREATE FUNCTION` and `CREATE VOLUME` on the schema. In the FINS demo workspace that
  comes from the `role.fe-industry-contributors-fins` role (Opal, time-boxed).

## Intraday stream (optional)

**Go live** on the Vendor Data Feed page streams simulated intraday ticks with no message bus. One serverless job
(`vendor_feeds/live_feed_job.py`) plays five vendors and writes each message twice, with one `seq`:

| Path | Where | Latency |
|---|---|---|
| Hot | Enriched in the job, upserted every 50 ms into Lakebase `live.ticks` (ring buffer); triggers keep `live.quotes` and `live.breaches` | tens of ms |
| Record | Zerobus Ingest into `vf_bronze_intraday_raw` (append-only), then the intraday record pipeline into `vf_silver_intraday_ticks` | ~5 s to bronze |

The job and the pipeline use the same formulas (`vendor_feeds/vendor_feed_common.py`), and the page compares
Lakebase with Delta row by row on `seq`. Without the stream the page shows end of day only.

The stream is declared per target in `resources/live_stream.yml` (today `fins-dev`). For another target, copy the
block under its name. It needs:

1. **Zerobus Ingest and Lakebase Autoscaling** in the workspace's region (Databricks docs, "Features with limited
   regional availability"), and `psql` on PATH.
2. **Rights to create a service principal and a secret scope** (workspace admin) and to create a table in the schema.
   `setup.sh` runs `live_stream.py --phase pre` before its deploys: it creates the service principal
   `ironshore-zerobus-producer`, stores its OAuth client in secret scope `ironshore-vendor-feeds`
   (`zerobus-client-id`, `zerobus-client-secret`), creates the bronze table, grants the principal `USE CATALOG`,
   `USE SCHEMA`, `SELECT` and `MODIFY` on it directly (Zerobus requires that), and creates the Lakebase project.
   After the app deploy, `--phase post` applies the `live` schema, grants the app's Lakebase role `SELECT`, and
   writes the stream ids, then `setup.sh` deploys once more to sync them.

The app runs the job and starts the pipeline from Go live, and its watchdog cancels and stops them after 10 minutes
with no viewer or 90 minutes of runtime; the job also ends itself after 95 minutes. If the app is down, cancel the
job run and stop the pipeline by hand after a demo. Never full-refresh the intraday record pipeline: it would
rebuild silver.
