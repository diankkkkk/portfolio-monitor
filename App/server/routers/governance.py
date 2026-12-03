"""Platform & Data: column masks and a row filter on gold_client_accounts.

The same SELECT runs under two identities and Unity Catalog decides what comes back:
  * "app": the app's service principal
  * "me": the signed-in user, on behalf of the user (Databricks Apps user authorization)
The masks and the row filter are SQL functions attached to the table with SET MASK and
SET ROW FILTER (governance/client_accounts_governance.sql). They read the caller's attributes
from gov_persona_entitlements. The app never masks anything itself.

Applying / removing them runs on behalf of the signed-in user, so it only works for the
owner of the table; everyone else gets Unity Catalog's permission error.
"""

import logging
import os
from concurrent.futures import ThreadPoolExecutor

from databricks import sql as dbsql
from fastapi import APIRouter, HTTPException, Request
from services.data_service import CATALOG, SCHEMA, _host, _sanitize_value, _token, _warehouse_id

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/governance", tags=["governance"])

NS = f"{CATALOG}.{SCHEMA}"
TABLE = f"{NS}.gold_client_accounts"
ENTITLEMENTS = f"{NS}.gov_persona_entitlements"
IDENTITIES = ("app", "me")

ACCOUNTS_SQL = f"""SELECT current_user() AS principal, COUNT(*) OVER () AS visible_rows,
       client_id, client_name, client_type, advisor_id, advisor_name, strategy, status,
       ssn, tax_id, aum, commitment_amount
FROM {TABLE}
ORDER BY client_id
LIMIT 25"""

# function -> the columns it is attached to. The row filter takes its column as an argument.
MASKS = {
    "mask_government_id": ("ssn", "tax_id"),
    "mask_client_name": ("client_name",),
    "mask_financial": ("aum", "commitment_amount", "funded_amount", "distributions_received"),
}
ROW_FILTER = "filter_book_of_business"
ROW_FILTER_COLUMN = "advisor_id"
POLICIES = [*MASKS, ROW_FILTER]


def _user_token(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-access-token")
    if forwarded:
        return forwarded
    if os.getenv("DATABRICKS_APP_NAME"):
        raise HTTPException(401, "User authorization is required. Reopen the app and accept the consent prompt.")
    return _token()


def _run(token: str, statement: str) -> list[dict]:
    with dbsql.connect(server_hostname=_host(), http_path=f"/sql/1.0/warehouses/{_warehouse_id()}",
                       access_token=token) as conn, conn.cursor() as cur:
        cur.execute(statement)
        if cur.description is None:
            return []
        cols = [d[0] for d in cur.description]
        return [{c: _sanitize_value(v) for c, v in zip(cols, row)} for row in cur.fetchall()]


def _token_for(persona: str, request: Request) -> str:
    if persona == "me":
        return _user_token(request)
    if persona == "app":
        return _token()
    raise HTTPException(404, f"Unknown identity '{persona}'")


def _accounts(token: str) -> dict:
    rows = _run(token, ACCOUNTS_SQL)
    principal = rows[0]["principal"] if rows else None
    visible = rows[0]["visible_rows"] if rows else 0
    for row in rows:
        row.pop("principal", None)
        row.pop("visible_rows", None)
    return {"principal": principal, "visible_rows": visible, "rows": rows}


def _error(exc: Exception) -> str:
    message = str(exc)
    # Unity Catalog's permission message is the point of this page, so it is shown. Anything else stays in the log.
    for marker in ("PERMISSION_DENIED", "INSUFFICIENT_PERMISSIONS"):
        if marker in message:
            return message[message.index(marker):].split("\n")[0][:400]
    return "The query could not be run. See the app log."


@router.get("/client-accounts")
def client_accounts(request: Request, persona: str):
    token = _token_for(persona, request)
    try:
        return {"persona": persona, "sql": ACCOUNTS_SQL, **_accounts(token)}
    except Exception as exc:
        logger.warning("client_accounts as %s failed: %s", persona, exc)
        return {"persona": persona, "sql": ACCOUNTS_SQL, "principal": None, "visible_rows": 0,
                "rows": [], "error": _error(exc)}


@router.get("/entitlements")
def entitlements():
    """Entitlement table: one attribute row per principal (read by the app service principal)."""
    return _run(_token(), f"""SELECT principal, persona, role_title, id_access, name_access, financial_access,
       array_join(advisor_scope, ',') AS advisor_scope
FROM {ENTITLEMENTS} ORDER BY persona""")


SPOTLIGHT_CLIENT = "CLT-00023"  # an ADV-015 client, inside the default book of business


@router.get("/compare")
def compare(request: Request):
    """Per identity: visible row count and how one spotlight client looks to it."""
    tokens = {"app": _token()}
    try:
        tokens["me"] = _user_token(request)
    except HTTPException:
        pass
    spotlight_sql = f"""SELECT current_user() AS principal, (SELECT COUNT(*) FROM {TABLE}) AS visible_rows,
       s.client_id, s.client_name, s.ssn, s.tax_id, s.aum
FROM (SELECT 1) AS d
LEFT JOIN (SELECT client_id, client_name, ssn, tax_id, aum FROM {TABLE} WHERE client_id = '{SPOTLIGHT_CLIENT}') AS s ON TRUE"""

    def one(item):
        persona, token = item
        try:
            row = _run(token, spotlight_sql)[0]
            spotlight = None if row["client_id"] is None else {k: row[k] for k in ("client_name", "ssn", "tax_id", "aum")}
            return persona, {"principal": row["principal"], "visible_rows": row["visible_rows"], "spotlight": spotlight}
        except Exception as exc:
            return persona, {"principal": None, "visible_rows": None, "spotlight": None, "error": _error(exc)}

    with ThreadPoolExecutor(max_workers=len(tokens)) as pool:
        return {"client_id": SPOTLIGHT_CLIENT, "identities": dict(pool.map(one, tokens.items()))}


def _attached(token: str) -> set[str]:
    """Names of our mask and row filter functions currently attached to the table."""
    rows = _run(token, f"""SELECT mask_name AS fn FROM {CATALOG}.information_schema.column_masks
WHERE table_schema = '{SCHEMA}' AND table_name = 'gold_client_accounts'
UNION SELECT filter_name FROM {CATALOG}.information_schema.row_filters
WHERE table_schema = '{SCHEMA}' AND table_name = 'gold_client_accounts'""")
    return {str(r["fn"]).rsplit(".", 1)[-1] for r in rows}


@router.get("/policies")
def policies(request: Request):
    """Masks and row filter attached to the table, read as the signed-in user."""
    try:
        attached = _attached(_user_token(request))
    except Exception as exc:
        return {"known": False, "active": [], "expected": POLICIES, "error": _error(exc)}
    return {"known": True, "active": [n for n in POLICIES if n in attached], "expected": POLICIES}


@router.post("/policies/{action}")
def set_policies(action: str, request: Request):
    if action not in ("apply", "remove"):
        raise HTTPException(400, "action must be 'apply' or 'remove'")
    token = _user_token(request)
    try:
        if action == "apply":
            for fn, columns in MASKS.items():
                for column in columns:
                    _run(token, f"ALTER TABLE {TABLE} ALTER COLUMN {column} SET MASK {NS}.{fn}")
            _run(token, f"ALTER TABLE {TABLE} SET ROW FILTER {NS}.{ROW_FILTER} ON ({ROW_FILTER_COLUMN})")
        else:
            # Dropping a mask or filter that is not attached is an error, so drop only what is attached.
            attached = _attached(token)
            for fn, columns in MASKS.items():
                if fn in attached:
                    for column in columns:
                        _run(token, f"ALTER TABLE {TABLE} ALTER COLUMN {column} DROP MASK")
            if ROW_FILTER in attached:
                _run(token, f"ALTER TABLE {TABLE} DROP ROW FILTER")
    except Exception as exc:
        logger.warning("policy %s failed: %s", action, exc)
        raise HTTPException(403, _error(exc))
    return policies(request)


# ── Data catalog tab ─────────────────────────────────────────────────────────
# Demo assets with the domain, product, owner, source and lifecycle status their Unity Catalog tags
# give them (governance/build_catalog_metadata.py sets the tags). Everything is in one schema, so the
# layer shown on the page comes from the object name prefix.

CATALOG_TAGS = {
    "domain": "ironshore_demo_domain",
    "product": "ironshore_demo_product",
    "owner": "ironshore_demo_owner",
    "source": "ironshore_demo_source",
    "status": "system.certification_status",
}
INFO = f"{CATALOG}.information_schema"


def _tag_columns(alias: str) -> str:
    return ",\n       ".join(f"MAX(CASE WHEN {alias}.tag_name = '{key}' THEN {alias}.tag_value END) AS {field}"
                            for field, key in CATALOG_TAGS.items())


# Pipeline bookkeeping tables (event log, sink state) are left out with left(), because a negated
# startswith() on information_schema returns no rows. A registered model is listed by
# information_schema.routines with a body that is neither SQL nor external code.
ASSETS_SQL = f"""WITH assets AS (
  SELECT 'table' AS object, table_schema AS schema_name, table_name AS name, table_type AS kind, comment
  FROM {INFO}.tables
  WHERE table_schema = '{SCHEMA}' AND left(table_name, 2) <> '__' AND left(table_name, 10) <> 'event_log_'
  UNION ALL
  SELECT 'volume', volume_schema, volume_name, 'VOLUME', comment FROM {INFO}.volumes WHERE volume_schema = '{SCHEMA}'
  UNION ALL
  SELECT 'function', routine_schema, routine_name,
         CASE WHEN routine_body IN ('SQL', 'EXTERNAL') THEN 'FUNCTION' ELSE 'MODEL' END, comment
  FROM {INFO}.routines WHERE routine_schema = '{SCHEMA}'
), tags AS (
  SELECT 'table' AS object, schema_name, table_name AS name, tag_name, tag_value FROM {INFO}.table_tags WHERE schema_name = '{SCHEMA}'
  UNION ALL
  SELECT 'volume', schema_name, volume_name, tag_name, tag_value FROM {INFO}.volume_tags WHERE schema_name = '{SCHEMA}'
)
SELECT a.object, a.schema_name, a.name, a.kind, a.comment,
       {_tag_columns('t')}
FROM assets a
LEFT JOIN tags t ON t.object = a.object AND t.schema_name = a.schema_name AND t.name = a.name
GROUP BY ALL
ORDER BY a.name"""

# The access rules on this page are column masks and a row filter attached to the table, so the
# "tags that drive access" panel lists the protected columns rather than ABAC tag matches.
ACCESS_SQL = f"""SELECT table_name, column_name, mask_name AS fn, 'Column mask' AS kind
FROM {INFO}.column_masks WHERE table_schema = '{SCHEMA}'
UNION ALL
SELECT table_name, target_columns AS column_name, filter_name, 'Row filter'
FROM {INFO}.row_filters WHERE table_schema = '{SCHEMA}'"""

EFFECTS = {
    "mask_government_id": "SSN and tax ID: full, last 4 digits or redacted, by id_access",
    "mask_client_name": "Client name: clear text or a stable pseudonym, by name_access",
    "mask_financial": "AUM and flows: exact or banded, by financial_access",
    "filter_book_of_business": "Rows limited to the advisors in advisor_scope",
}


def _function_tags(token: str, full_names: list[str]) -> dict[str, dict[str, str]]:
    """Tags on functions and registered models. information_schema has no view for them, so this reads the tag API."""
    import httpx

    def one(client: httpx.Client, full_name: str) -> tuple[str, dict[str, str]]:
        try:
            response = client.get(f"/api/2.1/unity-catalog/entity-tag-assignments/functions/{full_name}/tags")
            response.raise_for_status()
            return full_name, {t["tag_key"]: t.get("tag_value", "") for t in response.json().get("tag_assignments", [])}
        except Exception as exc:
            logger.warning("tags of %s could not be read: %s", full_name, type(exc).__name__)
            return full_name, {}

    if not full_names:
        return {}
    with httpx.Client(base_url=f"https://{_host()}", headers={"Authorization": f"Bearer {token}"}, timeout=20) as client, \
            ThreadPoolExecutor(max_workers=8) as pool:
        return dict(pool.map(lambda n: one(client, n), full_names))


@router.get("/catalog")
def catalog():
    """Demo assets with the domain, product, owner, source and status their Unity Catalog tags give them."""
    token = _token()
    try:
        assets = _run(token, ASSETS_SQL)
        try:
            access = _run(token, ACCESS_SQL)
        except Exception:
            logger.warning("mask and row filter metadata not readable; the catalog is shown without it")
            access = []
        functions = [a for a in assets if a["object"] == "function"]
        tags = _function_tags(token, [f"{CATALOG}.{a['schema_name']}.{a['name']}" for a in functions])
    except Exception:
        logger.exception("catalog metadata query failed")
        raise HTTPException(502, "The catalog metadata could not be read. See the app log.")
    for asset in functions:
        found = tags.get(f"{CATALOG}.{asset['schema_name']}.{asset['name']}", {})
        asset.update({field: found.get(key) for field, key in CATALOG_TAGS.items()})
    # One row per protected column, shaped like a column tag so the page can count and list them.
    column_tags = [{"schema_name": SCHEMA, "table_name": r["table_name"], "column_name": str(r["column_name"]).strip(),
                    "tag_name": "protected_by", "tag_value": str(r["fn"]).rsplit(".", 1)[-1]} for r in access]
    rules = [{"policy": fn, "tag_name": "protected_by", "tag_value": fn,
              "kind": "Row filter" if fn == ROW_FILTER else "Column mask", "effect": EFFECTS.get(fn, "")}
             for fn in POLICIES]
    return {"catalog": CATALOG, "tag_keys": CATALOG_TAGS, "assets": assets,
            "column_tags": column_tags, "policy_rules": rules}
