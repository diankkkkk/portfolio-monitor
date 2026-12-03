"""Vendor Data Feed: ingest real public market data and simulate licensed vendor feeds around it.

Real (fetched every run, raw files kept in the landing volume):
  SEC EDGAR N-PORT holdings of three public funds (FUNDS below: high yield, municipal, equity),
  S&P 500 constituents by proxy (the N-PORT holdings of an S&P 500 index ETF), US Treasury par curve,
  ICE BofA OAS and total-return indices (via FRED), public fund NAVs and US equity
  closes (Yahoo chart API), GLEIF LEI records, OpenFIGI identifier mapping.
Simulated (deterministic, anchored on the real data):
  ICE/IDC, Bloomberg BVAL, LSEG, PricingDirect, Markit loan, broker quotes; S&P, Moody's,
  Fitch ratings; index constituents; an AAA municipal scale; feed delivery history; price challenges.
Derived (rules over the real sources): the security master (every field of every security with its source,
  logic, status and last change), its attribute conflicts and its audit trail.

Runs as a serverless Python task. Writes bank_pmt.portfolio_monitor.vf_{bronze,silver,gold}_<table>.
"""

import datetime as dt
import difflib
import hashlib
import io
import json
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from pyspark.sql import SparkSession

spark = SparkSession.builder.getOrCreate()

CAT = "bank_pmt"
B, S, G = (f"{CAT}.portfolio_monitor.vf_{x}_" for x in ("bronze", "silver", "gold"))
LAND = f"/Volumes/{CAT}/portfolio_monitor/vf_landing"
UA = "Databricks field demo george.theodosopoulos@databricks.com"
ET_TZ = ZoneInfo("America/New_York")
NOW_UTC = dt.datetime.now(dt.timezone.utc)
NOW_ET = NOW_UTC.astimezone(ET_TZ)
TODAY = NOW_ET.date()
# The books are the latest public N-PORT filings of real funds, used as realistic stand-in portfolios.
# They are not Ironshore funds. `series` is the EDGAR series id (one registrant can hold several series).
# `anchor`: a fixed income fund, whose bonds are priced from the filing price forward, so these funds share one filing
# period (ANCHOR). An equity fund is priced at real exchange closes, keeps its own latest filing and adds equities only.
FUNDS = [
    dict(ticker="AHITX", series="S000009230", tax_exempt=False, anchor=True, benchmark=None),   # American High-Income Trust (Capital Group)
    dict(ticker="FHIGX", series="S000007131", tax_exempt=True, anchor=True, benchmark=None),    # Fidelity Municipal Income Fund
    dict(ticker="AMRMX", series="S000008999", tax_exempt=False, anchor=False, benchmark="S&P 500"),  # American Mutual Fund (Capital Group)
]
# S&P's constituent file is licensed. The holdings an S&P 500 index ETF files with the SEC are public and carry weights.
SP500_PROXY = dict(series="S000004310", index="S&P 500", label="S&P 500 (ETF proxy)")  # iShares Core S&P 500 ETF
INDEX_LEVELS = {"^GSPC": "S&P 500"}
TAX_EXEMPT_FUNDS = {f["ticker"] for f in FUNDS if f["tax_exempt"]}
# NAVs on the market strip: the three books first, then other public bond funds for context.
FUND_TICKERS = ["AHITX", "FHIGX", "AMRMX", "ABNDX", "MIAQX", "CWBFX", "AIBAX", "BFIAX"]
FRED_SERIES = {
    "BAMLC0A0CM": "ICE BofA US Corporate OAS", "BAMLC0A1CAAA": "ICE BofA AAA OAS",
    "BAMLC0A2CAA": "ICE BofA AA OAS", "BAMLC0A3CA": "ICE BofA A OAS", "BAMLC0A4CBBB": "ICE BofA BBB OAS",
    "BAMLH0A0HYM2": "ICE BofA US High Yield OAS", "BAMLH0A1HYBB": "ICE BofA BB OAS",
    "BAMLH0A2HYB": "ICE BofA B OAS", "BAMLH0A3HYC": "ICE BofA CCC & Lower OAS",
    "BAMLCC0A0CMTRIV": "ICE BofA US Corporate Total Return Index",
    "BAMLHYH0A0HYM2TRIV": "ICE BofA US High Yield Total Return Index",
}
run_log: list[dict] = []

spark.sql(f"CREATE VOLUME IF NOT EXISTS {CAT}.portfolio_monitor.vf_landing")


# ── helpers ─────────────────────────────────────────────────────────────

def seed(*parts) -> int:
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:8], 16)


def rng(*parts) -> np.random.Generator:
    return np.random.default_rng(seed(*parts))


def has(v) -> bool:
    """False for None, NaN and the empty string."""
    return v is not None and not (isinstance(v, float) and np.isnan(v)) and v != ""


def fetch(feed: str, url: str, name: str, data: bytes | None = None, headers: dict | None = None) -> bytes:
    """GET/POST with retries; keeps the raw payload in the landing volume and logs the run."""
    hdrs = {"User-Agent": UA, "Accept": "*/*", **(headers or {})}
    t0, err, body, status = time.time(), None, b"", None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=hdrs), timeout=60) as r:
                body, status = r.read(), r.status
            err = None
            break
        except Exception as e:  # noqa: BLE001 - logged into the run log
            err, status = str(e)[:300], getattr(e, "code", None)
            time.sleep(2 * (attempt + 1))
    if body:
        path = f"{LAND}/{feed}/{TODAY.isoformat()}"
        import os
        os.makedirs(path, exist_ok=True)
        with open(f"{path}/{name}", "wb") as f:
            f.write(body)
    run_log.append(dict(feed_id=feed, run_ts=NOW_UTC, url=url[:400], http_status=status, bytes=len(body),
                        seconds=round(time.time() - t0, 2), error=err, file_name=name))
    if err:
        raise RuntimeError(f"{feed}: {err}")
    return body


def save(df: pd.DataFrame, table: str, mode: str = "overwrite"):
    df = df.copy()
    for c in df.columns:
        if df[c].dtype != object:
            continue
        vals = [v for v in df[c] if v is not None and not (isinstance(v, float) and np.isnan(v)) and v is not pd.NaT]
        if not vals:
            df[c] = df[c].astype("string")
        elif all(isinstance(v, (pd.Timestamp, dt.datetime)) for v in vals):
            df[c] = pd.to_datetime(df[c])
        elif all(isinstance(v, bool) for v in vals):
            df[c] = df[c].astype("boolean")
        elif all(isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, bool) for v in vals):
            df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
        elif all(isinstance(v, dt.date) for v in vals):
            df[c] = df[c].map(lambda v: v if isinstance(v, dt.date) else None)
        else:
            df[c] = df[c].map(lambda v: None if v is None or (isinstance(v, float) and np.isnan(v)) else str(v))
    # an empty frame (a first run's audit trail) has nothing to infer types from: write its columns as strings
    sdf = spark.createDataFrame(df) if len(df) else spark.createDataFrame([], ", ".join(f"`{c}` STRING" for c in df.columns))
    w = sdf.write.mode(mode)
    if mode == "overwrite":
        w = w.option("overwriteSchema", "true")
    w.saveAsTable(table)
    print(f"wrote {table}: {len(df)} rows")


def et_ts(d: dt.date, hhmm: float) -> pd.Timestamp:
    """ET wall-clock (fractional hours, may exceed 24) on business day d -> naive UTC timestamp."""
    base = dt.datetime.combine(d, dt.time(0, 0), tzinfo=ET_TZ) + dt.timedelta(hours=hhmm)
    return pd.Timestamp(base.astimezone(dt.timezone.utc).replace(tzinfo=None))


# ── 1. real: SEC N-PORT holdings ────────────────────────────────────────

def strip(tag: str) -> str:
    return tag.split("}", 1)[-1]


def parse_nport(xml_bytes: bytes, accession: str, filing_date: str) -> tuple[pd.DataFrame, dict]:
    root = ET.fromstring(xml_bytes)
    for el in root.iter():
        el.tag = strip(el.tag)
    gen = root.find(".//genInfo")
    fund = root.find(".//fundInfo")
    meta = dict(accession=accession, filing_date=filing_date, series_name=root.findtext(".//seriesName"),
                series_id=gen.findtext("seriesId"), period_date=gen.findtext("repPdDate"),
                net_assets=float(fund.findtext("netAssets") or 0), reg_lei=gen.findtext("regLei"))
    rows = []
    for s in root.iter("invstOrSec"):
        ids = s.find("identifiers")
        isin = ids.find("isin").get("value") if ids is not None and ids.find("isin") is not None else None
        other = ids.find("other").get("value") if ids is not None and ids.find("other") is not None else None
        ac = s.findtext("assetCat") or (s.find("assetConditional").get("assetCat") if s.find("assetConditional") is not None else None)
        ic = s.findtext("issuerCat") or (s.find("issuerConditional").get("issuerCat") if s.find("issuerConditional") is not None else None)
        d = s.find("debtSec")
        lei = (s.findtext("lei") or "").strip()
        rows.append(dict(
            accession=accession, period_date=meta["period_date"], issuer_name=s.findtext("name"),
            lei=lei if len(lei) == 20 else None, title=s.findtext("title"),  # the filing writes N/A when there is none
            cusip=s.findtext("cusip"), isin=isin, other_id=other,
            balance=float(s.findtext("balance") or 0), units=s.findtext("units"),
            currency=s.findtext("curCd") or (s.find("currencyConditional").get("curCd") if s.find("currencyConditional") is not None else None),
            value_usd=float(s.findtext("valUSD") or 0), pct_nav=float(s.findtext("pctVal") or 0),
            asset_cat=ac, issuer_cat=ic, country=s.findtext("invCountry"),
            restricted=s.findtext("isRestrictedSec"), fair_value_level=s.findtext("fairValLevel"),
            maturity_date=d.findtext("maturityDt") if d is not None else None,
            coupon_kind=d.findtext("couponKind") if d is not None else None,
            coupon=float(d.findtext("annualizedRt")) if d is not None and d.findtext("annualizedRt") else None,
            is_default=d.findtext("isDefault") if d is not None else None,
        ))
    return pd.DataFrame(rows), meta


def series_filings(series_id: str, feed: str = "sec_nport") -> tuple[str, list[tuple[str, str]]]:
    """(registrant CIK, [(accession, filing date)]) of a fund series' N-PORT filings, newest first."""
    root = ET.fromstring(fetch(feed, "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany"
                               f"&CIK={series_id}&type=NPORT-P&dateb=&owner=include&count=10&output=atom", f"{series_id}_filings.xml"))
    for el in root.iter():
        el.tag = strip(el.tag)
    return root.findtext(".//cik"), [(e.findtext(".//accession-number"), e.findtext(".//filing-date")) for e in root.iter("entry")]


def fetch_filing(fund: dict, cik: str, acc: str, fdate: str, feed: str = "sec_nport") -> tuple[pd.DataFrame, dict]:
    xml = fetch(feed, f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/primary_doc.xml", f"{acc}.xml")
    df, meta = parse_nport(xml, acc, fdate)
    if meta["series_id"] != fund["series"]:
        raise RuntimeError(f"{feed}: {acc} is series {meta['series_id']}, expected {fund['series']}")
    df["fund_ticker"] = meta["fund_ticker"] = fund.get("ticker")
    time.sleep(0.3)
    return df, meta


# Per fund: the latest filing and the one before it.
filings: dict[str, list[tuple[pd.DataFrame, dict]]] = {}
listings: dict[str, tuple[str, list[tuple[str, str]]]] = {}
for f in FUNDS:
    cik, listing = listings[f["ticker"]] = series_filings(f["series"])
    filings[f["ticker"]] = [fetch_filing(f, cik, acc, fdate) for acc, fdate in listing[:2]]
# The fixed income books are anchored on the same period. One that has already filed a later period steps back a filing.
ANCHOR = min(dt.date.fromisoformat(filings[f["ticker"]][0][1]["period_date"]) for f in FUNDS if f["anchor"])
for f in FUNDS:
    got = filings[f["ticker"]]
    if f["anchor"] and dt.date.fromisoformat(got[0][1]["period_date"]) > ANCHOR:
        cik, listing = listings[f["ticker"]]
        filings[f["ticker"]] = [got[1], fetch_filing(f, cik, *listing[2])]
filing_meta = [m for got in filings.values() for _, m in got]
BOOK_META = {tk: got[0][1] for tk, got in filings.items()}   # the filing each fund's book comes from
ANCHOR_FUNDS = {f["ticker"] for f in FUNDS if f["anchor"]}
raw_holdings = pd.concat([df for got in filings.values() for df, _ in got], ignore_index=True)
save(raw_holdings, f"{B}sec_nport_holdings")
save(pd.DataFrame(filing_meta), f"{B}sec_nport_filings")
def series_title(name: str) -> str:
    """A series name as filed, in title case when the filer wrote it in capitals (AMERICAN HIGH INCOME TRUST)."""
    return re.sub(r"\bInc$", "Inc.", name.title()) if name.isupper() else name


FUND_NAME = {tk: series_title(got[0][1]["series_name"]) for tk, got in filings.items()}


def sec_id(r) -> str:
    """CUSIP, else ISIN, else an internal id. Keys are read by label: `r.isin` on a row is the pandas method, not the column."""
    if r["cusip"] and r["cusip"] != "000000000" and len(r["cusip"]) == 9:
        return r["cusip"]
    if isinstance(r["isin"], str) and r["isin"]:
        return r["isin"]
    return "XX" + hashlib.sha1(f"{r['issuer_name']}|{r['title']}|{r['other_id']}".encode()).hexdigest()[:9].upper()


def fund_book(df: pd.DataFrame) -> pd.DataFrame:
    """One row per security of one fund's filing."""
    df = df.copy()
    df["security_id"] = df.apply(sec_id, axis=1)
    return df.groupby("security_id", as_index=False).agg({**{c: "first" for c in df.columns if c not in ("security_id", "balance", "value_usd", "pct_nav")},
                                                          "balance": "sum", "value_usd": "sum", "pct_nav": "sum"})


# fh: fund x security (positions). h: one row per security across the funds (the issue-level book), first fund first.
fh = pd.concat([fund_book(filings[f["ticker"]][0][0]) for f in FUNDS], ignore_index=True)
h = fh.groupby("security_id", as_index=False, sort=False).agg({**{c: "first" for c in fh.columns if c not in ("security_id", "balance", "value_usd", "pct_nav")},
                                                              "balance": "sum", "value_usd": "sum", "pct_nav": "max"})
h["funds"] = h["security_id"].map(fh.groupby("security_id")["fund_ticker"].agg(",".join))
prev = pd.concat([fund_book(filings[f["ticker"]][1][0]) for f in FUNDS], ignore_index=True)

# Benchmark constituents by proxy: the latest N-PORT of an S&P 500 index ETF (common stock lines, weight = % of net assets).
_cik, _listing = series_filings(SP500_PROXY["series"], "index_sp500_const")
_idx, index_meta = fetch_filing(SP500_PROXY, _cik, *_listing[0], feed="index_sp500_const")
index_const = _idx[_idx["asset_cat"] == "EC"].sort_values("pct_nav", ascending=False).reset_index(drop=True)
index_const["filed_id"] = index_const.apply(sec_id, axis=1)

# ── 2. real: Treasury curve, FRED ICE BofA, Yahoo NAV/equities ──────────

tsy_frames = []
for yr in sorted({ANCHOR.year, TODAY.year}):
    body = fetch("treasury_curve", "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
                 f"daily-treasury-rates.csv/{yr}/all?type=daily_treasury_yield_curve&_format=csv", f"par_curve_{yr}.csv")
    tsy_frames.append(pd.read_csv(io.BytesIO(body)))
tsy = pd.concat(tsy_frames, ignore_index=True)
tsy["date"] = pd.to_datetime(tsy["Date"]).dt.date
TENORS = {"1 Mo": 1 / 12, "1.5 Month": 1.5 / 12, "2 Mo": 2 / 12, "3 Mo": 0.25, "4 Mo": 4 / 12, "6 Mo": 0.5, "1 Yr": 1,
          "2 Yr": 2, "3 Yr": 3, "5 Yr": 5, "7 Yr": 7, "10 Yr": 10, "20 Yr": 20, "30 Yr": 30}
tsy_long = tsy.melt(id_vars=["date"], value_vars=[c for c in TENORS if c in tsy.columns], var_name="tenor", value_name="yield_pct").dropna()
tsy_long["tenor_years"] = tsy_long["tenor"].map(TENORS)
save(tsy_long.sort_values(["date", "tenor_years"]), f"{B}treasury_par_curve")

fred_body = fetch("fred_ice_bofa", "https://fred.stlouisfed.org/graph/fredgraph.csv?id=" + ",".join(FRED_SERIES), "ice_bofa.csv")
fred = pd.read_csv(io.BytesIO(fred_body), na_values=["."])
fred["date"] = pd.to_datetime(fred.iloc[:, 0]).dt.date
fred_long = fred.melt(id_vars=["date"], value_vars=list(FRED_SERIES), var_name="series_id", value_name="value").dropna()
fred_long["series_name"] = fred_long["series_id"].map(FRED_SERIES)
save(fred_long, f"{B}fred_ice_bofa")

# ── 3. real: GLEIF + OpenFIGI (OpenFIGI cached between runs) ────────────

def gleif_batches(leis: list[str], tag: str, include: bool) -> list[dict]:
    """GLEIF LEI records, 100 per request. With `include`, each record carries its direct and ultimate accounting
    consolidation parent: a parent LEI, or the reason the entity reports none (a reporting exception)."""
    rows = []
    for i in range(0, len(leis), 100):
        params = {"filter[lei]": ",".join(leis[i:i + 100]), "page[size]": 100}
        if include:
            params["include"] = "direct-parent,ultimate-parent"
        js = json.loads(fetch("gleif_lei", "https://api.gleif.org/api/v1/lei-records?" + urllib.parse.urlencode(params),
                              f"{tag}_{i // 100:02d}.json", headers={"Accept": "application/vnd.api+json"}))
        why = {x["id"]: x["attributes"].get("reason") for x in js.get("included", []) if x["type"] == "reporting-exceptions"}
        for rec in js.get("data", []):
            a, e = rec["attributes"], rec["attributes"]["entity"]
            row = dict(lei=rec["id"], legal_name=e["legalName"]["name"], entity_status=e.get("status"),
                       registration_status=a["registration"].get("status"),
                       next_renewal=(a["registration"].get("nextRenewalDate") or "")[:10] or None,
                       last_update=(a["registration"].get("lastUpdateDate") or "")[:10] or None,
                       initial_registration=(a["registration"].get("initialRegistrationDate") or "")[:10] or None,
                       corroboration=a["registration"].get("corroborationLevel"), legal_country=e["legalAddress"].get("country"),
                       hq_country=(e.get("headquartersAddress") or {}).get("country"), jurisdiction=e.get("jurisdiction"),
                       legal_form=(e.get("legalForm") or {}).get("id"), entity_category=e.get("category"),
                       entity_created=(e.get("creationDate") or "")[:10] or None,
                       managing_lou=a["registration"].get("managingLou"), role="held" if include else "parent")
            for k in ("direct", "ultimate"):
                link = (rec["relationships"].get(f"{k}-parent") or {}).get("data") if include else None
                row[f"{k}_parent_lei"] = link["id"] if link and link["type"] == "lei-records" else None
                row[f"{k}_parent_exception"] = why.get(link["id"]) if link and link["type"] == "reporting-exceptions" else None
            rows.append(row)
    return rows


leis = sorted({x for x in h["lei"].dropna() if len(x) == 20} | {m["reg_lei"] for m in filing_meta if m["reg_lei"]})
gleif_rows = gleif_batches(leis, "lei_batch", include=True)
# the parents' own records, for their names and countries
parents = sorted({r[f"{k}_parent_lei"] for r in gleif_rows for k in ("direct", "ultimate") if r[f"{k}_parent_lei"]} - set(leis))
gleif_rows += gleif_batches(parents, "lei_parent_batch", include=False)
gleif = pd.DataFrame(gleif_rows)
save(gleif, f"{B}gleif_lei_records")
gleif_parents = gleif[gleif["role"] == "parent"].drop_duplicates("lei")
gleif = gleif[gleif["role"] == "held"].drop_duplicates("lei").reset_index(drop=True)

try:
    figi_cache = spark.table(f"{B}openfigi_mapping").toPandas()
except Exception:  # first run
    figi_cache = pd.DataFrame(columns=["security_id", "id_type", "figi", "figi_ticker", "exch_code", "security_type", "market_sector", "figi_name", "matched"])
if "mapped_on" not in figi_cache.columns:  # mappings cached before the date was recorded
    figi_cache["mapped_on"] = None
todo = pd.concat([h[["security_id"]], index_const[["filed_id"]].rename(columns={"filed_id": "security_id"})]).drop_duplicates("security_id")
todo = todo[~todo["security_id"].isin(figi_cache["security_id"])]
sid = todo["security_id"].astype(str)
todo = todo[sid.str.len().isin([9, 12]).to_numpy()]  # ids made up for holdings without a CUSIP or ISIN are 11 characters
new_figi = []
jobs = [(r.security_id, "ID_CUSIP" if len(r.security_id) == 9 else "ID_ISIN") for r in todo.itertuples()]
for i in range(0, len(jobs), 10):
    chunk = jobs[i:i + 10]
    payload = json.dumps([{"idType": t, "idValue": v} for v, t in chunk]).encode()
    try:
        res = json.loads(fetch("openfigi", "https://api.openfigi.com/v3/mapping", f"mapping_{i // 10:03d}.json", data=payload,
                               headers={"Content-Type": "application/json"}))
    except RuntimeError:
        time.sleep(30)
        continue
    for (v, t), r in zip(chunk, res):
        data = r.get("data") or []
        pick = next((d for d in data if d.get("exchCode") == "US"), data[0] if data else None)
        new_figi.append(dict(security_id=v, id_type=t, figi=pick and pick.get("figi"), figi_ticker=pick and pick.get("ticker"),
                             exch_code=pick and pick.get("exchCode"), security_type=pick and pick.get("securityType"),
                             market_sector=pick and pick.get("marketSector"), figi_name=pick and pick.get("name"),
                             matched=bool(pick), mapped_on=TODAY))
    time.sleep(2.6)  # anonymous limit: 25 requests / minute
figi = pd.concat([figi_cache, pd.DataFrame(new_figi)], ignore_index=True).drop_duplicates("security_id", keep="last")
figi["mapped_on"] = [d.date() if isinstance(d, pd.Timestamp) else d for d in pd.to_datetime(figi["mapped_on"], errors="coerce")]
figi["mapped_on"] = figi["mapped_on"].map(lambda d: None if pd.isna(d) else d)
save(figi, f"{B}openfigi_mapping")

h = h.merge(figi[["security_id", "figi", "figi_ticker", "figi_name", "exch_code", "security_type", "market_sector", "matched", "mapped_on"]],
            on="security_id", how="left")

eq_tickers = sorted({r.figi_ticker for r in h.itertuples() if r.asset_cat in ("EC", "EP") and r.exch_code == "US" and r.figi_ticker})
yahoo_rows = []
for tk in FUND_TICKERS + list(INDEX_LEVELS) + eq_tickers:
    try:
        js = json.loads(fetch("yahoo_prices", f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(tk)}?range=1y&interval=1d",
                              f"{tk.lstrip('^')}.json", headers={"User-Agent": "Mozilla/5.0"}))
    except RuntimeError:
        continue
    res = (js.get("chart", {}).get("result") or [None])[0]
    if not res or not res.get("timestamp"):
        continue
    q = res["indicators"]["quote"][0]
    adj = (res["indicators"].get("adjclose") or [{}])[0].get("adjclose") or q["close"]
    for ts, c, a in zip(res["timestamp"], q["close"], adj):
        if c is None:
            continue
        yahoo_rows.append(dict(ticker=tk, kind="fund_nav" if tk in FUND_TICKERS else "index_level" if tk in INDEX_LEVELS else "equity_close",
                               name=INDEX_LEVELS.get(tk) or res["meta"].get("longName") or tk, date=dt.datetime.fromtimestamp(ts, ET_TZ).date(),
                               close=float(c), adj_close=float(a) if a is not None else float(c)))
    time.sleep(0.2)
yahoo = pd.DataFrame(yahoo_rows)
save(yahoo, f"{B}yahoo_prices")

# ── 4. calendar + market drivers ────────────────────────────────────────

tsy_dates = sorted(d for d in tsy["date"].unique() if d >= ANCHOR)
days = list(tsy_dates)
# Evaluated prices for today only exist once the vendors have delivered (SLAs 16:15 to 19:00 ET). The 07:30 run
# therefore prices through the prior business day; the 21:30 run adds today. The delivery calendar always
# includes today so the watchlist can show today's files as pending.
if TODAY.weekday() < 5 and TODAY not in days and NOW_ET.hour >= 19:
    days.append(TODAY)  # today's curve may not be published yet; vendors still deliver
days = sorted(days)
deliv_days = days + ([TODAY] if TODAY.weekday() < 5 and TODAY not in days else [])
D = len(days)
tsy_w = tsy.set_index("date")[[c for c in TENORS if c in tsy.columns]].sort_index().ffill()
tsy_w = tsy_w.reindex(sorted(set(tsy_w.index) | set(days))).ffill()
tenor_x = np.array([TENORS[c] for c in tsy_w.columns])
fred_w = fred.set_index("date")[list(FRED_SERIES)].sort_index()
fred_w = fred_w.reindex(sorted(set(fred_w.index) | set(days))).ffill()


def tsy_at(d, years):
    return np.interp(years, tenor_x, tsy_w.loc[d].values.astype(float))


BUCKET_SERIES = {"AAA": "BAMLC0A1CAAA", "AA": "BAMLC0A2CAA", "A": "BAMLC0A3CA", "BBB": "BAMLC0A4CBBB",
                 "BB": "BAMLH0A1HYBB", "B": "BAMLH0A2HYB", "CCC": "BAMLH0A3HYC"}
oas = {b: np.array([fred_w.loc[d, s] for d in days], dtype=float) for b, s in BUCKET_SERIES.items()}
oas["D"] = oas["CCC"] * 0
oas["AGY"] = oas["AA"]

# Simulated AAA municipal scale (no licensed scale is used): an illustrative muni / Treasury yield ratio per tenor
# applied to the real Treasury par curve, plus a small mean-reverting daily move of its own.
MUNI_RATIO = {1: 0.62, 2: 0.63, 5: 0.66, 10: 0.72, 20: 0.86, 30: 0.90}
MUNI_TENORS = np.array(list(MUNI_RATIO), dtype=float)
MUNI_SPREAD = {"AAA": 0.0, "AA": 0.3, "A": 0.7, "BBB": 1.3, "BB": 2.4, "B": 3.4, "CCC": 5.0}  # illustrative, pct over the scale
MUNI_SPREAD_BETA = 0.5  # illustrative: muni credit spreads move half as much as the same corporate rating bucket
_g, _walk = rng("muni_scale"), [0.0]
for _ in days[1:]:
    _walk.append(0.97 * _walk[-1] + float(_g.normal(0, 0.012)))
muni_scale = {d: np.array([MUNI_RATIO[int(t)] * float(tsy_at(d, t)) for t in MUNI_TENORS]) + w for d, w in zip(days, _walk)}


def muni_at(d, years):
    return np.interp(years, MUNI_TENORS, muni_scale[max(d, days[0])])


muni_long = pd.DataFrame([dict(date=d, tenor=f"{int(t)} Yr", tenor_years=float(t), yield_pct=round(float(muni_scale[d][k]), 3),
                               ust_yield_pct=round(float(tsy_at(d, t)), 3),
                               ratio_pct=round(100 * float(muni_scale[d][k]) / float(tsy_at(d, t)), 1))
                          for d in days for k, t in enumerate(MUNI_TENORS)])

# ── 5. securities: model inputs + simulated ratings ─────────────────────

SP = ["AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-", "BB+", "BB", "BB-", "B+", "B", "B-", "CCC+", "CCC", "CCC-", "CC", "C", "D"]
MOODY = ["Aaa", "Aa1", "Aa2", "Aa3", "A1", "A2", "A3", "Baa1", "Baa2", "Baa3", "Ba1", "Ba2", "Ba3", "B1", "B2", "B3", "Caa1", "Caa2", "Caa3", "Ca", "C", "C"]
# Approximate public sovereign ratings (S&P notch index into SP), so the demo does not show e.g. Argentina at AAA.
SOVEREIGN_NOTCH = {"ARGENTINA": 17, "SALVADOR": 15, "COLOMBIA": 10, "CORDOBA": 17, "BUENOS AIRES": 17, "CHUBUT": 17,
                   "ENTRE RIOS": 17, "BENIN": 12, "DRC": 15, "BOLIVIA": 17, "HAZINE": 12, "TURKIYE": 12, "ISTANBUL": 13,
                   "PANAMA": 9, "ROMANIA": 9, "MONTENEGRO": 12, "SURINAME": 15, "TRINIDAD": 9, "UZBEKISTAN": 11}
BUCKET_MID = {"AAA": 0, "AA": 2, "A": 5, "BBB": 8, "BB": 11, "B": 14, "CCC": 17, "D": 21}


def bucket_of(notch: int) -> str:
    if notch <= 0:
        return "AAA"
    for b, lo, hi in (("AA", 1, 3), ("A", 4, 6), ("BBB", 7, 9), ("BB", 10, 12), ("B", 13, 15), ("CCC", 16, 20)):
        if lo <= notch <= hi:
            return b
    return "D"


# The priced book: vendor-evaluated categories in USD. Repurchase agreements, derivatives and short-term vehicles are
# left out, and so are non-USD holdings: the filing reports their value in USD and there is no FX feed to price them.
PRICED_CATS = {"DBT", "ABS-MBS", "ABS-O", "ABS-CBDO", "LON", "SN", "EC", "EP"}
# A bond is priced forward from its filing price, so it must come from a fund on the anchor period.
on_anchor = h["funds"].map(lambda f: bool(ANCHOR_FUNDS & set(f.split(",")))) | h["asset_cat"].isin(["EC", "EP"])
sec = h[h["asset_cat"].isin(PRICED_CATS) & (h["currency"] == "USD") & (h["balance"] > 0) & (h["value_usd"] > 0) & on_anchor].copy().reset_index(drop=True)
sec["is_equity"] = sec["asset_cat"].isin(["EC", "EP"])
sec["anchor_price"] = np.where(sec["is_equity"], sec["value_usd"] / sec["balance"], sec["value_usd"] / sec["balance"] * 100)
sec = sec[(sec["is_equity"]) | sec["anchor_price"].between(0.5, 200)].reset_index(drop=True)
mat = pd.to_datetime(sec["maturity_date"], errors="coerce")
sec["years_to_mat"] = ((mat - pd.Timestamp(ANCHOR)).dt.days / 365.25).clip(lower=0.1).fillna(5.0)
sec["is_float"] = sec["coupon_kind"].isin(["Floating", "Variable"]) | sec["asset_cat"].isin(["LON", "ABS-CBDO"])
# Tax-exempt municipals are priced off the AAA municipal scale. Municipal issuers held only by the taxable fund are
# taxable municipals, which trade off Treasuries like corporates.
sec["is_muni"] = (sec["issuer_cat"] == "MUN") & sec["funds"].map(lambda f: bool(TAX_EXEMPT_FUNDS & set(f.split(","))))
# Premium municipals are valued to an assumed 10-year call, as most carry one.
sec["eff_term"] = np.where(sec["is_muni"] & (sec["anchor_price"] > 100), sec["years_to_mat"].clip(upper=10.0), sec["years_to_mat"])
# Duration term of a securitized bond (illustrative assumptions, no prepayment model): a mortgage pool pays down well before its
# legal final maturity, so its term is a weighted average life of a quarter of the maturity plus 6 months; other ABS (mostly
# whole-business deals) are taken to their anticipated repayment date, assumed at most 7 years. Yield and ratings keep eff_term.
sec["dur_term"] = np.select([sec["asset_cat"] == "ABS-MBS", sec["asset_cat"] == "ABS-O"],
                            [np.minimum(sec["eff_term"], 0.25 * sec["eff_term"] + 0.5), sec["eff_term"].clip(upper=7.0)], sec["eff_term"])

notches, buckets, dur_rate, dur_spread, ytm_est = [], [], [], [], []
for r in sec.itertuples():
    if r.is_equity:
        notches.append(None); buckets.append(None); dur_rate.append(0.0); dur_spread.append(0.0); ytm_est.append(None)
        continue
    T, P, c = r.eff_term, r.anchor_price, (r.coupon if has(r.coupon) else 0)
    y = (c + (100 - P) / max(T, 0.5)) / ((100 + P) / 2) * 100  # approximate yield to maturity (or assumed call), pct
    y_shown = y if 0.5 <= y <= 40 and r.is_default != "Y" else None  # outside the band the estimate means nothing
    y = float(np.clip(y, 0.5, 40))
    spread = y - float(muni_at(ANCHOR, T) if r.is_muni else tsy_at(ANCHOR, T))
    issuer_up = (r.issuer_name or "").upper()
    sov = next((v for k, v in SOVEREIGN_NOTCH.items() if k in issuer_up), None) if r.issuer_cat in ("NUSS", "RF") else None
    if r.is_default == "Y":
        n = 21
    elif r.issuer_cat in ("USGSE", "USGA") or r.asset_cat == "ABS-MBS" or "UMBS" in issuer_up:
        n = 1  # agency: AA+ / Aaa, identical for every holding
    elif sov is not None:
        n = sov
    elif r.is_float and r.asset_cat in ("LON", "ABS-CBDO"):
        n = int(np.clip(13 + rng("notch", r.security_id).integers(-2, 2), 9, 16))  # loans / CLO tranches: mostly B
    elif r.is_muni:
        best = min(MUNI_SPREAD, key=lambda b: abs(MUNI_SPREAD[b] - spread))
        n = int(np.clip(BUCKET_MID[best] + rng("notch", r.security_id).integers(-1, 2), 0, 20))
    else:
        best = min(BUCKET_SERIES, key=lambda b: abs(oas[b][0] - spread))
        n = int(np.clip(BUCKET_MID[best] + rng("notch", r.security_id).integers(-1, 2), 0, 20))
    yy, Td = y / 100 / 2, r.dur_term
    mod_d = (1 - (1 + yy) ** (-2 * Td)) / (yy * 2) if yy > 0 else Td
    if r.is_float:
        dr, ds = 0.25, min(T, 4.0) if r.asset_cat != "LON" else min(T, 2.5)
    else:
        dr = ds = mod_d
    if n == 21:
        dr = ds = 0.0
    notches.append(n); buckets.append("AGY" if n == 1 and r.asset_cat == "ABS-MBS" else bucket_of(n))
    dur_rate.append(dr); dur_spread.append(ds); ytm_est.append(None if y_shown is None else round(y_shown, 3))

# A rating belongs to the issuer first: issues of one corporate issuer sit within a notch of its median (seniority).
# Without this the spread at each bond's filing price would put one issuer at A on one bond and BB on another.
# Securitized tranches, municipal conduits (one LEI, many obligors), agencies, sovereigns and defaults keep their own.
_ikey = sec["lei"].where(sec["lei"].map(has), sec["issuer_name"].fillna("").str.upper())
_anchor = ~sec["is_equity"] & ~sec["asset_cat"].str.startswith("ABS") & ~sec["is_muni"] & (sec["issuer_cat"] == "CORP")
_n = pd.Series(notches, index=sec.index, dtype="float")
_ok = _anchor & _n.notna() & (_n < 21) & (_n != 1)
_med = _n[_ok].groupby(_ikey[_ok]).transform("median").round()
notches = [int(np.clip(n, m - 1, m + 1)) if j in _med.index else n for j, (n, m) in enumerate(zip(notches, _med.reindex(sec.index)))]
buckets = [b if n is None or j not in _med.index else bucket_of(n) for j, (b, n) in enumerate(zip(buckets, notches))]
sec["sp_notch"] = pd.to_numeric(pd.Series(notches, dtype="object"), errors="coerce")
sec["bucket"], sec["dur_rate"], sec["dur_spread"], sec["ytm_est"] = buckets, dur_rate, dur_spread, ytm_est
sec["is_hy"] = sec["sp_notch"].fillna(0) >= 10


def liq_class(r) -> str:
    if r.is_equity:
        return "EQUITY"
    if r.fair_value_level == "3":
        return "L3"
    if r.is_muni:
        return "MUNI_HY" if r.is_hy else "MUNI"
    if r.asset_cat == "LON":
        return "LOAN"
    if r.asset_cat.startswith("ABS"):
        return "SECURITIZED"
    if (r.sp_notch or 0) >= 16:
        return "DISTRESSED"
    return "HY" if r.is_hy else "IG"


sec["liq_class"] = sec.apply(liq_class, axis=1)
TOL = {"IG": 0.75, "HY": 1.5, "DISTRESSED": 3.0, "L3": 3.0, "LOAN": 1.0, "SECURITIZED": 0.75, "EQUITY": 0.01, "MUNI": 0.75, "MUNI_HY": 1.5}
NOISE = {"IG": 0.12, "HY": 0.3, "DISTRESSED": 0.9, "L3": 1.6, "LOAN": 0.25, "SECURITIZED": 0.15, "EQUITY": 0.0005, "MUNI": 0.15, "MUNI_HY": 0.35}
IDIO = {"IG": 0.04, "HY": 0.12, "DISTRESSED": 0.45, "L3": 0.3, "LOAN": 0.06, "SECURITIZED": 0.05, "EQUITY": 0.0, "MUNI": 0.03, "MUNI_HY": 0.1}
sec["tolerance"] = sec["liq_class"].map(TOL)
N = len(sec)

# rating actions (simulated, coupled to price shocks)
actions = []
hy_corp = sec[(~sec["is_equity"]) & sec["sp_notch"].between(8, 18) & (sec["issuer_cat"] == "CORP")]
issuers = hy_corp.drop_duplicates("issuer_name")
pick = issuers.sample(n=min(16, len(issuers)), random_state=7)
for k, r in enumerate(pick.itertuples()):
    g = rng("action", r.issuer_name)
    day_idx = int(g.integers(5, max(6, D - 1)))
    down = g.random() < 0.7
    steps = int(g.integers(1, 3))
    agency = ["S&P", "Moody's", "Fitch"][k % 3]
    actions.append(dict(issuer_name=r.issuer_name, lei=r.lei, agency=agency, action_date=days[day_idx],
                        day_idx=day_idx, notch_change=steps if down else -steps,
                        action="DOWNGRADE" if down else "UPGRADE",
                        price_shock=-float(g.uniform(1.5, 5.5)) * steps if down else float(g.uniform(0.5, 2.0)) * steps))
actions_df = pd.DataFrame(actions)


def agency_offsets(sid):
    g = rng("agency", sid)
    return int(g.choice([-1, 0, 0, 0, 1])), int(g.choice([-1, 0, 0, 1, 1])), bool(g.random() < 0.22)


# ── 6. true price paths ─────────────────────────────────────────────────

true_px = np.zeros((D, N))
has_close = np.zeros(N, dtype=bool)  # an equity with a real exchange close; the others are unlisted (private shares, LP units)
eq_px = yahoo[yahoo["kind"] == "equity_close"].pivot_table(index="date", columns="ticker", values="close")
eq_px = eq_px.reindex(sorted(set(eq_px.index) | set(days))).ffill()
spx = fred_w["BAMLCC0A0CMTRIV"]  # fallback driver for equities without a real close
for j, r in enumerate(sec.itertuples()):
    if r.is_equity:
        if r.figi_ticker in eq_px.columns and not np.isnan(eq_px.loc[days[0], r.figi_ticker]):
            true_px[:, j] = [eq_px.loc[d, r.figi_ticker] for d in days]
            has_close[j] = True
        else:
            g = rng("eqwalk", r.security_id)
            true_px[:, j] = r.anchor_price * np.exp(np.cumsum(np.r_[0, g.normal(0, 0.012, D - 1)]))
        continue
    T = r.eff_term
    b = r.bucket or "B"
    d_oas = oas[b] - oas[b][0]
    if r.is_muni:  # base curve = AAA municipal scale; credit spread follows the corporate bucket at a fraction
        d_tsy = np.array([muni_at(d, T) for d in days]) - muni_at(ANCHOR, T)
        d_oas = d_oas * MUNI_SPREAD_BETA
    else:
        d_tsy = np.array([tsy_at(d, T) for d in days]) - tsy_at(ANCHOR, T)
    g = rng("idio", r.security_id)
    walk = np.cumsum(np.r_[0, g.normal(0, IDIO[r.liq_class], D - 1)])
    px = r.anchor_price * (1 - (r.dur_rate * d_tsy + r.dur_spread * d_oas) / 100) + walk
    if r.is_default != "Y":  # a defaulted bond trades on recovery, not toward par
        px += np.linspace(0, (100 - r.anchor_price) * min(1, (D / 252) / max(T, 0.5)), D)  # pull to par
    hit = actions_df[actions_df["issuer_name"] == r.issuer_name] if len(actions_df) else actions_df
    for a in hit.itertuples():
        px[a.day_idx:] += a.price_shock
    if r.asset_cat == "LON":
        px = np.minimum(px, 101.0)
    true_px[:, j] = np.maximum(px, 0.25)

# ── 7. vendor simulation with challenges (sequential over days) ─────────

VENDORS = {
    "ICE": dict(name="ICE Data Services (IDC) Evaluated Pricing", sla=16.75),
    "BVAL": dict(name="Bloomberg BVAL", sla=17.5),
    "LSEG": dict(name="LSEG (Refinitiv) Evaluated Pricing", sla=18.0),
    "PDIR": dict(name="PricingDirect", sla=19.0),
    "MARKIT": dict(name="S&P Global Markit Loan Pricing", sla=18.0),
    "LPC": dict(name="LSEG LPC Loan Pricing", sla=18.5),
    "BROKER": dict(name="Dealer broker quotes", sla=17.0),
    "EXCH": dict(name="Exchange closing prices", sla=16.25),
}
VKEYS = list(VENDORS)
V = len(VKEYS)


def vendor_plan(r):
    """(hierarchy, coverage probability per vendor)"""
    lc = r.liq_class
    if lc == "EQUITY" and not has_close[r.Index]:  # unlisted: no exchange close, dealer quotes and an evaluation
        return ["BROKER", "BVAL"], {"BROKER": 1.0, "BVAL": 0.6}
    if lc == "EQUITY":
        return ["EXCH", "BVAL"], {"EXCH": 1.0, "BVAL": 0.97}
    if lc == "LOAN":
        return ["MARKIT", "LPC"], {"MARKIT": 0.97, "LPC": 0.8}
    if lc == "L3":
        return ["BROKER", "ICE"], {"BROKER": 0.9, "ICE": 0.5}
    if lc == "SECURITIZED":
        return ["ICE", "PDIR", "BVAL"], {"ICE": 0.97, "PDIR": 0.85, "BVAL": 0.8}
    if lc in ("MUNI", "MUNI_HY"):
        cov = {"ICE": 0.99, "BVAL": 0.95, "PDIR": 0.6 if lc == "MUNI" else 0.35}
        return (["BVAL", "ICE", "PDIR"] if rng("primary", r.security_id).random() < 0.3 else ["ICE", "BVAL", "PDIR"]), cov
    cov = {"ICE": 0.99, "BVAL": 0.97, "LSEG": 0.82, "PDIR": 0.7 if lc == "IG" else 0.45}
    # Hierarchy is set per sector by the pricing committee; about a third of credits are BVAL-primary.
    if rng("primary", r.security_id).random() < 0.33:
        return ["BVAL", "ICE", "LSEG", "PDIR"], cov
    return ["ICE", "BVAL", "LSEG", "PDIR"], cov


cover = np.zeros((N, V), dtype=bool)
hier = []
for j, r in enumerate(sec.itertuples()):
    order, cov = vendor_plan(r)
    hier.append(order)
    for v, p in cov.items():
        cover[j, VKEYS.index(v)] = rng("cov", r.security_id, v).random() < p
    cover[j, VKEYS.index(order[0])] = True
sec["primary_vendor"] = [o[0] for o in hier]
sec["vendor_hierarchy"] = [">".join(o) for o in hier]

noise_scale = sec["liq_class"].map(NOISE).values * np.where(sec["is_equity"], true_px[0], 1.0)
tol_abs = sec["tolerance"].values * np.where(sec["is_equity"], true_px[0], 1.0)
bias = np.zeros((N, V))
for j in range(N):
    for k in range(V):
        bias[j, k] = rng("bias", j, k).normal(0, noise_scale[j] * 1.1)

# feed incidents relative to the last business day
last = D - 1
INCIDENTS = [
    dict(feed_id="vendor_lseg", day=last - 4, kind="PARTIAL", detail="Partial file: 62% of expected rows, resend not received", frac=0.62),
    dict(feed_id="vendor_pdir", day=last - 2, kind="LATE", detail="File landed 21:47 ET against 19:00 SLA", late_h=2.8),
    dict(feed_id="vendor_ice", day=last - 9, kind="SCHEMA_DRIFT", detail="New column ICE_LIQUIDITY_SCORE added to EOD layout; parser mapped it, no data loss"),
    dict(feed_id="vendor_bval", day=last - 7, kind="STALE_BLOCK", detail="30 high-yield prices repeated for 4 days (BVAL fallback to prior evaluation)", length=4, count=30),
    dict(feed_id="vendor_markit", day=last - 15, kind="MISSING", detail="No file: SFTP host migration cutover; resent next morning 07:12 ET"),
    dict(feed_id="rating_moodys", day=last - 1, kind="LATE", detail="Daily ratings file landed 08:41 ET against 06:00 SLA", late_h=2.7),
    dict(feed_id="index_icebofa_const", day=None, kind="LATE", detail="Month-end rebalance constituent file landed 23:55 ET against 20:00 SLA", late_h=3.9),
]
month_ends = [i for i in range(D - 1) if days[i].month != days[i + 1].month]
if month_ends:
    INCIDENTS[-1]["day"] = month_ends[-1]
INCIDENTS = [x for x in INCIDENTS if x["day"] is not None and 0 <= x["day"] < D]
inc_by = {(x["feed_id"], x["day"]): x for x in INCIDENTS}
FEED_OF_VENDOR = {"ICE": "vendor_ice", "BVAL": "vendor_bval", "LSEG": "vendor_lseg", "PDIR": "vendor_pdir",
                  "MARKIT": "vendor_markit", "LPC": "vendor_lpc", "BROKER": "vendor_broker", "EXCH": "vendor_exch"}

bval_k = VKEYS.index("BVAL")
stale_block = set()
bv = [x for x in INCIDENTS if x["kind"] == "STALE_BLOCK"]
if bv:
    hy_idx = [j for j in range(N) if sec.at[j, "liq_class"] in ("HY", "DISTRESSED") and cover[j, bval_k]]
    chosen = rng("staleblock").choice(hy_idx, size=min(bv[0]["count"], len(hy_idx)), replace=False)
    stale_block = {(int(j), d) for j in chosen for d in range(bv[0]["day"], min(D, bv[0]["day"] + bv[0]["length"]))}

vp_rows, gold_rows, exc_rows, chal_rows = [], [], [], []
prev_v = np.full((N, V), np.nan)
stale_days = np.zeros((N, V), dtype=int)
stale_left = np.zeros((N, V), dtype=int)
shock = np.zeros((N, V))
shock_left = np.zeros((N, V), dtype=int)
open_chal: dict[tuple[int, int], dict] = {}
prev_gold = np.full(N, np.nan)
chal_seq = 0
STALE_P = {"ICE": 0.0004, "BVAL": 0.0012, "LSEG": 0.0025, "PDIR": 0.003, "MARKIT": 0.001, "LPC": 0.003, "BROKER": 0.004, "EXCH": 0.0}
JUMP_P = {"ICE": 0.0016, "BVAL": 0.0018, "LSEG": 0.002, "PDIR": 0.002, "MARKIT": 0.0015, "LPC": 0.002, "BROKER": 0.003, "EXCH": 0.0}

for i, d in enumerate(days):
    g = rng("day", d.isoformat())
    px = true_px[i][:, None] + bias + shock + g.normal(0, 1, (N, V)) * (noise_scale[:, None] * 0.35)
    present = cover.copy()
    for k, v in enumerate(VKEYS):
        inc = inc_by.get((FEED_OF_VENDOR[v], i))
        if inc and inc["kind"] == "MISSING":
            present[:, k] = False
        elif inc and inc["kind"] == "PARTIAL":
            drop = g.random(N) > inc["frac"]
            present[:, k] &= ~drop
        # new stale streaks / mispricing episodes
        start = (g.random(N) < STALE_P[v]) & (stale_left[:, k] == 0)
        stale_left[start, k] = g.integers(3, 9, start.sum())
        jump = (g.random(N) < JUMP_P[v]) & (shock_left[:, k] == 0)
        shock[jump, k] = g.choice([-1, 1], jump.sum()) * g.uniform(1.6, 4.0, jump.sum()) * tol_abs[jump]
        shock_left[jump, k] = g.integers(4, 12, jump.sum())
    for (j, dd) in stale_block:
        if dd == i:
            stale_left[j, bval_k] = max(stale_left[j, bval_k], 1)
    is_stale = (stale_left > 0) & ~np.isnan(prev_v) & present
    px = np.where(is_stale, prev_v, px)
    stale_days = np.where(is_stale, stale_days + 1, np.where(present, 0, stale_days))
    stale_left = np.maximum(stale_left - 1, 0)
    shock_left = np.maximum(shock_left - 1, 0)
    shock = np.where(shock_left == 0, 0.0, shock)
    px[:, VKEYS.index("EXCH")] = np.where(has_close, true_px[i], np.nan)  # exchange closes are the real Yahoo closes
    px = np.where(present, np.round(px, 4), np.nan)

    for j in range(N):
        r_hier = hier[j]
        vals = {v: px[j, VKEYS.index(v)] for v in r_hier if present[j, VKEYS.index(v)]}
        for v, p in vals.items():
            k = VKEYS.index(v)
            vp_rows.append((d, sec.at[j, "security_id"], v, float(p), int(stale_days[j, k])))
        cons = float(np.median(list(vals.values()))) if len(vals) >= 2 else (next(iter(vals.values())) if vals else np.nan)
        disp = float(np.max(list(vals.values())) - np.min(list(vals.values()))) if len(vals) >= 2 else 0.0
        prim = r_hier[0]
        pk = VKEYS.index(prim)
        status, method, src, gold = "OK", "PRIMARY", prim, np.nan
        issues = []
        if prim not in vals:
            issues.append("MISSING_PRIMARY")
        else:
            if stale_days[j, pk] >= 3:
                issues.append("STALE_PRICE")
            if len(vals) >= 2 and abs(vals[prim] - cons) > tol_abs[j]:
                if sec.at[j, "is_equity"]:  # exchange close is authoritative; flag the evaluated price instead
                    for v, p in vals.items():
                        if v != prim:
                            exc_rows.append((d, sec.at[j, "security_id"], v, "VENDOR_OUTLIER", float(p), float(vals[prim]),
                                             float(p - vals[prim]), "INFO"))
                else:
                    issues.append("TOLERANCE_BREAK")
        for v, p in vals.items():
            if v != prim and len(vals) >= 3 and abs(p - cons) > 2 * tol_abs[j]:
                exc_rows.append((d, sec.at[j, "security_id"], v, "VENDOR_OUTLIER", float(p), cons, float(p - cons), "INFO"))
        if not issues:
            gold = vals[prim]
        else:
            alt = next((v for v in r_hier[1:] if v in vals and stale_days[j, VKEYS.index(v)] < 3), None)
            if alt is not None:
                gold, method, src = vals[alt], "FALLBACK_SECONDARY", alt
            elif not np.isnan(prev_gold[j]):
                gold, method, src = prev_gold[j], "PRIOR_DAY", "GOLDEN"
            status = "EXCEPTION"
        if sec.at[j, "liq_class"] == "L3":
            method, src = "FAIR_VALUE_COMMITTEE", "PVC"
            gold = float(np.round(true_px[i, j] + rng("fvc", j).normal(0, tol_abs[j] * 0.3), 4))
        if not np.isnan(prev_gold[j]) and not np.isnan(gold):
            if sec.at[j, "is_equity"]:
                if abs(gold - prev_gold[j]) > 0.07 * prev_gold[j] and len(vals) >= 2 and disp <= tol_abs[j]:
                    exc_rows.append((d, sec.at[j, "security_id"], "GOLDEN", "LARGE_MOVE_CONFIRMED", float(gold), float(prev_gold[j]),
                                     float(gold - prev_gold[j]), "INFO"))
            elif abs(gold - prev_gold[j]) > 3 * tol_abs[j]:
                issues.append("DOD_MOVE")
                status = "EXCEPTION"
        for iss in issues:
            pv = vals.get(prim, np.nan)
            exc_rows.append((d, sec.at[j, "security_id"], prim if iss != "DOD_MOVE" else "GOLDEN", iss,
                             None if np.isnan(pv) else float(pv), cons, None if np.isnan(pv) else float(pv - cons),
                             "HIGH" if sec.at[j, "pct_nav"] > 0.2 else "MEDIUM"))
        # challenges against the primary vendor
        key = (j, pk)
        if ("TOLERANCE_BREAK" in issues or "STALE_PRICE" in issues) and key not in open_chal and sec.at[j, "liq_class"] != "L3":
            chal_seq += 1
            gg = rng("chal", chal_seq)
            u = gg.random()
            outcome = "PRICE_CHANGED" if u < 0.58 else ("PRICE_UPHELD" if u < 0.86 else "OVERRIDE_PVC")
            open_chal[key] = dict(challenge_id=f"PC-{d:%y%m}-{chal_seq:04d}", security_id=sec.at[j, "security_id"], vendor=prim,
                                  reason="TOLERANCE_BREAK" if "TOLERANCE_BREAK" in issues else "STALE_PRICE",
                                  opened_date=d, open_idx=i, vendor_price=float(vals.get(prim, np.nan)), consensus_price=cons,
                                  tolerance=float(tol_abs[j]), due_idx=i + int(gg.integers(1, 4)), outcome=outcome,
                                  market_value=float(sec.at[j, "value_usd"]))
        ch = open_chal.get(key)
        if ch and i >= ch["due_idx"]:
            ch.update(status="RESOLVED", resolved_date=d, days_open=i - ch["open_idx"],
                      vendor_response={"PRICE_CHANGED": "Vendor revised evaluation", "PRICE_UPHELD": "Vendor upheld price with trade support",
                                       "OVERRIDE_PVC": "Pricing committee override applied"}[ch["outcome"]])
            if ch["outcome"] == "PRICE_CHANGED":
                bias[j, pk] = 0.0
                shock[j, pk], shock_left[j, pk], stale_left[j, pk] = 0.0, 0, 0
            chal_rows.append(ch)
            del open_chal[key]
        gold_rows.append((d, sec.at[j, "security_id"], None if np.isnan(gold) else float(gold), src, method, cons, disp,
                          len(vals), float(tol_abs[j]), status, ",".join(issues) or None))
        if not np.isnan(gold):
            prev_gold[j] = gold
    prev_v = np.where(present, px, prev_v)

for ch in open_chal.values():
    ch.update(status="OPEN" if ch["due_idx"] > last else "VENDOR_REVIEW", resolved_date=None, days_open=last - ch["open_idx"],
              vendor_response="Awaiting vendor response" if ch["due_idx"] > last else "Vendor reviewing")
    ch["outcome"] = None
    chal_rows.append(ch)

vendor_prices = pd.DataFrame(vp_rows, columns=["as_of_date", "security_id", "vendor", "price", "stale_days"])
golden = pd.DataFrame(gold_rows, columns=["as_of_date", "security_id", "golden_price", "golden_source", "method", "consensus_price",
                                          "dispersion", "n_vendors", "tolerance", "status", "issues"])
exceptions = pd.DataFrame(exc_rows, columns=["as_of_date", "security_id", "vendor", "exception_type", "vendor_price", "consensus_price",
                                             "diff", "severity"])
challenges = pd.DataFrame(chal_rows).drop(columns=["open_idx", "due_idx"])

# ── 8. security master (silver) with ratings and index membership ───────

sp_now, md_now, ft_now = [], [], []
for r in sec.itertuples():
    if r.is_equity or r.sp_notch is None or (isinstance(r.sp_notch, float) and np.isnan(r.sp_notch)):
        sp_now.append(None); md_now.append(None); ft_now.append(None)
        continue
    base = int(r.sp_notch)
    if base == 1 and (r.asset_cat == "ABS-MBS" or r.issuer_cat in ("USGSE", "USGA") or "UMBS" in (r.issuer_name or "").upper()):
        sp_now.append("AA+"); md_now.append("Aaa"); ft_now.append("AA+")
        continue
    dm, df_, fitch_nr = agency_offsets(r.security_id)
    adj = {"S&P": 0, "Moody's": 0, "Fitch": 0}
    for a in actions_df[actions_df["issuer_name"] == r.issuer_name].itertuples() if len(actions_df) else []:
        adj[a.agency] += a.notch_change
    clip = lambda n: int(np.clip(n, 0, 21))
    sp_now.append(SP[clip(base + adj["S&P"])])
    md_now.append(MOODY[clip(base + dm + adj["Moody's"])])
    ft_now.append(None if (fitch_nr and base >= 10 and base < 21) else SP[clip(base + df_ + adj["Fitch"])])
sec["sp_rating"], sec["moodys_rating"], sec["fitch_rating"] = sp_now, md_now, ft_now


def is_ig_sp(x):
    return x is not None and x in SP[:10]


def is_ig_md(x):
    return x is not None and x in MOODY[:10]


sec["split_ig_hy"] = [(r.sp_rating is not None) and (len({is_ig_sp(r.sp_rating), is_ig_md(r.moodys_rating)} | ({is_ig_sp(r.fitch_rating)} if r.fitch_rating else set())) > 1)
                      for r in sec.itertuples()]
sec = sec.merge(gleif.rename(columns={"legal_name": "lei_legal_name", "last_update": "lei_last_update"})[
    ["lei", "lei_legal_name", "legal_country", "registration_status", "entity_status", "next_renewal", "lei_last_update"]], on="lei", how="left")


# Constituents are matched to the master by CUSIP, then by ISIN: some holdings are filed with an ISIN only. A share whose
# identifier changed between the ETF's filing and the fund's is not matched (the ticker of a retired CUSIP is not the
# live one). The ticker comes from the constituent's own FIGI record and is for display.
_by_cusip = {r.cusip: r.security_id for r in sec.itertuples() if has(r.cusip) and r.cusip != "000000000"}
_by_isin = {r.isin: r.security_id for r in sec.itertuples() if has(r.isin)}
_figi = figi.set_index("security_id")
index_const["ticker"] = [_figi.at[i, "figi_ticker"] if i in _figi.index and _figi.at[i, "exch_code"] == "US" else None for i in index_const["filed_id"]]
_match = [(_by_cusip[r.cusip], "CUSIP") if r.cusip in _by_cusip else (_by_isin[r.isin], "ISIN") if r.isin in _by_isin else (r.filed_id, None)
          for r in index_const.itertuples()]
index_const["security_id"], index_const["matched_on"] = [m[0] for m in _match], [m[1] for m in _match]
index_weight = index_const.groupby("security_id")["pct_nav"].sum().to_dict()


def index_member(r):
    if r.is_equity:
        return SP500_PROXY["label"] if r.security_id in index_weight else None
    if r.asset_cat == "LON":
        return "Morningstar LSTA US Leveraged Loan"
    if r.is_muni:
        if r.is_float or r.years_to_mat <= 1 or not r.sp_rating or r.sp_rating == "D":
            return None
        return "Bloomberg Municipal High Yield" if r.is_hy else "Bloomberg Municipal Bond"
    if r.issuer_cat == "CORP" and r.currency == "USD" and not r.is_float and r.years_to_mat > 1 and r.sp_rating and r.sp_rating != "D":
        return "ICE BofA US High Yield (H0A0)" if r.is_hy else "ICE BofA US Corporate (C0A0)"
    if r.asset_cat == "ABS-MBS" and r.issuer_cat == "USGSE":
        return "Bloomberg US MBS"
    return None


sec["index_membership"] = sec.apply(index_member, axis=1)


def display_ticker(r):
    if has(r.figi_ticker):
        return r.figi_ticker
    base = (r.issuer_name or "").upper().replace(",", "").split()
    root = (base[0][:6] if base else "UNK")
    if r.is_equity:
        return root
    md = pd.to_datetime(r.maturity_date, errors="coerce")
    return f"{root} {r.coupon if has(r.coupon) else 0:g} {md:%m/%d/%y}" if not pd.isna(md) else root


sec["display_ticker"] = sec.apply(display_ticker, axis=1)
master_cols = ["security_id", "display_ticker", "issuer_name", "title", "cusip", "isin", "lei", "lei_legal_name", "registration_status",
               "entity_status", "next_renewal", "figi", "matched", "funds", "asset_cat", "issuer_cat", "liq_class", "country", "currency",
               "fair_value_level", "restricted", "is_default", "coupon_kind", "coupon", "maturity_date", "years_to_mat", "balance", "units",
               "value_usd", "pct_nav", "anchor_price", "ytm_est", "dur_rate", "dur_spread", "sp_rating", "moodys_rating", "fitch_rating",
               "split_ig_hy", "index_membership", "primary_vendor", "vendor_hierarchy", "tolerance"]
master = sec[master_cols].rename(columns={"matched": "figi_matched", "value_usd": "nport_value_usd", "pct_nav": "nport_pct_nav",
                                          "anchor_price": "nport_price"})
master["nport_period"] = master["funds"].map(lambda f: dt.date.fromisoformat(BOOK_META[f.split(",")[0]]["period_date"]))
master["fund_name"] = master["funds"].map(lambda f: " / ".join(FUND_NAME[t] for t in f.split(",")))

# ── 8b. security master evidence: each source's value per attribute, and the golden value picked by rule ──

# Survivorship rules. The precedence orders are illustrative demo assumptions, not Ironshore's data policy.
SM_RULES = [
    # attribute, label, sources in order of precedence, how values are compared, why this order
    ("issuer_legal_name", "Issuer legal name", ["GLEIF", "SEC N-PORT"],
     "Closest of the names filed for the issuer, after removing case, punctuation and legal-form words",
     "The LEI record holds the registered legal name; without one, the name the filings use most for the issuer. "
     "A legal name registered in a non-Latin script falls back to the filing"),
    ("country", "Country", ["GLEIF", "SEC N-PORT"], "Same ISO country code",
     "Legal address on the LEI record, then the country reported in the filing"),
    ("asset_class", "Asset class", ["SEC N-PORT", "OpenFIGI"], "Same class after mapping both sources to one list",
     "The fund's own classification in its filing, then the FIGI market sector"),
    ("coupon_type", "Coupon type", ["OpenFIGI", "SEC N-PORT"], "Same type",
     "The FIGI ticker carries the terms (V = variable, F = floating); the filing reports the coupon in effect at period end"),
    ("coupon_rate", "Coupon rate", ["SEC N-PORT", "OpenFIGI"], "Within 0.01 of a percentage point",
     "The filing reports the rate to more decimals; the FIGI ticker is rounded"),
    ("maturity_date", "Maturity", ["OpenFIGI", "SEC N-PORT"], "Same date",
     "The FIGI ticker carries the legal maturity and marks perpetuals; the filing may report a call date instead. "
     "A maturity that has passed on a security not in default goes to review"),
    ("composite_rating", "Composite rating", ["S&P", "Moody's", "Fitch"], "Same notch on one scale",
     "The middle of three ratings, the lower of two: a common index convention. The agency ratings on this page are simulated"),
]
SM_SIMULATED = {"S&P", "Moody's", "Fitch"}
SM_NO_ORDER = {"composite_rating"}  # every source counts: none is taken over another
RUN_DATE = days[-1]


def precedence_text(attr: str, order: list[str]) -> str:
    return ", ".join(order) if attr in SM_NO_ORDER else " > ".join(order)


LEGAL_FORM = {"INC", "INCORPORATED", "CORP", "CORPORATION", "CO", "COMPANY", "LLC", "LTD", "LIMITED", "PLC", "LP", "SA", "NV", "AG", "THE", "OF"}
COUPON_KIND = {"None": "Zero coupon"}  # N-PORT couponKind is Fixed, Floating, Variable or None (no coupon)
FIGI_TERMS = re.compile(r"\s(?P<kind>[VF]?)(?P<cpn>\d+(?:\.\d+)?)\s+(?P<mat>\d{2}/\d{2}/\d{2,4}|PERP)\b")


def norm_name(x: str) -> str:
    return " ".join(t for t in re.sub(r"[^A-Z0-9 ]", " ", x.upper().replace("&", " AND ")).split() if t not in LEGAL_FORM)


def name_similarity(a: str, b: str) -> float:
    na, nb = norm_name(a), norm_name(b)
    if na == nb or (min(len(na), len(nb)) >= 6 and (na.startswith(nb) or nb.startswith(na))):
        return 1.0
    return difflib.SequenceMatcher(None, na, nb).ratio()


# The issuer of a security: its LEI when the filing reports one, else an internal id over the normalized issuer name,
# so that issues filed under one name without an LEI share a record.
sec["issuer_id"] = [r.lei if has(r.lei) else "XI" + hashlib.sha1(norm_name(r.issuer_name or "UNKNOWN").encode()).hexdigest()[:9].upper()
                    for r in sec.itertuples()]
master["issuer_id"] = sec["issuer_id"].to_numpy()
# One issuer, one name: the name the filings use most for its securities, and every name filed for it. The security
# record (8b) and the issuer record (8d) read the same two, so they show the same legal name and the same status.
issuer_name_filed = {iid: g["issuer_name"].dropna().value_counts().index[0] if g["issuer_name"].notna().any() else None
                     for iid, g in sec.groupby("issuer_id", sort=False)}
issuer_names = {iid: set(g["issuer_name"].dropna()) | set(g["title"].dropna()) for iid, g in sec.groupby("issuer_id", sort=False)}


def figi_terms(r) -> dict:
    """Coupon type, coupon and maturity as encoded in the FIGI ticker of a bond (for example `BPLN V6.45 PERP`)."""
    if r.market_sector not in ("Corp", "Govt", "Muni") or not isinstance(r.figi_ticker, str) or "TERM" in str(r.security_type):
        return {}
    m = FIGI_TERMS.search(r.figi_ticker)
    if not m:
        return {}
    cpn, mat = float(m["cpn"]), m["mat"]
    if mat != "PERP":
        mm, dd, yy = (int(x) for x in mat.split("/"))
        mat = dt.date(yy if yy > 100 else 2000 + yy, mm, dd).isoformat()
    kind = {"V": "Variable", "F": "Floating"}.get(m["kind"], "Fixed" if cpn else "Zero coupon")
    return {"coupon_type": kind, "coupon_rate": f"{cpn:g}", "maturity_date": "Perpetual" if mat == "PERP" else mat}


def nport_class(r) -> str:
    if r.asset_cat in ("EC", "EP"):
        return "Equity" if r.asset_cat == "EC" else "Preferred"
    if r.asset_cat == "LON":
        return "Loan"
    if r.asset_cat.startswith("ABS"):
        return "Securitized"
    if r.issuer_cat == "MUN":
        return "Municipal"
    return "Government" if r.issuer_cat in ("UST", "USGA", "USGSE", "NUSS") else "Corporate"


def figi_class(r) -> str | None:
    if "TERM" in str(r.security_type):
        return "Loan"
    return {"Equity": "Equity", "Pfd": "Preferred", "Muni": "Municipal", "Mtge": "Securitized", "Govt": "Government",
            "Corp": "Corporate"}.get(r.market_sector)


sm_sources, sm_attrs = [], []
for r in sec.itertuples():
    ft = figi_terms(r)
    debt = has(r.maturity_date)
    # attribute -> {source: value}
    vals = {
        "issuer_legal_name": {"GLEIF": r.lei_legal_name, "SEC N-PORT": issuer_name_filed[r.issuer_id]},
        "country": {"GLEIF": r.legal_country, "SEC N-PORT": r.country},
        "asset_class": {"SEC N-PORT": nport_class(r), "OpenFIGI": figi_class(r)},
        "coupon_type": {"OpenFIGI": ft.get("coupon_type"), "SEC N-PORT": None if r.asset_cat == "LON" and r.coupon_kind == "None" else COUPON_KIND.get(r.coupon_kind, r.coupon_kind)}
                       if debt else {},  # a loan filed with couponKind None reports no rate, not a zero coupon
        "coupon_rate": {"SEC N-PORT": f"{r.coupon:g}" if has(r.coupon) else None, "OpenFIGI": ft.get("coupon_rate")} if debt else {},
        "maturity_date": {"OpenFIGI": ft.get("maturity_date"), "SEC N-PORT": r.maturity_date} if debt else {},
        "composite_rating": {"S&P": r.sp_rating, "Moody's": r.moodys_rating, "Fitch": r.fitch_rating},
    }
    for attr, _, order, _, _ in SM_RULES:
        got = {src: str(vals[attr].get(src)) for src in order if has(vals[attr].get(src))}
        if not got:
            continue
        for src, v in got.items():
            sm_sources.append(dict(security_id=r.security_id, attribute=attr, source=src, value=v, precedence=order.index(src) + 1,
                                   source_type="SIMULATED" if src in SM_SIMULATED else "REAL"))
        first = next(iter(got))
        golden_value, golden_source, note = got[first], first, None
        if len(got) == 1:
            status = "SINGLE_SOURCE"
        elif attr == "composite_rating":
            notch = sorted(SP.index(v) if src != "Moody's" else MOODY.index(v) for src, v in got.items())
            pick = notch[1] if len(notch) == 3 else notch[-1]
            golden_value, golden_source = SP[pick], "Composite rule"
            status = "AGREED" if notch[0] == notch[-1] else "RESOLVED"
            if (notch[0] < 10) != (notch[-1] < 10):
                status, note = "REVIEW", "Agencies split between investment grade and high yield"
        elif attr == "issuer_legal_name":
            sim = max((name_similarity(got["GLEIF"], n) for n in issuer_names[r.issuer_id]), default=0.0)
            status = "AGREED" if sim >= 0.8 else ("RESOLVED" if sim >= 0.45 else "REVIEW")
            if not re.search(r"[A-Za-z]", got["GLEIF"]):
                golden_value, golden_source, status = got["SEC N-PORT"], "SEC N-PORT", "RESOLVED"
                note = "Legal name on the LEI record is not in Latin script: the name in the filing is used"
            elif status == "REVIEW":
                note = "Legal name on the LEI record does not resemble the name in the filing (other language, parent or co-issuer): confirm the LEI"
            elif status == "RESOLVED":
                note = "Name on the LEI record differs from the filing (rename, parent or co-issuer)"
        elif attr == "coupon_rate":
            diff = abs(float(got["SEC N-PORT"]) - float(got["OpenFIGI"]))
            resets = r.is_float or ft.get("coupon_type") != "Fixed"
            status = "AGREED" if diff <= 0.0101 else ("RESOLVED" if resets or diff < 0.25 else "REVIEW")
            if status != "AGREED":
                note = "Rate in effect at period end differs from the coupon in the ticker" if resets else f"Sources differ by {diff:.3f}"
        else:
            status = "AGREED" if len(set(got.values())) == 1 else "RESOLVED"
            if status == "RESOLVED" and attr == "maturity_date":
                note = ("Perpetual: the filing reports a call date as maturity" if golden_value == "Perpetual"
                        else "Legal maturity differs from the date in the filing")
            elif status == "RESOLVED" and attr == "coupon_type":
                note = "Terms differ from the coupon type reported for the period"
            elif status == "RESOLVED" and attr == "country":
                note = "Legal address on the LEI record is in a different country than the filing reports"
            elif status == "RESOLVED":
                note = "The sources classify the instrument differently"
        # A bond past its maturity that the filing does not flag as in default should have been redeemed.
        if attr == "maturity_date" and golden_value != "Perpetual" and golden_value < RUN_DATE.isoformat() and r.is_default != "Y":
            status, note = "REVIEW", "Maturity has passed since the filing and the security is not in default: confirm the redemption"
        sm_attrs.append(dict(security_id=r.security_id, attribute=attr, golden_value=golden_value, golden_source=golden_source, status=status,
                             n_sources=len(got), n_values=len(set(got.values())), note=note))
sm_sources, sm_attrs = pd.DataFrame(sm_sources), pd.DataFrame(sm_attrs)
sm_rules = pd.DataFrame([dict(sort=i, attribute=a, label=lab, precedence=precedence_text(a, order), comparison=cmp, rationale=why,
                              simulated=bool(set(order) & SM_SIMULATED)) for i, (a, lab, order, cmp, why) in enumerate(SM_RULES)])

# ── 8c. security master record: every field of every security, with its source, status, dates and audit trail ──

ASSET_CAT = {"DBT": "Debt", "EC": "Equity, common", "EP": "Equity, preferred", "LON": "Loan", "ABS-MBS": "Mortgage-backed security",
             "ABS-O": "Asset-backed security, other", "ABS-CBDO": "Collateralized bond or debt obligation", "SN": "Structured note"}
ISSUER_CAT = {"CORP": "Corporate", "UST": "US Treasury", "USGA": "US government agency", "USGSE": "US government sponsored entity",
              "MUN": "Municipal", "NUSS": "Non-US sovereign", "RF": "Registered fund", "PF": "Private fund", "OTHER": "Other"}
UNITS = {"PA": "Principal amount", "NS": "Number of shares", "NC": "Number of contracts", "OU": "Other units"}
RULE_LOGIC = {a: f"{'Sources' if a in SM_NO_ORDER else 'Precedence'} {precedence_text(a, order)}. {why}. Compared as: {cmp[0].lower()}{cmp[1:]}"
              for a, _, order, cmp, why in SM_RULES}
NPORT, GLEIF_SRC, FIGI_SRC = "SEC N-PORT", "GLEIF", "OpenFIGI"

# field, group, label, logic, tracked (a change between two builds is written to the audit trail), simulated
FIELD_DEFS = [
    ("security_id", "Identifiers", "Master security id", "CUSIP when the filing has one, else ISIN, else an internal id (XX plus a hash of issuer, title and other identifier)", False, False),
    ("cusip", "Identifiers", "CUSIP", "As reported in the fund's filing. 000000000 in the filing is treated as not reported", True, False),
    ("isin", "Identifiers", "ISIN", "As reported in the fund's filing", True, False),
    ("figi", "Identifiers", "FIGI", "OpenFIGI mapping of the CUSIP or ISIN. The US listing is taken when several match", True, False),
    ("ticker", "Identifiers", "Ticker", "Ticker on the OpenFIGI record. When unmapped, built from the issuer name, coupon and maturity", True, False),
    ("lei", "Identifiers", "Issuer LEI", "As reported in the fund's filing. A value that is not 20 characters is treated as not reported", True, False),
    ("description", "Description", "Security description", "Title of the holding in the fund's filing", True, False),
    ("figi_name", "Description", "Name on the FIGI record", "Name on the OpenFIGI record", True, False),
    ("issuer_id", "Issuer", "Master issuer id", "The issuer LEI when the filing reports one; else an internal id (XI plus a hash of the issuer name "
     "without case, punctuation and legal-form words). Links the security to its Issuer Master record", True, False),
    ("issuer_legal_name", "Issuer", "Issuer legal name", RULE_LOGIC["issuer_legal_name"], True, False),
    ("issuer_name_filed", "Issuer", "Issuer name as filed", "Issuer name in the fund's filing", True, False),
    ("country", "Issuer", "Country", RULE_LOGIC["country"], True, False),
    ("issuer_category", "Issuer", "Issuer category", "Issuer category code in the fund's filing, decoded", True, False),
    ("lei_registration_status", "Issuer", "LEI registration status", "Registration status on the GLEIF record of the issuer LEI. Anything but ISSUED needs a refresh", True, False),
    ("lei_entity_status", "Issuer", "LEI entity status", "Entity status on the GLEIF record", True, False),
    ("lei_next_renewal", "Issuer", "LEI next renewal", "Next renewal date on the GLEIF record", True, False),
    ("asset_class", "Classification", "Asset class", RULE_LOGIC["asset_class"], True, False),
    ("filing_asset_category", "Classification", "Asset category as filed", "Asset category code in the fund's filing, decoded", True, False),
    ("figi_market_sector", "Classification", "FIGI market sector", "Market sector on the OpenFIGI record", True, False),
    ("figi_security_type", "Classification", "FIGI security type", "Security type on the OpenFIGI record", True, False),
    ("liquidity_class", "Classification", "Liquidity class",
     "EQUITY; else L3 when the filing reports fair value level 3; else MUNI for a tax-exempt municipal (MUNI_HY when rated below BBB-); else LOAN; "
     "else SECURITIZED; else DISTRESSED (CCC+ or lower), HY (below BBB-) or IG from the S&P rating. Sets the pricing tolerance", False, True),
    ("tax_status", "Classification", "Tax status", "Tax-exempt when the issuer category is municipal and a tax-exempt fund holds it; else taxable", True, False),
    ("fair_value_level", "Classification", "Fair value level", "Fair value hierarchy level in the fund's filing", True, False),
    ("restricted", "Classification", "Restricted security", "Restricted flag in the fund's filing", True, False),
    ("in_default", "Classification", "In default", "Default flag of the debt security in the fund's filing", True, False),
    ("currency", "Terms", "Currency", "Currency in the fund's filing", True, False),
    ("coupon_type", "Terms", "Coupon type", RULE_LOGIC["coupon_type"], True, False),
    ("coupon_rate", "Terms", "Coupon rate (%)", RULE_LOGIC["coupon_rate"], True, False),
    ("maturity_date", "Terms", "Maturity", RULE_LOGIC["maturity_date"], True, False),
    ("years_to_maturity", "Terms", "Years to maturity at filing", "The maturity date in the filing (a call date for a perpetual) minus the filing period date, in years, "
     "with a floor of 0.1. Used for the yield and duration estimates", False, False),
    ("quantity_basis", "Terms", "Quantity basis", "Units code in the fund's filing, decoded", True, False),
    ("sp_rating", "Ratings", "S&P rating", "Simulated: inferred from the spread at the filing price against rating bucket spreads, then moved by simulated rating actions", False, True),
    ("moodys_rating", "Ratings", "Moody's rating", "Simulated: the S&P rating with a per-security offset of at most one notch, then moved by simulated rating actions", False, True),
    ("fitch_rating", "Ratings", "Fitch rating", "Simulated: the S&P rating with a per-security offset of at most one notch. About one in five high yield names is not rated", False, True),
    ("composite_rating", "Ratings", "Composite rating", RULE_LOGIC["composite_rating"], False, True),
    ("rating_split", "Ratings", "IG / HY split", "Yes when the agencies disagree on investment grade against high yield", False, True),
    ("yield_estimate", "Analytics", "Yield estimate (%)",
     "(coupon + (100 - price) / term) / ((100 + price) / 2) at the filing price. Term is the maturity, or an assumed 10-year call for a premium municipal. "
     "Left empty in default, or when the estimate falls outside 0.5% to 40%", False, False),
    ("rate_duration", "Analytics", "Rate duration", "Modified duration at the yield estimate, to maturity (or the assumed call). A mortgage-backed "
     "bond uses an illustrative average life of a quarter of its term plus 6 months, other ABS an assumed repayment date of at most 7 years. "
     "0.25 when the filing reports a floating or variable coupon, and for loans and CLO tranches; 0 in default", False, False),
    ("spread_duration", "Analytics", "Spread duration", "Same as rate duration for a fixed rate. For a floating rate, the term capped at 4 years (2.5 for a loan)", False, False),
    ("price_of_record", "Pricing", "Price of record", "Golden copy: the first vendor in the hierarchy that is inside tolerance of the vendor median and not stale 3 days; "
     "else the next vendor, else the prior day. Level 3 is a committee fair value", False, True),
    ("pricing_date", "Pricing", "Pricing date", "Business date of the price of record, 16:00 ET", False, False),
    ("price_source", "Pricing", "Price source", "Vendor that set the price of record", False, True),
    ("pricing_method", "Pricing", "Pricing method", "PRIMARY, FALLBACK_SECONDARY, PRIOR_DAY or FAIR_VALUE_COMMITTEE", False, True),
    ("vendor_hierarchy", "Pricing", "Vendor hierarchy", "Order in which vendors are tried, set per liquidity class. About a third of credits are BVAL first", False, True),
    ("price_tolerance", "Pricing", "Price tolerance", "Illustrative, by liquidity class: price points for bonds; "
     "for equities 1% of the price on the first pricing date", False, True),
    ("vendors_pricing", "Pricing", "Vendors pricing", "Vendors with a price on the pricing date", False, True),
    ("pricing_status", "Pricing", "Pricing status", "EXCEPTION when the primary vendor is missing, stale, outside tolerance, or the price moved more than 3 times tolerance in a day", False, True),
    ("index_membership", "Benchmark", "Index membership", "Equities: in the S&P 500 by proxy (holdings an S&P 500 index ETF files with the SEC). "
     "Bonds: simulated from asset class, rating, coupon type and maturity", False, True),
    ("index_weight", "Benchmark", "Index weight (%)", "Share of the index ETF's net assets in its latest filing, summed over the issuer's share classes", False, False),
    ("held_by", "Holdings", "Held by", "Funds whose latest filing reports the security. Reloaded with each filing", False, False),
    ("quantity_held", "Holdings", "Quantity held", "Balance in the filing, summed over the funds that hold it. Reloaded with each filing", False, False),
    ("market_value_filed", "Holdings", "Market value as filed (USD)", "Value in USD in the filing, summed over the funds that hold it. Reloaded with each filing", False, False),
    ("filing_period", "Holdings", "Filing period", "Reporting period of the filing the record was loaded from", False, False),
    ("first_reported", "Record", "First reported", "Filing date of the earlier of the two latest filings that reports the security", False, False),
    ("record_status", "Record", "Record status", "Incomplete setup when the security has no FIGI (no match on OpenFIGI, or no CUSIP or ISIN to map); "
     "Needs review when a field is flagged for review; else Active", False, False),
]
FIELD_KEYS = [f[0] for f in FIELD_DEFS]
sm_dictionary = pd.DataFrame([dict(field=k, field_group=g, label=lab, logic=logic, tracked=tr, simulated=sim, sort=i)
                              for i, (k, g, lab, logic, tr, sim) in enumerate(FIELD_DEFS)])

period_of = {tk: dt.date.fromisoformat(m["period_date"]) for tk, m in BOOK_META.items()}
filed_on = {tk: dt.date.fromisoformat(m["filing_date"]) for tk, m in BOOK_META.items()}
prev_filed_on = {tk: dt.date.fromisoformat(got[1][1]["filing_date"]) for tk, got in filings.items()}
prev_period = {tk: got[1][1]["period_date"] for tk, got in filings.items()}
prev_by_id = prev.drop_duplicates("security_id").set_index("security_id")
attr_of = {(a.security_id, a.attribute): a for a in sm_attrs.itertuples()}
gold_last = golden[golden["as_of_date"] == RUN_DATE].set_index("security_id")


def to_date(v):
    d = pd.to_datetime(v, errors="coerce")
    return None if pd.isna(d) else d.date()


def text_of(v) -> str | None:
    if not has(v):
        return None
    return f"{v:,.4f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)


sm_fields = []
for r in sec.itertuples():
    home = r.funds.split(",")[0]                  # the fund whose filing the record was loaded from
    period, in_prev = period_of[home], r.security_id in prev_by_id.index
    first_reported = prev_filed_on[prev_by_id.at[r.security_id, "fund_ticker"]] if in_prev else filed_on[home]
    lei_as_of, figi_as_of = to_date(r.lei_last_update), to_date(r.mapped_on) or first_reported
    debt = has(r.maturity_date)
    gl = gold_last.loc[r.security_id]
    out = {}

    def put(field, value, source, kind, as_of, status="SINGLE_SOURCE", expected=True):
        """One field of the record. A value that is expected but absent is kept, as not reported."""
        v = text_of(value)
        if v is None and not expected:
            return
        out[field] = dict(security_id=r.security_id, field=field, value=v, source=source, source_type=kind,
                          status=status if v is not None else "NOT_REPORTED", as_of=as_of)

    def golden_attr(field, as_of_by_source):
        a = attr_of.get((r.security_id, field))
        if a is None:
            return
        kind = "SIM" if a.golden_source == "Composite rule" or a.golden_source in SM_SIMULATED else "PUBLIC"
        put(field, a.golden_value, a.golden_source, kind, as_of_by_source.get(a.golden_source, period), a.status)

    src_dates = {NPORT: period, GLEIF_SRC: lei_as_of, FIGI_SRC: figi_as_of, "Composite rule": RUN_DATE}
    put("security_id", r.security_id, "Security master", "DERIVED", period, "DERIVED")
    put("cusip", r.cusip if r.cusip != "000000000" else None, NPORT, "PUBLIC", period)
    put("isin", r.isin, NPORT, "PUBLIC", period)
    put("figi", r.figi, FIGI_SRC, "PUBLIC", figi_as_of)
    out["figi"]["status"] = "SINGLE_SOURCE" if has(r.figi) else "MISSING"
    put("ticker", r.display_ticker, FIGI_SRC if has(r.figi_ticker) else "Security master", "PUBLIC" if has(r.figi_ticker) else "DERIVED",
        figi_as_of if has(r.figi_ticker) else period, "SINGLE_SOURCE" if has(r.figi_ticker) else "DERIVED")
    put("lei", r.lei, NPORT, "PUBLIC", period)
    put("description", r.title, NPORT, "PUBLIC", period)
    put("figi_name", r.figi_name, FIGI_SRC, "PUBLIC", figi_as_of, expected=False)
    put("issuer_id", r.issuer_id, "Security master", "DERIVED", period, "DERIVED")
    golden_attr("issuer_legal_name", src_dates)
    put("issuer_name_filed", r.issuer_name, NPORT, "PUBLIC", period)
    golden_attr("country", src_dates)
    put("issuer_category", ISSUER_CAT.get(r.issuer_cat, r.issuer_cat), NPORT, "PUBLIC", period)
    for field, value in (("lei_registration_status", r.registration_status), ("lei_entity_status", r.entity_status), ("lei_next_renewal", r.next_renewal)):
        put(field, value, GLEIF_SRC, "PUBLIC", lei_as_of, expected=has(r.lei))
    golden_attr("asset_class", src_dates)
    put("filing_asset_category", ASSET_CAT.get(r.asset_cat, r.asset_cat), NPORT, "PUBLIC", period)
    put("figi_market_sector", r.market_sector, FIGI_SRC, "PUBLIC", figi_as_of, expected=False)
    put("figi_security_type", r.security_type, FIGI_SRC, "PUBLIC", figi_as_of, expected=False)
    # the rating-based classes rest on the simulated ratings
    put("liquidity_class", r.liq_class, "Security master", "SIM" if r.liq_class in ("IG", "HY", "DISTRESSED", "MUNI", "MUNI_HY") else "DERIVED",
        RUN_DATE, "DERIVED")
    put("tax_status", "Tax-exempt" if r.is_muni else "Taxable", "Security master", "DERIVED", period, "DERIVED")
    put("fair_value_level", r.fair_value_level, NPORT, "PUBLIC", period)
    put("restricted", {"Y": "Yes", "N": "No"}.get(r.restricted, r.restricted), NPORT, "PUBLIC", period)
    put("in_default", {"Y": "Yes", "N": "No"}.get(r.is_default, r.is_default), NPORT, "PUBLIC", period, expected=debt)
    put("currency", r.currency, NPORT, "PUBLIC", period)
    for field in ("coupon_type", "coupon_rate", "maturity_date"):
        golden_attr(field, src_dates)
    if debt:
        put("years_to_maturity", round(float(r.years_to_mat), 2), "Security master", "DERIVED", period, "DERIVED")
    put("quantity_basis", UNITS.get(r.units, r.units), NPORT, "PUBLIC", period)
    if has(r.sp_rating):
        put("sp_rating", r.sp_rating, "S&P", "SIM", RUN_DATE)
        put("moodys_rating", r.moodys_rating, "Moody's", "SIM", RUN_DATE)
        put("fitch_rating", r.fitch_rating if has(r.fitch_rating) else "NR", "Fitch", "SIM", RUN_DATE)
        golden_attr("composite_rating", src_dates)
        put("rating_split", "Yes" if r.split_ig_hy else "No", "Security master", "SIM", RUN_DATE, "DERIVED")
    if not r.is_equity:
        put("yield_estimate", r.ytm_est, "Security master", "DERIVED", period, "DERIVED")
        put("rate_duration", round(float(r.dur_rate), 2), "Security master", "DERIVED", period, "DERIVED")
        put("spread_duration", round(float(r.dur_spread), 2), "Security master", "DERIVED", period, "DERIVED")
    real_price = gl.golden_source == "EXCH"       # exchange closes are real; every other vendor price is simulated
    put("price_of_record", None if pd.isna(gl.golden_price) else round(float(gl.golden_price), 4), "Golden copy", "PUBLIC" if real_price else "SIM", RUN_DATE, "DERIVED")
    put("pricing_date", RUN_DATE.isoformat(), "Golden copy", "DERIVED", RUN_DATE, "DERIVED")
    put("price_source", gl.golden_source, "Golden copy", "PUBLIC" if real_price else "SIM", RUN_DATE, "DERIVED")
    put("pricing_method", gl.method, "Golden copy", "DERIVED" if real_price else "SIM", RUN_DATE, "DERIVED")
    put("vendor_hierarchy", r.vendor_hierarchy.replace(">", " > "), "Pricing policy", "SIM", RUN_DATE, "DERIVED")
    put("price_tolerance", round(float(gl.tolerance), 4), "Pricing policy", "SIM", RUN_DATE, "DERIVED")
    put("vendors_pricing", int(gl.n_vendors), "Golden copy", "SIM", RUN_DATE, "DERIVED")  # the count includes simulated vendors
    put("pricing_status", gl.status + (f": {gl.issues.replace('_', ' ').lower()}" if has(gl.issues) else ""), "Golden copy",
        "DERIVED" if real_price else "SIM", RUN_DATE, "DERIVED")
    sp500 = r.is_equity and r.security_id in index_weight
    put("index_membership", r.index_membership, f"{index_meta['series_name']} filing" if sp500 else "Index constituents feed",
        "PUBLIC" if sp500 else "SIM", dt.date.fromisoformat(index_meta["period_date"]) if sp500 else RUN_DATE, expected=False)
    if sp500:
        put("index_weight", round(float(index_weight[r.security_id]), 4), f"{index_meta['series_name']} filing", "PUBLIC", dt.date.fromisoformat(index_meta["period_date"]))
    put("held_by", r.funds.replace(",", ", "), NPORT, "PUBLIC", period)
    put("quantity_held", float(r.balance), NPORT, "PUBLIC", period)
    put("market_value_filed", round(float(r.value_usd), 2), NPORT, "PUBLIC", period)
    put("filing_period", period.isoformat(), NPORT, "PUBLIC", period)
    put("first_reported", first_reported.isoformat(), NPORT, "PUBLIC", first_reported, "DERIVED")
    n_review = sum(1 for f in out.values() if f["status"] == "REVIEW")
    record_status = "Incomplete setup" if not has(r.figi) else "Needs review" if n_review else "Active"
    put("record_status", record_status, "Security master", "DERIVED", RUN_DATE, "DERIVED")
    unknown = set(out) - set(FIELD_KEYS)
    assert not unknown, f"fields without a definition: {unknown}"
    sm_fields.extend(out[k] for k in FIELD_KEYS if k in out)
sm_fields = pd.DataFrame(sm_fields)

# Audit trail. Three kinds of entry are rebuilt on every run from the sources: a security's first report, values that
# changed between the two latest filings, and the simulated rating actions. The fourth kind, a value that changed
# between two builds of the master, is detected against the previous build and kept.
hist = []
field_label = {k: lab for k, _, lab, *_ in FIELD_DEFS}
FILING_FIELDS = [("coupon_rate", "coupon"), ("maturity_date", "maturity_date"), ("coupon_type", "coupon_kind"), ("fair_value_level", "fair_value_level"),
                 ("in_default", "is_default"), ("restricted", "restricted"), ("description", "title"), ("issuer_name_filed", "issuer_name")]
YES_NO = {"Y": "Yes", "N": "No"}


def as_filed(field: str, v) -> str | None:
    """A value from a filing, shown the way the record shows it."""
    if field in ("in_default", "restricted"):
        return YES_NO.get(v, text_of(v))
    if field == "coupon_type":
        return COUPON_KIND.get(v, text_of(v))
    return f"{v:g}" if field == "coupon_rate" and has(v) else text_of(v)


for r in sec.itertuples():
    home = r.funds.split(",")[0]
    if r.security_id not in prev_by_id.index:
        hist.append(dict(security_id=r.security_id, field="record_status", old_value=None, new_value="Set up", changed_on=filed_on[home], source=NPORT,
                         cause=f"First reported in the {home} filing for period {period_of[home]}", origin="SETUP", simulated=False))
        continue
    was = prev_by_id.loc[r.security_id]
    for field, col in FILING_FIELDS:
        old, new = as_filed(field, was[col]), as_filed(field, getattr(r, col))
        if old != new:
            hist.append(dict(security_id=r.security_id, field=field, old_value=old, new_value=new, changed_on=filed_on[home], source=NPORT,
                             cause=f"Changed between the filings for periods {prev_period[was['fund_ticker']]} and {period_of[home]}", origin="FILING", simulated=False))
RATING_FIELD = {"S&P": ("sp_rating", SP), "Moody's": ("moodys_rating", MOODY), "Fitch": ("fitch_rating", SP)}
for a in actions_df.itertuples() if len(actions_df) else []:
    field, scale = RATING_FIELD[a.agency]
    for r in sec[sec["issuer_name"] == a.issuer_name].itertuples():
        new = getattr(r, field)
        if not has(new):
            continue
        old = scale[int(np.clip(scale.index(new) - a.notch_change, 0, len(scale) - 1))]  # each issuer has one action; a positive change is a downgrade
        if old == new:  # the action was clipped at the end of the scale
            continue
        hist.append(dict(security_id=r.security_id, field=field, old_value=old, new_value=new, changed_on=a.action_date, source=a.agency,
                         cause=f"Simulated rating action: {a.action.lower()} of {abs(a.notch_change)} notch{'es' if abs(a.notch_change) > 1 else ''}",
                         origin="RATING_ACTION", simulated=True))
HIST_COLS = ["security_id", "field", "old_value", "new_value", "changed_on", "source", "cause", "origin", "simulated"]
kept = pd.DataFrame(columns=HIST_COLS)
tracked = set(sm_dictionary[sm_dictionary["tracked"]]["field"])
if spark.catalog.tableExists(f"{G}security_master_fields"):
    before = spark.table(f"{G}security_master_fields").select("security_id", "field", "value", "source").toPandas()
    if spark.catalog.tableExists(f"{G}security_master_history"):
        kept = spark.table(f"{G}security_master_history").toPandas()
        kept = kept[kept["origin"] == "BUILD"][HIST_COLS]
    _ct = before["field"] == "coupon_type"
    before.loc[_ct, "value"] = before.loc[_ct, "value"].map(lambda v: COUPON_KIND.get(v, v))  # relabelled 2026-11-12, not a change
    # 2026-11-13: a legal name taken from the filing is the issuer's name as filed, no longer the security title. Not a change.
    # Only names the previous build took from the filing: a name from GLEIF that equals the title must still log a rename.
    _ln = ((before["field"] == "issuer_legal_name") & (before["source"] == NPORT)
           & (before["value"] == before["security_id"].map(sec.set_index("security_id")["title"])))
    before.loc[_ln, "value"] = before.loc[_ln, "security_id"].map(sm_fields[sm_fields["field"] == "issuer_legal_name"].set_index("security_id")["value"])
    both = sm_fields.merge(before, on=["security_id", "field"], suffixes=("", "_before"))
    moved = both[both["field"].isin(tracked) & (both["value"].fillna("") != both["value_before"].fillna(""))]
    from_filing = {(x["security_id"], x["field"]) for x in hist if x["origin"] == "FILING"}
    for m in moved.itertuples():
        if (m.security_id, m.field) in from_filing:
            continue
        hist.append(dict(security_id=m.security_id, field=m.field, old_value=m.value_before, new_value=m.value, changed_on=TODAY, source=m.source,
                         cause="Value changed since the previous build of the master", origin="BUILD", simulated=m.source_type == "SIM"))
sm_history = pd.concat([kept, pd.DataFrame(hist, columns=HIST_COLS)], ignore_index=True).drop_duplicates(["security_id", "field", "changed_on", "new_value", "origin"])
sm_history["changed_on"] = [to_date(d) for d in sm_history["changed_on"]]
sm_history["label"] = sm_history["field"].map(field_label)

# Last change per field, in this order: the latest audit entry for it; for a pricing field, the last pricing date on
# which it differs from the day before; for holdings, the filing they were loaded from; else the date the security
# was first reported (for an OpenFIGI value, the date it was mapped when that is later).
last_move = sm_history.groupby(["security_id", "field"])["changed_on"].max().to_dict()
first_rep = {f["security_id"]: dt.date.fromisoformat(f["value"]) for f in sm_fields[sm_fields["field"] == "first_reported"].to_dict("records")}
group_of = {k: g for k, g, *_ in FIELD_DEFS}
home_filed = {r.security_id: filed_on[r.funds.split(",")[0]] for r in sec.itertuples()}


def last_price_change(values: pd.Series) -> dict:
    """Per security, the last pricing date on which the value differs from the prior pricing date. A value that has not
    changed since pricing began gets the first pricing date. Every security has a row for every pricing date."""
    wide = pd.DataFrame({"d": golden["as_of_date"], "s": golden["security_id"], "v": values.astype(str)}).pivot(index="d", columns="s", values="v").reindex(days)
    moved = wide.ne(wide.shift()).to_numpy()
    return dict(zip(wide.columns, [days[D - 1 - i] for i in moved[::-1].argmax(axis=0)]))


price_changed = {"price_of_record": last_price_change(golden["golden_price"]), "price_source": last_price_change(golden["golden_source"]),
                 "pricing_method": last_price_change(golden["method"]), "vendors_pricing": last_price_change(golden["n_vendors"]),
                 "pricing_status": last_price_change(golden["status"] + golden["issues"].fillna("")), "pricing_date": {}}


def last_changed(f) -> dt.date:
    if (f.security_id, f.field) in last_move:
        return last_move[(f.security_id, f.field)]
    if f.field in price_changed:
        return price_changed[f.field].get(f.security_id, RUN_DATE)
    if group_of[f.field] == "Holdings":
        return home_filed[f.security_id]
    if group_of[f.field] == "Benchmark" and f.source_type == "PUBLIC":
        return dt.date.fromisoformat(index_meta["filing_date"])
    return max(first_rep[f.security_id], f.as_of) if f.source == FIGI_SRC else first_rep[f.security_id]


sm_fields["last_changed"] = [last_changed(f) for f in sm_fields.itertuples()]
# a field derived from the agency ratings changes when one of them does
_agency = sm_fields[sm_fields["field"].isin(["sp_rating", "moodys_rating", "fitch_rating"])].groupby("security_id")["last_changed"].max()
_derived = sm_fields["field"].isin(["composite_rating", "rating_split"]) | ((sm_fields["field"] == "liquidity_class") & (sm_fields["source_type"] == "SIM"))
sm_fields.loc[_derived, "last_changed"] = sm_fields.loc[_derived, "security_id"].map(_agency)
# Per security, for the list: status, open review items and the last change to its reference data.
master["record_status"] = master["security_id"].map(sm_fields[sm_fields["field"] == "record_status"].set_index("security_id")["value"])
master["fields_to_review"] = master["security_id"].map(sm_fields[sm_fields["status"] == "REVIEW"].groupby("security_id").size()).fillna(0).astype(int)
master["first_reported"] = master["security_id"].map(first_rep)
_ref = sm_fields[~sm_fields["field"].map(group_of).isin({"Pricing", "Holdings", "Record"}) & (sm_fields["source_type"] != "SIM")]  # real reference data only
master["reference_last_changed"] = master["security_id"].map(_ref.groupby("security_id")["last_changed"].max())
master["index_weight_pct"] = master["security_id"].map(index_weight).where(master["liq_class"] == "EQUITY")

# ── 8d. issuer master: one record per issuer, built from its securities, its GLEIF record and its GLEIF parents ──
#
# The issuer is the LEI in the filing, else a name-based internal id (8c). Entity, registration and hierarchy fields
# are real (GLEIF); the names, category and holdings come from the filings (real); the issuer rating rests on the
# simulated agency ratings of its issues.

GLEIF_REL = "GLEIF relationship record"
PARENT_EXCEPTION = {"NO_KNOWN_PERSON": "No known person controls it", "NATURAL_PERSONS": "Controlled by natural persons",
                    "NON_CONSOLIDATING": "Parent does not consolidate it", "NON_PUBLIC": "Parent not disclosed (non-public)",
                    "NO_LEI": "Parent has no LEI", "BINDING_LEGAL_COMMITMENTS": "Not disclosed (legal commitments)",
                    "LEGAL_OBSTACLES": "Not disclosed (legal obstacles)", "DISCLOSURE_DETRIMENTAL": "Not disclosed (detrimental)",
                    "DETRIMENT_NOT_EXCLUDED": "Not disclosed (detriment not excluded)", "CONSENT_NOT_OBTAINED": "Not disclosed (no consent)"}
ENTITY_CATEGORY = {"GENERAL": "General", "FUND": "Fund", "BRANCH": "Branch", "SOLE_PROPRIETOR": "Sole proprietor",
                   "RESIDENT_GOVERNMENT_ENTITY": "Government entity", "INTERNATIONAL_ORGANIZATION": "International organization"}

# field, group, label, logic, tracked (a change between two builds goes to the issuer audit trail), simulated
ISSUER_FIELDS = [
    ("issuer_id", "Identifiers", "Master issuer id", "The issuer LEI when the filing reports one; else XI plus a hash of the issuer name without case, punctuation and legal-form words", False, False),
    ("lei", "Identifiers", "LEI", "Issuer LEI as reported in the fund's filing. Issuers without one are identified by name only", True, False),
    ("legal_name", "Entity", "Legal name", "Precedence GLEIF > SEC N-PORT. The registered legal name on the LEI record; else the name the filings use most. "
     "A name not in Latin script falls back to the filing. Compared to every name filed for the issuer, without case, punctuation and legal-form words", True, False),
    ("name_filed", "Entity", "Name as filed", "The issuer name the filings use most for its securities", True, False),
    ("names_filed", "Entity", "Names filed", "Every distinct issuer name the filings use for its securities. Municipal conduits file one name per program", False, False),
    ("issuer_category", "Entity", "Issuer category", "Issuer category code in the filings, decoded. The filings agree for every issuer", True, False),
    ("country", "Entity", "Country", "Precedence GLEIF > SEC N-PORT. Legal address on the LEI record; else the country in the filings", True, False),
    ("hq_country", "Entity", "Headquarters country", "Headquarters address on the LEI record", True, False),
    ("jurisdiction", "Entity", "Jurisdiction", "Legal jurisdiction on the LEI record (ISO country or subdivision)", True, False),
    ("legal_form", "Entity", "Legal form (ELF code)", "ISO 20275 entity legal form code on the LEI record", True, False),
    ("entity_category", "Entity", "Entity category", "Category on the LEI record: general, fund, branch, government entity", True, False),
    ("entity_status", "Entity", "Entity status", "Entity status on the LEI record. INACTIVE means the entity no longer exists (merged or dissolved)", True, False),
    ("entity_created", "Entity", "Entity created", "Creation date of the legal entity on the LEI record", False, False),
    ("registration_status", "LEI registration", "Registration status", "On the LEI record. ISSUED is current; LAPSED means the annual renewal is overdue and the reference data may be stale", True, False),
    ("initial_registration", "LEI registration", "Initial registration", "Date the LEI was first issued", False, False),
    ("lei_last_update", "LEI registration", "Last update", "Date the LEI record was last updated by its issuing organization", False, False),
    ("next_renewal", "LEI registration", "Next renewal", "Renewal date on the LEI record. A date in the past with status LAPSED is overdue", True, False),
    ("corroboration", "LEI registration", "Corroboration level", "How fully the issuing organization validated the record against an authoritative register", True, False),
    ("managing_lou", "LEI registration", "Managing LOU", "LEI of the local operating unit that manages the record", False, False),
    ("direct_parent", "Hierarchy", "Direct parent", "Direct accounting consolidation parent on GLEIF Level 2: its legal name and LEI, or the reason the entity reports none", True, False),
    ("ultimate_parent", "Hierarchy", "Ultimate parent", "Ultimate accounting consolidation parent on GLEIF Level 2: its legal name and LEI, or the reason the entity reports none", True, False),
    ("ultimate_parent_country", "Hierarchy", "Ultimate parent country", "Legal address of the ultimate parent on its LEI record", True, False),
    ("group", "Hierarchy", "Group", "The ultimate parent when GLEIF reports one; else the issuer itself. Exposure is summed by group", False, False),
    ("group_issuers", "Hierarchy", "Issuers in the group", "Issuers in the master that share the ultimate parent", False, False),
    ("issuer_rating", "Credit", "Issuer rating (S&P)", "Simulated: the median S&P rating of the issuer's rated issues. Issues of a corporate issuer sit within a notch of it", False, True),
    ("issue_rating_range", "Credit", "Range across issues", "Simulated: lowest and highest S&P rating of the issuer's issues. A corporate issuer whose issues "
     "split between investment grade and high yield goes to review; a municipal conduit or a trust finances many obligors, so its range is expected", False, True),
    ("rated_issues", "Credit", "Rated issues", "Issues of the issuer with a simulated S&P rating", False, True),
    ("in_default", "Credit", "Issues in default", "Issues the filings flag as in default", True, False),
    ("securities", "Holdings", "Securities held", "Securities of the issuer in the master", False, False),
    ("held_by", "Holdings", "Held by", "Funds whose latest filing reports a security of the issuer", False, False),
    ("asset_classes", "Holdings", "Asset classes", "Asset classes of its securities in the master", False, False),
    ("market_value_filed", "Holdings", "Market value as filed (USD)", "Value in USD in the filings, summed over its securities and the funds that hold them", False, False),
    ("pct_of_book", "Holdings", "Share of the book (%)", "Market value as filed over the value of every security in the master", False, False),
    ("first_reported", "Record", "First reported", "The earliest first report of any of its securities", False, False),
    ("review_items", "Record", "Review items", "LEI not ISSUED, entity not ACTIVE, legal name unlike every filed name, or (simulated) issue ratings split between investment grade and high yield", False, False),
    ("record_status", "Record", "Record status", "Needs review when there is a review item; No LEI when the issuer is identified by name only; else Active", False, False),
]
ISSUER_KEYS = [f[0] for f in ISSUER_FIELDS]
im_dictionary = pd.DataFrame([dict(field=k, field_group=g, label=lab, logic=logic, tracked=tr, simulated=sim, sort=i)
                              for i, (k, g, lab, logic, tr, sim) in enumerate(ISSUER_FIELDS)])

g_all = pd.concat([gleif, gleif_parents], ignore_index=True).drop_duplicates("lei").set_index("lei")
g_held = gleif.set_index("lei")
sec_issuer = sec.set_index("security_id")["issuer_id"]
value_of = fh.groupby("security_id")["value_usd"].sum()
book_value = float(value_of.reindex(sec["security_id"]).sum())
act_dates = actions_df.groupby("issuer_name")["action_date"].max().to_dict() if len(actions_df) else {}
asset_class_of = {a.security_id: a.golden_value for a in sm_attrs[sm_attrs["attribute"] == "asset_class"].itertuples()}


def entity_name(lei: str) -> str:
    """Legal name of an LEI for display. A name not in Latin script gives way to the name the filings use for it."""
    n = g_all.at[lei, "legal_name"] if lei in g_all.index else None
    if has(n) and re.search(r"[A-Za-z]", n):
        return n
    filed = sec.loc[sec["lei"] == lei, "issuer_name"].dropna()
    return filed.mode().iloc[0] if len(filed) else (n or lei)


def parent_text(lei, exception) -> str | None:
    if has(lei):
        return f"{entity_name(lei)} ({lei})"
    return PARENT_EXCEPTION.get(exception, exception.replace("_", " ").capitalize()) if has(exception) else None


ult_of = {lei: g_held.at[lei, "ultimate_parent_lei"] for lei in sec["lei"].dropna().unique() if lei in g_held.index and has(g_held.at[lei, "ultimate_parent_lei"])}
group_key = {iid: (ult_of.get(iid) or iid) for iid in sec["issuer_id"].unique()}
group_size = pd.Series(group_key).value_counts().to_dict()

im_rows, im_fields, im_exposure = [], [], []
for iid, grp in sec.groupby("issuer_id", sort=False):
    lei = iid if has(grp["lei"].iloc[0]) else None
    gl_ = g_held.loc[lei] if lei and lei in g_held.index else None
    names = grp["issuer_name"].dropna()
    name_filed = issuer_name_filed[iid]
    period = max(period_of[f.split(",")[0]] for f in grp["funds"])
    lei_as_of = to_date(gl_["last_update"]) if gl_ is not None else None
    first = min(first_rep[s] for s in grp["security_id"])
    out = {}

    def put(field, value, source, kind, as_of, status="SINGLE_SOURCE", expected=True, note=None):
        v = text_of(value)
        if v is None and not expected:
            return
        out[field] = dict(issuer_id=iid, field=field, value=v, source=source, source_type=kind,
                          status=status if v is not None else "NOT_REPORTED", as_of=as_of, note=note)

    put("issuer_id", iid, "Security master", "DERIVED", period, "DERIVED")
    put("lei", lei, NPORT, "PUBLIC", period)
    # legal name: GLEIF, else the filing; compared with every name filed
    if gl_ is not None and re.search(r"[A-Za-z]", gl_["legal_name"] or ""):
        sim = max((name_similarity(gl_["legal_name"], n) for n in issuer_names[iid]), default=0.0)
        st = "AGREED" if sim >= 0.8 else ("RESOLVED" if sim >= 0.45 else "REVIEW")
        note = (None if st == "AGREED" else "Name on the LEI record differs from the filings (rename, parent or co-issuer)" if st == "RESOLVED"
                else "Legal name on the LEI record does not resemble any name filed: confirm the LEI")
        put("legal_name", gl_["legal_name"], GLEIF_SRC, "PUBLIC", lei_as_of, st, note=note)
    elif gl_ is not None:
        put("legal_name", name_filed, NPORT, "PUBLIC", period, "RESOLVED", note="Legal name on the LEI record is not in Latin script: the name in the filing is used")
    else:
        put("legal_name", name_filed, NPORT, "PUBLIC", period)
    put("name_filed", name_filed, NPORT, "PUBLIC", period)
    distinct = sorted(set(names))
    put("names_filed", f"{len(distinct)}: " + "; ".join(distinct) if len(distinct) > 1 else distinct[0] if distinct else None, NPORT, "PUBLIC", period)
    put("issuer_category", ISSUER_CAT.get(grp["issuer_cat"].mode().iloc[0], grp["issuer_cat"].mode().iloc[0]), NPORT, "PUBLIC", period)
    filed_country = grp["country"].dropna().mode()
    filed_country = filed_country.iloc[0] if len(filed_country) else None
    if gl_ is not None and has(gl_["legal_country"]):
        st = "SINGLE_SOURCE" if not has(filed_country) else "AGREED" if gl_["legal_country"] == filed_country else "RESOLVED"
        put("country", gl_["legal_country"], GLEIF_SRC, "PUBLIC", lei_as_of, st,
            note=f"The filings report {filed_country}; the legal address is used" if st == "RESOLVED" else None)
    else:
        put("country", filed_country, NPORT, "PUBLIC", period)
    has_lei = gl_ is not None
    for field, col, conv in (("hq_country", "hq_country", None), ("jurisdiction", "jurisdiction", None), ("legal_form", "legal_form", None),
                             ("entity_category", "entity_category", ENTITY_CATEGORY), ("entity_status", "entity_status", None),
                             ("entity_created", "entity_created", None), ("registration_status", "registration_status", None),
                             ("initial_registration", "initial_registration", None), ("lei_last_update", "last_update", None),
                             ("next_renewal", "next_renewal", None), ("corroboration", "corroboration", None), ("managing_lou", "managing_lou", None)):
        v = gl_[col] if has_lei else None
        put(field, (conv or {}).get(v, v) if has(v) else None, GLEIF_SRC, "PUBLIC", lei_as_of, expected=bool(lei) and field not in ("legal_form",))
    for k in ("direct", "ultimate"):
        put(f"{k}_parent", parent_text(gl_[f"{k}_parent_lei"], gl_[f"{k}_parent_exception"]) if has_lei else None, GLEIF_REL, "PUBLIC", lei_as_of,
            expected=bool(lei))
    up = gl_["ultimate_parent_lei"] if has_lei and has(gl_["ultimate_parent_lei"]) else None
    put("ultimate_parent_country", g_all.at[up, "legal_country"] if up and up in g_all.index else None, GLEIF_SRC, "PUBLIC", lei_as_of, expected=bool(up))
    group_name = entity_name(up) if up else out["legal_name"]["value"]
    put("group", group_name, GLEIF_REL if up else "Security master", "PUBLIC" if up else "DERIVED", lei_as_of if up else period, "DERIVED")
    put("group_issuers", int(group_size[group_key[iid]]), "Security master", "DERIVED", RUN_DATE, "DERIVED")
    # credit: simulated
    rated = grp[grp["sp_rating"].map(has)]
    notch = sorted(SP.index(x) for x in rated["sp_rating"])
    single_obligor = (grp["issuer_cat"] == "CORP").all() and not grp["asset_cat"].str.startswith("ABS").any()
    split = single_obligor and bool(notch) and (notch[0] < 10) != (notch[-1] < 10)
    if notch:
        put("issuer_rating", SP[notch[(len(notch) - 1) // 2]], "S&P", "SIM", RUN_DATE, "DERIVED")
        put("issue_rating_range", SP[notch[0]] if notch[0] == notch[-1] else f"{SP[notch[0]]} to {SP[notch[-1]]}", "S&P", "SIM", RUN_DATE,
            "REVIEW" if split else "DERIVED", note="Issues split between investment grade and high yield" if split else None)
        put("rated_issues", len(notch), "S&P", "SIM", RUN_DATE, "DERIVED")
    debt = grp[grp["maturity_date"].map(has)]
    if len(debt):
        put("in_default", int((debt["is_default"] == "Y").sum()), NPORT, "PUBLIC", period, "DERIVED")
    funds = sorted({t for f in grp["funds"] for t in f.split(",")}, key=[f["ticker"] for f in FUNDS].index)
    mv = float(value_of.reindex(grp["security_id"]).sum())
    put("securities", len(grp), "Security master", "DERIVED", period, "DERIVED")
    put("held_by", ", ".join(funds), NPORT, "PUBLIC", period)
    put("asset_classes", ", ".join(sorted({asset_class_of.get(s) or "n/a" for s in grp["security_id"]})), "Security master", "DERIVED", period, "DERIVED")
    put("market_value_filed", round(mv, 2), NPORT, "PUBLIC", period, "DERIVED")
    put("pct_of_book", round(100 * mv / book_value, 4), "Security master", "DERIVED", period, "DERIVED")
    put("first_reported", first.isoformat(), NPORT, "PUBLIC", first, "DERIVED")
    reasons = []
    if has_lei and gl_["registration_status"] != "ISSUED":
        reg = str(gl_["registration_status"])
        reasons.append({"LAPSED": f"LEI lapsed (renewal due {gl_['next_renewal']})", "DUPLICATE": "LEI is a duplicate registration",
                        "RETIRED": "LEI retired", "MERGED": "LEI merged into another"}.get(reg, f"LEI {reg.lower().replace('_', ' ')}"))
    if has_lei and gl_["entity_status"] not in ("ACTIVE", "NULL", None):  # NULL: a duplicate registration carries no entity status
        reasons.append(f"Entity {str(gl_['entity_status']).lower()}")
    if out["legal_name"]["status"] == "REVIEW":
        reasons.append("Legal name unlike the filings")
    if split:
        reasons.append("Issue ratings split IG / HY (simulated)")
    put("review_items", "; ".join(reasons) if reasons else "No open item", "Security master", "DERIVED", RUN_DATE, "REVIEW" if reasons else "DERIVED")
    status = "Needs review" if reasons else "No LEI" if not lei else "Active"
    put("record_status", status, "Security master", "DERIVED", RUN_DATE, "DERIVED")
    for s in ("registration_status", "entity_status"):
        if s in out and out[s]["value"] not in (None, "ISSUED", "ACTIVE", "NULL"):
            out[s]["status"] = "REVIEW"
    assert not set(out) - set(ISSUER_KEYS), f"issuer fields without a definition: {set(out) - set(ISSUER_KEYS)}"
    im_fields.extend(out[k] for k in ISSUER_KEYS if k in out)
    rating_moved = max((act_dates[n] for n in set(names) if n in act_dates), default=None)
    im_rows.append(dict(
        issuer_id=iid, lei=lei, legal_name=out["legal_name"]["value"], name_source=out["legal_name"]["source"], name_filed=name_filed,
        names_filed=len(distinct), issuer_category=out["issuer_category"]["value"], country=out["country"]["value"],
        registration_status=gl_["registration_status"] if has_lei else None, entity_status=gl_["entity_status"] if has_lei else None,
        next_renewal=gl_["next_renewal"] if has_lei else None, ultimate_parent_lei=up, group_id=group_key[iid], group_name=group_name,
        group_issuers=int(group_size[group_key[iid]]), parent_reported=bool(up) or bool(has_lei and has(gl_["direct_parent_lei"])),
        issuer_rating=out.get("issuer_rating", {}).get("value"), issue_rating_range=out.get("issue_rating_range", {}).get("value"),
        rating_split=split, securities=len(grp), in_default=int((debt["is_default"] == "Y").sum()) if len(debt) else 0, funds=",".join(funds),
        market_value_usd=mv, pct_of_book=100 * mv / book_value, first_reported=first, review_items="; ".join(reasons) or None,
        record_status=status, rating_last_action=rating_moved))
    for f in funds:
        held = fh[(fh["fund_ticker"] == f) & fh["security_id"].isin(grp["security_id"])]
        im_exposure.append(dict(issuer_id=iid, fund_ticker=f, securities=len(held), market_value_usd=float(held["value_usd"].sum()),
                                pct_nav=float(held["pct_nav"].sum())))
issuer_master, im_fields, issuer_exposure = pd.DataFrame(im_rows), pd.DataFrame(im_fields), pd.DataFrame(im_exposure)

# Issuer audit trail: a tracked field that differs from the previous build is kept, as for securities.
IM_HIST_COLS = ["issuer_id", "field", "old_value", "new_value", "changed_on", "source", "cause", "simulated"]
im_history = pd.DataFrame(columns=IM_HIST_COLS)
im_tracked = set(im_dictionary[im_dictionary["tracked"]]["field"])
if spark.catalog.tableExists(f"{G}issuer_master_fields"):
    _before = spark.table(f"{G}issuer_master_fields").select("issuer_id", "field", "value").toPandas()
    if spark.catalog.tableExists(f"{G}issuer_master_history"):
        im_history = spark.table(f"{G}issuer_master_history").toPandas()[IM_HIST_COLS]
    _both = im_fields.merge(_before, on=["issuer_id", "field"], suffixes=("", "_before"))
    _moved = _both[_both["field"].isin(im_tracked) & (_both["value"].fillna("") != _both["value_before"].fillna(""))]
    im_history = pd.concat([im_history, pd.DataFrame([dict(issuer_id=m.issuer_id, field=m.field, old_value=m.value_before, new_value=m.value,
                                                            changed_on=TODAY, source=m.source, cause="Value changed since the previous build of the master",
                                                            simulated=m.source_type == "SIM") for m in _moved.itertuples()], columns=IM_HIST_COLS)],
                           ignore_index=True).drop_duplicates(["issuer_id", "field", "changed_on", "new_value"])
im_history["changed_on"] = [to_date(d) for d in im_history["changed_on"]]
im_history["label"] = im_history["field"].map({k: lab for k, _, lab, *_ in ISSUER_FIELDS})
_im_moved = im_history.groupby(["issuer_id", "field"])["changed_on"].max().to_dict()
_im_first = issuer_master.set_index("issuer_id")["first_reported"].to_dict()
_im_rating = issuer_master.set_index("issuer_id")["rating_last_action"].to_dict()
_im_group = {k: g for k, g, *_ in ISSUER_FIELDS}
_latest_filing = max(filed_on.values())


def im_last_changed(f) -> dt.date:
    if (f.issuer_id, f.field) in _im_moved:
        return _im_moved[(f.issuer_id, f.field)]
    if _im_group[f.field] == "Holdings":
        return _latest_filing
    if _im_group[f.field] == "Credit" and f.source_type == "SIM" and has(_im_rating.get(f.issuer_id)):
        return to_date(_im_rating[f.issuer_id])
    return _im_first[f.issuer_id]


im_fields["last_changed"] = [im_last_changed(f) for f in im_fields.itertuples()]
issuer_master["fields_to_review"] = issuer_master["issuer_id"].map(im_fields[im_fields["status"] == "REVIEW"].groupby("issuer_id").size()).fillna(0).astype(int)
issuer_master = issuer_master.drop(columns=["rating_last_action"])

# ── 9. ratings feed history + rating actions ────────────────────────────

rating_actions = actions_df.drop(columns=["day_idx"]) if len(actions_df) else pd.DataFrame()
if len(rating_actions):
    m = sec.drop_duplicates("issuer_name").set_index("issuer_name")
    rating_actions["new_rating"] = [m.at[a.issuer_name, {"S&P": "sp_rating", "Moody's": "moodys_rating", "Fitch": "fitch_rating"}[a.agency]]
                                    for a in rating_actions.itertuples()]
    rating_actions["outlook"] = np.where(rating_actions["action"] == "DOWNGRADE", "Negative", "Stable")

# ── 10. feed catalog + delivery history ─────────────────────────────────

FEEDS = [
    # id, vendor, name, category, method, sla_h (ET), cadence, source_type, marketplace alternative
    # SLA hours, cadences and Marketplace alternatives are illustrative demo assumptions. The listings were not verified.
    ("vendor_ice", "ICE", "ICE Data Services (IDC) Evaluated Pricing", "Pricing", "SFTP", 16.75, "Daily", "SIMULATED", "ICE Data Services via Delta Sharing (on request)"),
    ("vendor_bval", "Bloomberg", "Bloomberg BVAL Evaluated Pricing", "Pricing", "Bloomberg Data License (SFTP)", 17.5, "Daily", "SIMULATED", "Bloomberg Data License Plus cloud delivery"),
    ("vendor_lseg", "LSEG", "LSEG (Refinitiv) Evaluated Pricing", "Pricing", "SFTP", 18.0, "Daily", "SIMULATED", "Marketplace: LSEG Historical Fixed Income Analytics"),
    ("vendor_pdir", "J.P. Morgan", "PricingDirect", "Pricing", "SFTP", 19.0, "Daily", "SIMULATED", None),
    ("vendor_markit", "S&P Global", "Markit Loan Pricing (WSO)", "Pricing", "SFTP", 18.0, "Daily", "SIMULATED", "Marketplace: S&P Global listings"),
    ("vendor_lpc", "LSEG", "LSEG LPC Loan Pricing", "Pricing", "SFTP", 18.5, "Daily", "SIMULATED", "Marketplace: LSEG Loan Connector: LPC"),
    ("vendor_broker", "Dealers", "Broker quotes (Level 3)", "Pricing", "Email / Excel", 17.0, "Daily", "SIMULATED", None),
    ("vendor_exch", "Exchanges", "Exchange closing prices (US equities)", "Pricing", "API", 16.25, "Daily", "REAL", None),
    ("treasury_curve", "US Treasury", "Daily Treasury Par Yield Curve", "Rates", "HTTPS CSV", 18.0, "Daily", "REAL", None),
    ("fred_ice_bofa", "ICE / FRED", "ICE BofA OAS and total-return indices", "Index", "API", 8.0 + 24, "Daily (T+1)", "REAL", None),
    ("index_icebofa_const", "ICE", "ICE BofA index constituents", "Index", "SFTP", 20.0, "Daily", "SIMULATED", "Marketplace: Rimes Global Benchmark & Index Data"),
    ("index_bbg_const", "Bloomberg", "Bloomberg US Aggregate / MBS constituents", "Index", "SFTP", 21.0, "Daily", "SIMULATED", "Marketplace: Rimes Global Benchmark & Index Data"),
    ("index_bbg_muni", "Bloomberg", "Bloomberg Municipal Bond index constituents", "Index", "SFTP", 21.0, "Daily", "SIMULATED", "Marketplace: Rimes Global Benchmark & Index Data"),
    ("muni_aaa_scale", "Municipal scale provider", "AAA municipal yield scale", "Rates", "SFTP", 15.5, "Daily", "SIMULATED", None),
    ("index_sp500_const", "SEC EDGAR", "S&P 500 constituents (proxy: index ETF N-PORT holdings)", "Index", "API", None, "Quarterly (60-day lag)", "REAL",
     "Marketplace: S&P Global listings"),
    ("rating_sp", "S&P Global Ratings", "S&P issuer and issue ratings", "Ratings", "SFTP", 6.0 + 24, "Daily", "SIMULATED", None),
    ("rating_moodys", "Moody's", "Moody's ratings (Risk Data Suite)", "Ratings", "SFTP", 6.0 + 24, "Daily", "SIMULATED", "Marketplace: Moody's Risk Data Suite - Instrument Ratings"),
    ("rating_fitch", "Fitch", "Fitch ratings", "Ratings", "SFTP", 6.0 + 24, "Daily", "SIMULATED", None),
    ("sec_nport", "SEC EDGAR", "Form N-PORT holdings (three public funds)", "Reference", "API", None, "Quarterly (60-day lag)", "REAL", None),
    ("gleif_lei", "GLEIF", "LEI legal entity records", "Reference", "API", 7.0, "Daily", "REAL", None),
    ("openfigi", "OpenFIGI", "FIGI identifier mapping", "Reference", "API", None, "On demand", "REAL", None),
    ("yahoo_prices", "Market data", "Bond fund NAVs", "Fund", "API", 18.5, "Daily", "REAL", "Marketplace: LSEG Lipper on Databricks"),
]
catalog = pd.DataFrame(FEEDS, columns=["feed_id", "vendor", "feed_name", "category", "delivery_method", "sla_hour_et", "cadence",
                                       "source_type", "marketplace_alternative"])
# Only public feeds are fetched into the landing volume. Simulated feeds have no landing file, so no path is published.
# Exchange closes come from the Yahoo fetch, which lands under yahoo_prices.
FETCH_FEED = {"vendor_exch": "yahoo_prices"}  # which fetch() feed backs a catalog feed, when the ids differ
catalog["landing_path"] = [f"{LAND}/{FETCH_FEED.get(fid, fid)}" if st == "REAL" else None
                           for fid, st in zip(catalog["feed_id"], catalog["source_type"])]

# Arrival times. Simulated feeds are modeled. A public feed gets the real fetch time of the ingest run that first saw
# the data for a business date; that time is carried forward by later runs. History from before this was recorded,
# and anything else without a recorded fetch, stays modeled. Publication time at the source is never recorded.
fetched_ok = {r["feed_id"] for r in run_log if not r["error"] and r["bytes"]}
FETCH_TS = pd.Timestamp(NOW_UTC.replace(tzinfo=None))
prev_fetched: dict[tuple, pd.Timestamp] = {}
prev_had_rows: set[tuple] = set()
have_prev = False
if spark.catalog.tableExists(f"{G}feed_deliveries"):
    _prev = spark.table(f"{G}feed_deliveries")
    if "arrival_basis" in _prev.columns:
        have_prev = True
        for p in _prev.select("feed_id", "business_date", "arrival_ts", "arrival_basis", "row_count").toPandas().itertuples():
            if p.arrival_basis == "fetched" and not pd.isna(p.arrival_ts):
                prev_fetched[(p.feed_id, p.business_date)] = pd.Timestamp(p.arrival_ts)
            if p.row_count and p.row_count > 0:
                prev_had_rows.add((p.feed_id, p.business_date))

vp_counts = vendor_prices.groupby(["as_of_date", "vendor"]).size()
expected_counts = {VKEYS[k]: int(cover[:, k].sum()) for k in range(V)}
n_rated = int(sec["sp_rating"].notna().sum())
INDEX_OF_FEED = {"index_icebofa_const": "ICE BofA", "index_bbg_const": "Bloomberg US MBS", "index_bbg_muni": "Bloomberg Municipal"}
n_index = {f: int(sec["index_membership"].fillna("").str.startswith(pre).sum()) for f, pre in INDEX_OF_FEED.items()}
tsy_dates_set = set(tsy["date"])
fred_dates = set(fred.dropna(subset=["BAMLH0A0HYM2"])["date"])
yahoo_dates = set(yahoo[yahoo["ticker"] == FUND_TICKERS[0]]["date"]) if len(yahoo) else set()
exch_dates = set(yahoo[yahoo["kind"] == "equity_close"]["date"]) if len(yahoo) else set()
# Business dates for which each public feed really returned data in this run.
REAL_DATES = {"treasury_curve": tsy_dates_set, "fred_ice_bofa": fred_dates, "yahoo_prices": yahoo_dates, "vendor_exch": exch_dates,
              "gleif_lei": {TODAY}}
VENDOR_OF_FEED = {v: k for k, v in FEED_OF_VENDOR.items()}

deliveries = []
for f in catalog.itertuples():
    if f.sla_hour_et is None or pd.isna(f.sla_hour_et):
        continue
    for i, d in enumerate(deliv_days):
        g = rng("deliv", f.feed_id, d.isoformat())
        expected = et_ts(d, f.sla_hour_et)
        lead_h = float(np.clip(g.normal(0.7, 0.35), 0.05, 2.0))
        arrival = expected - pd.Timedelta(hours=lead_h)
        status, detail, schema_drift = "DELIVERED", None, False
        if f.feed_id in VENDOR_OF_FEED:
            rows = int(vp_counts.get((d, VENDOR_OF_FEED[f.feed_id]), 0))
            exp_rows = expected_counts[VENDOR_OF_FEED[f.feed_id]]
        elif f.feed_id.startswith("rating_"):
            rows = exp_rows = n_rated if f.feed_id != "rating_fitch" else int(sec["fitch_rating"].notna().sum())
        elif f.feed_id.startswith("index_"):
            rows = exp_rows = n_index[f.feed_id]
        elif f.feed_id == "muni_aaa_scale":
            rows = exp_rows = len(MUNI_TENORS)
        elif f.feed_id == "treasury_curve":
            rows, exp_rows = (len(TENORS) if d in tsy_dates_set else 0), len(TENORS)
        elif f.feed_id == "fred_ice_bofa":
            rows, exp_rows = (len(FRED_SERIES) if d in fred_dates else 0), len(FRED_SERIES)
        elif f.feed_id == "yahoo_prices":
            rows, exp_rows = (len(FUND_TICKERS) if d in yahoo_dates else 0), len(FUND_TICKERS)
        elif f.feed_id == "vendor_exch":
            rows = exp_rows = expected_counts["EXCH"]
        else:
            rows = exp_rows = 1
        inc = inc_by.get((f.feed_id, i))
        if inc:
            detail = inc["detail"]
            if inc["kind"] == "LATE":
                status, arrival = "LATE", expected + pd.Timedelta(hours=inc["late_h"])
            elif inc["kind"] == "MISSING":
                status, arrival, rows = "MISSING", None, 0
            elif inc["kind"] == "PARTIAL":
                status = "PARTIAL"
            elif inc["kind"] == "SCHEMA_DRIFT":
                schema_drift = True
        elif g.random() < 0.025:
            status, arrival = "LATE", expected + pd.Timedelta(minutes=int(g.integers(12, 95)))
            detail = "Late delivery"
        if f.source_type == "REAL" and rows == 0 and f.feed_id != "vendor_exch":
            status, arrival, detail = "MISSING", None, "No observation published for this date"
        due_passed = expected <= pd.Timestamp(NOW_UTC.replace(tzinfo=None))
        if f.source_type != "REAL" and d not in days:  # today, before the evening run has priced it
            status, arrival, rows, detail = "PENDING", None, 0, "Awaiting the 21:30 ET evening run" if due_passed else "Not yet due"
        elif not due_passed:
            # A public feed counts as in before its SLA only when the source really returned this date.
            if f.source_type == "REAL" and rows > 0 and (f.feed_id not in REAL_DATES or d in REAL_DATES[f.feed_id]):
                pass
            else:
                status, arrival, rows, detail = "PENDING", None, 0, "Not yet due"
        elif f.source_type == "REAL" and status == "MISSING" and d == deliv_days[-1]:
            status, detail = "LATE", "Due but not yet published at source"
        basis = "modeled"
        if f.source_type == "REAL" and arrival is not None:
            key = (f.feed_id, d)
            # These two feeds always report a row count, so the count is no evidence that the date was seen before.
            seen_before = d != TODAY if f.feed_id in ("vendor_exch", "gleif_lei") else key in prev_had_rows
            first_seen_now = (have_prev and not seen_before and d in REAL_DATES.get(f.feed_id, ())
                              and FETCH_FEED.get(f.feed_id, f.feed_id) in fetched_ok)
            if key in prev_fetched:
                arrival, basis = prev_fetched[key], "fetched"
            elif first_seen_now:
                arrival, basis = FETCH_TS, "fetched"
            if basis == "fetched":  # no modeled lateness on a row that carries a real time
                status, detail = "DELIVERED", "Fetched by the ingest run. Publication time at the source is not recorded"
        # A fetch time follows the job schedule, not the source's publication time, so it is not scored against the SLA.
        mins = None if arrival is None or basis == "fetched" else round((arrival - expected).total_seconds() / 60, 1)
        deliveries.append(dict(feed_id=f.feed_id, business_date=d, expected_ts=expected, arrival_ts=arrival, status=status,
                               row_count=rows, expected_rows=exp_rows, schema_drift=schema_drift, detail=detail,
                               arrival_basis=basis, minutes_vs_sla=mins))
deliveries = pd.DataFrame(deliveries)

# N-PORT: one row per reporting period (real filing dates, all anchor funds), plus the next expected filing
for period in sorted({m["period_date"] for m in filing_meta}):
    ms = [m for m in filing_meta if m["period_date"] == period]
    pdate = dt.date.fromisoformat(period)
    due = pdate + dt.timedelta(days=60)
    fd = max(dt.date.fromisoformat(m["filing_date"]) for m in ms)
    deliveries = pd.concat([deliveries, pd.DataFrame([dict(
        feed_id="sec_nport", business_date=pdate, expected_ts=et_ts(due, 17.5), arrival_ts=et_ts(fd, 17.0),
        status="DELIVERED" if fd <= due else "LATE", row_count=int(raw_holdings["accession"].isin([m["accession"] for m in ms]).sum()),
        expected_rows=None, schema_drift=False, detail="Accessions " + ", ".join(f"{m['accession']} ({m['fund_ticker']})" for m in ms),
        arrival_basis="filing_date",  # real filing date; 17:00 ET is a placeholder
        minutes_vs_sla=round((et_ts(fd, 17.0) - et_ts(due, 17.5)).total_seconds() / 60, 1))])], ignore_index=True)
_ipd, _ifd = dt.date.fromisoformat(index_meta["period_date"]), dt.date.fromisoformat(index_meta["filing_date"])
deliveries = pd.concat([deliveries, pd.DataFrame([dict(
    feed_id="index_sp500_const", business_date=_ipd, expected_ts=et_ts(_ipd + dt.timedelta(days=60), 17.5), arrival_ts=et_ts(_ifd, 17.0),
    status="DELIVERED" if _ifd <= _ipd + dt.timedelta(days=60) else "LATE", row_count=len(index_const), expected_rows=None, schema_drift=False,
    detail=f"Accession {index_meta['accession']} ({index_meta['series_name']})", arrival_basis="filing_date",
    minutes_vs_sla=round((et_ts(_ifd, 17.0) - et_ts(_ipd + dt.timedelta(days=60), 17.5)).total_seconds() / 60, 1))])], ignore_index=True)
next_period = (pd.Timestamp(ANCHOR) + pd.offsets.QuarterEnd(1)).date()
deliveries = pd.concat([deliveries, pd.DataFrame([dict(
    feed_id="sec_nport", business_date=next_period, expected_ts=et_ts(next_period + dt.timedelta(days=60), 17.5), arrival_ts=None,
    status="PENDING", row_count=0, expected_rows=None, schema_drift=False,
    detail=f"Next filing for period {next_period} due {next_period + dt.timedelta(days=60)}", arrival_basis="filing_date", minutes_vs_sla=None)])],
    ignore_index=True)

# ── 11. data quality checks (real public data, except the one check on simulated ratings) ──

dq = []


def check(feed, name, failed_df, total, severity, note):
    dq.append(dict(feed_id=feed, check_name=name, failed=int(len(failed_df)), total=int(total), severity=severity, note=note,
                   sample=", ".join(failed_df.head(6).astype(str).tolist()) if len(failed_df) else None, checked_at=NOW_UTC.replace(tzinfo=None)))


check("sec_nport", "Missing CUSIP (000000000)", h[h["cusip"] == "000000000"]["issuer_name"], len(h), "MEDIUM",
      "Non-US or private positions filed without CUSIP; keyed by ISIN or internal id")
check("sec_nport", "Defaulted securities (isDefault = Y)", h[h["is_default"] == "Y"]["issuer_name"], len(h), "HIGH", "No vendor price expected; needs a recovery-based fair value")
check("sec_nport", "Level 3 fair value", h[h["fair_value_level"] == "3"]["issuer_name"], len(h), "HIGH", "No vendor evaluation; needs a fair value process")
check("sec_nport", "Missing LEI", h[h["lei"].isna()]["issuer_name"], len(h), "LOW", "Issuer without LEI in filing")
lapsed = sec[sec["registration_status"].notna() & (sec["registration_status"] != "ISSUED")].drop_duplicates("lei")
check("gleif_lei", "LEI not ISSUED (lapsed/retired)", lapsed["issuer_name"], int(sec["lei"].notna().sum()), "MEDIUM", "Counterparty KYC refresh needed")
nomatch = sec[~sec["figi"].map(has)]  # includes internal ids (no CUSIP or ISIN), which cannot be sent to OpenFIGI
check("openfigi", "No FIGI (identifier not found, or no CUSIP or ISIN to map)", nomatch["security_id"], len(sec), "MEDIUM",
      "Security master setup incomplete; manual mapping")
name_diff = sec[sec["lei_legal_name"].notna() & (sec["lei_legal_name"].str.upper().str[:8] != sec["issuer_name"].str.upper().str[:8])].drop_duplicates("lei")
check("gleif_lei", "Issuer name differs from LEI legal name", name_diff["issuer_name"], int(sec["lei"].notna().sum()), "LOW",
      "Security master name vs GLEIF legal name (subsidiary/rename)")
check("rating_sp", "IG/HY split across agencies (simulated ratings)", sec[sec["split_ig_hy"]]["display_ticker"], n_rated, "HIGH",
      "Simulated agency ratings, not real S&P, Moody's or Fitch data. Index and compliance eligibility differ by agency")
if len(prev):
    added = h[~h["security_id"].isin(prev["security_id"])]
    dropped = prev[~prev["security_id"].isin(h["security_id"])]
    check("sec_nport", "New securities since prior filing", added["issuer_name"], len(h), "INFO", "Need security master setup")
    check("sec_nport", "Securities exited since prior filing", dropped["issuer_name"], len(prev), "INFO", "Close out pricing coverage")
dq = pd.DataFrame(dq)

# ── 12. model fidelity vs each fund's real NAV ──────────────────────────

gp = golden.pivot(index="as_of_date", columns="security_id", values="golden_price").reindex(days).ffill()
pos = fh.merge(sec[["security_id", "display_ticker", "liq_class", "is_equity", "matched"]], on="security_id")  # priced positions, fund x security
day_count = np.array([(d - ANCHOR).days for d in days])
fid = []
for f in FUNDS:
    start = next(i for i, d in enumerate(days) if d >= dt.date.fromisoformat(BOOK_META[f["ticker"]]["period_date"]))  # the book's own period
    hold_value = np.zeros(D)
    for r in pos[pos["fund_ticker"] == f["ticker"]].itertuples():
        px = gp[r.security_id].values
        if r.is_equity:
            hold_value += px * r.balance
        else:  # price plus coupon carry since the filing date, so it compares with a total-return NAV
            carry = r.coupon if has(r.coupon) and r.is_default != "Y" else 0
            hold_value += (px + carry * day_count / 365.0) / 100 * r.balance
    nav = yahoo[yahoo["ticker"] == f["ticker"]].set_index("date")["adj_close"] if len(yahoo) else pd.Series(dtype=float)
    nav = nav.reindex(sorted(set(nav.index) | set(days))).ffill().reindex(days)
    one = pd.DataFrame(dict(fund_ticker=f["ticker"], fund_name=FUND_NAME[f["ticker"]], as_of_date=days, model_holdings_value=hold_value,
                            fund_adj_nav=nav.values))
    one = one.iloc[start:].reset_index(drop=True)
    one["model_return_cum"] = one["model_holdings_value"] / one["model_holdings_value"].iloc[0] - 1
    one["nav_return_cum"] = one["fund_adj_nav"] / one["fund_adj_nav"].iloc[0] - 1
    fid.append(one)
fidelity = pd.concat(fid, ignore_index=True)
fidelity_corr = {one["fund_ticker"].iloc[0]: float(one["model_return_cum"].diff().corr(one["nav_return_cum"].diff())) for one in fid}

# The funds on the page: which filing each book comes from, and its benchmark.
funds_table = pd.DataFrame([dict(
    fund_ticker=f["ticker"], fund_name=FUND_NAME[f["ticker"]], series_id=f["series"], period_date=dt.date.fromisoformat(BOOK_META[f["ticker"]]["period_date"]),
    filing_date=dt.date.fromisoformat(BOOK_META[f["ticker"]]["filing_date"]), accession=BOOK_META[f["ticker"]]["accession"],
    net_assets_usd=BOOK_META[f["ticker"]]["net_assets"], positions_priced=int((pos["fund_ticker"] == f["ticker"]).sum()),
    benchmark=f["benchmark"], sort=i) for i, f in enumerate(FUNDS)])

# Fund holdings with their analytics, and fund-level duration and yield rolled up from them (value-weighted, filing values).
_golden = sm_attrs.drop_duplicates(["security_id", "attribute"]).pivot(index="security_id", columns="attribute", values="golden_value")
_cols = ["security_id", "display_ticker", "cusip", "isin", "title", "issuer_name", "issuer_id", "asset_cat", "is_equity", "is_muni", "is_float",
         "is_default", "coupon_kind", "coupon", "maturity_date", "years_to_mat", "ytm_est", "dur_rate", "dur_spread"]
fund_holdings = fh[["fund_ticker", "security_id", "balance", "value_usd", "pct_nav"]].merge(sec[_cols], on="security_id")
fund_holdings["fund_name"] = fund_holdings["fund_ticker"].map(FUND_NAME)
fund_holdings["asset_class"] = fund_holdings["security_id"].map(_golden["asset_class"])
fund_holdings["composite_rating"] = fund_holdings["security_id"].map(_golden["composite_rating"])
fund_holdings["coupon_kind"] = fund_holdings["coupon_kind"].map(lambda k: COUPON_KIND.get(k, k))
fund_holdings["period_date"] = fund_holdings["fund_ticker"].map(lambda t: dt.date.fromisoformat(BOOK_META[t]["period_date"]))
fund_holdings.loc[fund_holdings["is_equity"], ["dur_rate", "dur_spread"]] = np.nan
fund_holdings = fund_holdings.rename(columns={"dur_rate": "rate_duration", "dur_spread": "spread_duration", "ytm_est": "yield_estimate_pct",
                                              "is_muni": "is_tax_exempt_muni"})
fund_holdings["data_label"] = np.where(fund_holdings["is_equity"], "PUBLIC", "PUBLIC holdings, DERIVED analytics")
fund_holdings = fund_holdings.sort_values(["fund_ticker", "value_usd"], ascending=[True, False]).reset_index(drop=True)


def _wavg(x: pd.Series, w: pd.Series):
    ok = x.notna() & w.notna()
    return round(float((x[ok] * w[ok]).sum() / w[ok].sum()), 2) if w[ok].sum() > 0 else None


_fa = []
for f in FUNDS:
    b = fund_holdings[fund_holdings["fund_ticker"] == f["ticker"]]
    fi = b[~b["is_equity"]]
    na = float(BOOK_META[f["ticker"]]["net_assets"])
    notch = fi["composite_rating"].map(lambda r: SP.index(r) if r in SP else None)
    _fa.append(dict(
        fund_ticker=f["ticker"], fund_name=FUND_NAME[f["ticker"]], period_date=dt.date.fromisoformat(BOOK_META[f["ticker"]]["period_date"]),
        net_assets_usd=na, holdings=len(b), fixed_income_holdings=len(fi),
        priced_value_usd=round(float(b["value_usd"].sum()), 2), fixed_income_value_usd=round(float(fi["value_usd"].sum()), 2),
        fixed_income_pct_nav=round(100 * float(fi["value_usd"].sum()) / na, 2) if na else None,
        rate_duration=_wavg(fi["rate_duration"], fi["value_usd"]), spread_duration=_wavg(fi["spread_duration"], fi["value_usd"]),
        rate_duration_nav_basis=round(float((fi["rate_duration"].fillna(0) * fi["value_usd"]).sum()) / na, 2) if len(fi) and na else None,
        yield_estimate_pct=_wavg(fi["yield_estimate_pct"], fi["value_usd"]),
        yield_coverage_pct=round(100 * float(fi.loc[fi["yield_estimate_pct"].notna(), "value_usd"].sum()) / float(fi["value_usd"].sum()), 1) if len(fi) else None,
        avg_years_to_maturity=_wavg(fi["years_to_mat"], fi["value_usd"]), avg_coupon_pct=_wavg(fi["coupon"], fi["value_usd"]),
        investment_grade_pct=round(100 * float(fi.loc[notch <= 9, "value_usd"].sum()) / float(fi["value_usd"].sum()), 1) if len(fi) else None,
        high_yield_pct=round(100 * float(fi.loc[notch > 9, "value_usd"].sum()) / float(fi["value_usd"].sum()), 1) if len(fi) else None,
        floating_rate_pct=round(100 * float(fi.loc[fi["is_float"], "value_usd"].sum()) / float(fi["value_usd"].sum()), 1) if len(fi) else None,
        benchmark=f["benchmark"], data_label="DERIVED" if len(fi) else "PUBLIC"))
fund_analytics = pd.DataFrame(_fa)

# Benchmark constituents (proxy) against the fund that is measured against it.
_bench = next(f["ticker"] for f in FUNDS if f["benchmark"] == SP500_PROXY["index"])
_fw = fh[fh["fund_ticker"] == _bench].set_index("security_id")["pct_nav"].to_dict()
_tick = dict(zip(sec["security_id"], sec["display_ticker"]))
index_table = pd.DataFrame([dict(
    index_name=SP500_PROXY["label"], security_id=r.security_id, issuer_name=r.issuer_name, cusip=r.cusip,
    display_ticker=_tick.get(r.security_id) or r.ticker, index_weight_pct=round(r.pct_nav, 4), in_book=r.security_id in _tick,
    matched_on=r.matched_on, fund_ticker=_bench,
    fund_weight_pct=round(_fw[r.security_id], 4) if r.security_id in _fw else None,
    active_weight_pct=round(_fw.get(r.security_id, 0.0) - r.pct_nav, 4), proxy_period=dt.date.fromisoformat(index_meta["period_date"]),
    proxy_source=index_meta["series_name"]) for r in index_const.itertuples()])

# ── 12b. position and cash reconciliation: Charles River IBOR vs State Street custody (simulated) ──
#
# The book is real (N-PORT quantities). Everything that moves it is simulated: per business day the job generates
# trades, settlement fails, paydowns, partial calls, coupons, fees and shareholder flows, each booked by the two
# sides on its own date. A break is an item the two sides have booked differently on the reconciliation date.
# Owners, lags and probabilities are illustrative demo assumptions.

RECON_DATE = days[-1]
RECON_START = max(1, last - 7)  # first business day of simulated activity


def add_bdays(d: dt.date, n: int) -> dt.date:
    while n > 0:
        d += dt.timedelta(days=1)
        n -= d.weekday() < 5
    return d


def day_at(i: int) -> dt.date:
    return days[i] if i < D else add_bdays(days[-1], i - last)


BREAKS = {
    # type: (side that is behind, owner, review status, what happened)
    "TIMING": ("Custody", "Auto-matched", "Expected to clear", "Trade booked in the IBOR on trade date; custody is on a settled basis"),
    "FAILED_TRADE": ("Custody", "Trade Settlements", "In review", "Trade did not settle on the contractual date"),
    "PAYDOWN_FACTOR": ("IBOR", "Asset Servicing", "In review", "Custodian applied the new pool factor; the IBOR still holds the prior face"),
    "PARTIAL_CALL": ("IBOR", "Asset Servicing", "In review", "Custodian processed a partial call; the IBOR still holds the full position"),
    "SECURITY_NOT_SET_UP": ("IBOR", "Enterprise Data Management", "Open", "Held in custody; not set up in the IBOR security master (no FIGI match)"),
    "PRICE_DIFFERENCE": ("None", "Pricing and Valuation", "Open", "Quantities agree; the two sides price the position outside tolerance"),
    "COUPON_NOT_RECEIVED": ("Custody", "Asset Servicing", "Custodian inquiry", "Coupon accrued and booked in the IBOR on pay date; not yet credited by the custodian"),
    "DIVIDEND_NOT_RECEIVED": ("Custody", "Asset Servicing", "Custodian inquiry", "Dividend booked in the IBOR on pay date; not yet credited by the custodian"),
    "FEE_NOT_BOOKED": ("IBOR", "Fund Accounting", "Open", "Custody fee debited by the custodian; not yet booked in the IBOR"),
    "FLOW_ESTIMATE": ("IBOR", "Fund Accounting", "Expected to clear", "IBOR holds the transfer agent's estimate; the custodian holds the final net flow"),
}
gp_last = gp.iloc[-1].to_dict()
vp_last = {(r.security_id, r.vendor): r.price for r in vendor_prices[vendor_prices["as_of_date"] == RECON_DATE].itertuples()}
hier_of = dict(zip(sec["security_id"], hier))
tol_of = dict(zip(sec["security_id"], tol_abs))
net_assets = {tk: m["net_assets"] for tk, m in BOOK_META.items()}

pos_rows, cash_rows, cash_bal = [], [], []


def reconcile_fund(f: dict) -> None:
    """Simulate one fund's activity on both sides and append its position rows, cash movements and cash balance."""
    tk = f["ticker"]
    book = pos[pos["fund_ticker"] == tk].reset_index(drop=True)
    ibor_adj: dict[str, float] = {}     # security -> quantity booked in the IBOR on top of the filing quantity
    cust_adj: dict[str, float] = {}     # same for custody
    brk: dict[str, dict] = {}           # security -> open position break
    touched: set[str] = set()           # one simulated event per position
    seq = 0

    def open_break(kind: str, opened_idx: int, clear_idx: int | None, **kw) -> dict:
        nonlocal seq
        seq += 1
        behind, owner, review, what = BREAKS[kind]
        return dict(break_type=kind, break_id=f"RB-{day_at(opened_idx):%y%m%d}-{tk}-{seq:03d}", opened_date=day_at(opened_idx),
                    age_days=last - opened_idx, expected_clear_date=day_at(clear_idx) if clear_idx is not None else None,
                    side_behind=behind, owner=owner, review_status=review, note=what, **kw)

    def cash(i: int, kind: str, ibor: float | None, cust: float | None, r=None, brk_: dict | None = None, trade_id: str | None = None):
        cash_rows.append(dict(fund_ticker=tk, currency="USD", value_date=days[i], activity_type=kind,
                              security_id=r.security_id if r is not None else None, display_ticker=r.display_ticker if r is not None else None,
                              ibor_amount_usd=None if ibor is None else round(ibor, 2), custody_amount_usd=None if cust is None else round(cust, 2),
                              trade_id=trade_id, status="BREAK" if brk_ else "MATCHED",
                              **{k: (brk_ or {}).get(k) for k in ("break_type", "break_id", "opened_date", "age_days", "expected_clear_date",
                                                                    "side_behind", "owner", "review_status", "note")}))

    def pick(g, mask=None):
        """A position of this fund without a simulated event yet, or None."""
        idx = [k for k in (np.flatnonzero(mask) if mask is not None else range(len(book))) if book.at[k, "security_id"] not in touched]
        if not idx:
            return None
        r = book.iloc[int(g.choice(idx))]
        touched.add(r.security_id)
        return r

    # pools and tranches that pay down principal; TBA contracts have no factor
    is_sec = (book["asset_cat"].isin(["ABS-MBS", "ABS-O"]) & ~book["title"].fillna("").str.contains("TBA")).to_numpy()
    is_callable_muni = book["liq_class"].isin(["MUNI", "MUNI_HY"]).to_numpy() & f["tax_exempt"]
    coupon_day = {}                      # (month, day) -> index of the business day a coupon dated then is paid
    for i in range(RECON_START, D):
        d = days[i - 1] + dt.timedelta(days=1)
        while d <= days[i]:
            coupon_day[(d.month, d.day)] = i
            d += dt.timedelta(days=1)

    opening = round(net_assets[tk] * 0.006, 2)
    traded = 0.0                         # net cash of the trades booked so far: buys are funded by sales
    for i in range(RECON_START, D):
        g = rng("recon", tk, days[i].isoformat())
        # trades: the IBOR books on trade date, custody on settlement (T+1)
        for n in range(int(g.integers(5, 12))):
            r = pick(g)
            if r is None:
                break
            unit = 1 if r.is_equity else 0.01
            lot = 100 if r.is_equity else 1000
            # a buy when cash allows, a sale when the trades so far have drawn cash down
            side = 1 if g.random() < float(np.clip(0.5 + traded / (2 * opening), 0.15, 0.85)) else -1
            qty = max(lot, round(r.balance * g.uniform(0.02, 0.12) / lot) * lot)
            amount = -side * qty * float(gp.iloc[i][r.security_id]) * unit
            traded += amount
            trade_id = f"T{days[i]:%y%m%d}-{tk}-{n + 1:02d}"
            settle = i + 1
            actual = settle + (int(g.integers(2, 6)) if g.random() < 0.06 else 0)
            ibor_adj[r.security_id] = side * qty
            if actual <= last:
                cust_adj[r.security_id] = side * qty
                cash(settle, "TRADE_SETTLEMENT", amount, amount, r, trade_id=trade_id)
            elif settle > last:
                brk[r.security_id] = open_break("TIMING", i, settle, trade_id=trade_id)
            else:
                b = brk[r.security_id] = open_break("FAILED_TRADE", settle, actual, trade_id=trade_id)
                cash(settle, "TRADE_SETTLEMENT", amount, None, r, b, trade_id)
        # principal events: custody applies them on the day, the IBOR after a lag
        for kind, mask, p, lag_lo, lag_hi in (("PAYDOWN_FACTOR", is_sec, 0.6, 1, 4), ("PARTIAL_CALL", is_callable_muni, 0.4, 2, 6)):
            if g.random() >= p:
                continue
            r = pick(g, mask)
            if r is None:
                continue
            qty = round(r.balance * g.uniform(0.004, 0.02), 2) if kind == "PAYDOWN_FACTOR" else max(5000, round(r.balance * g.uniform(0.03, 0.15) / 5000) * 5000)
            booked = i + int(g.integers(lag_lo, lag_hi))
            cust_adj[r.security_id] = -qty
            if booked <= last:
                ibor_adj[r.security_id] = -qty
                cash(i, "PRINCIPAL", qty, qty, r)
            else:
                b = brk[r.security_id] = open_break(kind, i, booked)
                cash(i, "PRINCIPAL", None, qty, r, b)
        # shareholder flows from the transfer agent: an estimate on the day, the final the next morning
        flow = round(net_assets[tk] * float(g.normal(0, 0.0004)), 2)
        if i < last:
            cash(i, "SHAREHOLDER_FLOW", flow, flow)
        else:
            est = round(flow * (1 + float(g.normal(0, 0.03))), 2)
            cash(i, "SHAREHOLDER_FLOW", est, flow, brk_=open_break("FLOW_ESTIMATE", i, i + 1))

    # semiannual coupons on fixed-rate bonds, on the maturity day and six months from it
    for r in book.itertuples():
        md = pd.to_datetime(r.maturity_date, errors="coerce")
        if r.is_equity or r.coupon_kind != "Fixed" or not has(r.coupon) or not r.coupon or r.is_default == "Y" or pd.isna(md):
            continue
        i = coupon_day.get((md.month, md.day), coupon_day.get(((md.month + 5) % 12 + 1, md.day)))
        if i is None:
            continue
        g = rng("coupon", tk, r.security_id, days[i].isoformat())
        amount = r.balance * r.coupon / 100 / 2
        credited = i + (int(g.integers(3, 12)) if g.random() < 0.06 else 0)  # a late credit takes days to chase
        if credited <= last:
            cash(i, "COUPON", amount, amount, r)
        else:
            cash(i, "COUPON", amount, None, r, open_break("COUPON_NOT_RECEIVED", i, credited))
    # quarterly dividends on common stock: a simulated pay date in the window for about a third of the names and an
    # illustrative yield of 0.5% to 3.5%, credited by the custodian on the pay date like a coupon
    for r in book[book["asset_cat"] == "EC"].itertuples():
        g = rng("dividend", tk, r.security_id, days[RECON_START].isoformat())
        px = gp_last.get(r.security_id)
        if g.random() >= 0.33 or px is None or np.isnan(px):
            continue
        i = int(g.integers(RECON_START, D))
        amount = r.balance * px * float(g.uniform(0.005, 0.035)) / 4
        credited = i + (int(g.integers(3, 8)) if g.random() < 0.06 else 0)
        if credited <= last:
            cash(i, "DIVIDEND", amount, amount, r)
        else:
            cash(i, "DIVIDEND", amount, None, r, open_break("DIVIDEND_NOT_RECEIVED", i, credited))
    if last - 2 >= RECON_START:
        cash(last - 2, "CUSTODY_FEE", None, -round(net_assets[tk] * 0.00001, 2), brk_=open_break("FEE_NOT_BOOKED", last - 2, last + 2))
    # one position held in custody that the IBOR cannot book: its identifier has no FIGI match
    unmatched = book[(book["matched"] == False) & ~book["security_id"].isin(touched)]  # noqa: E712
    not_set_up = unmatched.sort_values("value_usd", ascending=False)["security_id"].head(1).tolist()
    for sid in not_set_up:
        brk[sid] = open_break("SECURITY_NOT_SET_UP", max(RECON_START, last - 3), None)

    for r in book.itertuples():
        unit = 1 if r.is_equity else 0.01
        cq = r.balance + cust_adj.get(r.security_id, 0.0)
        iq = None if r.security_id in not_set_up else r.balance + ibor_adj.get(r.security_id, 0.0)
        ipx = gp_last.get(r.security_id)          # the IBOR is fed the golden copy
        # the custodian prices from its own source: here the next vendor in the security's hierarchy
        cv = next((v for v in hier_of[r.security_id][1:] + hier_of[r.security_id][:1] if (r.security_id, v) in vp_last), None)
        cpx = vp_last.get((r.security_id, cv))
        b = brk.get(r.security_id)
        if b is None and iq == cq and ipx is not None and cpx is not None and abs(ipx - cpx) > tol_of[r.security_id]:
            b = open_break("PRICE_DIFFERENCE", last, None)
        imv = None if iq is None or ipx is None else iq * ipx * unit
        cmv = None if cpx is None else cq * cpx * unit
        pos_rows.append(dict(
            fund_ticker=tk, as_of_date=RECON_DATE, security_id=r.security_id, display_ticker=r.display_ticker, issuer_name=r.issuer_name,
            liq_class=r.liq_class, units=r.units, filing_quantity=r.balance, ibor_quantity=iq, custody_quantity=cq,
            quantity_diff=(iq or 0.0) - cq, ibor_price=ipx, custody_price=cpx, custody_price_source=cv, tolerance=float(tol_of[r.security_id]),
            ibor_market_value=imv, custody_market_value=cmv, market_value_diff=None if cmv is None else (imv or 0.0) - cmv,
            status="BREAK" if b else "MATCHED",
            **{k: (b or {}).get(k) for k in ("break_type", "break_id", "opened_date", "age_days", "expected_clear_date", "side_behind",
                                             "owner", "review_status", "note", "trade_id")}))

    mine = [c for c in cash_rows if c["fund_ticker"] == tk]
    ibor_bal = opening + sum(c["ibor_amount_usd"] or 0.0 for c in mine)
    cust_bal = opening + sum(c["custody_amount_usd"] or 0.0 for c in mine)
    open_items = [c for c in mine if c["status"] == "BREAK"]
    explained = sum((c["ibor_amount_usd"] or 0.0) - (c["custody_amount_usd"] or 0.0) for c in open_items)
    cash_bal.append(dict(fund_ticker=tk, fund_name=FUND_NAME[tk], currency="USD", as_of_date=RECON_DATE, opening_date=days[RECON_START - 1],
                         opening_balance_usd=opening, ibor_balance_usd=round(ibor_bal, 2), custody_balance_usd=round(cust_bal, 2),
                         difference_usd=round(ibor_bal - cust_bal, 2), open_items=len(open_items), explained_usd=round(explained, 2),
                         unexplained_usd=round(ibor_bal - cust_bal - explained, 2), activity_rows=len(mine)))


for f in FUNDS:
    reconcile_fund(f)
recon_positions = pd.DataFrame(pos_rows)
recon_cash_activity = pd.DataFrame(cash_rows)
recon_cash = pd.DataFrame(cash_bal)
recon_positions["fund_name"] = recon_positions["fund_ticker"].map(FUND_NAME)
assert (recon_cash["unexplained_usd"].abs() < 0.01).all(), "cash difference is not explained by the open items"

# ── 13. event tape ──────────────────────────────────────────────────────

ev = []
tick = master.set_index("security_id")["display_ticker"].to_dict()
for r in deliveries.itertuples():
    if r.status == "PENDING":
        continue
    ts = r.arrival_ts if r.arrival_ts is not None and not pd.isna(r.arrival_ts) else r.expected_ts
    sev = {"DELIVERED": "OK", "LATE": "WARN", "PARTIAL": "WARN", "MISSING": "ERROR"}[r.status]
    if r.schema_drift:
        sev = "WARN"
    msg = f"{r.status.title()}: {r.row_count:,} rows" + (f". {r.detail}" if r.detail else "")
    ev.append(dict(event_ts=ts, business_date=r.business_date, feed_id=r.feed_id, event_type="SCHEMA_DRIFT" if r.schema_drift else f"FILE_{r.status}",
                   severity=sev, security_id=None, message=msg))
ex_main = exceptions[exceptions["exception_type"] != "VENDOR_OUTLIER"]  # includes INFO large-move confirmations
for r in ex_main.itertuples():
    f = FEED_OF_VENDOR.get(r.vendor, "golden_copy")
    msg = f"{tick.get(r.security_id, r.security_id)}: {r.exception_type.replace('_', ' ').lower()}"
    if r.diff is not None and not pd.isna(r.diff):
        msg += f" ({r.vendor} {r.vendor_price:.3f} vs consensus {r.consensus_price:.3f})"
    ev.append(dict(event_ts=et_ts(r.as_of_date, 19.5), business_date=r.as_of_date, feed_id=f, event_type=r.exception_type,
                   severity={"HIGH": "ERROR", "INFO": "INFO"}.get(r.severity, "WARN"), security_id=r.security_id, message=msg))
for r in challenges.itertuples():
    t = tick.get(r.security_id, r.security_id)
    ev.append(dict(event_ts=et_ts(r.opened_date, 20.0), business_date=r.opened_date, feed_id=FEED_OF_VENDOR[r.vendor],
                   event_type="CHALLENGE_OPENED", severity="WARN", security_id=r.security_id,
                   message=f"Simulated challenge {r.challenge_id} raised to {r.vendor} on {t}: {r.reason.replace('_', ' ').lower()}"))
    if r.resolved_date is not None and not pd.isna(r.resolved_date):
        ev.append(dict(event_ts=et_ts(r.resolved_date, 11.0), business_date=r.resolved_date, feed_id=FEED_OF_VENDOR[r.vendor],
                       event_type="CHALLENGE_RESOLVED", severity="OK", security_id=r.security_id,
                       message=f"Simulated challenge {r.challenge_id} {t}: {r.vendor_response.lower()}"))
for r in (rating_actions.itertuples() if len(rating_actions) else []):
    fid = {"S&P": "rating_sp", "Moody's": "rating_moodys", "Fitch": "rating_fitch"}[r.agency]
    ev.append(dict(event_ts=et_ts(r.action_date, 6.0 + 24), business_date=r.action_date, feed_id=fid, event_type=f"RATING_{r.action}",
                   severity="ERROR" if r.action == "DOWNGRADE" else "OK", security_id=None,
                   message=f"Simulated rating action: {r.agency} {r.action.lower()}s {r.issuer_name} to {r.new_rating} (outlook {r.outlook.lower()})"))
for i in month_ends:
    ev.append(dict(event_ts=et_ts(days[i], 20.0), business_date=days[i], feed_id="index_icebofa_const", event_type="INDEX_REBALANCE",
                   severity="INFO", security_id=None, message=f"Month-end rebalance: ICE BofA constituents effective {days[i + 1]}"))
events = pd.DataFrame(ev).sort_values("event_ts", ascending=False)
events = events[events["event_ts"] <= pd.Timestamp(NOW_UTC.replace(tzinfo=None))]

# ── 14. write ───────────────────────────────────────────────────────────

save(master, f"{S}security_master")
save(vendor_prices, f"{S}vendor_prices")
save(golden, f"{G}golden_prices")
save(exceptions, f"{G}price_exceptions")
save(challenges, f"{G}price_challenges")
save(rating_actions, f"{G}rating_actions")
save(catalog, f"{G}feed_catalog")
save(deliveries, f"{G}feed_deliveries")
save(dq, f"{G}dq_checks")
save(fidelity, f"{G}model_fidelity")
save(funds_table, f"{G}funds")
save(fund_holdings, f"{G}fund_holdings")
save(fund_analytics, f"{G}fund_analytics")
save(index_table, f"{G}index_constituents")
save(muni_long, f"{S}muni_aaa_scale")
save(sm_sources, f"{S}security_master_sources")
save(sm_attrs, f"{G}security_master_attributes")
save(sm_rules, f"{G}security_master_rules")
save(sm_fields, f"{G}security_master_fields")
save(sm_history, f"{G}security_master_history")
save(sm_dictionary, f"{G}security_master_dictionary")
save(issuer_master, f"{G}issuer_master")
save(im_fields, f"{G}issuer_master_fields")
save(im_dictionary, f"{G}issuer_master_dictionary")
save(im_history, f"{G}issuer_master_history")
save(issuer_exposure, f"{G}issuer_exposure")
save(recon_positions, f"{G}recon_positions")
save(recon_cash_activity, f"{G}recon_cash_activity")
save(recon_cash, f"{G}recon_cash")
save(events, f"{G}feed_events")
save(pd.DataFrame(run_log), f"{B}ingest_runs", mode="append")

for t, c in [(f"{S}security_master", "One row per security held by the anchor funds (SEC N-PORT), enriched with OpenFIGI, GLEIF and simulated agency ratings"),
             (f"{G}funds", "The funds whose SEC N-PORT holdings make up the book: filing, period, net assets and benchmark"),
             (f"{G}fund_holdings", "Holdings of each fund (one row per fund and security, from its SEC N-PORT filing) with the security analytics: "
                                      "rate and spread duration, yield estimate, maturity, coupon, asset class and composite rating. Use it for the "
                                      "duration or yield of a security or of the holdings of a fund"),
             (f"{G}fund_analytics", "Fund-level analytics per fund: duration, spread duration, yield estimate, average maturity and coupon, "
                                      "investment grade and high yield share, value-weighted over the fixed income holdings at filing values. "
                                      "Derived by the demo from the N-PORT holdings, not the duration the fund publishes. Use it for the duration of a fund"),
             (f"{G}index_constituents", "S&P 500 constituents by proxy (holdings an S&P 500 index ETF files with the SEC), with index weight, "
                                           "the weight in the fund measured against it and the active weight. Not the licensed S&P file"),
             (f"{S}muni_aaa_scale", "Simulated AAA municipal yield scale: an illustrative ratio to the real Treasury par curve per tenor. Not a licensed scale"),
             (f"{S}security_master_sources", "Value of each security master attribute as each source reports it. Agency ratings are simulated"),
             (f"{G}security_master_attributes", "Golden value per security and attribute, the source it came from and whether the sources agreed"),
             (f"{G}security_master_rules", "Source precedence per security master attribute. Illustrative demo assumptions"),
             (f"{G}security_master_fields", "The security master record in long form: one row per security and field with the value, the source it "
                                               "came from, whether that source is public, simulated or derived, its status, the date the source "
                                               "reported it and the date it last changed"),
             (f"{G}security_master_history", "Audit trail of the security master: first report of a security, values that changed between two filings "
                                                "or two builds, and simulated rating actions"),
             (f"{G}security_master_dictionary", "Data dictionary of the security master: every field with its group, the logic that fills it, "
                                                   "whether changes are tracked and whether it rests on simulated inputs"),
             (f"{G}issuer_master", "Issuer master: one record per issuer of the securities in the book, keyed by LEI (else a name-based id), "
                                     "with its GLEIF entity, registration and parent records, holdings and a simulated issuer rating"),
             (f"{G}issuer_master_fields", "The issuer master record in long form: one row per issuer and field with the value, source, source type, "
                                            "status, the date the source reported it and the date it last changed"),
             (f"{G}issuer_master_dictionary", "Data dictionary of the issuer master: every field with its group and the logic that fills it"),
             (f"{G}issuer_master_history", "Audit trail of the issuer master: tracked fields that changed between two builds"),
             (f"{G}issuer_exposure", "Exposure per issuer and fund, from the SEC N-PORT filings of the funds"),
             (f"{G}recon_positions", "Position reconciliation per fund and security: Charles River IBOR vs State Street custody. Quantities start from "
                                        "the N-PORT filing; trades, fails, paydowns and calls are simulated"),
             (f"{G}recon_cash_activity", "Simulated cash movements per fund as booked by the IBOR and by the custodian, with open items"),
             (f"{G}recon_cash", "Cash reconciliation per fund: IBOR balance, custodian balance and the open items that explain the difference"),
             (f"{S}vendor_prices", "Simulated vendor evaluated prices anchored on real N-PORT prices and real Treasury/ICE BofA moves"),
             (f"{G}golden_prices", "Golden copy price per security and day with selection method"),
             (f"{G}feed_deliveries", "Feed delivery history vs illustrative SLA. arrival_basis: fetched = real fetch time of the ingest run, "
                                        "filing_date = SEC filing date, modeled = simulated")]:
    assert "'" not in c, t  # the comment is a SQL string literal
    spark.sql(f"COMMENT ON TABLE {t} IS '{c}'")

# Column comments, so Genie One and Genie spaces read the analytics right.
_DUR = ("Modified duration in years at the yield estimate (DERIVED). A mortgage-backed bond uses an illustrative average life, "
        "other ABS an assumed repayment date of at most 7 years; 0.25 for a floating rate; 0 in default")
_SDUR = "Spread duration in years (DERIVED). Same as rate duration for a fixed rate; for a floating rate the term capped at 4 years, 2.5 for a loan"
_YLD = "Yield estimate in percent at the filing price (DERIVED approximation). Empty when the estimate is outside 0.5 to 40 or in default"
for t, cols in [
    (f"{S}security_master", {"dur_rate": _DUR, "dur_spread": _SDUR, "ytm_est": _YLD, "funds": "Comma-separated tickers of the funds that hold the security",
                             "display_ticker": "Short security name: issuer root, coupon and maturity"}),
    (f"{G}fund_holdings", {"rate_duration": _DUR + ". Empty for an equity", "spread_duration": _SDUR + ". Empty for an equity",
                           "yield_estimate_pct": _YLD, "value_usd": "Value in USD reported in the fund filing",
                           "pct_nav": "Percent of the fund net assets reported in the filing", "period_date": "Period end of the fund filing"}),
    (f"{G}fund_analytics", {"rate_duration": "Fund duration in years: value-weighted rate duration of the fixed income holdings (DERIVED)",
                            "rate_duration_nav_basis": "Duration contribution to the whole fund: the same sum divided by net assets (equities and cash count as 0)",
                            "spread_duration": "Value-weighted spread duration of the fixed income holdings (DERIVED)",
                            "yield_estimate_pct": "Value-weighted yield estimate of the fixed income holdings that have one (DERIVED)",
                            "yield_coverage_pct": "Share of fixed income value that has a yield estimate",
                            "investment_grade_pct": "Share of fixed income value rated BBB- or better (composite of simulated ratings)",
                            "high_yield_pct": "Share of fixed income value rated below BBB- (composite of simulated ratings)"})]:
    for col, c in cols.items():
        assert "'" not in c, (t, col)
        spark.sql(f"ALTER TABLE {t} ALTER COLUMN {col} COMMENT '{c}'")

print(json.dumps(dict(securities=N, days=D, window=[str(days[0]), str(days[-1])], vendor_prices=len(vendor_prices),
                      exceptions=int((ex_main["severity"] != "INFO").sum()), challenges=len(challenges), fidelity_corr=fidelity_corr,
                      securities_by_fund=pos.groupby("fund_ticker").size().to_dict(),
                      master_attributes=sm_attrs.groupby("status").size().to_dict(),
                      master_fields=len(sm_fields), master_history=sm_history.groupby("origin").size().to_dict(),
                      record_status=master["record_status"].value_counts().to_dict(),
                      issuers=dict(n=len(issuer_master), status=issuer_master["record_status"].value_counts().to_dict(),
                                   with_parent=int(issuer_master["ultimate_parent_lei"].notna().sum()),
                                   groups=int(issuer_master["group_id"].nunique()), fields=len(im_fields)),
                      index=dict(constituents=len(index_table), in_book=int(index_table["in_book"].sum()), held=int(index_table["fund_weight_pct"].notna().sum())),
                      recon=(recon_positions["fund_ticker"] + "/" + recon_positions["status"]).value_counts().to_dict(),
                      cash_difference=recon_cash.set_index("fund_ticker")["difference_usd"].round(2).to_dict())))
