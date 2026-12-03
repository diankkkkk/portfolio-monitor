# Manual deployment steps

**None.** Every component deploys from the bundle (`databricks.yml` and `resources/*.yml`) or from a
script with an idempotent create, update and delete path. `setup/setup.sh` then `setup/teardown.sh`
then `setup/setup.sh` again needs no step in the UI.

## Deployed by the bundle (`databricks bundle deploy`)

| Component | Resource file |
|---|---|
| 2 Lakeflow pipelines: lakehouse (with total exposure), AI enrichment | `resources/pipelines.yml` |
| 5 jobs: training, batch scoring, stress analytics, vendor feeds, quarterly orchestration | `resources/jobs.yml` |
| Model Serving endpoint for the covenant pressure model | `resources/model_serving.yml` |
| 4 SQL alerts on the metric views | `resources/alerts.yml` |
| AI/BI dashboard on the metric views | `resources/dashboards.yml` |
| Databricks App `portfolio-monitor`, its resources and user scopes (command and environment in `App/app.yaml`) | `resources/app.yml` |
| Optional, fins-dev only: the intraday feed job, the intraday record pipeline and the app's `live-feed-job` and `live-lakebase` resources | `resources/live_stream.yml` |

## Created by script (no bundle resource type)

| Component | How |
|---|---|
| Volumes | `setup_workspace.sql`, `IF NOT EXISTS` (setup step 1) |
| Source files in the volumes | `upload_to_volumes.py`, mirrors each folder (step 3) |
| Legacy warehouse snapshot table | `setup_legacy_snapshot.sql`, `CREATE OR REPLACE` (step 3) |
| Client accounts table, entitlement table, mask and row filter functions | `governance/client_accounts_governance.sql` (step 3) |
| 4 metric views and the point-in-time exposure function | `metric_views/*.sql`, `exposure/setup_exposure.sql`, `CREATE OR REPLACE` (step 7) |
| Registered model `ml_covenant_pressure_model` | the training job (step 8) |
| Resource ids the app links to (`App/runtime-ids.json`), and the app's settings where a platform team manages its telemetry | `setup/prepare_app.py` (step 9) |
| Optional: Lakebase project and `live` schema, the app role's grant, the stream ids | `setup/live_stream.py` (step 9), skipped where the stream is not enabled |
| 4 UC functions over the security master and fund analytics (served as MCP tools) | `vendor_feeds/mcp_functions.sql`, `CREATE OR REPLACE` (step 10) |
| Domain, data product, owner, source and lifecycle tags for the Data catalog tab | `governance/catalog_metadata.sql`, written by `build_catalog_metadata.py` (step 10) |
| The app's entitlement row and its schema grants | `setup/setup.sh` (step 11) |
| Genie spaces "Ironshore Portfolio Analytics" and "Ironshore \| Fixed Income Analytics" | `setup/genie_space.py create`, found by title and updated in place (step 12) |

`setup/teardown.sh` removes all of it: `bundle destroy`, the Genie spaces, then every table, view,
volume and function in the schema, and the model. The schema and the catalog are left in place. A Lakebase
project created by `live_stream.py` is left in place: `databricks postgres delete-project projects/ironshore-vendor-feeds-live`.

## Not part of this demo

| Component | Status |
|---|---|
| Lakehouse Federation | Not built. Target state on the Architecture page. The legacy table is a Delta snapshot. |
| Agent endpoints (supervisor, financial expert), Knowledge Assistant | Not used. Chat is Genie One. |
| Vector Search | Not used. |
| Intraday stream: Zerobus service principal and secret, bronze table, Lakebase project and `live` schema | `setup/live_stream.py`, run by `setup.sh`. See `setup/README.md`, Intraday stream. |
