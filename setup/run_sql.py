#!/usr/bin/env python3
"""Run SQL files or one statement on a SQL warehouse through the Databricks CLI. Stops at the first failure.

Usage:
    python3 setup/run_sql.py --profile P --warehouse-id W [--catalog C] file.sql [file.sql ...]
    python3 setup/run_sql.py --profile P --warehouse-id W [--catalog C] --statement "SELECT 1"

The files are written against catalog bank_pmt; --catalog replaces it. With --statement the
first column of the first row is printed.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time

DEFAULT_CATALOG = "bank_pmt"
RUNNING = ("PENDING", "RUNNING")


def split_statements(sql: str) -> list[str]:
    """Split on semicolons that are outside strings, quoted names, $$ bodies and comments."""
    statements, current, i, n = [], [], 0, len(sql)
    while i < n:
        two = sql[i:i + 2]
        if two == "--":
            end = sql.find("\n", i)
            i = n if end == -1 else end
        elif two == "/*":
            end = sql.find("*/", i + 2)
            i = n if end == -1 else end + 2
        elif two == "$$":
            end = sql.find("$$", i + 2)
            end = n if end == -1 else end + 2
            current.append(sql[i:end])
            i = end
        elif sql[i] in "'\"`":
            quote, j = sql[i], i + 1
            while j < n and sql[j] != quote:
                j += 2 if sql[j] == "\\" else 1
            current.append(sql[i:j + 1])
            i = j + 1
        elif sql[i] == ";":
            statements.append("".join(current).strip())
            current = []
            i += 1
        else:
            current.append(sql[i])
            i += 1
    statements.append("".join(current).strip())
    return [s for s in statements if s]


def api(profile: str, method: str, path: str, body: dict | None = None) -> dict:
    cmd = ["databricks", "api", method, path, "-p", profile]
    if body is not None:
        cmd += ["--json", json.dumps(body)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        sys.exit(f"{method} {path} failed: {result.stderr.strip()}")
    return json.loads(result.stdout)


def execute(profile: str, warehouse_id: str, statement: str) -> dict:
    response = api(profile, "post", "/api/2.0/sql/statements",
                   {"warehouse_id": warehouse_id, "statement": statement, "wait_timeout": "50s"})
    while response["status"]["state"] in RUNNING:
        time.sleep(3)
        response = api(profile, "get", f"/api/2.0/sql/statements/{response['statement_id']}")
    if response["status"]["state"] != "SUCCEEDED":
        message = response["status"].get("error", {}).get("message", response["status"]["state"])
        sys.exit(f"SQL failed: {message}\n  statement: {' '.join(statement.split())[:300]}")
    return response


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="*")
    parser.add_argument("--statement")
    parser.add_argument("--profile", required=True)
    parser.add_argument("--warehouse-id", required=True)
    parser.add_argument("--catalog", default=DEFAULT_CATALOG)
    args = parser.parse_args()
    if bool(args.statement) == bool(args.files):
        parser.error("give SQL files or --statement, not both")

    def prepare(sql: str) -> str:
        return sql.replace(DEFAULT_CATALOG, args.catalog)

    if args.statement:
        rows = execute(args.profile, args.warehouse_id, prepare(args.statement)).get("result", {}).get("data_array") or []
        if rows:
            print(rows[0][0])
        return
    for path in args.files:
        statements = split_statements(prepare(open(path).read()))
        for statement in statements:
            execute(args.profile, args.warehouse_id, statement)
        print(f"      {path}: {len(statements)} statements")


if __name__ == "__main__":
    main()
