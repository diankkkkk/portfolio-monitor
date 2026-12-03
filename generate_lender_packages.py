"""Generate realistic private-credit lender packages for the Portfolio Monitor demo.

What a direct lender such as Ironshore Capital Partners receives from a sponsor-backed
borrower each quarter: unaudited quarterly financial statements, an officer-signed
compliance certificate with the covenant calculation schedule, and a management
letter to lenders. Each borrower also has a credit agreement (covenant excerpt).

Inputs (frozen, so reruns are reproducible):
  fixtures/lender_package_base/*.parquet   prior extraction fixture (company_id keyed)
  borrower_names.json                      fictional borrower names + reference data
Outputs:
  generated_docs/{financial_statements,compliance_certificates,management_letters,credit_agreements}/
  generated_data/09..13_*.parquet          extraction fixture that ties out to the PDFs

All borrowers are fictional and all figures synthetic. Every number printed in a PDF is
computed from the same records written to the extraction tables (no OCR involved), and
quarterly figures are rebuilt so that four quarters sum to the reported LTM value.

Usage: python generate_lender_packages.py   (needs pandas, pyarrow, reportlab; pdftotext on PATH)
"""
from __future__ import annotations

import hashlib
import json
import random
import shutil
import subprocess
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np
import pandas as pd
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import (PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

ROOT = Path(__file__).resolve().parent
BASE = ROOT / "fixtures" / "lender_package_base"
DATA = ROOT / "generated_data"
DOCS = ROOT / "generated_docs"
CATALOG = "bank_pmt"
DOC_VOLUME = f"/Volumes/{CATALOG}/portfolio_monitor/doc_intel_quarterly_packages"
AGENT = "Ironshore Capital Agency LLC"
DISCLAIMER = "Fictional borrower. Synthetic figures prepared for a Databricks demonstration."

SIGNATURE_FONT = "/System/Library/Fonts/Supplemental/Bradley Hand Bold.ttf"
try:
    pdfmetrics.registerFont(TTFont("Signature", SIGNATURE_FONT))
    SIG = "Signature"
except Exception:  # font is cosmetic only
    SIG = "Helvetica-Oblique"

# ── Borrower reference data (fictional) ────────────────────────────────────────
NAMES = {k: v for k, v in json.loads((ROOT / "borrower_names.json").read_text()).items() if k.startswith("PC-")}
PROFILE = {  # legal suffix, sponsor, street, accent colour, gross margin, DSO, inventory days, CEO, CFO
    "PC-001": ("Holdings, Inc.", "Granite Harbor Partners", "4400 Northcorp Parkway", "#1F3A5F", 0.52, 58, 70, "Thomas Becker", "Jennifer Walsh"),
    "PC-002": ("Holdings, LLC", "Lattimore Street Capital", "13131 Dairy Ashford Road", "#7A2E1F", 0.55, 62, 0, "Margaret Sullivan", "Richard Townsend"),
    "PC-003": ("Holdings, LLC", "Bellhaven Infrastructure Partners", "120 Lucy Lane", "#0F5C55", 0.62, 35, 0, "Ryan Patel", "David Nakamura"),
    "PC-004": ("Intermediate, Inc.", "Northvale Equity Partners", "1210 Highway 52 Bypass", "#B5651D", 0.58, 55, 65, "Elizabeth Herrera", "Christina Reeves"),
    "PC-005": ("Holdings, Inc.", "Copperline Capital", "377 Simarano Drive", "#2E3F7F", 0.41, 60, 85, "William Garrett", "Mark Holloway"),
    "PC-006": ("Holdings, LLC", "Granite Harbor Partners", "9000 Commerce Parkway", "#4B5320", 0.45, 70, 0, "Catherine Liu", "Susan Chen"),
    "PC-007": ("Holdings, LLC", "Pinecrest Growth Partners", "4555 Lake Forest Drive", "#00577A", 0.52, 64, 0, "Steven Novak", "Brian Kowalski"),
    "PC-008": ("Holdings, Inc.", "Copperline Capital", "1300 South Lewis Street", "#5B2C6F", 0.30, 52, 60, "Angela Morris", "Laura Simmons"),
    "PC-009": ("Holdings, LLC", "Lattimore Street Capital", "1600 Tysons Boulevard", "#1B4F72", 0.48, 40, 0, "Paul Donovan", "James Fitzgerald"),
    "PC-010": ("Holdings, LLC", "Northvale Equity Partners", "2501 Chestnut Street", "#9C640C", 0.38, 66, 0, "Teresa Garcia", "Patricia Morales"),
    "PC-011": ("Holdings, Inc.", "Pinecrest Growth Partners", "2 Burlington Woods Drive", "#117864", 0.68, 48, 0, "Kevin Hwang", "Andrew Kim"),
    "PC-012": ("Holdings, LLC", "Bellhaven Infrastructure Partners", "220 Gibraltar Road", "#21618C", 0.44, 50, 0, "Diane Olsen", "Karen Phillips"),
    "PC-013": ("Holdings, LLC", "Bellhaven Infrastructure Partners", "1660 Lincoln Street", "#6E2C00", 0.63, 30, 0, "Samuel Adeyemi", "Daniel Okafor"),
    "PC-014": ("Holdings, LLC", "Granite Harbor Partners", "1201 Center Street", "#424949", 0.47, 57, 0, "Heather Connolly", "Michelle Brennan"),
}
SECTION_CURE = "Section 7.4"
REVIEWERS = ["Marcus Hale", "Priya Raman", "Laura Mitchell", "Katie Park", "Tom Brennan"]

# ── Formatting ────────────────────────────────────────────────────────────────
def k(v: float) -> str:
    """USD millions -> thousands string, accounting style."""
    t = round(v * 1000)
    return f"({abs(t):,})" if t < 0 else f"{t:,}"

def mm(v: float) -> str:
    return f"${v:,.1f} million"

def x2(v: float) -> str:
    return f"{v:.2f}x"

def pct(v: float, d: int = 1) -> str:
    return f"{v * 100:.{d}f}%"

def long_date(d: date) -> str:
    return d.strftime("%B %-d, %Y")

def q_label(q: str) -> tuple[int, int]:
    return int(q[1]), int(q[3:])

def q_end(q: str) -> date:
    n, y = q_label(q)
    return {1: date(y, 3, 31), 2: date(y, 6, 30), 3: date(y, 9, 30), 4: date(y, 12, 31)}[n]

def fiscal_title(q: str) -> str:
    n, y = q_label(q)
    return f"{['First', 'Second', 'Third', 'Fourth'][n - 1]} Quarter {y}"

def slug(name: str) -> str:
    return name.replace(" ", "_").replace(",", "").replace("&", "and")

# ── Styles ────────────────────────────────────────────────────────────────────
def style(name, **kw):
    base = dict(fontName="Helvetica", fontSize=9, leading=12, textColor=colors.HexColor("#1A1A1A"))
    base.update(kw)
    return ParagraphStyle(name, **base)

S = {
    "body": style("body", alignment=4),
    "small": style("small", fontSize=7.5, leading=9.5, textColor=colors.HexColor("#555555")),
    "h1": style("h1", fontName="Helvetica-Bold", fontSize=14, leading=18, spaceAfter=2),
    "h2": style("h2", fontName="Helvetica-Bold", fontSize=10.5, leading=14, spaceBefore=8, spaceAfter=4),
    "h3": style("h3", fontName="Helvetica-Bold", fontSize=9, leading=12, spaceBefore=4, spaceAfter=2),
    "center": style("center", alignment=TA_CENTER),
    "center_b": style("center_b", alignment=TA_CENTER, fontName="Helvetica-Bold", fontSize=11, leading=15),
    "legal": style("legal", fontName="Times-Roman", fontSize=10, leading=13.5, alignment=4),
    "legal_b": style("legal_b", fontName="Times-Bold", fontSize=10, leading=13.5),
    "legal_c": style("legal_c", fontName="Times-Bold", fontSize=12, leading=16, alignment=TA_CENTER),
    "cell": style("cell", fontSize=8, leading=10),
    "cell_r": style("cell_r", fontSize=8, leading=10, alignment=TA_RIGHT),
    "cell_b": style("cell_b", fontSize=8, leading=10, fontName="Helvetica-Bold"),
    "cell_br": style("cell_br", fontSize=8, leading=10, fontName="Helvetica-Bold", alignment=TA_RIGHT),
    "hdr": style("hdr", fontSize=8, leading=10, fontName="Helvetica-Bold", textColor=colors.white),
    "hdr_r": style("hdr_r", fontSize=8, leading=10, fontName="Helvetica-Bold", textColor=colors.white, alignment=TA_RIGHT),
    "sig": style("sig", fontName=SIG, fontSize=17, leading=20, textColor=colors.HexColor("#1B2A6B")),
}

def P(text, st="body"):
    return Paragraph(text, S[st])

def fin_table(rows, widths, accent, bold_rows=(), rule_rows=(), header=True):
    """rows: list of lists of str. First column left, others right."""
    data = []
    for i, r in enumerate(rows):
        b = i in bold_rows or (header and i == 0)
        data.append([P(escape(str(c)), ("cell_b" if b else "cell") if j == 0 else ("cell_br" if b else "cell_r"))
                     for j, c in enumerate(r)])
    t = Table(data, colWidths=widths, hAlign="LEFT")
    cmds = [("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 2.2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.2), ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3)]
    if header:
        cmds += [("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.HexColor(accent)),
                 ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F2F4F7"))]
    for r in rule_rows:
        cmds.append(("LINEABOVE", (1, r), (-1, r), 0.5, colors.HexColor("#444444")))
    t.setStyle(TableStyle(cmds))
    return t

def grid_table(rows, widths, accent, align_right_from=1, status_col=None):
    data = []
    for i, r in enumerate(rows):
        cells = []
        for j, c in enumerate(r):
            st = ("hdr" if i == 0 else "cell") if j < align_right_from else ("hdr_r" if i == 0 else "cell_r")
            cells.append(P(escape(str(c)), st))
        data.append(cells)
    t = Table(data, colWidths=widths, hAlign="LEFT", repeatRows=1)
    cmds = [("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#B8BEC6")),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(accent)),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    if status_col is not None:
        for i, r in enumerate(rows[1:], start=1):
            if str(r[status_col]) == "No":
                cmds.append(("BACKGROUND", (status_col, i), (status_col, i), colors.HexColor("#F9D9D6")))
    t.setStyle(TableStyle(cmds))
    return t

# ── Canvas: letterhead, page x of y, disclaimer ───────────────────────────────
def make_canvas(header_left: str, header_right: str, accent: str, confidential: str):
    class NumberedCanvas(rl_canvas.Canvas):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self._saved = []

        def showPage(self):
            self._saved.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._saved)
            for st in self._saved:
                self.__dict__.update(st)
                self._decorate(total)
                super().showPage()
            super().save()

        def _decorate(self, total):
            w, h = letter
            self.setFillColor(colors.HexColor(accent))
            self.rect(0.75 * inch, h - 0.62 * inch, 0.07 * inch, 0.32 * inch, stroke=0, fill=1)
            self.setFont("Helvetica-Bold", 10.5)
            self.setFillColor(colors.HexColor("#1A1A1A"))
            self.drawString(0.92 * inch, h - 0.47 * inch, header_left)
            self.setFont("Helvetica", 7.5)
            self.setFillColor(colors.HexColor("#555555"))
            self.drawString(0.92 * inch, h - 0.60 * inch, header_right)
            self.setStrokeColor(colors.HexColor("#C9CED6"))
            self.setLineWidth(0.5)
            self.line(0.75 * inch, h - 0.72 * inch, w - 0.75 * inch, h - 0.72 * inch)
            self.line(0.75 * inch, 0.62 * inch, w - 0.75 * inch, 0.62 * inch)
            self.setFont("Helvetica", 6.8)
            self.drawString(0.75 * inch, 0.46 * inch, confidential)
            self.drawString(0.75 * inch, 0.34 * inch, DISCLAIMER)
            self.drawRightString(w - 0.75 * inch, 0.46 * inch, f"Page {self._pageNumber} of {total}")

    return NumberedCanvas

def build_pdf(path: Path, story, header_left, header_right, accent,
              confidential="CONFIDENTIAL. Provided to the Administrative Agent and Lenders under the Credit Agreement."):
    path.parent.mkdir(parents=True, exist_ok=True)
    # invariant: no creation time or random id in the file, so a rerun writes the same bytes and checksum
    doc = SimpleDocTemplate(str(path), pagesize=letter, invariant=1, leftMargin=0.75 * inch, rightMargin=0.75 * inch,
                            topMargin=0.95 * inch, bottomMargin=0.85 * inch, title=header_left,
                            author=header_left.split(" | ")[0], creator="Borrower reporting")
    doc.build(story, canvasmaker=make_canvas(header_left, header_right, accent, confidential))

def pdf_pages(path: Path) -> list[str]:
    out = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True, check=True).stdout
    return out.split("\f")[:-1] if out.endswith("\f") else out.split("\f")

# ── Data preparation ──────────────────────────────────────────────────────────
def rebuild_quarters(ltm: np.ndarray) -> np.ndarray:
    """Quarterly values (hundredths of $M) whose trailing four sum exactly to each LTM.

    Returns an array aligned to [q-3, q-2, q-1, q0, q1, ...] so that index i+3 is quarter i.
    """
    L = np.round(ltm * 100).astype(int)
    g = (L[4] / L[0]) ** 0.25 - 1 if len(L) > 4 and L[0] > 0 else 0.0
    w = np.array([(1 + g) ** p for p in (-3, -2, -1, 0)])
    seed = np.floor(L[0] * w / w.sum()).astype(int)
    seed[3] = L[0] - seed[:3].sum()
    q = list(seed)
    for t in range(1, len(L)):
        q.append(L[t] - L[t - 1] + q[t - 1])  # q[t+3] = L[t]-L[t-1]+q[t-1] (index t-1 == quarter t-4)
    return np.array(q) / 100.0, g

def prepare():
    fin = pd.read_parquet(BASE / "09_extracted_financials.parquet")
    cov = pd.read_parquet(BASE / "10_extracted_covenants.parquet")
    com = pd.read_parquet(BASE / "11_extracted_commentary.parquet")
    log = pd.read_parquet(BASE / "12_document_ingestion_log.parquet")
    cat = pd.read_parquet(BASE / "13_quarterly_documents.parquet")

    old_to_new = {v["old"]: v["new"] for v in NAMES.values()}
    rename_file = lambda s: s if s is None else next(
        (s.replace(slug(o), slug(n), 1) for o, n in old_to_new.items() if s.startswith(slug(o) + "_")), s)
    for df in (fin, cov, com, log, cat):
        df["company_name"] = df["company_id"].map(lambda c: NAMES[c]["new"])
    for df, col in ((fin, "source_document"), (cov, "source_document"), (com, "source_document"),
                    (log, "file_name"), (cat, "file_name")):
        df[col] = df[col].map(rename_file)
    cat["volume_path"] = cat.apply(lambda r: f"{DOC_VOLUME}/{folder(r.file_name)}/{r.file_name}", axis=1)

    # Rebuild quarterly revenue / EBITDA / interest from the LTM series, then recompute ratios.
    fin["_qend"] = pd.to_datetime(fin["quarter_end_date"])
    fin = fin.sort_values(["company_id", "_qend"]).reset_index(drop=True)
    extra = {}
    for cid, g in fin.groupby("company_id", sort=False):
        idx = g.index
        rq, rg = rebuild_quarters(g.revenue_ltm.values)
        eq, _ = rebuild_quarters(g.ebitda_ltm.values)
        iq, _ = rebuild_quarters(g.interest_expense_ltm.values)
        n = len(idx)
        fin.loc[idx, "revenue_qtr"] = rq[3:]
        fin.loc[idx, "ebitda_qtr"] = eq[3:]
        prior_year = np.r_[rq[0] / (1 + rg), rq[:n - 1]]  # quarter i-4 sits at index i-1
        yoy = rq[3:] / prior_year - 1
        qoq = rq[3:] / rq[2:n + 2] - 1
        fin.loc[idx, "revenue_growth_yoy"] = np.round(yoy, 4)
        fin.loc[idx, "revenue_growth_qoq"] = np.round(qoq, 4)
        for i, (j, row) in enumerate(g.iterrows()):
            extra[(cid, row.quarter)] = {"rev_q4": rq[i:i + 4], "ebitda_q4": eq[i:i + 4], "int_q4": iq[i:i + 4],
                                         "int_qtr": iq[i + 3]}
    fin["ebitda_margin"] = (fin.ebitda_ltm / fin.revenue_ltm).round(4)
    fin["ebitda_margin_change_qoq_bps"] = (
        fin.groupby("company_id").ebitda_margin.diff().fillna(0) * 10000).round().astype("int64")
    fin["net_debt"] = (fin.total_debt - fin.cash).round(2)
    fin["total_debt_ebitda"] = (fin.total_debt / fin.ebitda_ltm).round(2)
    fin["net_debt_ebitda"] = (fin.net_debt / fin.ebitda_ltm).round(2)
    fin["interest_coverage"] = (fin.ebitda_ltm / fin.interest_expense_ltm).round(2)
    fin["dscr"] = (fin.operating_cash_flow / fin.total_debt_service).round(2)
    fin["free_cash_flow"] = (fin.operating_cash_flow - fin.capex - fin.interest_expense_ltm).round(2)
    fin["capex_as_pct_revenue"] = (fin.capex / fin.revenue_ltm).round(3)
    fin = fin.drop(columns="_qend")

    # Covenant tests use exactly the ratios printed in the compliance certificate.
    ratio = {"Maximum Total Leverage": "total_debt_ebitda", "Minimum Interest Coverage": "interest_coverage",
             "Minimum Debt Service Coverage": "dscr"}
    f_idx = fin.set_index(["company_id", "quarter"])
    before = cov.compliance_status.copy()
    cov["tested_value"] = cov.apply(lambda r: float(f_idx.loc[(r.company_id, r.quarter), ratio[r.covenant_name]]), axis=1)
    cov["headroom"] = np.where(cov.covenant_direction == "max", cov.threshold - cov.tested_value,
                               cov.tested_value - cov.threshold).round(2)
    cov["headroom_pct"] = (cov.headroom / cov.threshold).round(4)
    cov["compliance_status"] = np.where(cov.headroom >= 0, "Pass", "Breach")
    changed = (before != cov.compliance_status).sum()
    if changed:
        raise SystemExit(f"Recomputed ratios changed {changed} covenant outcomes; review before publishing")
    cov.loc[cov.cure_right_available, "cure_right_reference"] = SECTION_CURE
    # Replace legacy free-text notes with statements that tie to the reported figures.
    prev = fin.assign(_q=fin.groupby("company_id").cumcount()).set_index(["company_id", "_q"])
    pos = fin.assign(_q=fin.groupby("company_id").cumcount()).set_index(["company_id", "quarter"])["_q"]
    def note(r):
        if r.notes is None or pd.isna(r.notes):
            return None
        now = f_idx.loc[(r.company_id, r.quarter)]
        was = prev.loc[(r.company_id, pos[(r.company_id, r.quarter)] - 1)]
        if r.covenant_name == "Minimum Debt Service Coverage":
            return (f"Consolidated Debt Service rose to {mm(now.total_debt_service)} from {mm(was.total_debt_service)} after the "
                    f"incremental term loan funded this quarter; operating cash flow was {mm(now.operating_cash_flow)}.")
        return (f"Consolidated Interest Expense rose to {mm(now.interest_expense_ltm)} from {mm(was.interest_expense_ltm)} after the "
                f"incremental term loan funded this quarter. Cure Right available under {SECTION_CURE}.")
    cov["notes"] = cov.apply(note, axis=1)
    return fin, cov, com, log, cat, extra

def folder(file_name: str) -> str:
    if "compliance_cert" in file_name:
        return "compliance_certificates"
    if "mgmt_letter" in file_name:
        return "management_letters"
    if "credit_agreement" in file_name:
        return "credit_agreements"
    return "financial_statements"

# ── Per-company static figures ────────────────────────────────────────────────
def company_statics(fin: pd.DataFrame, cov: pd.DataFrame):
    out = {}
    for cid, g in fin.groupby("company_id"):
        legal, sponsor, street, accent, gm, dso, inv_days, ceo, cfo = PROFILE[cid]
        n = NAMES[cid]
        g = g.sort_values("quarter_end_date")
        term = (g.total_debt - g.revolver_drawn).values
        revolver_commit = float(np.ceil((g.revolver_drawn + g.revolver_capacity).max() / 5) * 5)
        term_initial = float(np.ceil(term[0] / 5) * 5)
        rate = float((g.interest_expense_ltm / g.total_debt).iloc[-1])
        margin = max(1.75, round((rate - 0.0425) * 400) / 4 * 100) / 100  # nearest 0.25%
        c = cov[cov.company_id == cid]
        lev = c[c.covenant_name == "Maximum Total Leverage"].iloc[0]
        step_to = float(str(lev.step_down_schedule).split("to ")[1].split("x")[0]) if lev.step_down_schedule else None
        out[cid] = dict(
            name=n["new"], legal=f"{n['new']}, {'LLC' if 'LLC' in legal else 'Inc.'}",
            holdings=f"{n['new'].split()[0]} {legal}", sponsor=sponsor, accent=accent, gm=gm, dso=dso,
            inv_days=inv_days, ceo=ceo, cfo=cfo, city=n["hq_city"], state=n["hq_state"], street=street,
            sector=n["sector"], sub_sector=n["sub_sector"], description=n["description"],
            closing=date.fromisoformat(n["entry_date"]), equity=float(n["equity_invested"]),
            revolver_commit=revolver_commit, term_initial=term_initial, margin=margin,
            lev_max=float(lev.threshold), lev_step=step_to,
            ic_min=float(c[c.covenant_name == "Minimum Interest Coverage"].threshold.iloc[0]),
            dscr_min=float(c[c.covenant_name == "Minimum Debt Service Coverage"].threshold.iloc[0]),
            cure=bool(c.cure_right_available.any()),
            da_ratio=0.9, addback_pct=0.035,
        )
        # Goodwill sized once so equity stays near sponsor equity across all quarters.
        need = []
        for _, r in g.iterrows():
            bs = balance_sheet(r, out[cid], goodwill=0.0)
            need.append(bs["_liab"] - bs["_assets_ex_gw"])
        out[cid]["goodwill"] = round(max(need) + out[cid]["equity"] * 0.85, 2)
    return out

def balance_sheet(r, st, goodwill):
    ar = r.revenue_qtr * st["dso"] / 91.25
    inv = r.revenue_qtr * (1 - st["gm"]) * st["inv_days"] / 91.25
    prepaid = r.revenue_ltm * 0.012
    ppe = r.capex * 4.2
    ap = r.revenue_qtr * (1 - st["gm"]) * 38 / 91.25
    accrued = r.revenue_qtr * 0.07
    principal = max(r.total_debt_service - r.interest_expense_ltm, 0)
    term = r.total_debt - r.revolver_drawn
    current_debt = min(principal, term * 0.25)
    lt_debt = term - current_debt
    other_lt = r.revenue_ltm * 0.015
    assets_ex = r.cash + ar + inv + prepaid + ppe
    liab = ap + accrued + current_debt + r.revolver_drawn + lt_debt + other_lt
    return dict(cash=r.cash, ar=ar, inv=inv, prepaid=prepaid, ppe=ppe, goodwill=goodwill, ap=ap, accrued=accrued,
                current_debt=current_debt, revolver=r.revolver_drawn, lt_debt=lt_debt, other_lt=other_lt,
                _assets_ex_gw=assets_ex, _liab=liab, equity=assets_ex + goodwill - liab)

# ── Document builders ─────────────────────────────────────────────────────────
def header_right(st):
    return f"{st['street']}, {st['city']}, {st['state']}  |  Portfolio company of {st['sponsor']}"

def financial_statement(path, r, st, ex, prior):
    q = r.quarter
    qe = q_end(q)
    gm = st["gm"]
    rev_q4, e_q4, i_q4 = ex["rev_q4"], ex["ebitda_q4"], ex["int_q4"]
    addb = lambda e: round(e * st["addback_pct"], 2)
    da_q = lambda: r.capex / 4 * st["da_ratio"]

    def is_col(rev, ebitda, interest, da):
        cogs = rev * (1 - gm)
        gp = rev - cogs
        add = addb(ebitda)
        reported = ebitda - add
        sga = gp - reported
        ebit = reported - da
        pretax = ebit - interest
        tax = max(pretax, 0) * 0.25
        return [rev, -cogs, gp, -sga, reported, add, ebitda, -da, -interest, pretax, -tax, pretax - tax]

    qcol = is_col(r.revenue_qtr, r.ebitda_qtr, ex["int_qtr"], da_q())
    pcol = is_col(prior["revenue_qtr"], prior["ebitda_qtr"], prior["int_qtr"], prior["capex"] / 4 * st["da_ratio"]) if prior else None
    lcols = [is_col(rv, eb, it, da_q()) for rv, eb, it in zip(rev_q4, e_q4, i_q4)]
    lcol = [sum(c[i] for c in lcols) for i in range(len(qcol))]
    labels = ["Net revenue", "Cost of revenue", "Gross profit", "Selling, general and administrative",
              "EBITDA (reported)", "Permitted add-backs (sponsor fees, non-cash compensation)",
              "Consolidated EBITDA", "Depreciation and amortization", "Interest expense", "Income before taxes",
              "Income tax expense", "Net income"]
    prior_label = f"Three months ended {q_end(prior['quarter']).strftime('%b %-d, %Y')}" if prior else "Prior quarter"
    is_rows = [["(USD in thousands)", f"Three months ended {qe.strftime('%b %-d, %Y')}", prior_label,
                f"Twelve months ended {qe.strftime('%b %-d, %Y')}"]]
    for i, lab in enumerate(labels):
        is_rows.append([lab, k(qcol[i]), k(pcol[i]) if pcol else "n/a", k(lcol[i])])

    bs = balance_sheet(r, st, st["goodwill"])
    total_ca = bs["cash"] + bs["ar"] + bs["inv"] + bs["prepaid"]
    total_assets = total_ca + bs["ppe"] + bs["goodwill"]
    total_cl = bs["ap"] + bs["accrued"] + bs["current_debt"] + bs["revolver"]
    total_liab = total_cl + bs["lt_debt"] + bs["other_lt"]
    bs_rows = [["(USD in thousands)", qe.strftime("%b %-d, %Y")],
               ["Cash and cash equivalents", k(bs["cash"])], ["Accounts receivable, net", k(bs["ar"])],
               ["Inventories", k(bs["inv"])], ["Prepaid expenses and other current assets", k(bs["prepaid"])],
               ["Total current assets", k(total_ca)], ["Property and equipment, net", k(bs["ppe"])],
               ["Goodwill and intangible assets, net", k(bs["goodwill"])], ["Total assets", k(total_assets)],
               ["Accounts payable", k(bs["ap"])], ["Accrued liabilities", k(bs["accrued"])],
               ["Current portion of term loan", k(bs["current_debt"])], ["Revolving credit facility", k(bs["revolver"])],
               ["Total current liabilities", k(total_cl)], ["Term loan, net of current portion", k(bs["lt_debt"])],
               ["Other long-term liabilities", k(bs["other_lt"])], ["Total liabilities", k(total_liab)],
               ["Members' / stockholders' equity", k(total_assets - total_liab)],
               ["Total liabilities and equity", k(total_assets)]]

    wc = r.operating_cash_flow - r.ebitda_ltm
    cf_rows = [["(USD in thousands)", f"Twelve months ended {qe.strftime('%b %-d, %Y')}"],
               ["Consolidated EBITDA", k(r.ebitda_ltm)],
               ["Changes in working capital and other operating items", k(wc)],
               ["Operating cash flow before interest", k(r.operating_cash_flow)],
               ["Capital expenditures", k(-r.capex)], ["Cash interest paid", k(-r.interest_expense_ltm)],
               ["Free cash flow", k(r.free_cash_flow)],
               ["Scheduled principal payments", k(-(r.total_debt_service - r.interest_expense_ltm))],
               ["Free cash flow after debt service", k(r.free_cash_flow - (r.total_debt_service - r.interest_expense_ltm))]]

    stats = [["Key credit statistics", qe.strftime("%b %-d, %Y")],
             ["LTM net revenue", k(r.revenue_ltm)], ["LTM Consolidated EBITDA", k(r.ebitda_ltm)],
             ["LTM EBITDA margin", pct(r.ebitda_margin)], ["Revenue growth, quarter vs. prior-year quarter", pct(r.revenue_growth_yoy)],
             ["Total debt (term loan plus revolver)", k(r.total_debt)], ["Cash", k(r.cash)], ["Net debt", k(r.net_debt)],
             ["Total debt / LTM EBITDA", x2(r.total_debt_ebitda)], ["Net debt / LTM EBITDA", x2(r.net_debt_ebitda)],
             ["LTM EBITDA / LTM interest expense", x2(r.interest_coverage)],
             ["Operating cash flow / debt service", x2(r.dscr)],
             ["Revolver borrowings", k(r.revolver_drawn)], ["Revolver availability", k(r.revolver_capacity)],
             ["Capital expenditures (LTM)", k(r.capex)], ["Capex as % of LTM revenue", pct(r.capex_as_pct_revenue)],
             ["Employees at quarter end", f"{int(r.headcount):,}"],
             ["Largest customer, % of LTM revenue", pct(r.top_customer_concentration_pct)],
             ["Top three customers, % of LTM revenue", pct(r.top_3_customer_concentration_pct)]]

    accent = st["accent"]
    story = [P(f"{escape(st['holdings'])} and Subsidiaries", "h1"),
             P(f"Unaudited Consolidated Financial Statements | {fiscal_title(q)}", "h3"),
             P(f"Prepared for {AGENT}, as Administrative Agent, and the Lenders pursuant to Section 5.1(b) of the "
               f"Credit Agreement dated as of {long_date(st['closing'])}. Amounts in USD thousands unless noted. "
               "These statements have not been audited or reviewed and omit footnote disclosures.", "small"),
             Spacer(1, 8), P("Key credit statistics", "h2"),
             fin_table(stats, [3.9 * inch, 1.8 * inch], accent), PageBreak(),
             P("Consolidated statement of operations", "h2"),
             fin_table(is_rows, [2.75 * inch, 1.3 * inch, 1.3 * inch, 1.4 * inch], accent,
                       bold_rows=(3, 5, 7, 12), rule_rows=(3, 5, 7, 10, 12)),
             Spacer(1, 4),
             P("Consolidated EBITDA is presented as defined in the Credit Agreement. Permitted add-backs are subject "
               "to the 15% cap in clause (e) of that definition.", "small"),
             P("Consolidated balance sheet", "h2"),
             fin_table(bs_rows, [3.9 * inch, 1.8 * inch], accent, bold_rows=(5, 8, 13, 16, 18), rule_rows=(5, 8, 13, 16, 18)),
             P("Summary of cash flows and debt service", "h2"),
             fin_table(cf_rows, [3.9 * inch, 1.8 * inch], accent, bold_rows=(3, 6, 8), rule_rows=(3, 6, 8)),
             Spacer(1, 10),
             P(f"Certified as fairly presenting, in all material respects, the financial condition and results of "
               f"operations of the Borrower, subject to normal year-end adjustments.<br/><br/>"
               f"{escape(st['cfo'])}, Chief Financial Officer", "small")]
    build_pdf(path, story, f"{st['holdings']} | Quarterly Financial Statements", header_right(st), accent)

def compliance_certificate(path, r, st, ex, covs, received):
    q = r.quarter
    qe = q_end(q)
    n, y = q_label(q)
    qs = [f"Q{(n - 1 - i) % 4 + 1} {y + (n - 1 - i) // 4}" for i in (3, 2, 1, 0)]
    accent = st["accent"]
    principal = r.total_debt_service - r.interest_expense_ltm
    breaches = covs[covs.compliance_status == "Breach"]
    story = [P("COMPLIANCE CERTIFICATE", "legal_c"), Spacer(1, 6),
             P(f"Fiscal quarter ended {long_date(qe)}", "center"), Spacer(1, 10),
             P(f"To: {AGENT}, as Administrative Agent, and each Lender party to the Credit Agreement", "legal_b"),
             Spacer(1, 6),
             P(f"Reference is made to the Credit Agreement dated as of {long_date(st['closing'])} (as amended, the "
               f"\"Credit Agreement\") among {escape(st['legal'])} (the \"Borrower\"), {escape(st['holdings'])}, the Lenders "
               f"party thereto and {AGENT}, as Administrative Agent. Capitalized terms used and not defined herein have "
               "the meanings given in the Credit Agreement.", "legal"), Spacer(1, 6),
             P(f"The undersigned, a Financial Officer of the Borrower, certifies in that capacity and not individually that:", "legal"),
             Spacer(1, 4),
             P(f"1. The financial statements delivered under Section 5.1(b) for the fiscal quarter ended {long_date(qe)} fairly "
               "present in all material respects the financial condition and results of operations of the Borrower and its "
               "Subsidiaries, subject to normal year-end audit adjustments and the absence of footnotes.", "legal"),
             P("2. The undersigned has reviewed the terms of the Credit Agreement and has made, or caused to be made under "
               "the undersigned's supervision, a review of the transactions and condition of the Borrower during the period "
               "covered by such financial statements.", "legal")]
    if breaches.empty:
        story.append(P("3. No Default or Event of Default has occurred and is continuing as of the date hereof.", "legal"))
    else:
        names = ", ".join(f"Section 6.12({ {'Maximum Total Leverage': 'a', 'Minimum Interest Coverage': 'b', 'Minimum Debt Service Coverage': 'c'}[n] }) ({n})"
                          for n in breaches.covenant_name)
        cure = (f" The Borrower hereby notifies the Administrative Agent of its intention to exercise the Cure Right under "
                f"{SECTION_CURE}; the Sponsor has committed to contribute the Cure Amount within fifteen Business Days after "
                f"the date on which this certificate is required to be delivered." if st["cure"] else
                " The Credit Agreement provides no equity cure for this covenant. The Borrower has requested a meeting with "
                "the Required Lenders to discuss a waiver and amendment.")
        story.append(P(f"3. <b>Disclosure of Default.</b> The Borrower was not in compliance with {escape(names)} for the Test Period "
                       f"ended {long_date(qe)}, as shown on Schedule 1.{cure} Except as so disclosed, no Default or Event of "
                       "Default has occurred and is continuing.", "legal"))
    story += [P("4. Schedule 1 sets forth true and correct computations of the financial covenants in Section 6.12 as of the "
                "last day of the Test Period.", "legal"), Spacer(1, 12)]
    sig = Table([[P(escape(st["cfo"]), "sig")],
                 [P(f"Name: {escape(st['cfo'])}<br/>Title: Chief Financial Officer<br/>Date: {long_date(received)}", "legal")]],
                colWidths=[3.2 * inch], hAlign="LEFT")
    sig.setStyle(TableStyle([("LINEBELOW", (0, 0), (0, 0), 0.6, colors.black), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    story += [P(f"{escape(st['legal'])}", "legal_b"), Spacer(1, 4), sig, PageBreak(),
              P("SCHEDULE 1: FINANCIAL COVENANT CALCULATIONS", "legal_c"),
              P(f"Test Period: four consecutive fiscal quarters ended {long_date(qe)} (USD in thousands)", "center"),
              Spacer(1, 8)]
    eb = [["Consolidated EBITDA by fiscal quarter", *qs, "Test Period"],
          ["Consolidated EBITDA", *[k(v) for v in ex["ebitda_q4"]], k(r.ebitda_ltm)],
          ["Consolidated Interest Expense", *[k(v) for v in ex["int_q4"]], k(r.interest_expense_ltm)]]
    story += [grid_table(eb, [2.0 * inch] + [0.95 * inch] * 5, accent), Spacer(1, 10)]
    calc = [["Line", "Computation", "Amount"],
            ["A", "Term Loans outstanding", k(r.total_debt - r.revolver_drawn)],
            ["B", "Revolving Loans outstanding", k(r.revolver_drawn)],
            ["C", "Consolidated Total Debt (A + B)", k(r.total_debt)],
            ["D", "Consolidated EBITDA for the Test Period", k(r.ebitda_ltm)],
            ["E", "Total Leverage Ratio (C / D)", x2(r.total_debt_ebitda)],
            ["F", "Consolidated Interest Expense for the Test Period", k(r.interest_expense_ltm)],
            ["G", "Interest Coverage Ratio (D / F)", x2(r.interest_coverage)],
            ["H", "Consolidated Operating Cash Flow for the Test Period", k(r.operating_cash_flow)],
            ["I", "Scheduled principal payments for the Test Period", k(principal)],
            ["J", "Consolidated Debt Service (F + I)", k(r.total_debt_service)],
            ["K", "Debt Service Coverage Ratio (H / J)", x2(r.dscr)]]
    story += [grid_table(calc, [0.45 * inch, 4.6 * inch, 1.3 * inch], accent, align_right_from=2), Spacer(1, 10)]
    clause = {"Maximum Total Leverage": "6.12(a)", "Minimum Interest Coverage": "6.12(b)", "Minimum Debt Service Coverage": "6.12(c)"}
    test = [["Covenant", "Section", "Requirement", "Actual", "Cushion", "In compliance?"]]
    for c in covs.itertuples():
        req = f"{'Not more than' if c.covenant_direction == 'max' else 'Not less than'} {c.threshold:.2f}:1.00"
        test.append([c.covenant_name.replace("Maximum ", "").replace("Minimum ", "") + " Ratio", clause[c.covenant_name], req,
                     f"{c.tested_value:.2f}:1.00", f"{c.headroom:+.2f}x ({c.headroom_pct * 100:+.1f}%)",
                     "Yes" if c.compliance_status == "Pass" else "No"])
    story += [grid_table(test, [1.55 * inch, 0.6 * inch, 1.45 * inch, 0.85 * inch, 1.05 * inch, 1.0 * inch], accent,
                         align_right_from=3, status_col=5), Spacer(1, 8)]
    lev = covs[covs.covenant_name == "Maximum Total Leverage"]
    if not lev.empty and lev.step_down_schedule.iloc[0]:
        story.append(P(f"The maximum Total Leverage Ratio steps down to {st['lev_step']:.2f}:1.00 for the Test Period ending "
                       "December 31, 2026 and each Test Period thereafter.", "small"))
    for c in covs.itertuples():
        if c.notes:
            story.append(P(f"Borrower note ({c.covenant_name}): {escape(c.notes)}", "small"))
    build_pdf(path, story, f"{st['legal']} | Compliance Certificate", header_right(st), accent)

def commentary_text(theme: str, r, prev, st) -> str:
    """Management-voice paragraph for one theme, grounded in the quarter's reported figures."""
    bps = int(r.ebitda_margin_change_qoq_bps)
    margin_move = (f"up {bps} basis points from last quarter" if bps > 0 else
                   f"down {abs(bps)} basis points from last quarter" if bps < 0 else "flat with last quarter")
    growth = r.revenue_growth_yoy
    g_txt = f"{'up' if growth >= 0 else 'down'} {abs(growth) * 100:.1f}% on the prior-year quarter"
    lev_move = (r.total_debt_ebitda - prev.total_debt_ebitda) if prev is not None else 0
    t = {
        "Revenue Growth": f"Net revenue for the quarter was {mm(r.revenue_qtr)}, {g_txt}, bringing LTM revenue to {mm(r.revenue_ltm)}. Growth came mainly from existing customers, with renewal pricing holding up.",
        "Market Share Gain": f"We won work from two regional competitors this quarter. Quarterly revenue was {mm(r.revenue_qtr)}, {g_txt}. We'll report retention on these accounts over the next two quarters.",
        "New Contract Win": f"We signed a multi-year master services agreement with a new customer. Ramp revenue is expected to start next quarter and is not included in the {mm(r.revenue_ltm)} of LTM revenue reported here.",
        "Margin Expansion": f"LTM EBITDA margin was {pct(r.ebitda_margin)}, {margin_move}. Pricing actions taken earlier in the year and procurement savings are flowing through, and we expect further gains as the remaining contracts reprice.",
        "Margin Compression": f"LTM EBITDA margin was {pct(r.ebitda_margin)}, {margin_move}. Labor and materials costs rose faster than our contract escalators. We are renegotiating pass-through terms on the affected contracts.",
        "Operational Efficiency": f"Operating cash flow before interest was {mm(r.operating_cash_flow)} for the LTM period. We consolidated two field offices and cut overtime, and receivables collection improved.",
        "Capex Acceleration": f"LTM capital expenditures were {mm(r.capex)}, or {pct(r.capex_as_pct_revenue)} of revenue, funded from operating cash flow. Most of the spend is growth capex tied to contracted volume.",
        "Customer Concentration": f"Our largest customer was {pct(r.top_customer_concentration_pct)} of LTM revenue and the top three were {pct(r.top_3_customer_concentration_pct)}. The largest contract runs through 2027, and we are adding new accounts to reduce the concentration.",
        "Competitive Pressure": f"Competitive bidding got tougher this quarter, especially on larger tenders. Quarterly revenue was {mm(r.revenue_qtr)}. We passed on some low-margin work rather than cut price.",
        "Supply Chain Risk": f"Lead times on key components are still longer than normal. We are carrying extra inventory on critical items and have qualified a second supplier. Cash at quarter end was {mm(r.cash)}.",
        "One-Time Charges": f"Results include non-recurring costs that we have not added back to Consolidated EBITDA. LTM Consolidated EBITDA was {mm(r.ebitda_ltm)} and total leverage was {x2(r.total_debt_ebitda)}.",
        "Market Conditions": f"Demand in our end markets was stable this quarter. Interest coverage was {x2(r.interest_coverage)} and total leverage was {x2(r.total_debt_ebitda)}, {'up' if lev_move > 0.005 else 'down' if lev_move < -0.005 else 'unchanged'}{f' {abs(lev_move):.2f}x' if abs(lev_move) > 0.005 else ''} from last quarter.",
        "Regulatory Update": "A new state permitting rule takes effect next year. We don't expect it to have a material effect on costs and will update lenders if that changes.",
        "Management Transition": f"We hired a new Chief Operating Officer this quarter, who reports to {st['ceo']}. Our finance team and the reporting calendar under the Credit Agreement are unchanged.",
    }
    if theme not in t:
        raise ValueError(f"No commentary template for theme {theme}")
    return t[theme]

def management_letter(path, r, st, prev, themes, received, covs):
    q = r.quarter
    qe = q_end(q)
    accent = st["accent"]
    story = [P(long_date(received), "body"), Spacer(1, 6),
             P(f"{AGENT}, as Administrative Agent<br/>and the Lenders under the Credit Agreement", "body"), Spacer(1, 8),
             P(f"<b>Re: {escape(st['legal'])}: {fiscal_title(q)} lender update</b>", "body"), Spacer(1, 8),
             P("Dear Lenders,", "body"), Spacer(1, 4),
             P(f"Here is our update for the quarter ended {long_date(qe)}. Our quarterly financial statements and compliance "
               "certificate are attached separately.", "body"),
             P("Highlights", "h2")]
    highlights = [f"Quarterly net revenue of {mm(r.revenue_qtr)}; LTM revenue of {mm(r.revenue_ltm)}.",
                  f"LTM Consolidated EBITDA of {mm(r.ebitda_ltm)}, a {pct(r.ebitda_margin)} margin.",
                  f"Total leverage of {x2(r.total_debt_ebitda)} and interest coverage of {x2(r.interest_coverage)}.",
                  f"Liquidity of {mm(r.cash + r.revolver_capacity)}: {mm(r.cash)} of cash and {mm(r.revolver_capacity)} of revolver availability."]
    story += [P(f"&bull; {escape(h)}", "body") for h in highlights]
    excerpts = []
    if themes:
        story.append(P("Discussion", "h2"))
        for th in themes:
            text = commentary_text(th, r, prev, st)
            excerpts.append((th, text))
            story += [P(escape(th), "h3"), P(escape(text), "body")]
    else:
        story += [P("Discussion", "h2"),
                  P(f"The business performed in line with our plan for the quarter. {st['description']}. We remain focused on "
                    "converting backlog and keeping working capital tight.", "body")]
    breaches = covs[covs.compliance_status == "Breach"]
    if not breaches.empty:
        missed = " and ".join(f"{c.covenant_name.replace('Maximum ', '').replace('Minimum ', '').lower()} ratio of "
                              f"{c.tested_value:.2f}x against a {'maximum' if c.covenant_direction == 'max' else 'minimum'} "
                              f"of {c.threshold:.2f}x" for c in breaches.itertuples())
        action = (f"{st['sponsor']} has committed to an equity contribution under the Cure Right in {SECTION_CURE}, and we "
                  "will confirm the amount with the Administrative Agent." if st["cure"] else
                  "The Credit Agreement has no equity cure, so we have asked the Administrative Agent to arrange a call "
                  "with the Required Lenders to discuss a waiver and amendment.")
        story += [P("Financial covenants", "h2"),
                  P(escape(f"We did not meet our {missed} for the quarter, as set out in the compliance certificate. {action}"), "body")]
    outlook = ("We are not changing our full-year plan." if breaches.empty else
               "We are reviewing our full-year plan with the Sponsor and will share a revised forecast with lenders.")
    story += [P("Outlook", "h2"),
              P(f"{outlook} We will report on the items above in next quarter's update.", "body"),
              Spacer(1, 14), P("Sincerely,", "body"), Spacer(1, 2), P(escape(st["ceo"]), "sig"),
              P(f"{escape(st['ceo'])}<br/>Chief Executive Officer", "body"), Spacer(1, 4),
              P(f"cc: {escape(st['sponsor'])}", "small")]
    build_pdf(path, story, f"{st['legal']} | Lender Update", header_right(st), accent)
    return excerpts

def credit_agreement(path, st, cid):
    accent = st["accent"]
    closing = st["closing"]
    maturity = date(closing.year + 6, closing.month, min(closing.day, 28))
    story = [Spacer(1, 1.2 * inch), P("CREDIT AGREEMENT", "legal_c"), Spacer(1, 10),
             P(f"dated as of {long_date(closing)}", "center"), Spacer(1, 16), P("among", "center"), Spacer(1, 8),
             P(f"<b>{escape(st['holdings'].upper())}</b>,<br/>as Holdings,", "center"), Spacer(1, 8),
             P(f"<b>{escape(st['legal'].upper())}</b>,<br/>as the Borrower,", "center"), Spacer(1, 8),
             P("<b>THE LENDERS PARTY HERETO</b>", "center"), Spacer(1, 8), P("and", "center"), Spacer(1, 8),
             P(f"<b>{AGENT.upper()}</b>,<br/>as Administrative Agent and Collateral Agent", "center"), Spacer(1, 30),
             P(f"${st['term_initial']:,.0f},000,000 Senior Secured First Lien Term Loan Facility<br/>"
               f"${st['revolver_commit']:,.0f},000,000 Senior Secured First Lien Revolving Credit Facility", "center"),
             Spacer(1, 0.9 * inch),
             P("Conformed copy. Excerpts only: Article I (selected definitions), Section 5.1, Section 6.12 and "
               "Section 7.4. Other provisions omitted.", "small"), PageBreak(),
             P("SUMMARY OF PRINCIPAL TERMS", "legal_b"), Spacer(1, 4)]
    terms = [["Term", "Provision"],
             ["Borrower", st["legal"]], ["Sponsor", st["sponsor"]], ["Closing Date", long_date(closing)],
             ["Facilities", f"Term Loan ${st['term_initial']:,.0f} million; Revolving Commitments ${st['revolver_commit']:,.0f} million"],
             ["Maturity Date", long_date(maturity)], ["Interest", f"Term SOFR plus {st['margin']:.2f}% per annum"],
             ["Amortization", "Scheduled quarterly installments per the amortization schedule; balance at maturity"],
             ["Security", "First-priority lien on substantially all assets of Holdings, the Borrower and guarantors"],
             ["Reporting", "Quarterly financials and Compliance Certificate within 45 days of quarter end; audited annuals within 120 days"],
             ["Financial covenants", "Section 6.12: maximum Total Leverage Ratio, minimum Interest Coverage Ratio, minimum Debt Service Coverage Ratio, tested quarterly"],
             ["Equity cure", f"{SECTION_CURE}: available, up to two times in any four fiscal quarters" if st["cure"] else "None"]]
    story += [grid_table(terms, [1.6 * inch, 5.0 * inch], accent, align_right_from=2), Spacer(1, 12),
              P("ARTICLE I. DEFINITIONS (SELECTED)", "legal_b"), Spacer(1, 4)]
    defs = [
        ("Consolidated EBITDA", "for any Test Period, Consolidated Net Income plus, to the extent deducted, (a) Consolidated "
         "Interest Expense, (b) provision for taxes, (c) depreciation and amortization, (d) non-cash compensation expense and "
         "(e) management and monitoring fees paid to the Sponsor and other non-recurring costs, provided that the amount added "
         "back under clause (e) shall not exceed 15% of Consolidated EBITDA for such Test Period (calculated before giving effect to such add-backs)."),
        ("Consolidated Total Debt", "as of any date, the aggregate principal amount of Term Loans and Revolving Loans "
         "outstanding, plus Capitalized Lease Obligations and other funded Indebtedness of the Borrower and its Subsidiaries."),
        ("Consolidated Interest Expense", "for any Test Period, total cash interest expense of the Borrower and its Subsidiaries."),
        ("Consolidated Operating Cash Flow", "for any Test Period, Consolidated EBITDA plus or minus changes in working capital and "
         "other operating items, in each case before cash interest."),
        ("Consolidated Debt Service", "for any Test Period, Consolidated Interest Expense plus scheduled principal payments of Indebtedness."),
        ("Test Period", "the four consecutive fiscal quarters most recently ended for which financial statements have been delivered."),
    ]
    for term, text in defs:
        story.append(P(f"\"<b>{term}</b>\" means {escape(text)}", "legal"))
        story.append(Spacer(1, 3))
    story += [Spacer(1, 6), P("Section 5.1 Financial Statements and Other Information.", "legal_b"),
              P("The Borrower shall deliver to the Administrative Agent for distribution to each Lender: (b) within 45 days after "
                "the end of each of the first three fiscal quarters of each fiscal year (and 60 days after the fourth fiscal quarter), "
                "the unaudited consolidated balance sheet and related statements of operations and cash flows of the Borrower, "
                "certified by a Financial Officer; (c) concurrently with each delivery under clause (b), a Compliance Certificate "
                "with reasonably detailed calculations of the financial covenants in Section 6.12; and (d) a quarterly management "
                "discussion of results.", "legal"), Spacer(1, 6),
              P("Section 6.12 Financial Covenants.", "legal_b")]
    step = f", stepping down to {st['lev_step']:.2f}:1.00 for the Test Period ending December 31, 2026 and each Test Period thereafter" if st["lev_step"] else ""
    story += [P(f"(a) <i>Maximum Total Leverage Ratio.</i> The Borrower shall not permit the ratio of Consolidated Total Debt as of the "
                f"last day of any Test Period to Consolidated EBITDA for such Test Period to exceed {st['lev_max']:.2f}:1.00{step}.", "legal"),
              P(f"(b) <i>Minimum Interest Coverage Ratio.</i> The Borrower shall not permit the ratio of Consolidated EBITDA to Consolidated "
                f"Interest Expense for any Test Period to be less than {st['ic_min']:.2f}:1.00.", "legal"),
              P(f"(c) <i>Minimum Debt Service Coverage Ratio.</i> The Borrower shall not permit the ratio of Consolidated Operating Cash Flow "
                f"to Consolidated Debt Service for any Test Period to be less than {st['dscr_min']:.2f}:1.00.", "legal"),
              Spacer(1, 6)]
    sched = [["Test Period ending", "Maximum Total Leverage", "Minimum Interest Coverage", "Minimum Debt Service Coverage"],
             ["Each Test Period through September 30, 2026", f"{st['lev_max']:.2f}:1.00", f"{st['ic_min']:.2f}:1.00", f"{st['dscr_min']:.2f}:1.00"]]
    if st["lev_step"]:
        sched.append(["December 31, 2026 and thereafter", f"{st['lev_step']:.2f}:1.00", f"{st['ic_min']:.2f}:1.00", f"{st['dscr_min']:.2f}:1.00"])
    story += [grid_table(sched, [2.3 * inch, 1.4 * inch, 1.45 * inch, 1.45 * inch], accent), Spacer(1, 10)]
    if st["cure"]:
        story += [P(f"{SECTION_CURE} Right to Cure.", "legal_b"),
                  P("If the Borrower fails to comply with Section 6.12 for any Test Period, then until the fifteenth Business Day after "
                    "the date the Compliance Certificate for that Test Period is required to be delivered, Holdings may receive a cash "
                    "equity contribution from the Sponsor (the \"Cure Amount\"), which shall increase Consolidated EBITDA for that Test "
                    "Period solely for determining compliance with Section 6.12. The Cure Right may be exercised no more than two times "
                    "in any four consecutive fiscal quarters and no more than five times during the term of this Agreement, and the "
                    "Cure Amount shall not exceed the amount required to cause the Borrower to be in compliance.", "legal")]
    else:
        story += [P(f"{SECTION_CURE} [Reserved].", "legal_b"),
                  P("No equity cure right is available under this Agreement.", "legal")]
    build_pdf(path, story, f"{st['legal']} | Credit Agreement", header_right(st), accent,
              confidential="CONFIDENTIAL. Conformed copy of executed agreement; excerpts only.")

# ── Main ──────────────────────────────────────────────────────────────────────
def document_log_fields(log, fin, cov, com, cat):
    """Derive the per-document log fields from the rows that cite the document.

    One prepared confidence per document (the lowest of its rows), so the document list and the
    field view agree. A document with no extracted rows has no confidence. The values remain
    generated fixture fields: no OCR or model produced them.
    """
    rows = pd.concat([
        fin[["source_document", "extraction_confidence"]].rename(columns={"extraction_confidence": "c"}),
        cov[["source_document", "extraction_confidence"]].rename(columns={"extraction_confidence": "c"}),
        com[["source_document", "confidence_score"]].rename(columns={"confidence_score": "c"}),
    ])
    # A document is logged when it lands in the volume (the catalog upload time), never before it was received.
    # A review keeps its original delay after that.
    review_delay = log.review_timestamp - log.ingestion_timestamp
    log = log.copy()
    log["ingestion_timestamp"] = log.file_name.map(cat.set_index("file_name").upload_timestamp)
    log["review_timestamp"] = log.ingestion_timestamp + review_delay
    lowest = rows.groupby("source_document").c.min()
    count = rows.groupby("source_document").c.size()
    kpi_fields = len([c for c in fin.select_dtypes("number").columns if c not in ("extraction_confidence", "source_page")])
    log["extraction_confidence"] = log.file_name.map(lowest)
    is_fin = log.doc_type == "Financial Statement"
    log["kpis_extracted"] = np.where(is_fin, kpi_fields, log.file_name.map(count).fillna(0)).astype("int64")
    log["human_review_required"] = (log.extraction_confidence < 0.85).fillna(False).astype(bool)
    reviewed = log.human_review_required & log.reviewed_by.notna()
    log["reviewed_by"] = log.reviewed_by.where(reviewed, None)
    log["review_timestamp"] = log.review_timestamp.where(reviewed, pd.NaT)
    log["extraction_status"] = np.where(log.human_review_required & ~reviewed, "Pending Review", "Completed")
    return log


def main():
    random.seed(7)
    fin, cov, com, log, cat, extra = prepare()
    statics = company_statics(fin, cov)
    if DOCS.exists():
        shutil.rmtree(DOCS)
    fin_idx = fin.set_index(["company_id", "quarter"])
    themes_by = com.groupby(["company_id", "quarter"]).theme.apply(list).to_dict()
    received = {(r.company_id, r.quarter, r.document_type): r.received_date for r in cat.itertuples()}
    excerpt_rows = {}
    for (cid, q), r in fin_idx.iterrows():
        r = r.copy()
        r["quarter"] = q
        st = statics[cid]
        order = fin[fin.company_id == cid].reset_index(drop=True)
        pos = order.index[order.quarter == q][0]
        prev = order.iloc[pos - 1] if pos > 0 else None
        prior = None
        if prev is not None:
            prior = {"quarter": prev.quarter, "revenue_qtr": prev.revenue_qtr, "ebitda_qtr": prev.ebitda_qtr,
                     "int_qtr": extra[(cid, prev.quarter)]["int_qtr"], "capex": prev.capex}
        base = slug(st["name"])
        qq = q.replace(" ", "_")
        financial_statement(DOCS / "financial_statements" / f"{base}_financial_statement_{qq}.pdf", r, st, extra[(cid, q)], prior)
        compliance_certificate(DOCS / "compliance_certificates" / f"{base}_compliance_cert_{qq}.pdf", r, st, extra[(cid, q)],
                               cov[(cov.company_id == cid) & (cov.quarter == q)], received[(cid, q, "Compliance Certificate")])
        ex = management_letter(DOCS / "management_letters" / f"{base}_mgmt_letter_{qq}.pdf", r, st, prev,
                               themes_by.get((cid, q), []), received[(cid, q, "Management Letter")],
                               cov[(cov.company_id == cid) & (cov.quarter == q)])
        for th, text in ex:
            excerpt_rows[(cid, q, th)] = text
    for cid, st in statics.items():
        credit_agreement(DOCS / "credit_agreements" / f"{slug(st['name'])}_credit_agreement.pdf", st, cid)

    # Extraction fixture: excerpts are verbatim document text; pages located in the rendered PDF.
    com["source_text_excerpt"] = com.apply(lambda r: excerpt_rows[(r.company_id, r.quarter, r.theme)], axis=1)
    page_cache = {}
    def page_of(doc, needle):
        path = DOCS / folder(doc) / doc
        if doc not in page_cache:
            page_cache[doc] = [" ".join(p.split()) for p in pdf_pages(path)]
        probe = " ".join(needle.split())[:60]
        for i, p in enumerate(page_cache[doc], start=1):
            if probe in p:
                return i
        raise AssertionError(f"Excerpt not found in {doc}: {probe}")
    com["source_page"] = com.apply(lambda r: page_of(r.source_document, r.source_text_excerpt), axis=1).astype("int64")
    fin["source_page"] = 1
    cov["source_page"] = 2

    files = {}
    for path in DOCS.rglob("*.pdf"):
        payload = path.read_bytes()
        files[path.name] = (len(payload), hashlib.sha256(payload).hexdigest(), len(pdf_pages(path)))
    missing = set(cat.file_name) - set(files)
    if missing:
        raise AssertionError(f"Catalog rows without a PDF: {sorted(missing)[:5]}")
    cat["file_size_bytes"] = cat.file_name.map(lambda n: files[n][0]).astype("int64")
    cat["checksum_sha256"] = cat.file_name.map(lambda n: files[n][1])
    cat["page_count"] = cat.file_name.map(lambda n: files[n][2]).astype("int64")
    cat["document_status"] = "Processed"
    cat["uploaded_by"] = cat.uploaded_by.map(lambda u: random.choice(REVIEWERS) if u in (None, "[Reviewer]") else u)
    log["file_size_bytes"] = log.file_name.map(lambda n: files[n][0]).astype("int64")
    log["classification_result"] = log.doc_type
    log = document_log_fields(log, fin, cov, com, cat)
    # Monitoring status is derived in the pipeline from covenant tests; the hand-set label is not published.
    fin = fin.drop(columns="status", errors="ignore")

    DATA.mkdir(exist_ok=True)
    for df, name in ((fin, "09_extracted_financials"), (cov, "10_extracted_covenants"), (com, "11_extracted_commentary"),
                     (log, "12_document_ingestion_log"), (cat, "13_quarterly_documents")):
        df.to_parquet(DATA / f"{name}.parquet", index=False, coerce_timestamps="us", allow_truncated_timestamps=True)
    print(json.dumps({"pdfs": len(files), "financial_rows": len(fin), "covenant_rows": len(cov),
                      "breaches": int((cov.compliance_status == "Breach").sum()), "commentary_rows": len(com)}))

if __name__ == "__main__":
    main()
