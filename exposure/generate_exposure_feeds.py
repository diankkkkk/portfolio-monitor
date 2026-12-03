"""Generate the total-credit-exposure source feeds for the Portfolio Monitor demo.

One total public + private credit exposure view by borrower
and sponsor, reconciled to the loan administrator, and reproducible "as known" at any past date.

Feeds (synthetic, named after the firm's systems of record; see ../SOURCE_SYSTEMS.md):
  edm_legal_entities              EDM legal-entity master: borrowers, sponsors, look-alike issuer
  edm_entity_relationships        EDM effective-dated sponsor ownership (valid_from / valid_to)
  charles_river_credit_positions  Charles River IBOR: public bonds / syndicated loans + private loans
  state_street_loan_admin         State Street loan administration ABOR: private facilities, one row
                                  per delivery (bitemporal: as_of_date + delivered_at), incl. restatements
  charles_river_concentration_limits  Charles River compliance rules: borrower and sponsor limits
  reporting_report_register       Published exposure reports with the figures as issued
  edm_credit_agreement_amendments Executed amendments with prospective effective dates
  ops_recon_break_reviews         Investment Operations break log: owner, status and resolution per IBOR vs ABOR break
  edm_entity_match_decisions      EDM steward decisions on non-LEI entity matches (confirmed / rejected / pending)

Borrowers, balances and dates are seeded from gold.portfolio_kpis_quarterly (fixtures/kpi_seed.json) so
revolver usage ties to the borrower financials. All names are fictional. Deterministic: no randomness.

Usage:  python generate_exposure_feeds.py            (writes ./generated/*.parquet)
"""

from __future__ import annotations

import json
import os
import string
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "generated")
AS_OF = [date(2025, 6, 30), date(2025, 9, 30), date(2025, 12, 31), date(2026, 3, 31)]
UTC = timezone.utc


def ts(y, m, d, hh=9, mm=0) -> datetime:
    return datetime(y, m, d, hh, mm, tzinfo=UTC)


# ── LEIs: ISO 17442 shape with valid mod-97 check digits, "DEMO" prefix so they are visibly fictional ──
def lei(seed: int) -> str:
    import hashlib
    alphabet = string.digits + string.ascii_uppercase
    h = int(hashlib.sha256(f"ironshore-demo-{seed}".encode()).hexdigest(), 16)
    body = "".join(alphabet[(h >> (6 * i)) % 36] for i in range(12))
    base = f"DEMOIS{body}"
    digits = "".join(str(int(c, 36)) for c in base + "00")
    return base + f"{98 - int(digits) % 97:02d}"


# ── Seeds ───────────────────────────────────────────────────────────────────────────────────────
KPI = {(r["company_id"], r["as_of_date"]): r for r in json.load(open(os.path.join(HERE, "fixtures", "kpi_seed.json")))["rows"]}
COMPANIES = sorted({(cid, v["company_name"], v["sector"], v["fund_name"]) for (cid, _), v in KPI.items()})

# Legal names (EDM) differ from the short names used in the app, as they do in practice.
LEGAL_NAME = {
    "PC-001": "Aldermoor Turbine Services, Inc.",
    "PC-002": "Redfield Industrial Services Holdings, LLC",
    "PC-003": "Ridgemark Fiber Networks, LLC",
    "PC-004": "Westbrook Power Components Corp.",
    "PC-005": "Halvorsen RF Systems, Inc.",
    "PC-006": "Kessington Line Services, LLC",
    "PC-007": "Brightwater Grid Engineering, LLC",
    "PC-008": "Corvane Circuits, Inc.",
    "PC-009": "Tessaly IT Partners, LLC",
    "PC-010": "Marlow Solar Constructors, LLC",
    "PC-011": "Veridane Health Data, Inc.",
    "PC-012": "Clearfork Water Operations, LLC",
    "PC-013": "Prairieline Fiber, LLC",
    "PC-014": "Bayridge Turnaround Services, Inc.",
}
CUSIP6 = {"PC-001": "01449K", "PC-002": "75663R", "PC-003": "76611F", "PC-004": "96124P", "PC-005": "40623M", "PC-006": "49233T"}

SPONSORS = {
    "SP-01": "Kestrel Moor Partners",
    "SP-02": "Carrow Lane Capital",
    "SP-03": "Halloran Brook Capital",
    "SP-04": "Wyndcliffe Equity Partners",
    "SP-05": "Brackenmoor Capital",
    "SP-06": "Ostrander Vale Partners",
}
# (company_id, sponsor, valid_from, valid_to). Westbrook changes sponsor on 2026-01-15 (secondary buyout).
SPONSOR_OWNERSHIP = [
    ("PC-001", "SP-01", date(2021, 6, 1), None),
    ("PC-002", "SP-01", date(2021, 9, 15), None),
    ("PC-008", "SP-01", date(2022, 3, 1), None),
    ("PC-004", "SP-04", date(2021, 4, 1), date(2026, 1, 14)),
    ("PC-004", "SP-01", date(2026, 1, 15), None),
    ("PC-003", "SP-02", date(2021, 10, 5), None),
    ("PC-013", "SP-02", date(2022, 5, 1), None),
    ("PC-009", "SP-02", date(2020, 7, 1), None),
    ("PC-006", "SP-03", date(2021, 2, 1), None),
    ("PC-007", "SP-03", date(2022, 1, 10), None),
    ("PC-010", "SP-03", date(2021, 11, 1), None),
    ("PC-012", "SP-04", date(2021, 8, 1), None),
    ("PC-005", "SP-05", date(2020, 12, 1), None),
    ("PC-011", "SP-05", date(2022, 2, 1), None),
    ("PC-014", "SP-06", date(2022, 7, 15), None),
]

DECOY = {"entity_id": "LE-9001", "legal_name": "Redfield Industrial Supply Co.", "sector": "Industrial Distribution", "cusip6": "75663W"}

# Ironshore hold share of each borrower's unitranche / revolver (deterministic per borrower).
HOLD = {cid: 0.30 + (int(cid[-2:]) * 7 % 26) / 100 for cid, *_ in COMPANIES}

# Delayed-draw term loans: commitment and funded balance per as_of_date (USD M), per the loan admin.
DDTL = {
    "PC-001": (20.0, [10.0, 10.0, 10.0, 10.0]),
    "PC-002": (25.0, [0.0, 5.0, 5.0, 17.5]),   # 12.5 draw on 2026-03-27: booked by admin, missing in IBOR
    "PC-003": (40.0, [0.0, 0.0, 18.0, 40.0]),  # 18.0 draw on 2025-12-19: admin first reported 0, restated 2026-02-10
}

# Public credit held in the public funds (Charles River IBOR). price per as_of_date.
PUBLIC_FUNDS = {
    "CR-201": "Ironshore High Yield Fund",
    "CR-202": "Ironshore Floating Rate Fund",
    "CR-203": "Ironshore Multi-Sector Income Fund",
}


@dataclass
class PublicIssue:
    company_id: str | None
    cr_issuer_name: str
    lei: str | None
    cusip: str | None
    loanx_id: str | None
    instrument: str
    seniority: str
    coupon: str
    maturity: date
    holdings: dict  # account -> par (USD M)
    prices: list    # per AS_OF


ENT_LEI = {cid: lei(i + 1) for i, (cid, *_) in enumerate(COMPANIES)}
SPONSOR_LEI = {sid: lei(100 + i) for i, sid in enumerate(SPONSORS)}
DECOY_LEI = lei(900)

PUBLIC = [
    PublicIssue("PC-001", "ALDERMOOR TURBINE SVCS INC", ENT_LEI["PC-001"], "01449KAB3", None, "Corporate Bond", "Senior Secured",
                "9.250% 2029", date(2029, 6, 15), {"CR-201": 22.0, "CR-203": 9.0}, [101.25, 100.50, 100.75, 94.25]),
    PublicIssue("PC-002", "REDFIELD INDL SVCS HLDGS LLC", None, "75663RAC1", None, "Corporate Bond", "Senior Unsecured",
                "8.500% 2030", date(2030, 3, 1), {"CR-201": 18.0, "CR-203": 6.0}, [100.25, 97.50, 96.00, 91.50]),
    PublicIssue("PC-003", "RIDGEMARK FIBER NETWORKS LLC", ENT_LEI["PC-003"], "76611FAA7", None, "Corporate Bond", "Senior Secured",
                "7.875% 2031", date(2031, 10, 1), {"CR-201": 27.0, "CR-203": 11.0}, [99.50, 98.75, 97.00, 86.25]),
    PublicIssue("PC-004", "WESTBROOK PWR COMPONENTS", None, "96124PAD5", None, "Corporate Bond", "Senior Unsecured",
                "6.750% 2032", date(2032, 4, 15), {"CR-201": 14.0}, [101.00, 101.50, 102.00, 102.25]),
    PublicIssue("PC-005", "HALVORSEN R F SYS INC", None, None, "LX219044", "Syndicated Term Loan B", "First Lien",
                "S+375 2030", date(2030, 12, 1), {"CR-202": 16.0}, [99.875, 100.00, 100.125, 100.25]),
    PublicIssue("PC-006", "KESSINGTON LINE SVCS LLC", None, None, "LX221187", "Syndicated Term Loan B", "First Lien",
                "S+350 2030", date(2030, 8, 15), {"CR-202": 21.0}, [100.00, 100.125, 100.25, 100.375]),
    PublicIssue(None, "REDFIELD INDL SUPPLY CO", DECOY_LEI, "75663WAA9", None, "Corporate Bond", "Senior Unsecured",
                "7.125% 2028", date(2028, 9, 1), {"CR-201": 12.0}, [99.00, 99.25, 99.50, 99.75]),
]

# How each source spells the borrower (State Street loan admin), and whether it sends the LEI.
ADMIN_NAME = {
    "PC-001": "Aldermoor Turbine Services Inc", "PC-002": "Redfield Industrial Services Holdings LLC",
    "PC-003": "Ridgemark Fiber Networks LLC", "PC-004": "Westbrook Power Components Corp",
    "PC-005": "Halvorsen RF Systems Inc", "PC-006": "Kessington Line Services LLC",
    "PC-007": "Brightwater Grid Engineering LLC", "PC-008": "Corvane Circuits Inc",
    "PC-009": "Tessaly IT Partners LLC", "PC-010": "Marlow Solar Constructors LLC",
    "PC-011": "Veridane Health Data Inc", "PC-012": "Clearfork Water Operations LLC",
    "PC-013": "Prairieline Fiber LLC", "PC-014": "Bayridge Turnaround Services Inc",
}
ADMIN_WITHOUT_LEI = {"PC-008"}  # resolved by normalised name instead


def biz_days_after(d: date, n: int) -> date:
    out = d
    while n:
        out += timedelta(days=1)
        if out.weekday() < 5:
            n -= 1
    return out


def fund_code(fund_name: str) -> str:
    return {"Ironshore Capital Partners Fund II": "SS-002", "Ironshore Capital Partners Fund III": "SS-003", "Ironshore Capital Partners Fund IV": "SS-004"}[fund_name]


# ── Builders ────────────────────────────────────────────────────────────────────────────────────
def legal_entities() -> pd.DataFrame:
    rec = ts(2026, 1, 2)
    rows = []
    for cid, name, sector, fund in COMPANIES:
        rows.append(dict(entity_id=f"LE-{cid[-3:]}", legal_name=LEGAL_NAME[cid], short_name=name, entity_type="Borrower",
                         lei=ENT_LEI[cid], cusip6=CUSIP6.get(cid), pm_company_id=cid, sector=sector, country="US",
                         status="Active", recorded_at=rec))
    for sid, sname in SPONSORS.items():
        rows.append(dict(entity_id=f"LE-{sid}", legal_name=f"{sname}, L.P.", short_name=sname, entity_type="Sponsor",
                         lei=SPONSOR_LEI[sid], cusip6=None, pm_company_id=None, sector="Private Equity", country="US",
                         status="Active", recorded_at=rec))
    rows.append(dict(entity_id=DECOY["entity_id"], legal_name=DECOY["legal_name"], short_name="Redfield Industrial Supply",
                     entity_type="Issuer", lei=DECOY_LEI, cusip6=DECOY["cusip6"], pm_company_id=None, sector=DECOY["sector"],
                     country="US", status="Active", recorded_at=rec))
    return pd.DataFrame(rows)


def entity_relationships() -> pd.DataFrame:
    rows = []
    for i, (cid, sid, vf, vt) in enumerate(SPONSOR_OWNERSHIP):
        rows.append(dict(relationship_id=f"REL-{i + 1:03d}", child_entity_id=f"LE-{cid[-3:]}", parent_entity_id=f"LE-{sid}",
                         relationship_type="SPONSOR_CONTROL", ownership_pct=1.0 if sid != "SP-06" else 0.82,
                         valid_from=vf, valid_to=vt, recorded_at=ts(vf.year, vf.month, vf.day) if vt is None else ts(2026, 1, 15)))
    return pd.DataFrame(rows)


def admin_records() -> pd.DataFrame:
    """State Street loan admin: one row per facility per delivery. Restatements are new rows with a later delivered_at."""
    rows = []
    for cid, name, sector, fund in COMPANIES:
        h = HOLD[cid]
        k0 = KPI[(cid, AS_OF[0].isoformat())]
        tl0 = round(h * (k0["total_debt"] - k0["revolver_drawn"]) * 0.55, 1)
        rcf_commit = round(h * k0["revolver_capacity"], 1)
        facilities = [("TL", "Unitranche Term Loan", "First Lien", round(tl0 * 1.0, 1)), ("RCF", "Revolving Credit Facility", "First Lien", rcf_commit)]
        if cid in DDTL:
            facilities.append(("DDTL", "Delayed Draw Term Loan", "First Lien", DDTL[cid][0]))
        for qi, d in enumerate(AS_OF):
            k = KPI[(cid, d.isoformat())]
            delivered = datetime.combine(biz_days_after(d, 6 + int(cid[-1]) % 3), datetime.min.time(), UTC) + timedelta(hours=7)
            if fund == "Ironshore Capital Partners Fund IV" and d == AS_OF[3]:
                delivered = ts(2026, 5, 12, 7)  # late delivery: after the Q1 2026 report was published
            for code, ftype, sen, commit in facilities:
                if code == "TL":
                    funded = commit = round(tl0 * (1 - 0.0025 * qi), 2)  # term loan: fully funded, amortising
                elif code == "RCF":
                    funded = round(min(rcf_commit, h * k["revolver_drawn"]), 2)
                else:
                    funded = DDTL[cid][1][qi]
                rec = dict(facility_id=f"FAC-{cid[-3:]}-{code}", admin_borrower_id=f"SSB-{int(cid[-3:]) * 37:05d}",
                           borrower_name=ADMIN_NAME[cid], borrower_lei=None if cid in ADMIN_WITHOUT_LEI else ENT_LEI[cid],
                           fund_code=fund_code(fund), fund_name=fund, facility_type=ftype, seniority=sen, currency="USD",
                           commitment_usd_m=commit, funded_usd_m=funded, undrawn_usd_m=round(commit - funded, 2),
                           spread_bps=525 + int(cid[-2:]) * 5, as_of_date=d, delivered_at=delivered,
                           record_version=1, restatement_reason=None)
                if cid == "PC-003" and code == "DDTL" and d == AS_OF[2]:
                    rows.append({**rec, "funded_usd_m": 0.0, "undrawn_usd_m": commit})  # as first delivered
                    rec = {**rec, "delivered_at": ts(2026, 2, 10, 15), "record_version": 2,
                           "restatement_reason": "Draw of 18.0 on 2025-12-19 omitted from original delivery; corrected by agent notice"}
                rows.append(rec)
    return pd.DataFrame(rows)


def credit_positions() -> pd.DataFrame:
    """Charles River IBOR. Public issues in the public funds; private loans booked in the private credit funds."""
    rows = []
    for d_i, d in enumerate(AS_OF):
        for p in PUBLIC:
            for acct, par in p.holdings.items():
                px = p.prices[d_i]
                rows.append(dict(position_id=f"CRP-{acct}-{(p.cusip or p.loanx_id)}-{d:%Y%m%d}", account_code=acct,
                                 account_name=PUBLIC_FUNDS[acct], book="Public", cr_issuer_name=p.cr_issuer_name,
                                 issuer_lei=p.lei, cusip=p.cusip, loanx_id=p.loanx_id, facility_id=None,
                                 instrument_type=p.instrument, seniority=p.seniority, coupon_desc=p.coupon, maturity_date=p.maturity,
                                 par_usd_m=par, price=px, market_value_usd_m=round(par * px / 100, 3),
                                 commitment_usd_m=None, funded_usd_m=None, as_of_date=d, position_source="IBOR"))
    adm = admin_records()
    final = adm.sort_values("delivered_at").groupby(["facility_id", "as_of_date"]).tail(1)
    for _, r in final.iterrows():
        funded = r.funded_usd_m
        if r.facility_id == "FAC-002-DDTL" and r.as_of_date == AS_OF[3]:
            funded = 5.0  # 12.5 draw on 2026-03-27 not yet booked in Charles River
        if r.facility_id == "FAC-006-RCF" and r.as_of_date == AS_OF[3]:
            funded = round(funded + 0.35, 2)  # paydown received by admin on 2026-03-31, booked in IBOR on 2026-04-01
        cid = "PC-" + r.facility_id.split("-")[1]
        rows.append(dict(position_id=f"CRP-{r.fund_code.replace('SS', 'CR')}-{r.facility_id}-{r.as_of_date:%Y%m%d}",
                         account_code=r.fund_code.replace("SS", "CR"), account_name=r.fund_name, book="Private",
                         cr_issuer_name=LEGAL_NAME[cid].upper().replace(",", "").replace(".", ""), issuer_lei=ENT_LEI[cid],
                         cusip=None, loanx_id=None, facility_id=r.facility_id, instrument_type=r.facility_type,
                         seniority=r.seniority, coupon_desc=f"S+{int(r.spread_bps)}", maturity_date=date(2029 + int(cid[-1]) % 3, 6, 30),
                         par_usd_m=funded, price=100.0, market_value_usd_m=funded, commitment_usd_m=r.commitment_usd_m,
                         funded_usd_m=funded, as_of_date=r.as_of_date, position_source="IBOR"))
    return pd.DataFrame(rows)


def as_known(adm: pd.DataFrame, pos: pd.DataFrame, as_of: date, known_at: datetime) -> dict:
    """Same rule as the gold TVF credit_exposure_as_known: latest admin delivery known at known_at, carried
    forward from the prior quarter when the current one has not arrived yet."""
    k = adm[(adm.delivered_at <= known_at) & (adm.as_of_date <= as_of)]
    k = k.sort_values(["as_of_date", "delivered_at"]).groupby("facility_id").tail(1)
    pub = pos[(pos.book == "Public") & (pos.as_of_date == as_of)]
    return dict(public_mv=round(pub.market_value_usd_m.sum(), 3), private_funded=round(k.funded_usd_m.sum(), 3),
                private_undrawn=round(k.undrawn_usd_m.sum(), 3), stale_facilities=int((k.as_of_date < as_of).sum()))


def report_register(adm, pos) -> pd.DataFrame:
    reports = [("RPT-2025Q3-TCE", AS_OF[1], ts(2025, 10, 31, 17)), ("RPT-2025Q4-TCE", AS_OF[2], ts(2026, 1, 30, 17)),
               ("RPT-2026Q1-TCE", AS_OF[3], ts(2026, 4, 30, 17))]
    rows = []
    for rid, d, pub in reports:
        f = as_known(adm, pos, d, pub)
        rows.append(dict(report_id=rid, report_name=f"Total Credit Exposure: {'Q' + str((d.month - 1) // 3 + 1)} {d.year}",
                         audience="Investment Committee", as_of_date=d, published_at=pub, published_by="Credit Risk Reporting",
                         public_mv_usd_m=f["public_mv"], private_funded_usd_m=f["private_funded"],
                         private_undrawn_usd_m=f["private_undrawn"],
                         total_funded_usd_m=round(f["public_mv"] + f["private_funded"], 3), stale_facilities=f["stale_facilities"]))
    return pd.DataFrame(rows)


def concentration_limits() -> pd.DataFrame:
    return pd.DataFrame([
        dict(rule_id="CRL-BORR-01", scope="BORROWER", description="Single borrower funded exposure across public and private books",
             limit_usd_m=110.0, warning_pct=0.85, effective_from=date(2025, 1, 1)),
        dict(rule_id="CRL-SPON-01", scope="SPONSOR", description="Aggregate funded exposure to borrowers controlled by one sponsor",
             limit_usd_m=230.0, warning_pct=0.85, effective_from=date(2025, 1, 1)),
    ])


def amendments() -> pd.DataFrame:
    return pd.DataFrame([
        dict(amendment_id="AMD-003-02", entity_id="LE-003", company_id="PC-003", agreement="Credit Agreement dated 2021-10-05",
             amendment_name="Amendment No. 2", executed_date=date(2026, 5, 4), effective_for_periods_from=date(2026, 6, 30),
             covenant_name="Maximum Total Leverage", old_threshold=5.25, new_threshold=6.50,
             summary="Covenant reset to 6.50x stepping down to 5.75x by Q2 2027; sponsor equity cure of 15.0 received. Prior test periods unchanged."),
        dict(amendment_id="AMD-002-01", entity_id="LE-002", company_id="PC-002", agreement="Credit Agreement dated 2021-09-15",
             amendment_name="Amendment No. 1", executed_date=date(2026, 5, 20), effective_for_periods_from=date(2026, 6, 30),
             covenant_name="Minimum Interest Coverage", old_threshold=2.50, new_threshold=2.00,
             summary="Interest coverage holiday through Q4 2026 in exchange for 50 bps fee and tighter reporting. Prior test periods unchanged."),
    ])


def recon_break_reviews() -> pd.DataFrame:
    """Investment Operations break log. One row per break raised, opened after the administrator delivery that revealed it;
    the pipeline joins it to the computed breaks."""
    return pd.DataFrame([
        dict(break_id="BRK-2026Q1-001", facility_id="FAC-002-DDTL", as_of_date=AS_OF[3], opened_at=ts(2026, 4, 10, 14, 30),
             assigned_to="Private Credit Operations", review_status="In review", resolved_at=None,
             resolution_note="Agent notice for the 12.5 draw on 2026-03-27 received by State Street; Charles River booking requested from the desk."),
        dict(break_id="BRK-2026Q1-002", facility_id="FAC-006-RCF", as_of_date=AS_OF[3], opened_at=ts(2026, 4, 8, 14, 30),
             assigned_to="Investment Operations", review_status="Resolved", resolved_at=ts(2026, 4, 10, 16, 5),
             resolution_note="Paydown received by the administrator on 2026-03-31 and booked in IBOR on 2026-04-01. Timing only; no restatement."),
    ])


def entity_match_decisions() -> pd.DataFrame:
    """EDM steward decisions on every match that did not come from an LEI. Pending rows are the review queue."""
    steward = "EDM data steward"
    return pd.DataFrame([
        dict(decision_id="EMD-0001", source_system="Charles River IBOR", source_ref="75663RAC1", candidate_entity_id="LE-002",
             decision="Confirmed", reviewer=steward, decided_at=ts(2026, 1, 20, 11),
             note="CUSIP issuer prefix 75663R is Redfield Industrial Services Holdings. 75663W (Redfield Industrial Supply Co.) is a different issuer and LEI."),
        dict(decision_id="EMD-0002", source_system="Charles River IBOR", source_ref="96124PAD5", candidate_entity_id="LE-004",
             decision="Confirmed", reviewer=steward, decided_at=ts(2026, 1, 20, 11, 20),
             note="Issuer prefix 96124P registered to Westbrook Power Components Corp. LEI requested from the vendor."),
        dict(decision_id="EMD-0003", source_system="Charles River IBOR", source_ref="LX219044", candidate_entity_id="LE-005",
             decision="Confirmed", reviewer=steward, decided_at=ts(2026, 1, 21, 9, 45),
             note="LoanX LX219044 borrower confirmed against the credit agreement as Halvorsen RF Systems, Inc."),
        dict(decision_id="EMD-0004", source_system="Charles River IBOR", source_ref="LX221187", candidate_entity_id="LE-006",
             decision="Confirmed", reviewer=steward, decided_at=ts(2026, 1, 21, 10, 5),
             note="LoanX LX221187 borrower confirmed against the credit agreement as Kessington Line Services, LLC."),
        dict(decision_id="EMD-0005", source_system="State Street loan admin", source_ref="SSB-00296", candidate_entity_id="LE-008",
             decision="Pending", reviewer=None, decided_at=None,
             note="Administrator sends no LEI for Corvane Circuits; name match only. Awaiting LEI confirmation from State Street onboarding."),
    ])


def save(df: pd.DataFrame, name: str):
    os.makedirs(os.path.join(OUT, name), exist_ok=True)
    for c in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[c]) or (df[c].dtype == object and df[c].map(lambda v: isinstance(v, datetime)).any()):
            df[c] = pd.to_datetime(df[c], utc=True)
    path = os.path.join(OUT, name, f"{name}.parquet")
    df.to_parquet(path, engine="pyarrow", index=False, coerce_timestamps="us", allow_truncated_timestamps=True)
    print(f"  {name}: {len(df)} rows")


def main():
    adm, pos = admin_records(), credit_positions()
    reg = report_register(adm, pos)
    save(legal_entities(), "edm_legal_entities")
    save(entity_relationships(), "edm_entity_relationships")
    save(pos, "charles_river_credit_positions")
    save(adm, "state_street_loan_admin")
    save(concentration_limits(), "charles_river_concentration_limits")
    save(reg, "reporting_report_register")
    save(amendments(), "edm_credit_agreement_amendments")
    save(recon_break_reviews(), "ops_recon_break_reviews")
    save(entity_match_decisions(), "edm_entity_match_decisions")
    print(reg[["report_id", "public_mv_usd_m", "private_funded_usd_m", "total_funded_usd_m", "stale_facilities"]].to_string(index=False))
    # Sizing aid for concentration limits: funded exposure per borrower / sponsor at the latest date (current knowledge).
    now = datetime(2026, 11, 9, tzinfo=UTC)
    for d in AS_OF[2:]:
        k = adm[(adm.delivered_at <= now) & (adm.as_of_date == d)].sort_values("delivered_at").groupby("facility_id").tail(1)
        priv = k.assign(cid="PC-" + k.facility_id.str.split("-").str[1]).groupby("cid").funded_usd_m.sum()
        pub = pos[(pos.book == "Public") & (pos.as_of_date == d)].copy()
        pub["cid"] = pub.cr_issuer_name.map({p.cr_issuer_name: p.company_id for p in PUBLIC})
        tot = priv.add(pub.groupby("cid").market_value_usd_m.sum(), fill_value=0).sort_values(ascending=False)
        spon = {cid: s for cid, s, vf, vt in SPONSOR_OWNERSHIP if vf <= d and (vt is None or vt >= d)}
        print(d, "top borrowers:", tot.head(4).round(1).to_dict())
        print(d, "sponsors:", tot.groupby(tot.index.map(spon)).sum().round(1).sort_values(ascending=False).to_dict())


if __name__ == "__main__":
    main()
