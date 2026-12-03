#!/bin/bash
# ============================================================================
# Ironshore Portfolio Monitor: idempotent setup
# ============================================================================
# Builds the demo from zero, or brings an existing deployment up to date. Every step is
# IF NOT EXISTS, OR REPLACE, a mirror upload or a bundle deploy, so a rerun is safe.
#
# Usage:
#   ./setup/setup.sh [--skip-data] [--skip-models]
#     --skip-data    keep the files already in the volumes (no generate, no upload, no pipeline refresh)
#     --skip-models  keep the registered model and its scores (no training, scoring or stress run)
#
# Environment (defaults in brackets):
#   DATABRICKS_PROFILE  CLI profile                                  [ironshore-capital]
#   BUNDLE_TARGET       bundle target                                [dev]
#   CATALOG             Unity Catalog catalog                        [bank_pmt]
#   WAREHOUSE_ID        SQL warehouse id                             [the target's warehouse_id]
#   PYTHON              interpreter with requirements.txt installed  [python3]
#
# Steps:
#    1. Volumes
#    2. Generate source feeds, lender packages (PDF) and exposure feeds; tie out the PDFs
#    3. Mirror the files into the volumes; load the legacy snapshot and the governed client accounts table
#    4. Build the client and the dashboard file
#    5. Deploy pipelines and jobs
#    6. Run the lakehouse pipeline
#    7. Metric views and the point-in-time exposure function
#    8. Train and register the model
#    9. Deploy everything (endpoint on the champion version, alerts, dashboard, app; the optional intraday stream)
#   10. Score every quarter, run stress analytics, the vendor feeds job and AI enrichment; MCP functions and catalog tags
#   11. The app's entitlement row and its grants
#   12. Genie spaces (portfolio analytics, fixed income analytics)
#   13. Start the app
# ============================================================================
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

DATABRICKS_PROFILE="${DATABRICKS_PROFILE:-ironshore-capital}"
BUNDLE_TARGET="${BUNDLE_TARGET:-dev}"
CATALOG="${CATALOG:-bank_pmt}"
PYTHON="${PYTHON:-python3}"
SCHEMA="${CATALOG}.portfolio_monitor"
MODEL="${SCHEMA}.ml_covenant_pressure_model"
APP_NAME="portfolio-monitor"

SKIP_DATA=false
SKIP_MODELS=false
for arg in "$@"; do
  case $arg in
    --skip-data) SKIP_DATA=true ;;
    --skip-models) SKIP_MODELS=true ;;
    *) echo "Unknown argument: $arg"; exit 1 ;;
  esac
done

bundle() { databricks bundle "$@" -t "$BUNDLE_TARGET" -p "$DATABRICKS_PROFILE"; }
json_field() { "$PYTHON" -c 'import json, sys; print(json.load(sys.stdin).get(sys.argv[1]) or "")' "$1"; }

WAREHOUSE_ID="${WAREHOUSE_ID:-$(bundle validate -o json 2>/dev/null | "$PYTHON" -c 'import json, sys; print(json.load(sys.stdin)["variables"]["warehouse_id"]["value"])')}"
sql() { "$PYTHON" setup/run_sql.py --profile "$DATABRICKS_PROFILE" --warehouse-id "$WAREHOUSE_ID" --catalog "$CATALOG" "$@"; }

echo "Target $BUNDLE_TARGET, profile $DATABRICKS_PROFILE, schema $SCHEMA, warehouse $WAREHOUSE_ID"

echo "[1/13] Volumes"
# The catalog is shared and exists already; contributors cannot create one.
databricks catalogs get "$CATALOG" -p "$DATABRICKS_PROFILE" > /dev/null || {
  echo "ERROR: catalog '$CATALOG' not found or not accessible. Ask a workspace admin to create or grant it."
  exit 1
}
sql setup_workspace.sql

if [ "$SKIP_DATA" = false ]; then
  echo "[2/13] Generating feeds and lender packages"
  "$PYTHON" generate_data.py > /dev/null
  "$PYTHON" generate_lender_packages.py   # replaces the placeholder document files written by generate_data.py
  "$PYTHON" exposure/generate_exposure_feeds.py > /dev/null
  TIEOUT=$("$PYTHON" tieout_lender_packages.py)
  echo "$TIEOUT"
  case "$TIEOUT" in
    *"errors 0 "*"name/dash hits 0 "*) ;;
    *) echo "ERROR: a PDF does not match the extraction fixture (see the lines above)."; exit 1 ;;
  esac
  echo "[3/13] Uploading to the volumes"
  CATALOG="$CATALOG" "$PYTHON" upload_to_volumes.py --profile "$DATABRICKS_PROFILE" --all
  sql setup_legacy_snapshot.sql
  # Client accounts: the file holds unmasked identifiers, so it is staged only for the load. The
  # table is created with its masks and row filter attached, then loaded, and the file is deleted
  # whether or not the load worked. The governed table is the only copy.
  STAGED_CLIENTS="dbfs:/Volumes/${CATALOG}/portfolio_monitor/legacy_staging/client_accounts.parquet"
  databricks fs cp --overwrite generated_data/19_legacy_dw2_client_accounts.parquet "$STAGED_CLIENTS" -p "$DATABRICKS_PROFILE"
  LOADED=true
  sql governance/client_accounts_governance.sql || LOADED=false
  databricks fs rm "$STAGED_CLIENTS" -p "$DATABRICKS_PROFILE"
  [ "$LOADED" = true ] || { echo "ERROR: the client accounts table was not loaded."; exit 1; }
else
  echo "[2/13] [3/13] Skipped (--skip-data)"
fi

echo "[4/13] Building the client and the dashboard file"
(cd App/client && npm ci --no-audit --no-fund > /dev/null && npm run build > /dev/null)
"$PYTHON" dashboards/build_dashboard.py

echo "[5/13] Deploying pipelines and jobs"
# Intraday stream, only where the target declares it (resources/live_stream.yml): the Zerobus principal and
# its secret, the bronze table Zerobus writes and the Lakebase project the app's postgres resource names.
"$PYTHON" setup/live_stream.py --profile "$DATABRICKS_PROFILE" --target "$BUNDLE_TARGET" --warehouse-id "$WAREHOUSE_ID" --phase pre
# The serving endpoint needs a registered model, and the model needs the pipeline and the
# training job, so those are deployed first.
bundle deploy --auto-approve --select \
  pipelines.ironshore_lakehouse_pipeline,pipelines.ironshore_ai_enrichment_pipeline,jobs.ironshore_credit_risk_training,jobs.ironshore_batch_scoring,jobs.ironshore_quant_analytics,jobs.ironshore_vendor_feeds,jobs.ironshore_quarterly_orchestration

if [ "$SKIP_DATA" = false ]; then
  echo "[6/13] Running the lakehouse pipeline"
  # A full refresh, because Auto Loader does not re-read a file it has seen. The volumes hold
  # every source file, so nothing is lost.
  bundle run ironshore_lakehouse_pipeline --full-refresh-all
else
  echo "[6/13] Skipped (--skip-data)"
fi

echo "[7/13] Metric views and the point-in-time exposure function"
sql metric_views/covenant_metrics.metric_view.sql metric_views/portfolio_metrics.metric_view.sql \
    metric_views/fund_metrics.metric_view.sql exposure/setup_exposure.sql

if [ "$SKIP_MODELS" = false ]; then
  echo "[8/13] Training and registering the model"
  bundle run ironshore_credit_risk_training
else
  echo "[8/13] Skipped (--skip-models)"
fi

echo "[9/13] Deploying everything"
MODEL_VERSION=$(databricks api get "/api/2.1/unity-catalog/models/${MODEL}/aliases/champion" -p "$DATABRICKS_PROFILE" | json_field version)
[ -n "$MODEL_VERSION" ] || { echo "ERROR: $MODEL has no champion version. Run without --skip-models."; exit 1; }
echo "      Serving $MODEL version $MODEL_VERSION"
MODEL_VAR="credit_risk_model_version=${MODEL_VERSION}"
# What the app depends on first, then the app's own settings, then everything (which also
# removes resources that are no longer in the bundle).
bundle deploy --auto-approve --var="$MODEL_VAR" --select \
  model_serving_endpoints.ironshore_credit_risk_scorer,dashboards.ironshore_governed_metrics,alerts.covenant_breach_alert,alerts.covenant_watch_alert,alerts.exposure_limit_breach_alert,alerts.exposure_recon_break_alert
"$PYTHON" setup/prepare_app.py --profile "$DATABRICKS_PROFILE" --target "$BUNDLE_TARGET" --var "$MODEL_VAR"
bundle deploy --auto-approve --var="$MODEL_VAR"
# Intraday stream, where declared: the live schema in Lakebase, the app role's grant (the role exists now that
# the app's postgres resource is deployed) and the stream ids, which one more deploy syncs to the app.
LIVE_OUT=$("$PYTHON" setup/live_stream.py --profile "$DATABRICKS_PROFILE" --target "$BUNDLE_TARGET" --warehouse-id "$WAREHOUSE_ID" --phase post)
echo "$LIVE_OUT"
case "$LIVE_OUT" in *"stream ids"*) bundle deploy --auto-approve --var="$MODEL_VAR" ;; esac

echo "[10/13] Scores, stress results, vendor feeds, AI enrichment"
if [ "$SKIP_MODELS" = false ]; then
  bundle run ironshore_batch_scoring --params quarter=ALL
  bundle run ironshore_quant_analytics --params quarter=ALL
fi
bundle run ironshore_vendor_feeds
bundle run ironshore_ai_enrichment_pipeline
# Tools over the security master and fund analytics (served as MCP tools), then the domain, product and
# lifecycle tags the Data catalog tab reads. Both need the vendor feed tables, so they run after the job.
sql vendor_feeds/mcp_functions.sql
"$PYTHON" governance/build_catalog_metadata.py > /dev/null
sql governance/catalog_metadata.sql || echo "      Some catalog tags were not set (APPLY TAG needed): the Data catalog tab shows those assets untagged"

echo "[11/13] Entitlement row and grants for the app"
APP_SP=$(databricks apps get "$APP_NAME" -p "$DATABRICKS_PROFILE" -o json | json_field service_principal_client_id)
[ -n "$APP_SP" ] || { echo "ERROR: app $APP_NAME has no service principal."; exit 1; }
# The app's own attribute row: every client, no identifiers, pseudonymised names, exact amounts.
sql --statement "MERGE INTO ${SCHEMA}.gov_persona_entitlements t USING (SELECT '${APP_SP}' AS principal) s ON t.persona = 'app' \
  WHEN MATCHED THEN UPDATE SET t.principal = s.principal \
  WHEN NOT MATCHED THEN INSERT (principal, persona, role_title, id_access, name_access, financial_access, advisor_scope) \
  VALUES (s.principal, 'app', 'Portfolio Monitor app service principal', 'none', 'pseudonym', 'exact', NULL)" > /dev/null
# Warehouse, endpoint and job permissions come from the app resources in the bundle. Data access
# is one schema-level grant. Only the schema owner or a principal with MANAGE can grant it; where
# the schema belongs to the platform team (FINS Demo Gateway) the app reads through the grants
# that team gives every account user, and the grants here are skipped.
NOT_GRANTED=""
for grant in "USE CATALOG ON CATALOG ${CATALOG}" "USE SCHEMA ON SCHEMA ${SCHEMA}" "SELECT ON SCHEMA ${SCHEMA}" \
             "EXECUTE ON SCHEMA ${SCHEMA}" "READ VOLUME ON SCHEMA ${SCHEMA}"; do
  sql --statement "GRANT ${grant} TO \`${APP_SP}\`" > /dev/null 2>&1 || NOT_GRANTED="yes"
done
[ -z "$NOT_GRANTED" ] || echo "      Schema grants skipped (no MANAGE on the schema): the app reads through the schema's existing grants"
# Objects of versions before November 2026. Nothing reads them, and left in place Genie could
# answer from them. A pipeline keeps a table whose definition was removed, so they are dropped here.
for old_model in credit_risk_early_warning ironshore_portfolio_supervisor_agent ironshore_financial_expert_agent; do
  # A model is deleted only once it has no versions.
  for version in $(databricks model-versions list "${SCHEMA}.${old_model}" -p "$DATABRICKS_PROFILE" -o json 2>/dev/null \
                   | "$PYTHON" -c 'import json, sys; print(*[v["version"] for v in json.load(sys.stdin)])' 2>/dev/null); do
    databricks model-versions delete "${SCHEMA}.${old_model}" "$version" -p "$DATABRICKS_PROFILE"
  done
  databricks registered-models delete "${SCHEMA}.${old_model}" -p "$DATABRICKS_PROFILE" > /dev/null 2>&1 || true
done
for old_table in bronze_sei_fund_accounting bronze_addepar_portfolios bronze_goldensource_securities bronze_salesforce_deals \
                 bronze_seismic_content silver_deals silver_portfolios; do
  sql --statement "DROP TABLE IF EXISTS ${SCHEMA}.${old_table}" > /dev/null 2>&1 || echo "      Not dropped: ${old_table}"
done
for old_view in bronze_parsed_documents_raw bronze_parsed_documents_classified bronze_parsed_documents_extracted; do
  sql --statement "DROP MATERIALIZED VIEW IF EXISTS ${SCHEMA}.${old_view}" > /dev/null 2>&1 || echo "      Not dropped: ${old_view}"
done

echo "[12/13] Genie space"
GENIE_SPACE_ID=$("$PYTHON" setup/genie_space.py create --profile "$DATABRICKS_PROFILE" --catalog "$CATALOG" --warehouse-id "$WAREHOUSE_ID")
echo "      Genie space $GENIE_SPACE_ID"
FI_SPACE_ID=$("$PYTHON" setup/genie_space.py create --space genie_space_fixed_income.json --profile "$DATABRICKS_PROFILE" --catalog "$CATALOG" --warehouse-id "$WAREHOUSE_ID")
echo "      Genie space (fixed income) $FI_SPACE_ID"

echo "[13/13] Starting the app"
bundle run ironshore_portfolio_monitor

echo ""
echo "Setup complete: $(databricks apps get "$APP_NAME" -p "$DATABRICKS_PROFILE" -o json | json_field url)"
