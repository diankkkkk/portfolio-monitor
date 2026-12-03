#!/usr/bin/env python3
"""Intraday stream (Go live on the Vendor Data Feed page): what the bundle cannot declare, and the app wiring.

Run by setup/setup.sh. Safe to rerun. Does nothing for a target that does not declare the stream
(resources/live_stream.yml): the page then shows end of day only.

  --phase pre   before the bundle deploys the stream (the app's postgres resource needs the Lakebase project):
     1. Zerobus service principal ironshore-zerobus-producer, with an OAuth secret in the secret scope
        (bundle variable live_secret_scope; keys zerobus-client-id, zerobus-client-secret). The feed job reads it.
     2. The bronze table vf_bronze_intraday_raw that Zerobus writes (Zerobus never creates tables), with
        USE CATALOG, USE SCHEMA, SELECT and MODIFY granted to that principal directly on the table.
     3. Lakebase Autoscaling project (bundle variable live_lakebase_project), created if missing.
     4. The feed job and the record pipeline, deployed alone, so the app update that names the job finds its id.
  --phase post  after the deploy:
     5. The live schema, tables and triggers from vendor_feeds/live_ticks.sql, applied as you with psql, with
        SELECT for the app service principal (its role exists once the app's live-lakebase resource is attached),
        and CAN_RUN for the app on the record pipeline.
     6. The ids the app reads, in App/runtime-ids.json under "live". The deploy that follows syncs the file.

Usage: python3 setup/live_stream.py --profile P --target T --warehouse-id W --phase pre|post
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IDS_FILE = ROOT / "App" / "runtime-ids.json"
DDL = ROOT / "vendor_feeds" / "live_ticks.sql"
APP_KEY = "ironshore_portfolio_monitor"
JOB_KEY = "ironshore_live_feed"
PIPELINE_KEY = "ironshore_live_intraday_record"
PRODUCER = "ironshore-zerobus-producer"
DATABASE = "databricks_postgres"
# The Zerobus target: one row per simulated vendor message (vendor_feeds/vendor_feed_common.py, message contract).
BRONZE_DDL = """CREATE TABLE IF NOT EXISTS {table} (
  seq BIGINT NOT NULL COMMENT 'Message sequence number, unique across runs; the same seq is in Lakebase live.ticks',
  feed STRING NOT NULL COMMENT 'Vendor feed: mkt.factors, exch.trades, ice.cep, trace.prints or bval.snapshots',
  source STRING NOT NULL COMMENT 'Intraday source: MKT, EXCH, ICE, TRACE or BVAL',
  security_id STRING NOT NULL,
  price DOUBLE NOT NULL COMMENT 'Price as sent (UST yield in percent and OAS in bp for MKT)',
  asof_ts TIMESTAMP NOT NULL COMMENT 'When the price is as of: execution, evaluation or snapshot time',
  published_ts TIMESTAMP NOT NULL COMMENT 'When the simulated vendor published it',
  trade_size DOUBLE COMMENT 'TRACE only: par traded',
  side STRING COMMENT 'TRACE only: B (customer buy), S (customer sell) or D (dealer)'
) CLUSTER BY (published_ts)
COMMENT 'Simulated intraday vendor messages as sent, landed by Zerobus Ingest from the Go live feed job. Append-only. The durable record of the stream; vf_silver_intraday_ticks is its enriched form.'
TBLPROPERTIES ('delta.appendOnly' = 'true')"""


def cli(profile: str, *args: str, check: bool = True) -> dict | list | None:
    result = subprocess.run(["databricks", *args, "-p", profile, "-o", "json"], capture_output=True, text=True)
    if result.returncode != 0:
        if check:
            sys.exit(f"databricks {' '.join(args[:3])} failed: {result.stderr.strip()[:500]}")
        return None
    return json.loads(result.stdout) if result.stdout.strip() else {}


def sql(profile: str, warehouse: str, statement: str, check: bool = True) -> bool:
    """One statement through setup/run_sql.py (it polls). False on failure when check is off."""
    run = subprocess.run([sys.executable, str(ROOT / "setup" / "run_sql.py"), "--profile", profile, "--warehouse-id", warehouse,
                          "--statement", statement], capture_output=True, text=True)
    if run.returncode != 0 and check:
        sys.exit(f"SQL failed: {(run.stderr or run.stdout).strip()[-500:]}")
    return run.returncode == 0


def zerobus_producer(p: str, scope: str) -> str:
    """The service principal Zerobus authenticates as, and its OAuth client in the secret scope. Returns its
    application id. A secret is only created when the scope does not hold one yet."""
    found = cli(p, "service-principals", "list", "--filter", f'displayName eq "{PRODUCER}"') or []
    sp = found[0] if found else cli(p, "service-principals", "create", "--json", json.dumps(
        {"displayName": PRODUCER, "active": True, "entitlements": [{"value": "workspace-access"}]}))
    app_id = sp["applicationId"]
    if cli(p, "secrets", "list-secrets", scope, check=False) is None:
        cli(p, "secrets", "create-scope", scope)
    keys = {s["key"] for s in cli(p, "secrets", "list-secrets", scope) or []}
    if "zerobus-client-secret" not in keys:
        secret = cli(p, "service-principal-secrets-proxy", "create", sp["id"])["secret"]
        cli(p, "secrets", "put-secret", scope, "zerobus-client-secret", "--string-value", secret)
        print(f"      Zerobus principal {PRODUCER}: OAuth secret stored in scope {scope}")
    cli(p, "secrets", "put-secret", scope, "zerobus-client-id", "--string-value", app_id)
    return app_id


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--warehouse-id", required=True)
    parser.add_argument("--phase", choices=("pre", "post"), required=True)
    args = parser.parse_args()
    p = args.profile

    bundle = cli(p, "bundle", "summary", "-t", args.target)
    variables = {k: v.get("value") for k, v in bundle.get("variables", {}).items()}
    resources = bundle["resources"]
    if JOB_KEY not in resources.get("jobs", {}) or PIPELINE_KEY not in resources.get("pipelines", {}):
        print("      Intraday stream not declared for this target (setup/README.md, Intraday stream): skipped")
        if IDS_FILE.exists():  # a target that had the stream before must not keep pointing at it
            ids = json.loads(IDS_FILE.read_text())
            if ids.pop("live", None) is not None:
                IDS_FILE.write_text(json.dumps(ids, indent=2) + "\n")
        return
    catalog, scope, project = variables["catalog"], variables["live_secret_scope"], variables["live_lakebase_project"]
    endpoint = f"projects/{project}/branches/production/endpoints/primary"

    if args.phase == "pre":
        producer = zerobus_producer(p, scope)
        table = f"{catalog}.portfolio_monitor.vf_bronze_intraday_raw"
        sql(p, args.warehouse_id, BRONZE_DDL.format(table=table))
        # Zerobus needs SELECT and MODIFY directly on the table (ALL PRIVILEGES or a schema grant is not enough).
        sql(p, args.warehouse_id, f"GRANT SELECT, MODIFY ON TABLE {table} TO `{producer}`")
        # USE CATALOG and USE SCHEMA: granted here where you may (catalog or schema owner or MANAGE); in the FINS
        # workspace the platform team already gives them to every account user.
        for grant in (f"USE CATALOG ON CATALOG {catalog}", f"USE SCHEMA ON SCHEMA {catalog}.portfolio_monitor"):
            sql(p, args.warehouse_id, f"GRANT {grant} TO `{producer}`", check=False)
        print(f"      {table}: ready for Zerobus, written as {PRODUCER}")
        if cli(p, "postgres", "get-project", f"projects/{project}", check=False) is None:
            print(f"      Creating Lakebase project {project} (a few minutes)")
            cli(p, "postgres", "create-project", project, "--json", json.dumps({"spec": {"display_name": project}}))
        print(f"      Lakebase project {project}: ready")
        run = subprocess.run(["databricks", "bundle", "deploy", "-t", args.target, "-p", p, "--auto-approve",
                              "--select", f"jobs.{JOB_KEY},pipelines.{PIPELINE_KEY}"], capture_output=True, text=True)
        if run.returncode != 0:
            sys.exit(f"bundle deploy of the stream failed: {run.stderr.strip()[-500:]}")
        print("      Feed job and record pipeline deployed")
        return

    host = cli(p, "postgres", "get-endpoint", endpoint)["status"]["hosts"]["host"]
    app = resources["apps"][APP_KEY]
    app_sp = (cli(p, "apps", "get", app["name"], check=False) or {}).get("service_principal_client_id", "")
    if not shutil.which("psql"):
        sys.exit("psql is needed to apply vendor_feeds/live_ticks.sql (brew install libpq)")
    token = cli(p, "postgres", "generate-database-credential", endpoint)["token"]
    user = cli(p, "current-user", "me")["userName"]
    ddl = DDL.read_text().replace(":app_sp", app_sp or "no-app-role-yet")  # the DDL skips a role that does not exist
    run = subprocess.run(["psql", f"host={host} user={user} dbname={DATABASE} sslmode=require", "-v", "ON_ERROR_STOP=1", "-q"],
                         input=ddl, text=True, capture_output=True, env={**os.environ, "PGPASSWORD": token})
    if run.returncode != 0:
        sys.exit(f"live_ticks.sql failed: {run.stderr.strip()[:500]}")
    print(f"      Lakebase {project}: schema live applied" + (f", SELECT for {app_sp} if its role exists" if app_sp else ""))

    # The app starts and stops the record pipeline (apps have no pipeline resource type, so it is granted here;
    # the bundle declares no pipeline permissions, so a deploy keeps it).
    pipeline_id = str(resources["pipelines"][PIPELINE_KEY]["id"])
    if app_sp:
        cli(p, "permissions", "update", "pipelines", pipeline_id, "--json", json.dumps(
            {"access_control_list": [{"service_principal_name": app_sp, "permission_level": "CAN_RUN"}]}))
        print(f"      Record pipeline: CAN_RUN for the app")

    ids = json.loads(IDS_FILE.read_text()) if IDS_FILE.exists() else {}
    ids["live"] = {"feed_job": str(resources["jobs"][JOB_KEY]["id"]), "intraday_record": pipeline_id,
                   "lakebase_project": project, "lakebase_endpoint": endpoint, "lakebase_host": host}
    IDS_FILE.write_text(json.dumps(ids, indent=2) + "\n")
    print(f"      Wrote the stream ids to {IDS_FILE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
