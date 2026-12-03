"""Build the AI/BI dashboard that reads the governed metric views.

Every dataset in datasets/*.sql is a MEASURE() query on one of the four metric views
(exposure_metrics, portfolio_metrics, covenant_metrics, fund_metrics), so the dashboard, the
app and Genie share one definition of each number. Limits are joined as reference data after
the measures are aggregated (a metric view cannot be joined directly).

Usage: python build_dashboard.py   (writes portfolio_monitor_dashboard.lvdash.json)
Deploy: the bundle (resources/dashboards.yml) publishes the generated file.
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Series colours must read on both the light and the dark dashboard theme.
BLUE, MAUVE, TEAL, AMBER, RED, SLATE = "#5E87AF", "#A9799F", "#1B9E91", "#C98A1B", "#C8404F", "#8A93A0"
USD = {"type": "number-currency", "currencyCode": "USD", "abbreviation": "compact", "decimalPlaces": {"type": "max", "places": 1}}
USD_M = {"type": "number-currency", "currencyCode": "USD", "decimalPlaces": {"type": "exact", "places": 1}}
STATUS_COLORS = [{"value": "Over limit", "color": RED}, {"value": "Near limit", "color": AMBER}, {"value": "Within limit", "color": TEAL}]


def dataset(name: str, title: str) -> dict:
    lines = (HERE / "datasets" / f"{name}.sql").read_text().strip().split("\n")
    return {"name": name, "displayName": title, "queryLines": [line + "\n" for line in lines]}


def query(ds: str, cols: list[str]) -> list[dict]:
    return [{"name": "main_query", "query": {"datasetName": ds, "fields": [{"name": c, "expression": f"`{c}`"} for c in cols], "disaggregated": True}}]


def place(widget: dict, x: int, y: int, w: int, h: int) -> dict:
    return {"widget": widget, "position": {"x": x, "y": y, "width": w, "height": h}}


def text(name: str, lines: list[str]) -> dict:
    return {"name": name, "multilineTextboxSpec": {"lines": lines}}


def counter(name: str, ds: str, col: str, title: str, fmt: dict | None = None, template: str | None = None, description: str | None = None) -> dict:
    value = {"fieldName": col, "displayName": title}
    if fmt:
        value["format"] = fmt
    if template:
        value["formatTemplate"] = template
    frame = {"title": title, "showTitle": True}
    if description:
        frame.update({"description": description, "showDescription": True})
    return {"name": name, "queries": query(ds, [col]), "spec": {"version": 2, "widgetType": "counter", "encodings": {"value": value}, "frame": frame}}


def table(name: str, ds: str, cols: list[tuple], title: str, description: str | None = None) -> dict:
    columns = []
    for col, label, *fmt in cols:
        c = {"fieldName": col, "displayName": label}
        if fmt:
            c["format"] = fmt[0]
        columns.append(c)
    frame = {"title": title, "showTitle": True}
    if description:
        frame.update({"description": description, "showDescription": True})
    return {"name": name, "queries": query(ds, [c[0] for c in cols]), "spec": {"version": 2, "widgetType": "table", "encodings": {"columns": columns}, "frame": frame}}


def chart(name: str, kind: str, ds: str, x: tuple, y: tuple, title: str, color: tuple | None = None, mappings: list | None = None,
          limit: tuple | None = None, description: str | None = None, order: list[str] | None = None) -> dict:
    cols = [x[0], y[0]] + ([color[0]] if color else [])
    x_scale = {"type": "categorical"}
    if order:
        x_scale["sort"] = {"by": "custom-order", "orderedValues": order}
    enc = {
        "x": {"fieldName": x[0], "displayName": x[1], "scale": x_scale},
        "y": {"fieldName": y[0], "displayName": y[1], "scale": {"type": "quantitative"}},
    }
    if color:
        scale = {"type": "categorical"}
        if mappings:
            scale["mappings"] = mappings
        enc["color"] = {"fieldName": color[0], "displayName": color[1], "scale": scale}
    frame = {"title": title, "showTitle": True}
    if description:
        frame.update({"description": description, "showDescription": True})
    spec = {"version": 3, "widgetType": kind, "encodings": enc, "frame": frame}
    if limit:
        spec["annotations"] = [{"type": "horizontal-line", "encodings": {
            "y": {"dataValue": str(limit[0]), "dataType": "DOUBLE"}, "label": {"value": limit[1]}, "color": {"value": RED}}}]
    return {"name": name, "queries": query(ds, cols), "spec": spec}


DATASETS = [
    dataset("portfolio_kpis", "Portfolio KPIs, latest quarter (portfolio_metrics, covenant_metrics, fund_metrics)"),
    dataset("portfolio_trend", "Portfolio leverage and coverage by quarter (portfolio_metrics)"),
    dataset("covenant_trend", "Covenant tests breached or on watch by quarter (covenant_metrics)"),
    dataset("covenant_by_company", "Covenant tests by company, latest quarter (covenant_metrics)"),
    dataset("fund_kpis", "Fund NAV and private holdings multiple (fund_metrics)"),
    dataset("exposure_kpis", "Total credit exposure, latest date (exposure_metrics)"),
    dataset("exposure_by_sponsor", "Exposure by sponsor against the sponsor limit (exposure_metrics)"),
    dataset("exposure_by_borrower", "Exposure by borrower against the borrower limit (exposure_metrics)"),
    dataset("exposure_trend", "Funded exposure by book and date (exposure_metrics)"),
]

portfolio_page = {
    "name": "portfolio", "displayName": "Portfolio and covenants", "pageType": "PAGE_TYPE_CANVAS",
    "layout": [
        place(text("portfolio_header", [
            "## Portfolio and covenants\n", "\n",
            "Every number on this page is a `MEASURE()` on a Unity Catalog metric view: `portfolio_metrics`, `covenant_metrics` and `fund_metrics`. "
            "The Portfolio Monitor app and Genie read the same views. Demonstration data, latest quarter unless a chart shows history."]), 0, 0, 12, 2),
        place(counter("kpi_companies", "portfolio_kpis", "companies", "Companies"), 0, 2, 2, 3),
        place(counter("kpi_ebitda", "portfolio_kpis", "ebitda_ltm_usd", "Portfolio EBITDA (LTM)", USD), 2, 2, 2, 3),
        place(counter("kpi_leverage", "portfolio_kpis", "portfolio_leverage", "Portfolio leverage", {"type": "number-plain", "decimalPlaces": {"type": "exact", "places": 2}}, "{{ @formatted }}x", "Total debt / total EBITDA"), 4, 2, 2, 3),
        place(counter("kpi_coverage", "portfolio_kpis", "portfolio_interest_coverage", "Interest coverage", {"type": "number-plain", "decimalPlaces": {"type": "exact", "places": 2}}, "{{ @formatted }}x", "Total EBITDA / total interest"), 6, 2, 2, 3),
        place(counter("kpi_action", "portfolio_kpis", "companies_action_required", "Action required", description="Companies with a breached test"), 8, 2, 2, 3),
        place(counter("kpi_breached", "portfolio_kpis", "breached_tests", "Breached tests", description="Covenant tests in breach"), 10, 2, 2, 3),
        place(chart("leverage_trend", "line", "portfolio_trend", ("quarter_end_date", "Quarter end"), ("portfolio_leverage", "Portfolio leverage (x)"), "Portfolio leverage by quarter",
                    description="Total debt divided by total LTM EBITDA"), 0, 5, 6, 6),
        place(chart("covenant_trend", "bar", "covenant_trend", ("quarter_end_date", "Quarter end"), ("tests", "Covenant tests"), "Covenant tests breached or on watch",
                    color=("result", "Result"), mappings=[{"value": "Breached", "color": RED}, {"value": "Watch: under 10% headroom", "color": AMBER}]), 6, 5, 6, 6),
        place(table("covenant_by_company", "covenant_by_company", [
            ("company_name", "Company"), ("fund_name", "Fund"), ("covenant_tests", "Tests"), ("breached_tests", "Breached"),
            ("watch_tests", "Watch"), ("tightest_headroom_pct", "Tightest headroom (%)")],
            "Covenant tests by company", "Negative headroom is a breach"), 0, 11, 7, 8),
        place(table("fund_kpis", "fund_kpis", [
            ("fund_name", "Fund"), ("total_nav_usd_m", "NAV ($M)", USD_M), ("pe_market_value_usd_m", "Private holdings ($M)", USD_M),
            ("pe_cost_basis_usd_m", "Cost basis ($M)", USD_M), ("pe_moic", "MOIC (x)")],
            "Funds", "State Street ABOR snapshot. MOIC is market value of private holdings over cost"), 7, 11, 5, 8),
    ],
}

exposure_page = {
    "name": "exposure", "displayName": "Total credit exposure", "pageType": "PAGE_TYPE_CANVAS",
    "layout": [
        place(text("exposure_header", [
            "## Total credit exposure\n", "\n",
            "Public and private books together, from the metric view `exposure_metrics`. Limits come from `concentration_limits` and are joined after the measures are aggregated. "
            "The SQL alert on the limit and the Total Exposure page of the app read the same view. Demonstration data."]), 0, 0, 12, 2),
        place(counter("kpi_funded", "exposure_kpis", "funded_usd", "Funded exposure", USD), 0, 2, 3, 3),
        place(counter("kpi_undrawn", "exposure_kpis", "undrawn_usd", "Undrawn commitments", USD, description="Reported separately from funded"), 3, 2, 3, 3),
        place(counter("kpi_borrowers", "exposure_kpis", "borrowers", "Borrowers"), 6, 2, 3, 3),
        place(counter("kpi_open_breaks", "exposure_kpis", "open_recon_breaks", "Open reconciliation breaks", description="IBOR against the loan administrator"), 9, 2, 3, 3),
        place(chart("sponsor_exposure", "bar", "exposure_by_sponsor", ("sponsor_name", "Sponsor"), ("funded_usd_m", "Funded exposure ($M)"), "Funded exposure by sponsor",
                    color=("limit_status", "Against limit"), mappings=STATUS_COLORS, limit=(230, "Sponsor limit $230M"),
                    description="Sum across every borrower the sponsor controls, public and private"), 0, 5, 6, 7),
        place(chart("exposure_trend", "bar", "exposure_trend", ("as_of_date", "As of"), ("funded_usd_m", "Funded exposure ($M)"), "Funded exposure by book",
                    color=("book", "Book"), mappings=[{"value": "Private", "color": MAUVE}, {"value": "Public", "color": BLUE}]), 6, 5, 6, 7),
        place(table("borrower_exposure", "exposure_by_borrower", [
            ("borrower_name", "Borrower"), ("sponsor_name", "Sponsor"), ("public_usd_m", "Public ($M)", USD_M), ("private_usd_m", "Private ($M)", USD_M),
            ("funded_usd_m", "Funded ($M)", USD_M), ("undrawn_usd_m", "Undrawn ($M)", USD_M), ("limit_usd_m", "Limit ($M)", USD_M),
            ("over_limit_usd_m", "Over limit ($M)", USD_M), ("limit_status", "Against limit")],
            "Exposure by borrower", "Single borrower limit applies to public and private exposure together"), 0, 12, 12, 9),
    ],
}

dashboard = {
    "datasets": DATASETS,
    "pages": [portfolio_page, exposure_page],
    "uiSettings": {"theme": {
        "canvasBackgroundColor": {"light": "#F5F7FA", "dark": "#1F272D"},
        "widgetBackgroundColor": {"light": "#FFFFFF", "dark": "#11171C"},
        "widgetBorderColor": {"light": "#DDE3EA", "dark": "#2A343C"},
        "fontColor": {"light": "#1B2733", "dark": "#E8ECF0"},
        "selectionColor": {"light": BLUE, "dark": "#8ACAFF"},
        "visualizationColors": [BLUE, MAUVE, TEAL, AMBER, RED, SLATE],
        "widgetHeaderAlignment": "LEFT",
    }},
}

out = HERE / "portfolio_monitor_dashboard.lvdash.json"
out.write_text(json.dumps(dashboard, indent=2))
print(f"{out.name}: {len(DATASETS)} datasets, {sum(len(p['layout']) for p in dashboard['pages'])} widgets")
