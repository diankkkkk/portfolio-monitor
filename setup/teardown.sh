#!/bin/bash
# ============================================================================
# Ironshore Portfolio Monitor: idempotent teardown
# ============================================================================
# Removes everything setup.sh created. Safe to re-run: a resource that is already gone is skipped.
#
# Usage:
#   ./setup/teardown.sh [--keep-data]
#     --keep-data  remove the bundle resources and the Genie space, keep the tables, views,
#                  volumes, functions and the model
#
# Environment: DATABRICKS_PROFILE, BUNDLE_TARGET, CATALOG, WAREHOUSE_ID, PYTHON (as in setup.sh)
#
# Steps:
#   1. bundle destroy: pipelines, jobs, alerts, dashboard, serving endpoint, app
#   2. Genie space
#   3. Every table, view, volume and function in <catalog>.portfolio_monitor, and the model.
#      The schema belongs to the platform team and the catalog is shared: neither is dropped.
# ============================================================================
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

DATABRICKS_PROFILE="${DATABRICKS_PROFILE:-ironshore-capital}"
BUNDLE_TARGET="${BUNDLE_TARGET:-dev}"
CATALOG="${CATALOG:-bank_pmt}"
PYTHON="${PYTHON:-python3}"
WAREHOUSE_ID="${WAREHOUSE_ID:-$(databricks bundle validate -o json -t "$BUNDLE_TARGET" -p "$DATABRICKS_PROFILE" 2>/dev/null | "$PYTHON" -c 'import json, sys; print(json.load(sys.stdin)["variables"]["warehouse_id"]["value"])')}"

KEEP_DATA=false
for arg in "$@"; do
  case $arg in
    --keep-data) KEEP_DATA=true ;;
    *) echo "Unknown argument: $arg"; exit 1 ;;
  esac
done

echo "[1/3] Destroying bundle resources (target $BUNDLE_TARGET)"
databricks bundle destroy -t "$BUNDLE_TARGET" -p "$DATABRICKS_PROFILE" --auto-approve || \
  echo "      bundle destroy failed or nothing was deployed; continuing"

echo "[2/3] Deleting the Genie space"
"$PYTHON" setup/genie_space.py delete --profile "$DATABRICKS_PROFILE"
"$PYTHON" setup/genie_space.py delete --space genie_space_fixed_income.json --profile "$DATABRICKS_PROFILE"

if [ "$KEEP_DATA" = true ]; then
  echo "[3/3] Skipped (--keep-data)"
  exit 0
fi

echo "[3/3] Dropping the demo objects in ${CATALOG}.portfolio_monitor"
"$PYTHON" - "$DATABRICKS_PROFILE" "$WAREHOUSE_ID" "$CATALOG" <<'PYEOF'
import json
import subprocess
import sys

profile, warehouse_id, catalog = sys.argv[1:4]
schema = "portfolio_monitor"


def run_sql(statement: str) -> list[list]:
    payload = json.dumps({"warehouse_id": warehouse_id, "statement": statement, "wait_timeout": "50s"})
    out = subprocess.run(["databricks", "api", "post", "/api/2.0/sql/statements", "-p", profile, "--json", payload],
                         capture_output=True, text=True)
    response = json.loads(out.stdout or "{}")
    if out.returncode != 0 or response.get("status", {}).get("state") != "SUCCEEDED":
        print(f"      failed, continuing: {statement[:90]}")
        return []
    return response.get("result", {}).get("data_array") or []


info = f"{catalog}.information_schema"
# Views first (metric views read the tables), then tables, then what the tables used.
KINDS = {"VIEW": "VIEW", "METRIC_VIEW": "VIEW", "MATERIALIZED_VIEW": "MATERIALIZED VIEW"}
objects = [(row[0], KINDS.get(row[1], "TABLE")) for row in run_sql(
    f"SELECT table_name, table_type FROM {info}.tables WHERE table_schema = '{schema}' "
    "ORDER BY CASE WHEN table_type IN ('VIEW', 'METRIC_VIEW') THEN 0 ELSE 1 END, table_name")]
objects += [(row[0], "FUNCTION") for row in run_sql(
    f"SELECT DISTINCT routine_name FROM {info}.routines WHERE routine_schema = '{schema}'")]
objects += [(row[0], "VOLUME") for row in run_sql(
    f"SELECT volume_name FROM {info}.volumes WHERE volume_schema = '{schema}'")]
for name, kind in objects:
    # Pipeline-managed tables go with their pipeline (step 1); whatever is left is dropped here.
    run_sql(f"DROP {kind} IF EXISTS {catalog}.{schema}.`{name}`")
    print(f"      dropped {kind.lower()} {name}")

model = f"{catalog}.{schema}.ml_covenant_pressure_model"
versions = subprocess.run(["databricks", "model-versions", "list", model, "-p", profile, "-o", "json"], capture_output=True, text=True)
for version in json.loads(versions.stdout) if versions.returncode == 0 else []:  # a model is deleted only once it has no versions
    subprocess.run(["databricks", "model-versions", "delete", model, str(version["version"]), "-p", profile], capture_output=True)
if subprocess.run(["databricks", "registered-models", "delete", model, "-p", profile], capture_output=True).returncode == 0:
    print(f"      dropped model {model}")
PYEOF

echo ""
echo "Teardown complete. The ${CATALOG} catalog and the portfolio_monitor schema are left in place."
