#!/usr/bin/env python3
"""Get the app ready for the full bundle deploy. Run after the app's dependencies are deployed.

1. Writes App/runtime-ids.json: the ids of the bundle's pipelines, dashboard, alerts and vendor
   feeds job, which the app serves to its client for deep links. No id is written in the source.
2. If the app already exists, applies its description, resources and user scopes through the
   Apps API. Where a platform team manages the app's telemetry export (the FINS Demo Gateway
   does), a contributor may not send an app update that includes it, and `bundle deploy` always
   includes it. After this step the deploy finds the app as configured and leaves it alone.
   A workspace where the app does not exist yet skips this: the deploy creates it.

Usage: python3 setup/prepare_app.py --profile P --target T [--var name=value ...]
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

APP_KEY = "ironshore_portfolio_monitor"
FIELDS = ("description", "resources", "user_api_scopes")
REFERENCE = re.compile(r"\$\{resources\.([a-z_]+)\.([a-z_]+)\.([a-z_]+)\}")
IDS_FILE = Path(__file__).resolve().parent.parent / "App" / "runtime-ids.json"


def cli(*args: str, check: bool = True) -> dict | None:
    result = subprocess.run(["databricks", *args], capture_output=True, text=True)
    if result.returncode != 0:
        if check:
            sys.exit(f"databricks {' '.join(args[:3])} failed: {result.stderr.strip()}")
        return None
    return json.loads(result.stdout)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--var", action="append", default=[])
    args = parser.parse_args()

    scope = ["-t", args.target, "-p", args.profile, *[f"--var={v}" for v in args.var]]
    resources = cli("bundle", "summary", "-o", "json", *scope)["resources"]

    def deployed(kind: str, key: str, field: str = "id") -> str:
        value = resources[kind][key].get(field)
        if not value:
            sys.exit(f"{kind}.{key} is not deployed yet")
        return str(value)

    live = json.loads(IDS_FILE.read_text()).get("live") if IDS_FILE.exists() else None  # setup/live_stream.py
    IDS_FILE.write_text(json.dumps({
        "pipeline_id": deployed("pipelines", "ironshore_lakehouse_pipeline"),
        "ai_pipeline_id": deployed("pipelines", "ironshore_ai_enrichment_pipeline"),
        "dashboard_id": deployed("dashboards", "ironshore_governed_metrics"),
        "vendor_feeds_job_id": deployed("jobs", "ironshore_vendor_feeds"),
        "alerts": {"exposure_limit_breach": deployed("alerts", "exposure_limit_breach_alert"),
                   "exposure_recon_break": deployed("alerts", "exposure_recon_break_alert")},
        **({"live": live} if live else {}),
    }, indent=2) + "\n")
    print(f"      Wrote {IDS_FILE.relative_to(IDS_FILE.parent.parent)}")

    app = resources["apps"][APP_KEY]
    if cli("apps", "get", app["name"], "-p", args.profile, "-o", "json", check=False) is None:
        print(f"      App {app['name']} does not exist yet; the deploy creates it")
        return
    settings = json.loads(REFERENCE.sub(lambda m: deployed(*m.groups()), json.dumps({f: app[f] for f in FIELDS})))
    body = {"app": {"name": app["name"], **settings}, "update_mask": ",".join(FIELDS)}
    cli("api", "post", f"/api/2.0/apps/{app['name']}/update", "-p", args.profile, "--json", json.dumps(body))
    while (status := cli("api", "get", f"/api/2.0/apps/{app['name']}/update", "-p", args.profile)["status"])["state"] == "IN_PROGRESS":
        pass
    if status["state"] != "SUCCEEDED":
        sys.exit(f"App update {status['state']}: {status.get('message', '')}")
    print(f"      App {app['name']}: {', '.join(FIELDS)} applied")


if __name__ == "__main__":
    main()
