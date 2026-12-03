#!/usr/bin/env python3
"""Idempotent create/delete of the demo Genie space via the Genie REST API.

Usage:
    python3 setup/genie_space.py create [--space FILE] [--profile P] [--catalog C] [--warehouse-id W]
    python3 setup/genie_space.py delete [--space FILE] [--profile P]
    python3 setup/genie_space.py get    [--space FILE] [--profile P]

--space picks the definition: genie_space.json (portfolio analytics, the default) or
genie_space_fixed_income.json (fund duration and yield over the vendor feed tables).

`create` is idempotent: if a space with the same title exists it is updated
in place, otherwise it is created. `delete` succeeds when no space exists.
Prints the resulting space_id (create/get).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SPACE = "genie_space.json"


def api(profile: str, method: str, path: str, body: dict | None = None) -> dict:
    cmd = ["databricks", "api", method.lower(), path, "-p", profile]
    if body is not None:
        cmd += ["--json", json.dumps(body)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"{method} {path} failed: {result.stderr.strip()}")
    return json.loads(result.stdout) if result.stdout.strip() else {}


def load_definition(space_def: str, catalog: str) -> dict:
    with open(space_def) as f:
        spec = json.load(f)
    serialized = json.dumps(spec["serialized_space"]).replace("__CATALOG__", catalog)
    return {
        "title": spec["title"],
        "description": spec["description"],
        "serialized_space": serialized,
    }


def find_spaces(profile: str, title: str) -> list[dict]:
    """All spaces matching the title, exact matches first.

    Prefix matches are included because the Genie API renames conflicting
    titles by appending a timestamp (observed live), so duplicates created
    during races would otherwise be orphaned.
    """
    spaces, token = [], None
    while True:  # the list is paged; a space on a later page must not be missed and created twice
        page = api(profile, "GET", "/api/2.0/genie/spaces" + (f"?page_token={token}" if token else ""))
        spaces += page.get("spaces", [])
        token = page.get("next_page_token")
        if not token:
            break
    matches = [s for s in spaces if s.get("title", "").startswith(title)]
    return sorted(matches, key=lambda s: s.get("title") != title)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["create", "delete", "get"])
    parser.add_argument("--space", default=DEFAULT_SPACE, help="definition file in setup/")
    parser.add_argument("--profile", default=os.getenv("DATABRICKS_PROFILE", "ironshore-capital"))
    parser.add_argument("--catalog", default=os.getenv("CATALOG", "bank_pmt"))
    parser.add_argument("--warehouse-id", default=os.getenv("WAREHOUSE_ID", ""))
    args = parser.parse_args()

    space_def = os.path.join(BASE_DIR, os.path.basename(args.space))
    title = json.load(open(space_def))["title"]
    matches = find_spaces(args.profile, title)

    if args.action == "get":
        if matches:
            print(matches[0]["space_id"])
            return 0
        print(f"No Genie space titled {title!r}", file=sys.stderr)
        return 1

    if args.action == "delete":
        if not matches:
            print("No Genie space to delete — already clean")
        for space in matches:
            api(args.profile, "DELETE", f"/api/2.0/genie/spaces/{space['space_id']}")
            print(f"Deleted Genie space {space['space_id']} ({space['title']!r})")
        return 0

    # create (idempotent)
    definition = load_definition(space_def, args.catalog)
    if not args.warehouse_id:
        print("--warehouse-id (or WAREHOUSE_ID env) is required for create", file=sys.stderr)
        return 2
    definition["warehouse_id"] = args.warehouse_id

    if matches:
        space_id = matches[0]["space_id"]
        api(args.profile, "PATCH", f"/api/2.0/genie/spaces/{space_id}", definition)
        # Clean up timestamp-suffixed duplicates from earlier conflicting creates.
        for dup in matches[1:]:
            api(args.profile, "DELETE", f"/api/2.0/genie/spaces/{dup['space_id']}")
            print(f"Removed duplicate space {dup['space_id']}", file=sys.stderr)
        print(space_id)
    else:
        created = api(args.profile, "POST", "/api/2.0/genie/spaces", definition)
        space_id = created["space_id"]
        # The spaces list is eventually consistent; wait until the new space
        # is visible so a subsequent create/delete sees it (no duplicates).
        for _ in range(30):
            if any(s["space_id"] == space_id for s in find_spaces(args.profile, title)):
                break
            time.sleep(2)
        else:
            print(f"Warning: space {space_id} not yet visible in list API", file=sys.stderr)
        print(space_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
