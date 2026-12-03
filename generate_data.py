#!/usr/bin/env python3
"""
Ironshore Capital Partners - Portfolio Intelligence Hub Demo Data Generator
=====================================================================
Generates ONLY bronze-level source system data with a shared reference universe.
All source systems share consistent security identifiers (CUSIP, ISIN, SEDOL, FIGI).

The Lakeflow pipeline (bronze -> silver -> gold) does the real analytical work:
  - Silver: cross-source joins, enrichment, validation
  - Gold: KPI aggregation, covenant compliance, scorecards

Bronze Sources Generated:
  01. SEI Fund Accounting (positions/NAV per fund)
  02. Bloomberg Reference & Pricing (10K securities)
  03. Addepar Portfolios (wealth/advisory accounts)
  04. GoldenSource Securities Master (10K securities, SCD Type 2)
  05. Salesforce Deals (CRM pipeline)
  06. Charles River Positions (IBOR positions per fund)
  07. Charles River Orders (OMS trade activity)
  08. Charles River Compliance (pre/post-trade checks)
  09. Extracted Financials (simulates Mosaic AI output from quarterly PDFs)
  10. Extracted Covenants (simulates Mosaic AI output from compliance certs)
  11. Extracted Commentary (simulates NLP output from management letters)
  12. Document Ingestion Log (processing status per document)
  13. Quarterly Documents Catalog (PDF metadata from UC Volumes)
  14. Seismic Content (sales enablement / content management)

Legacy Sources (for Lakehouse Federation demo):
  18. Legacy DW1 Historical Fund Performance
  19. Legacy DW2 Client Accounts

Output: generated_data/*.parquet
"""

import os
import random
import string
import warnings
from datetime import date, datetime, timedelta
from decimal import Decimal

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from faker import Faker

warnings.filterwarnings("ignore", category=FutureWarning)

# Faker resolves relative dates such as "+1y" against today's date. Pin "today" to the date the
# published feeds were generated so a rerun reproduces them exactly.
GENERATION_DATE = date(2026, 11, 5)


class _IsDate(type):
    def __instancecheck__(cls, obj):  # Faker type-checks its arguments against these names
        return isinstance(obj, date)


class _IsDateTime(type):
    def __instancecheck__(cls, obj):
        return isinstance(obj, datetime)


class _PinnedDate(date, metaclass=_IsDate):
    @classmethod
    def today(cls):
        return GENERATION_DATE


class _PinnedDateTime(datetime, metaclass=_IsDateTime):
    @classmethod
    def now(cls, tz=None):
        return datetime(GENERATION_DATE.year, GENERATION_DATE.month, GENERATION_DATE.day, tzinfo=tz)


import faker.providers.date_time as _faker_dates  # noqa: E402

# Fail loudly if Faker ever renames these: a silent no-op would let "today" drift.
assert hasattr(_faker_dates, "dtdate") and hasattr(_faker_dates, "datetime"), "Faker internals changed; update the date pin"
_faker_dates.dtdate = _PinnedDate
_faker_dates.datetime = _PinnedDateTime

fake = Faker()
Faker.seed(42)
random.seed(42)
np.random.seed(42)

OUTPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "generated_data")
os.makedirs(OUTPUT_DIR, exist_ok=True)


# =============================================================================
# SHARED CONSTANTS
# =============================================================================

FUNDS = [
    {"fund_id": "FUND-II",  "fund_name": "Ironshore Capital Partners Fund II",  "vintage_year": 2019,
     "sei_acct": "SS-002", "cr_acct": "CR-002", "committed": 450.0},
    {"fund_id": "FUND-III", "fund_name": "Ironshore Capital Partners Fund III", "vintage_year": 2021,
     "sei_acct": "SS-003", "cr_acct": "CR-003", "committed": 650.0},
    {"fund_id": "FUND-IV",  "fund_name": "Ironshore Capital Partners Fund IV",  "vintage_year": 2023,
     "sei_acct": "SS-004", "cr_acct": "CR-004", "committed": 500.0},
]

FUND_MAP = {f["fund_id"]: f for f in FUNDS}

QUARTERS = [
    "Q2 2022", "Q3 2022", "Q4 2022", "Q1 2023",
    "Q2 2023", "Q3 2023", "Q4 2023", "Q1 2024",
    "Q2 2024", "Q3 2024", "Q4 2024", "Q1 2025",
    "Q2 2025", "Q3 2025", "Q4 2025", "Q1 2026",
]

def quarter_end_date(q: str) -> date:
    parts = q.split()
    year = int(parts[1])
    qn = int(parts[0][1])
    month = qn * 3
    if month in (1, 3, 5, 7, 8, 10, 12):
        day = 31
    elif month in (4, 6, 9, 11):
        day = 30
    else:
        day = 28
    return date(year, month, day)

QUARTER_END_DATES = {q: quarter_end_date(q) for q in QUARTERS}


# =============================================================================
# REAL PUBLIC SECURITIES: sourced from S&P 500 + major ETFs
# These replace the Faker-generated names with real tickers and company names.
# yfinance pulls actual closing prices at generate time.
# =============================================================================

REAL_EQUITIES = [
    # Mega-cap tech
    ("AAPL", "Apple Inc.", "Technology", "Common Stock"),
    ("MSFT", "Microsoft Corporation", "Technology", "Common Stock"),
    ("AMZN", "Amazon.com Inc.", "Consumer Discretionary", "Common Stock"),
    ("GOOGL", "Alphabet Inc. Class A", "Technology", "Common Stock"),
    ("META", "Meta Platforms Inc.", "Technology", "Common Stock"),
    ("NVDA", "NVIDIA Corporation", "Technology", "Common Stock"),
    ("TSLA", "Tesla Inc.", "Consumer Discretionary", "Common Stock"),
    ("AVGO", "Broadcom Inc.", "Technology", "Common Stock"),
    # Large-cap tech
    ("ORCL", "Oracle Corporation", "Technology", "Common Stock"),
    ("CRM", "Salesforce Inc.", "Technology", "Common Stock"),
    ("ADBE", "Adobe Inc.", "Technology", "Common Stock"),
    ("ACN", "Accenture plc", "Technology", "Common Stock"),
    ("CSCO", "Cisco Systems Inc.", "Technology", "Common Stock"),
    ("IBM", "International Business Machines", "Technology", "Common Stock"),
    ("INTC", "Intel Corporation", "Technology", "Common Stock"),
    ("TXN", "Texas Instruments Inc.", "Technology", "Common Stock"),
    ("QCOM", "Qualcomm Inc.", "Technology", "Common Stock"),
    ("AMD", "Advanced Micro Devices Inc.", "Technology", "Common Stock"),
    ("AMAT", "Applied Materials Inc.", "Technology", "Common Stock"),
    ("NOW", "ServiceNow Inc.", "Technology", "Common Stock"),
    ("INTU", "Intuit Inc.", "Technology", "Common Stock"),
    ("PANW", "Palo Alto Networks Inc.", "Technology", "Common Stock"),
    ("ANET", "Arista Networks Inc.", "Technology", "Common Stock"),
    ("MU", "Micron Technology Inc.", "Technology", "Common Stock"),
    ("LRCX", "Lam Research Corporation", "Technology", "Common Stock"),
    ("KLAC", "KLA Corporation", "Technology", "Common Stock"),
    ("SNPS", "Synopsys Inc.", "Technology", "Common Stock"),
    ("CDNS", "Cadence Design Systems", "Technology", "Common Stock"),
    ("CRWD", "CrowdStrike Holdings Inc.", "Technology", "Common Stock"),
    ("ADSK", "Autodesk Inc.", "Technology", "Common Stock"),
    ("MRVL", "Marvell Technology Inc.", "Technology", "Common Stock"),
    ("FTNT", "Fortinet Inc.", "Technology", "Common Stock"),
    ("DELL", "Dell Technologies Inc.", "Technology", "Common Stock"),
    # Financials
    ("JPM", "JPMorgan Chase & Co.", "Financials", "Common Stock"),
    ("V", "Visa Inc.", "Financials", "Common Stock"),
    ("MA", "Mastercard Inc.", "Financials", "Common Stock"),
    ("BAC", "Bank of America Corporation", "Financials", "Common Stock"),
    ("WFC", "Wells Fargo & Company", "Financials", "Common Stock"),
    ("GS", "Goldman Sachs Group Inc.", "Financials", "Common Stock"),
    ("MS", "Morgan Stanley", "Financials", "Common Stock"),
    ("C", "Citigroup Inc.", "Financials", "Common Stock"),
    ("BLK", "BlackRock Inc.", "Financials", "Common Stock"),
    ("SCHW", "Charles Schwab Corporation", "Financials", "Common Stock"),
    ("AXP", "American Express Company", "Financials", "Common Stock"),
    ("CB", "Chubb Limited", "Financials", "Common Stock"),
    ("MMC", "Marsh & McLennan Companies", "Financials", "Common Stock"),
    ("PGR", "Progressive Corporation", "Financials", "Common Stock"),
    ("ICE", "Intercontinental Exchange Inc.", "Financials", "Common Stock"),
    ("CME", "CME Group Inc.", "Financials", "Common Stock"),
    ("AON", "Aon plc", "Financials", "Common Stock"),
    ("MCO", "Moody's Corporation", "Financials", "Common Stock"),
    ("SPGI", "S&P Global Inc.", "Financials", "Common Stock"),
    ("COF", "Capital One Financial", "Financials", "Common Stock"),
    ("USB", "U.S. Bancorp", "Financials", "Common Stock"),
    ("TFC", "Truist Financial Corporation", "Financials", "Common Stock"),
    ("PNC", "PNC Financial Services", "Financials", "Common Stock"),
    ("AIG", "American International Group", "Financials", "Common Stock"),
    ("MET", "MetLife Inc.", "Financials", "Common Stock"),
    ("PRU", "Prudential Financial Inc.", "Financials", "Common Stock"),
    ("ALL", "Allstate Corporation", "Financials", "Common Stock"),
    ("AFL", "Aflac Inc.", "Financials", "Common Stock"),
    ("BK", "Bank of New York Mellon", "Financials", "Common Stock"),
    ("STT", "State Street Corporation", "Financials", "Common Stock"),
    ("TROW", "T. Rowe Price Group Inc.", "Financials", "Common Stock"),
    # Healthcare
    ("UNH", "UnitedHealth Group Inc.", "Healthcare", "Common Stock"),
    ("JNJ", "Johnson & Johnson", "Healthcare", "Common Stock"),
    ("LLY", "Eli Lilly and Company", "Healthcare", "Common Stock"),
    ("ABBV", "AbbVie Inc.", "Healthcare", "Common Stock"),
    ("PFE", "Pfizer Inc.", "Healthcare", "Common Stock"),
    ("MRK", "Merck & Co. Inc.", "Healthcare", "Common Stock"),
    ("TMO", "Thermo Fisher Scientific", "Healthcare", "Common Stock"),
    ("ABT", "Abbott Laboratories", "Healthcare", "Common Stock"),
    ("DHR", "Danaher Corporation", "Healthcare", "Common Stock"),
    ("BMY", "Bristol-Myers Squibb Company", "Healthcare", "Common Stock"),
    ("AMGN", "Amgen Inc.", "Healthcare", "Common Stock"),
    ("GILD", "Gilead Sciences Inc.", "Healthcare", "Common Stock"),
    ("ISRG", "Intuitive Surgical Inc.", "Healthcare", "Common Stock"),
    ("VRTX", "Vertex Pharmaceuticals", "Healthcare", "Common Stock"),
    ("MDT", "Medtronic plc", "Healthcare", "Common Stock"),
    ("SYK", "Stryker Corporation", "Healthcare", "Common Stock"),
    ("REGN", "Regeneron Pharmaceuticals", "Healthcare", "Common Stock"),
    ("BSX", "Boston Scientific Corporation", "Healthcare", "Common Stock"),
    ("ZTS", "Zoetis Inc.", "Healthcare", "Common Stock"),
    ("ELV", "Elevance Health Inc.", "Healthcare", "Common Stock"),
    ("CI", "The Cigna Group", "Healthcare", "Common Stock"),
    ("HCA", "HCA Healthcare Inc.", "Healthcare", "Common Stock"),
    ("MCK", "McKesson Corporation", "Healthcare", "Common Stock"),
    ("EW", "Edwards Lifesciences", "Healthcare", "Common Stock"),
    ("A", "Agilent Technologies Inc.", "Healthcare", "Common Stock"),
    ("BDX", "Becton Dickinson and Company", "Healthcare", "Common Stock"),
    ("IQV", "IQVIA Holdings Inc.", "Healthcare", "Common Stock"),
    ("GEHC", "GE HealthCare Technologies", "Healthcare", "Common Stock"),
    ("BIIB", "Biogen Inc.", "Healthcare", "Common Stock"),
    # Consumer / Retail
    ("WMT", "Walmart Inc.", "Consumer Staples", "Common Stock"),
    ("PG", "Procter & Gamble Company", "Consumer Staples", "Common Stock"),
    ("KO", "The Coca-Cola Company", "Consumer Staples", "Common Stock"),
    ("PEP", "PepsiCo Inc.", "Consumer Staples", "Common Stock"),
    ("COST", "Costco Wholesale Corporation", "Consumer Staples", "Common Stock"),
    ("HD", "The Home Depot Inc.", "Consumer Discretionary", "Common Stock"),
    ("MCD", "McDonald's Corporation", "Consumer Discretionary", "Common Stock"),
    ("NKE", "Nike Inc.", "Consumer Discretionary", "Common Stock"),
    ("SBUX", "Starbucks Corporation", "Consumer Discretionary", "Common Stock"),
    ("LOW", "Lowe's Companies Inc.", "Consumer Discretionary", "Common Stock"),
    ("TJX", "TJX Companies Inc.", "Consumer Discretionary", "Common Stock"),
    ("TGT", "Target Corporation", "Consumer Discretionary", "Common Stock"),
    ("CL", "Colgate-Palmolive Company", "Consumer Staples", "Common Stock"),
    ("MDLZ", "Mondelez International", "Consumer Staples", "Common Stock"),
    ("KMB", "Kimberly-Clark Corporation", "Consumer Staples", "Common Stock"),
    ("GIS", "General Mills Inc.", "Consumer Staples", "Common Stock"),
    ("K", "Kellanova", "Consumer Staples", "Common Stock"),
    ("SYY", "Sysco Corporation", "Consumer Staples", "Common Stock"),
    ("HSY", "Hershey Company", "Consumer Staples", "Common Stock"),
    ("ROST", "Ross Stores Inc.", "Consumer Discretionary", "Common Stock"),
    ("ORLY", "O'Reilly Automotive Inc.", "Consumer Discretionary", "Common Stock"),
    ("AZO", "AutoZone Inc.", "Consumer Discretionary", "Common Stock"),
    ("MAR", "Marriott International", "Consumer Discretionary", "Common Stock"),
    ("HLT", "Hilton Worldwide Holdings", "Consumer Discretionary", "Common Stock"),
    ("CMG", "Chipotle Mexican Grill", "Consumer Discretionary", "Common Stock"),
    ("YUM", "Yum! Brands Inc.", "Consumer Discretionary", "Common Stock"),
    ("DG", "Dollar General Corporation", "Consumer Discretionary", "Common Stock"),
    ("DLTR", "Dollar Tree Inc.", "Consumer Discretionary", "Common Stock"),
    # Industrials
    ("CAT", "Caterpillar Inc.", "Industrials", "Common Stock"),
    ("RTX", "RTX Corporation", "Industrials", "Common Stock"),
    ("HON", "Honeywell International", "Industrials", "Common Stock"),
    ("UNP", "Union Pacific Corporation", "Industrials", "Common Stock"),
    ("BA", "Boeing Company", "Industrials", "Common Stock"),
    ("DE", "Deere & Company", "Industrials", "Common Stock"),
    ("LMT", "Lockheed Martin Corporation", "Industrials", "Common Stock"),
    ("GE", "GE Aerospace", "Industrials", "Common Stock"),
    ("GEV", "GE Vernova Inc.", "Industrials", "Common Stock"),
    ("MMM", "3M Company", "Industrials", "Common Stock"),
    ("UPS", "United Parcel Service Inc.", "Industrials", "Common Stock"),
    ("FDX", "FedEx Corporation", "Industrials", "Common Stock"),
    ("EMR", "Emerson Electric Co.", "Industrials", "Common Stock"),
    ("ETN", "Eaton Corporation plc", "Industrials", "Common Stock"),
    ("ITW", "Illinois Tool Works Inc.", "Industrials", "Common Stock"),
    ("WM", "Waste Management Inc.", "Industrials", "Common Stock"),
    ("CSX", "CSX Corporation", "Industrials", "Common Stock"),
    ("NSC", "Norfolk Southern Corporation", "Industrials", "Common Stock"),
    ("GD", "General Dynamics Corporation", "Industrials", "Common Stock"),
    ("NOC", "Northrop Grumman Corporation", "Industrials", "Common Stock"),
    ("PH", "Parker-Hannifin Corporation", "Industrials", "Common Stock"),
    ("CARR", "Carrier Global Corporation", "Industrials", "Common Stock"),
    ("TT", "Trane Technologies plc", "Industrials", "Common Stock"),
    ("ROK", "Rockwell Automation Inc.", "Industrials", "Common Stock"),
    ("FAST", "Fastenal Company", "Industrials", "Common Stock"),
    ("CTAS", "Cintas Corporation", "Industrials", "Common Stock"),
    ("CPRT", "Copart Inc.", "Industrials", "Common Stock"),
    ("ODFL", "Old Dominion Freight Line", "Industrials", "Common Stock"),
    ("VRSK", "Verisk Analytics Inc.", "Industrials", "Common Stock"),
    # Energy
    ("XOM", "Exxon Mobil Corporation", "Energy", "Common Stock"),
    ("CVX", "Chevron Corporation", "Energy", "Common Stock"),
    ("COP", "ConocoPhillips", "Energy", "Common Stock"),
    ("SLB", "Schlumberger Limited", "Energy", "Common Stock"),
    ("EOG", "EOG Resources Inc.", "Energy", "Common Stock"),
    ("MPC", "Marathon Petroleum Corporation", "Energy", "Common Stock"),
    ("PSX", "Phillips 66", "Energy", "Common Stock"),
    ("VLO", "Valero Energy Corporation", "Energy", "Common Stock"),
    ("WMB", "Williams Companies Inc.", "Energy", "Common Stock"),
    ("OKE", "ONEOK Inc.", "Energy", "Common Stock"),
    ("KMI", "Kinder Morgan Inc.", "Energy", "Common Stock"),
    ("HAL", "Halliburton Company", "Energy", "Common Stock"),
    ("DVN", "Devon Energy Corporation", "Energy", "Common Stock"),
    ("FANG", "Diamondback Energy Inc.", "Energy", "Common Stock"),
    ("OXY", "Occidental Petroleum", "Energy", "Common Stock"),
    # Utilities
    ("NEE", "NextEra Energy Inc.", "Utilities", "Common Stock"),
    ("SO", "Southern Company", "Utilities", "Common Stock"),
    ("DUK", "Duke Energy Corporation", "Utilities", "Common Stock"),
    ("D", "Dominion Energy Inc.", "Utilities", "Common Stock"),
    ("AEP", "American Electric Power", "Utilities", "Common Stock"),
    ("SRE", "Sempra", "Utilities", "Common Stock"),
    ("EXC", "Exelon Corporation", "Utilities", "Common Stock"),
    ("XEL", "Xcel Energy Inc.", "Utilities", "Common Stock"),
    ("ED", "Consolidated Edison Inc.", "Utilities", "Common Stock"),
    ("WEC", "WEC Energy Group Inc.", "Utilities", "Common Stock"),
    ("ES", "Eversource Energy", "Utilities", "Common Stock"),
    ("AWK", "American Water Works Company", "Utilities", "Common Stock"),
    # Real Estate
    ("PLD", "Prologis Inc.", "Real Estate", "Common Stock"),
    ("AMT", "American Tower Corporation", "Real Estate", "Common Stock"),
    ("CCI", "Crown Castle Inc.", "Real Estate", "Common Stock"),
    ("EQIX", "Equinix Inc.", "Real Estate", "Common Stock"),
    ("PSA", "Public Storage", "Real Estate", "Common Stock"),
    ("SPG", "Simon Property Group Inc.", "Real Estate", "Common Stock"),
    ("O", "Realty Income Corporation", "Real Estate", "Common Stock"),
    ("WELL", "Welltower Inc.", "Real Estate", "Common Stock"),
    ("DLR", "Digital Realty Trust Inc.", "Real Estate", "Common Stock"),
    ("AVB", "AvalonBay Communities Inc.", "Real Estate", "Common Stock"),
    # Materials
    ("LIN", "Linde plc", "Materials", "Common Stock"),
    ("APD", "Air Products and Chemicals", "Materials", "Common Stock"),
    ("SHW", "Sherwin-Williams Company", "Materials", "Common Stock"),
    ("FCX", "Freeport-McMoRan Inc.", "Materials", "Common Stock"),
    ("NEM", "Newmont Corporation", "Materials", "Common Stock"),
    ("ECL", "Ecolab Inc.", "Materials", "Common Stock"),
    ("NUE", "Nucor Corporation", "Materials", "Common Stock"),
    ("DOW", "Dow Inc.", "Materials", "Common Stock"),
    ("DD", "DuPont de Nemours Inc.", "Materials", "Common Stock"),
    ("VMC", "Vulcan Materials Company", "Materials", "Common Stock"),
    ("MLM", "Martin Marietta Materials", "Materials", "Common Stock"),
    ("PPG", "PPG Industries Inc.", "Materials", "Common Stock"),
    # Communications
    ("NFLX", "Netflix Inc.", "Consumer Discretionary", "Common Stock"),
    ("DIS", "Walt Disney Company", "Consumer Discretionary", "Common Stock"),
    ("CMCSA", "Comcast Corporation", "Consumer Discretionary", "Common Stock"),
    ("T", "AT&T Inc.", "Consumer Discretionary", "Common Stock"),
    ("VZ", "Verizon Communications Inc.", "Consumer Discretionary", "Common Stock"),
    ("TMUS", "T-Mobile US Inc.", "Consumer Discretionary", "Common Stock"),
    ("CHTR", "Charter Communications", "Consumer Discretionary", "Common Stock"),
    # Additional large-caps to fill out
    ("BRK-B", "Berkshire Hathaway Inc. Class B", "Financials", "Common Stock"),
    ("LLY", "Eli Lilly and Company", "Healthcare", "Common Stock"),
    ("PM", "Philip Morris International", "Consumer Staples", "Common Stock"),
    ("MO", "Altria Group Inc.", "Consumer Staples", "Common Stock"),
    ("BKNG", "Booking Holdings Inc.", "Consumer Discretionary", "Common Stock"),
    ("UBER", "Uber Technologies Inc.", "Consumer Discretionary", "Common Stock"),
    ("ABNB", "Airbnb Inc.", "Consumer Discretionary", "Common Stock"),
    ("SQ", "Block Inc.", "Financials", "Common Stock"),
    ("PYPL", "PayPal Holdings Inc.", "Financials", "Common Stock"),
    ("COIN", "Coinbase Global Inc.", "Financials", "Common Stock"),
    ("GM", "General Motors Company", "Consumer Discretionary", "Common Stock"),
    ("F", "Ford Motor Company", "Consumer Discretionary", "Common Stock"),
    ("RIVN", "Rivian Automotive Inc.", "Consumer Discretionary", "Common Stock"),
    ("DAL", "Delta Air Lines Inc.", "Industrials", "Common Stock"),
    ("UAL", "United Airlines Holdings", "Industrials", "Common Stock"),
    ("AAL", "American Airlines Group", "Industrials", "Common Stock"),
    ("LUV", "Southwest Airlines Co.", "Industrials", "Common Stock"),
    ("CCL", "Carnival Corporation", "Consumer Discretionary", "Common Stock"),
    ("RCL", "Royal Caribbean Cruises", "Consumer Discretionary", "Common Stock"),
    ("WDAY", "Workday Inc.", "Technology", "Common Stock"),
    ("ZS", "Zscaler Inc.", "Technology", "Common Stock"),
    ("DDOG", "Datadog Inc.", "Technology", "Common Stock"),
    ("SNOW", "Snowflake Inc.", "Technology", "Common Stock"),
    ("PLTR", "Palantir Technologies Inc.", "Technology", "Common Stock"),
    ("NET", "Cloudflare Inc.", "Technology", "Common Stock"),
    ("SHOP", "Shopify Inc.", "Technology", "Common Stock"),
    ("SQ", "Block Inc.", "Technology", "Common Stock"),
    ("SPOT", "Spotify Technology SA", "Consumer Discretionary", "Common Stock"),
    ("ROKU", "Roku Inc.", "Consumer Discretionary", "Common Stock"),
    ("SNAP", "Snap Inc.", "Technology", "Common Stock"),
    ("PINS", "Pinterest Inc.", "Technology", "Common Stock"),
    ("RBLX", "Roblox Corporation", "Technology", "Common Stock"),
    ("U", "Unity Software Inc.", "Technology", "Common Stock"),
    ("PATH", "UiPath Inc.", "Technology", "Common Stock"),
    ("MDB", "MongoDB Inc.", "Technology", "Common Stock"),
    ("TEAM", "Atlassian Corporation", "Technology", "Common Stock"),
    ("HUBS", "HubSpot Inc.", "Technology", "Common Stock"),
    ("TTD", "The Trade Desk Inc.", "Technology", "Common Stock"),
    ("VEEV", "Veeva Systems Inc.", "Healthcare", "Common Stock"),
    ("DXCM", "DexCom Inc.", "Healthcare", "Common Stock"),
    ("MRNA", "Moderna Inc.", "Healthcare", "Common Stock"),
    ("ILMN", "Illumina Inc.", "Healthcare", "Common Stock"),
    ("ALGN", "Align Technology Inc.", "Healthcare", "Common Stock"),
    ("SWKS", "Skyworks Solutions Inc.", "Technology", "Common Stock"),
    ("ON", "ON Semiconductor Corporation", "Technology", "Common Stock"),
    ("NXPI", "NXP Semiconductors NV", "Technology", "Common Stock"),
    ("MCHP", "Microchip Technology Inc.", "Technology", "Common Stock"),
    ("ADI", "Analog Devices Inc.", "Technology", "Common Stock"),
    ("GPN", "Global Payments Inc.", "Financials", "Common Stock"),
    ("FIS", "Fidelity National Information", "Financials", "Common Stock"),
    ("FISV", "Fiserv Inc.", "Financials", "Common Stock"),
    ("ADP", "Automatic Data Processing", "Industrials", "Common Stock"),
    ("PAYX", "Paychex Inc.", "Industrials", "Common Stock"),
    ("MSCI", "MSCI Inc.", "Financials", "Common Stock"),
    ("NDAQ", "Nasdaq Inc.", "Financials", "Common Stock"),
    ("TDG", "TransDigm Group Inc.", "Industrials", "Common Stock"),
    ("IRM", "Iron Mountain Inc.", "Real Estate", "Common Stock"),
    ("VICI", "VICI Properties Inc.", "Real Estate", "Common Stock"),
    ("KR", "Kroger Co.", "Consumer Staples", "Common Stock"),
    ("EL", "Estee Lauder Companies", "Consumer Staples", "Common Stock"),
    ("STZ", "Constellation Brands Inc.", "Consumer Staples", "Common Stock"),
    ("MNST", "Monster Beverage Corporation", "Consumer Staples", "Common Stock"),
    ("DPZ", "Domino's Pizza Inc.", "Consumer Discretionary", "Common Stock"),
    ("LULU", "Lululemon Athletica Inc.", "Consumer Discretionary", "Common Stock"),
    ("DECK", "Deckers Outdoor Corporation", "Consumer Discretionary", "Common Stock"),
    ("EBAY", "eBay Inc.", "Consumer Discretionary", "Common Stock"),
    ("ETSY", "Etsy Inc.", "Consumer Discretionary", "Common Stock"),
    ("W", "Wayfair Inc.", "Consumer Discretionary", "Common Stock"),
    ("ZM", "Zoom Video Communications", "Technology", "Common Stock"),
    ("DOCU", "DocuSign Inc.", "Technology", "Common Stock"),
    ("OKTA", "Okta Inc.", "Technology", "Common Stock"),
    ("SPLK", "Splunk Inc.", "Technology", "Common Stock"),
    ("FSLR", "First Solar Inc.", "Energy", "Common Stock"),
    ("ENPH", "Enphase Energy Inc.", "Energy", "Common Stock"),
    ("CEG", "Constellation Energy Corp", "Utilities", "Common Stock"),
    ("VST", "Vistra Corp.", "Utilities", "Common Stock"),
    ("PCG", "PG&E Corporation", "Utilities", "Common Stock"),
    ("AES", "AES Corporation", "Utilities", "Common Stock"),
    ("CNP", "CenterPoint Energy Inc.", "Utilities", "Common Stock"),
    ("FE", "FirstEnergy Corp.", "Utilities", "Common Stock"),
    ("DTE", "DTE Energy Company", "Utilities", "Common Stock"),
    ("PPL", "PPL Corporation", "Utilities", "Common Stock"),
    ("AEE", "Ameren Corporation", "Utilities", "Common Stock"),
    ("CMS", "CMS Energy Corporation", "Utilities", "Common Stock"),
    ("EVRG", "Evergy Inc.", "Utilities", "Common Stock"),
    ("NI", "NiSource Inc.", "Utilities", "Common Stock"),
]

# Bond ETFs treated as fixed income positions
REAL_BOND_ETFS = [
    ("AGG", "iShares Core US Aggregate Bond ETF", "Fixed Income", "ETF"),
    ("BND", "Vanguard Total Bond Market ETF", "Fixed Income", "ETF"),
    ("LQD", "iShares iBoxx $ Inv Grade Corp Bond ETF", "Fixed Income", "ETF"),
    ("HYG", "iShares iBoxx $ High Yield Corp Bond ETF", "Fixed Income", "ETF"),
    ("TLT", "iShares 20+ Year Treasury Bond ETF", "Fixed Income", "ETF"),
    ("IEF", "iShares 7-10 Year Treasury Bond ETF", "Fixed Income", "ETF"),
    ("SHY", "iShares 1-3 Year Treasury Bond ETF", "Fixed Income", "ETF"),
    ("VCSH", "Vanguard Short-Term Corp Bond ETF", "Fixed Income", "ETF"),
    ("VCIT", "Vanguard Intermediate-Term Corp Bond ETF", "Fixed Income", "ETF"),
    ("IGSB", "iShares 1-5 Year Inv Grade Corp Bond ETF", "Fixed Income", "ETF"),
    ("USIG", "iShares Broad USD Inv Grade Corp Bond ETF", "Fixed Income", "ETF"),
    ("FLOT", "iShares Floating Rate Bond ETF", "Fixed Income", "ETF"),
    ("GOVT", "iShares US Treasury Bond ETF", "Fixed Income", "ETF"),
    ("MUB", "iShares National Muni Bond ETF", "Fixed Income", "ETF"),
    ("VTEB", "Vanguard Tax-Exempt Bond ETF", "Fixed Income", "ETF"),
    ("BNDX", "Vanguard Total Intl Bond ETF", "Fixed Income", "ETF"),
    ("EMB", "iShares JP Morgan USD Emerging Markets Bond ETF", "Fixed Income", "ETF"),
    ("MINT", "PIMCO Enhanced Short Maturity Active ETF", "Fixed Income", "ETF"),
    ("SRLN", "SPDR Blackstone Senior Loan ETF", "Fixed Income", "ETF"),
    ("SPSB", "SPDR Portfolio Short Term Corp Bond ETF", "Fixed Income", "ETF"),
    ("SPIB", "SPDR Portfolio Intermediate Term Corp Bond ETF", "Fixed Income", "ETF"),
    ("SPLB", "SPDR Portfolio Long Term Corp Bond ETF", "Fixed Income", "ETF"),
    ("SPTL", "SPDR Portfolio Long Term Treasury ETF", "Fixed Income", "ETF"),
    ("SPAB", "SPDR Portfolio Aggregate Bond ETF", "Fixed Income", "ETF"),
    ("SGOV", "iShares 0-3 Month Treasury Bond ETF", "Fixed Income", "ETF"),
    ("BIL", "SPDR Bloomberg 1-3 Month T-Bill ETF", "Fixed Income", "ETF"),
    ("SCHZ", "Schwab US Aggregate Bond ETF", "Fixed Income", "ETF"),
    ("FBND", "Fidelity Total Bond ETF", "Fixed Income", "ETF"),
    ("JPST", "JPMorgan Ultra-Short Income ETF", "Fixed Income", "ETF"),
    ("VGSH", "Vanguard Short-Term Treasury ETF", "Fixed Income", "ETF"),
    ("VGIT", "Vanguard Intermediate-Term Treasury ETF", "Fixed Income", "ETF"),
    ("VGLT", "Vanguard Long-Term Treasury ETF", "Fixed Income", "ETF"),
    ("IGIB", "iShares 5-10 Year Inv Grade Corp Bond ETF", "Fixed Income", "ETF"),
    ("IUSB", "iShares Core Total USD Bond Market ETF", "Fixed Income", "ETF"),
    ("NEAR", "iShares Short Duration Bond Active ETF", "Fixed Income", "ETF"),
    ("STIP", "iShares 0-5 Year TIPS Bond ETF", "Fixed Income", "ETF"),
    ("TIP", "iShares TIPS Bond ETF", "Fixed Income", "ETF"),
    ("VMBS", "Vanguard Mortgage-Backed Securities ETF", "Fixed Income", "ETF"),
    ("MBB", "iShares MBS ETF", "Fixed Income", "ETF"),
    ("SHYG", "iShares 0-5 Year High Yield Corp Bond ETF", "Fixed Income", "ETF"),
    ("USHY", "iShares Broad USD High Yield Corp Bond ETF", "Fixed Income", "ETF"),
    ("JNK", "SPDR Bloomberg High Yield Bond ETF", "Fixed Income", "ETF"),
    ("ANGL", "VanEck Fallen Angel High Yield Bond ETF", "Fixed Income", "ETF"),
    ("HYLD", "High Yield ETF", "Fixed Income", "ETF"),
    ("BWX", "SPDR Bloomberg Intl Treasury Bond ETF", "Fixed Income", "ETF"),
    ("IAGG", "iShares Core Intl Aggregate Bond ETF", "Fixed Income", "ETF"),
    ("BKLN", "Invesco Senior Loan ETF", "Fixed Income", "ETF"),
    ("BOND", "PIMCO Active Bond ETF", "Fixed Income", "ETF"),
    ("FIXD", "First Trust TCW Opportunistic Fixed Income ETF", "Fixed Income", "ETF"),
    ("TOTL", "SPDR DoubleLine Total Return Tactical ETF", "Fixed Income", "ETF"),
]

# Deduplicate REAL_EQUITIES by ticker (keep first occurrence)
_seen_tickers = set()
_deduped_equities = []
for t in REAL_EQUITIES:
    if t[0] not in _seen_tickers:
        _seen_tickers.add(t[0])
        _deduped_equities.append(t)
REAL_EQUITIES = _deduped_equities

ALL_REAL_SECURITIES = REAL_EQUITIES + REAL_BOND_ETFS


# Deterministic scenario prices: no present-day market observations in historical fixtures.
REAL_PRICES = {}
print("Using generated scenario prices; named source systems are simulated feeds.")

# Deal team members
DEAL_TEAM = [
    "Michael Chen", "Sarah Williams", "James O'Brien", "Emily Rodriguez",
    "David Park", "Jennifer Morrison", "Robert Callahan", "Amanda Foster",
    "Thomas Wright", "Lisa Nguyen", "Christopher Hayes", "Rachel Kim",
]

BROKERS = [
    ("GS", "Goldman Sachs"), ("MS", "Morgan Stanley"), ("JPM", "J.P. Morgan"),
    ("BARC", "Barclays"), ("CITI", "Citigroup"), ("UBS", "UBS"),
    ("BofA", "Bank of America"), ("CS", "Credit Suisse"),
]

TRADERS = ["J. Walsh", "M. Torres", "K. Patel", "R. Okonkwo", "S. Lee"]
PORTFOLIO_MANAGERS = ["Michael Chen", "Sarah Williams", "David Park", "Jennifer Morrison"]

# =============================================================================
# PORTFOLIO COMPANIES (the 14 PE investments)
# =============================================================================

COMPANIES = [
    # --- PRE-WIRED SCENARIO COMPANIES (4) ---
    {"company_id": "PC-001", "company_name": "Aldermoor Turbine Services", "sector": "Onshoring", "sub_sector": "Aerospace Turbine Repair", "fund_id": "FUND-III", "status": "Action Required", "entry_ebitda": 76.0, "entry_leverage": 4.2, "entry_ev": 319.2, "equity_invested": 95.0, "entry_date": date(2021, 6, 1), "hq_city": "Palm Beach Gardens", "hq_state": "FL", "employee_count": 5000, "target_exit_year": 2027, "description": "Independent jet engine turbine airfoil repair and MRO services for commercial aviation and defense"},
    {"company_id": "PC-002", "company_name": "Redfield Industrial Services", "sector": "Onshoring", "sub_sector": "Industrial Maintenance", "fund_id": "FUND-III", "status": "Watch", "entry_ebitda": 54.3, "entry_leverage": 3.8, "entry_ev": 206.3, "equity_invested": 65.0, "entry_date": date(2021, 9, 15), "hq_city": "Sugar Land", "hq_state": "TX", "employee_count": 4200, "target_exit_year": 2027, "description": "Specialty industrial services: mechanical, heat-treating, and inspection for refineries and petrochemical plants"},
    {"company_id": "PC-003", "company_name": "Ridgemark Fiber Networks", "sector": "Digital Infrastructure", "sub_sector": "Fiber Optic Infrastructure", "fund_id": "FUND-III", "status": "Watch", "entry_ebitda": 33.1, "entry_leverage": 4.5, "entry_ev": 148.9, "equity_invested": 45.0, "entry_date": date(2021, 10, 5), "hq_city": "Waynesboro", "hq_state": "VA", "employee_count": 900, "target_exit_year": 2028, "description": "Regional fiber-to-the-premise broadband across the Mid-Atlantic, sponsor-backed"},
    {"company_id": "PC-004", "company_name": "Westbrook Power Components", "sector": "Electrification", "sub_sector": "Energy Storage / EBOS", "fund_id": "FUND-III", "status": "On Track", "entry_ebitda": 61.0, "entry_leverage": 3.2, "entry_ev": 195.2, "equity_invested": 60.0, "entry_date": date(2021, 11, 20), "hq_city": "Portland", "hq_state": "TN", "employee_count": 430, "target_exit_year": 2027, "description": "Electrical balance of systems for utility-scale solar, battery storage, and EV charging infrastructure"},

    # --- REMAINING PORTFOLIO (10) ---
    {"company_id": "PC-005", "company_name": "Halvorsen RF Systems", "sector": "Onshoring", "sub_sector": "Defense Electronics", "fund_id": "FUND-II", "status": "On Track", "entry_ebitda": 19.0, "entry_leverage": 3.6, "entry_ev": 182.0, "equity_invested": 55.0, "entry_date": date(2020, 3, 15), "hq_city": "Marlborough", "hq_state": "MA", "employee_count": 1700, "target_exit_year": 2026, "description": "RF/microwave components and electromagnetic spectrum management for radar, EW, and C4ISR platforms"},
    {"company_id": "PC-006", "company_name": "Kessington Line Services", "sector": "Electrification", "sub_sector": "Utility Infrastructure", "fund_id": "FUND-III", "status": "On Track", "entry_ebitda": 58.0, "entry_leverage": 4.0, "entry_ev": 232.0, "equity_invested": 70.0, "entry_date": date(2022, 4, 1), "hq_city": "Marlton", "hq_state": "NJ", "employee_count": 2500, "target_exit_year": 2028, "description": "Union electric utility contractor: high-voltage transmission, substation construction, and storm response in the Northeast"},
    {"company_id": "PC-007", "company_name": "Brightwater Grid Engineering", "sector": "Electrification", "sub_sector": "Smart Grid Engineering", "fund_id": "FUND-IV", "status": "On Track", "entry_ebitda": 22.0, "entry_leverage": 3.8, "entry_ev": 83.6, "equity_invested": 30.0, "entry_date": date(2023, 8, 15), "hq_city": "Cincinnati", "hq_state": "OH", "employee_count": 750, "target_exit_year": 2029, "description": "Protection & control engineering, substation testing, and commissioning for utilities and data centers"},
    {"company_id": "PC-008", "company_name": "Corvane Circuits", "sector": "Onshoring", "sub_sector": "PCB Manufacturing", "fund_id": "FUND-IV", "status": "On Track", "entry_ebitda": 4.0, "entry_leverage": 3.0, "entry_ev": 65.0, "equity_invested": 25.0, "entry_date": date(2023, 11, 1), "hq_city": "Anaheim", "hq_state": "CA", "employee_count": 1200, "target_exit_year": 2029, "description": "Largest privately held PCB manufacturer in North America: HDI rigid, rigid-flex, RF/microwave for defense and aerospace"},
    {"company_id": "PC-009", "company_name": "Tessaly IT Partners", "sector": "Digital Infrastructure", "sub_sector": "Managed IT / Cybersecurity", "fund_id": "FUND-II", "status": "On Track", "entry_ebitda": 10.0, "entry_leverage": 3.5, "entry_ev": 70.0, "equity_invested": 28.0, "entry_date": date(2020, 7, 1), "hq_city": "McLean", "hq_state": "VA", "employee_count": 450, "target_exit_year": 2026, "description": "Managed IT services, cybersecurity, and cloud solutions for mid-market enterprises across four U.S. regions"},
    {"company_id": "PC-010", "company_name": "Marlow Solar Constructors", "sector": "Electrification", "sub_sector": "Solar EPC", "fund_id": "FUND-II", "status": "On Track", "entry_ebitda": 6.0, "entry_leverage": 3.5, "entry_ev": 42.0, "equity_invested": 18.0, "entry_date": date(2019, 12, 1), "hq_city": "Chattanooga", "hq_state": "TN", "employee_count": 175, "target_exit_year": 2026, "description": "Full EPC services for utility-scale solar farms, battery storage, and high-voltage interconnection"},
    {"company_id": "PC-011", "company_name": "Veridane Health Data", "sector": "Digital Infrastructure", "sub_sector": "Healthcare Data Analytics", "fund_id": "FUND-IV", "status": "On Track", "entry_ebitda": 15.0, "entry_leverage": 3.1, "entry_ev": 93.0, "equity_invested": 35.0, "entry_date": date(2024, 2, 15), "hq_city": "Burlington", "hq_state": "MA", "employee_count": 604, "target_exit_year": 2030, "description": "Healthcare data platform aggregating clinical and claims data from 40+ EHR systems for value-based care analytics"},
    {"company_id": "PC-012", "company_name": "Clearfork Water Operations", "sector": "Electrification", "sub_sector": "Water / Utility O&M", "fund_id": "FUND-II", "status": "On Track", "entry_ebitda": 20.0, "entry_leverage": 3.8, "entry_ev": 76.0, "equity_invested": 30.0, "entry_date": date(2020, 1, 15), "hq_city": "Horsham", "hq_state": "PA", "employee_count": 1000, "target_exit_year": 2026, "description": "Outsourced O&M for 540 municipal water and wastewater systems across 33 states"},
    {"company_id": "PC-013", "company_name": "Prairieline Fiber", "sector": "Digital Infrastructure", "sub_sector": "Fiber-to-the-Home", "fund_id": "FUND-IV", "status": "On Track", "entry_ebitda": 18.0, "entry_leverage": 3.5, "entry_ev": 63.0, "equity_invested": 22.0, "entry_date": date(2024, 5, 1), "hq_city": "Denver", "hq_state": "CO", "employee_count": 419, "target_exit_year": 2030, "description": "Fiber-to-the-home broadband in Great Plains markets: 300K+ homes passed across six states"},
    {"company_id": "PC-014", "company_name": "Bayridge Turnaround Services", "sector": "Onshoring", "sub_sector": "Turnaround / Plant Safety", "fund_id": "FUND-III", "status": "On Track", "entry_ebitda": 12.0, "entry_leverage": 3.7, "entry_ev": 44.4, "equity_invested": 18.0, "entry_date": date(2022, 7, 15), "hq_city": "Deer Park", "hq_state": "TX", "employee_count": 450, "target_exit_year": 2028, "description": "Safety, logistics, and planning services for refinery and petrochemical turnarounds and capital projects"},
]


# =============================================================================
# SHARED SECURITY UNIVERSE
# Build a common set of securities with consistent identifiers across all systems
# =============================================================================

def build_security_universe():
    """Create a shared universe of securities with consistent IDs across all systems."""
    securities = []

    # --- 14 Portfolio Company Securities (PE equity stakes) ---
    for i, c in enumerate(COMPANIES):
        cusip = f"ICP{i+1:04d}01"  # deterministic, recognizable
        securities.append({
            "seq": i,
            "cusip": cusip,
            "isin": f"US{cusip}{(i % 10)}",
            "sedol": f"ICP{i+1:04d}S",
            "figi": f"BBG00PC{i+1:04d}",
            "gs_id": f"GS-PC-{i+1:04d}",
            "bb_unique": f"BBPC{i+1:06d}",
            "ticker": c["company_name"].split()[0].upper()[:5],
            "name": c["company_name"],
            "asset_class": "Alternative",
            "instrument_type": "Private Equity",
            "sector": c["sector"],
            "sub_sector": c["sub_sector"],
            "currency": "USD",
            "is_portfolio_company": True,
            "company_id": c["company_id"],
            "fund_id": c["fund_id"],
        })

    # --- Public Market Securities (real tickers from S&P 500 + bond ETFs) ---
    ratings_sp_choices = ["AAA", "AA+", "AA", "A+", "A", "BBB+", "BBB", "BB+", "BB", "B+", "NR"]
    ratings_moody_choices = ["Aaa", "Aa1", "Aa2", "A1", "A2", "Baa1", "Baa2", "Ba1", "Ba2", "B1", "NR"]

    for i, (ticker, name, sector, instrument_type) in enumerate(ALL_REAL_SECURITIES):
        seq = 14 + i
        is_bond = (sector == "Fixed Income")
        cusip = f"{seq+1000:05d}AA{random.randint(10,99)}"

        securities.append({
            "seq": seq,
            "cusip": cusip,
            "isin": f"US{cusip}{random.randint(0,9)}",
            "sedol": f"S{seq+1000:06d}",
            "figi": f"BBG{100000000 + seq:012d}",
            "gs_id": f"GS-{seq+1:07d}",
            "bb_unique": f"BB{seq+1:08d}",
            "ticker": ticker,
            "name": name,
            "asset_class": "Fixed Income" if is_bond else "Equity",
            "instrument_type": instrument_type,
            "sector": sector if not is_bond else "Fixed Income",
            "sub_sector": f"{sector} Sub {random.randint(1, 10)}",
            "currency": "USD",
            "is_portfolio_company": False,
            "company_id": None,
            "fund_id": None,
            "real_price": REAL_PRICES.get(ticker),  # actual Yahoo Finance price
            # Bond-specific fields
            "coupon": round(random.uniform(2.0, 8.0), 3) if is_bond else None,
            "maturity": fake.date_between(start_date="+1y", end_date="+30y") if is_bond else None,
            "credit_rating_sp": random.choice(ratings_sp_choices) if is_bond else None,
            "credit_rating_moody": random.choice(ratings_moody_choices) if is_bond else None,
        })

    return securities

SECURITY_UNIVERSE = build_security_universe()
PC_SECURITIES = [s for s in SECURITY_UNIVERSE if s["is_portfolio_company"]]
PUBLIC_SECURITIES = [s for s in SECURITY_UNIVERSE if not s["is_portfolio_company"]]

# Map company_id to security
COMPANY_SECURITY_MAP = {s["company_id"]: s for s in PC_SECURITIES}

# Map fund_id to its portfolio companies
FUND_COMPANIES = {}
for c in COMPANIES:
    FUND_COMPANIES.setdefault(c["fund_id"], []).append(c)


# =============================================================================
# PORTFOLIO COMPANY FINANCIAL MODEL
# Generates quarterly financials per company that will appear in "extracted" data
# =============================================================================

def purchase_ev(c: dict) -> float:
    """Enterprise value paid at entry: the recorded figure, or entry debt plus the equity cheque where that is larger.

    Several recorded entry EVs equal entry debt alone, which would mean a zero equity cheque. The valuation and the
    published deal reference both use this figure, so entry multiple, leverage and equity are consistent.
    """
    return max(c["entry_ev"], c["entry_ebitda"] * c["entry_leverage"] + c["equity_invested"])


def build_company_financials():
    """Build the quarterly financial model for all 14 portfolio companies.
    This remains synthetic, but uses deterministic company-specific arcs so the
    resulting KPI series look like believable sponsor portfolio company histories
    instead of flat or noisy Faker output.
    """
    all_financials = {}

    for c in COMPANIES:
        cid = c["company_id"]
        entry_ebitda = c["entry_ebitda"]
        entry_leverage = c["entry_leverage"]
        entry_ev = c["entry_ev"]
        base_revenue = entry_ev * 0.65
        base_margin = entry_ebitda / base_revenue
        base_interest_rate = 0.065
        base_capex_pct = random.uniform(0.03, 0.08)
        base_headcount = c["employee_count"]
        base_top_cust = random.uniform(0.08, 0.20)
        base_top3_cust = min(base_top_cust + random.uniform(0.12, 0.25), 0.75)

        company_quarters = []
        prev_revenue = None
        prev_margin = None

        for i, q in enumerate(QUARTERS):
            qed = QUARTER_END_DATES[q]

            if cid == "PC-001":
                rev_growth_yoy = 0.055 + 0.0022 * min(i, 10)
                revenue_ltm = base_revenue * (1 + rev_growth_yoy)
                margin = base_margin - 0.0012 * i
                if i >= 13:
                    margin -= 0.0015 * (i - 12)
                ebitda_ltm = revenue_ltm * margin
                total_debt = ebitda_ltm * (entry_leverage - 0.02 * min(i, 12))
                if i == 15:
                    ebitda_ltm -= 8.5
                    total_debt = ebitda_ltm * 4.55
                    status = "Action Required"
                elif i >= 13:
                    status = "Watch"
                else:
                    status = "On Track"
                top_cust = 0.13
                top3_cust = 0.31

            elif cid == "PC-002":
                rev_growth_yoy = 0.07 + 0.0030 * i
                revenue_ltm = base_revenue * (1 + rev_growth_yoy)
                margin = max(base_margin - 0.0020 * i, 0.050)
                ebitda_ltm = revenue_ltm * margin
                leverage_bump = 0.028 * i if i < 15 else 0.95
                total_debt = ebitda_ltm * (entry_leverage + leverage_bump)
                top_cust = 0.35
                top3_cust = 0.62
                status = "Watch" if i >= 13 else "On Track"

            elif cid == "PC-003":
                rev_growth_yoy = 0.085 + 0.0065 * i
                revenue_ltm = base_revenue * (1 + rev_growth_yoy)
                margin = min(base_margin + 0.0010 * i, 0.37)
                ebitda_ltm = revenue_ltm * margin
                total_debt = ebitda_ltm * (entry_leverage - 0.03 * min(i, 12))
                if i == 15:
                    total_debt = ebitda_ltm * 6.00
                    status = "Watch"
                elif i >= 14:
                    status = "Watch"
                else:
                    status = "On Track"
                top_cust = 0.11
                top3_cust = 0.28

            elif cid == "PC-004":
                rev_growth_yoy = 0.11 + 0.0050 * i
                revenue_ltm = base_revenue * (1 + rev_growth_yoy)
                margin = min(base_margin + 0.0018 * i, 0.38)
                ebitda_ltm = revenue_ltm * margin
                total_debt = max(ebitda_ltm * (entry_leverage - 0.05 * i), ebitda_ltm * 1.5)
                status = "On Track"
                top_cust = 0.10
                top3_cust = 0.25

            elif cid == "PC-005":
                rev_growth_yoy = 0.045 + 0.0040 * i
                revenue_ltm = base_revenue * (1 + rev_growth_yoy)
                margin = min(max(base_margin + 0.0015 * i + 0.008 * np.sin(i / 1.9), 0.14), 0.19)
                ebitda_ltm = revenue_ltm * margin
                total_debt = ebitda_ltm * max(entry_leverage - 0.02 * i, 2.7)
                status = "On Track"
                top_cust = 0.16
                top3_cust = 0.36

            elif cid == "PC-009":
                rev_growth_yoy = 0.06 + 0.0060 * i + 0.012 * np.sin(i / 1.8)
                revenue_ltm = base_revenue * (1 + rev_growth_yoy)
                margin = min(max(base_margin + 0.004 * np.sin(i / 1.3) + 0.0008 * i, 0.19), 0.26)
                ebitda_ltm = revenue_ltm * margin
                total_debt = ebitda_ltm * max(entry_leverage - 0.018 * i + 0.04 * np.sin(i / 2.2), 2.8)
                status = "On Track"
                top_cust = 0.09
                top3_cust = 0.24

            elif cid == "PC-006":
                rev_growth_yoy = 0.07 + 0.0052 * i + 0.009 * np.sin(i / 1.9)
                revenue_ltm = base_revenue * (1 + rev_growth_yoy)
                margin = min(max(base_margin + 0.0012 * i - 0.010 * np.exp(-((i - 6) ** 2) / 7), 0.19), 0.27)
                ebitda_ltm = revenue_ltm * margin
                total_debt = ebitda_ltm * max(entry_leverage - 0.03 * i, 2.6)
                status = "On Track"
                top_cust = 0.14
                top3_cust = 0.33

            elif cid == "PC-007":
                rev_growth_yoy = 0.08 + 0.0075 * i + 0.008 * np.sin(i / 1.6)
                revenue_ltm = base_revenue * (1 + rev_growth_yoy)
                margin = min(max(base_margin + 0.0015 * i + 0.006 * np.cos(i / 2.0), 0.20), 0.31)
                ebitda_ltm = revenue_ltm * margin
                total_debt = ebitda_ltm * max(entry_leverage - 0.028 * i, 2.7)
                status = "On Track"
                top_cust = 0.12
                top3_cust = 0.27

            elif cid == "PC-008":
                rev_growth_yoy = 0.045 + 0.0070 * i + 0.014 * np.sin(i / 1.4)
                revenue_ltm = base_revenue * (1 + rev_growth_yoy)
                margin = min(max(base_margin + 0.0023 * i + 0.010 * np.sin(i / 1.7), 0.08), 0.18)
                ebitda_ltm = revenue_ltm * margin
                total_debt = ebitda_ltm * max(entry_leverage - 0.025 * i, 2.4)
                status = "On Track"
                top_cust = 0.18
                top3_cust = 0.41

            elif cid == "PC-010":
                rev_growth_yoy = 0.035 + 0.0068 * i + 0.018 * np.sin(i / 1.9)
                revenue_ltm = base_revenue * (1 + rev_growth_yoy)
                margin = min(max(base_margin + 0.0022 * np.sin(i / 1.5) + 0.0007 * i, 0.12), 0.21)
                ebitda_ltm = revenue_ltm * margin
                total_debt = ebitda_ltm * max(entry_leverage - 0.022 * i, 2.5)
                status = "On Track"
                top_cust = 0.17
                top3_cust = 0.39

            elif cid == "PC-011":
                rev_growth_yoy = 0.09 + 0.0080 * i + 0.010 * np.sin(i / 2.1)
                revenue_ltm = base_revenue * (1 + rev_growth_yoy)
                margin = min(max(base_margin + 0.0018 * i + 0.007 * np.cos(i / 2.4), 0.20), 0.31)
                ebitda_ltm = revenue_ltm * margin
                total_debt = ebitda_ltm * max(entry_leverage - 0.026 * i, 2.2)
                status = "On Track"
                top_cust = 0.10
                top3_cust = 0.22

            elif cid == "PC-012":
                rev_growth_yoy = 0.05 + 0.0045 * i + 0.006 * np.sin(i / 2.3)
                revenue_ltm = base_revenue * (1 + rev_growth_yoy)
                margin = min(max(base_margin + 0.0010 * i - 0.004 * np.sin(i / 1.8), 0.17), 0.26)
                ebitda_ltm = revenue_ltm * margin
                total_debt = ebitda_ltm * max(entry_leverage - 0.024 * i, 2.7)
                status = "On Track"
                top_cust = 0.11
                top3_cust = 0.29

            elif cid == "PC-013":
                rev_growth_yoy = 0.11 + 0.0100 * i + 0.016 * np.sin(i / 1.5)
                revenue_ltm = base_revenue * (1 + rev_growth_yoy)
                margin = min(max(base_margin + 0.0015 * i - 0.006 * np.exp(-((i - 5) ** 2) / 8), 0.18), 0.30)
                ebitda_ltm = revenue_ltm * margin
                total_debt = ebitda_ltm * max(entry_leverage - 0.030 * i, 2.4)
                status = "On Track"
                top_cust = 0.13
                top3_cust = 0.30

            elif cid == "PC-014":
                rev_growth_yoy = 0.055 + 0.0048 * i + 0.013 * np.sin(i / 1.8)
                revenue_ltm = base_revenue * (1 + rev_growth_yoy)
                margin = min(max(base_margin + 0.0009 * i + 0.006 * np.cos(i / 2.2), 0.18), 0.28)
                ebitda_ltm = revenue_ltm * margin
                total_debt = ebitda_ltm * max(entry_leverage - 0.022 * i, 2.6)
                status = "On Track"
                top_cust = 0.15
                top3_cust = 0.35

            else:
                cycle = np.sin(i / 2.0)
                rev_growth_yoy = 0.05 + 0.0035 * i + 0.01 * cycle
                revenue_ltm = base_revenue * (1 + rev_growth_yoy)
                margin = min(max(base_margin + 0.0009 * i + 0.006 * np.cos(i / 2.5), 0.10), 0.32)
                ebitda_ltm = revenue_ltm * margin
                leverage_multiple = max(entry_leverage - 0.018 * i + random.uniform(-0.05, 0.05), 1.8)
                total_debt = ebitda_ltm * leverage_multiple
                status = c["status"]
                top_cust = max(min(base_top_cust + 0.01 * np.sin(i / 2.7), 0.28), 0.08)
                top3_cust = max(min(base_top3_cust + 0.015 * np.cos(i / 2.9), 0.55), top_cust + 0.10)

            revenue_qtr = revenue_ltm / 4
            ebitda_qtr = ebitda_ltm / 4
            ebitda_margin = ebitda_ltm / revenue_ltm if revenue_ltm > 0 else 0

            if prev_revenue is None:
                ebitda_margin_change_bps = 0
                rev_growth_qoq = 0.0
            else:
                ebitda_margin_change_bps = int((ebitda_margin - prev_margin) * 10000)
                rev_growth_qoq = (revenue_ltm - prev_revenue) / prev_revenue if prev_revenue > 0 else 0

            cash = round(total_debt * random.uniform(0.05, 0.12), 2)
            net_debt = total_debt - cash
            revolver_capacity = round(total_debt * 0.15, 2)
            revolver_drawn = round(revolver_capacity * random.uniform(0.1, 0.5), 2)

            total_debt_ebitda = round(total_debt / ebitda_ltm, 2) if ebitda_ltm > 0 else 0
            net_debt_ebitda = round(net_debt / ebitda_ltm, 2) if ebitda_ltm > 0 else 0

            interest_expense = round(total_debt * base_interest_rate, 2)
            interest_coverage = round(ebitda_ltm / interest_expense, 2) if interest_expense > 0 else 0

            if cid == "PC-002":
                if i <= 10:
                    interest_coverage = round(2.8 + random.uniform(-0.1, 0.1), 2)
                elif i <= 14:
                    interest_coverage = round(2.55 + random.uniform(-0.08, 0.05), 2)
                else:
                    interest_coverage = 2.2
                interest_expense = round(ebitda_ltm / interest_coverage, 2)
            elif cid == "PC-001" and i == 15:
                interest_coverage = 2.39
                interest_expense = round(ebitda_ltm / interest_coverage, 2)
            elif cid == "PC-003":
                interest_coverage = round(3.45 + 0.01 * i, 2) if i < 15 else 2.55
                interest_expense = round(ebitda_ltm / interest_coverage, 2)

            scheduled_principal = round(total_debt * 0.02, 2)
            total_debt_service = round(scheduled_principal + interest_expense, 2)
            cash_taxes = round(ebitda_ltm * 0.06, 2)
            wc_change = round(revenue_ltm * random.uniform(-0.02, 0.02), 2)
            operating_cash_flow = round(ebitda_ltm - cash_taxes - wc_change, 2)
            dscr = round(operating_cash_flow / total_debt_service, 2) if total_debt_service > 0 else 0

            if cid == "PC-003":
                if i <= 12:
                    dscr = round(1.50 + random.uniform(-0.04, 0.04), 2)
                elif i == 13:
                    dscr = round(1.34 + random.uniform(-0.02, 0.02), 2)
                elif i == 14:
                    dscr = 1.22
                else:
                    dscr = 0.80
                total_debt_service = round(operating_cash_flow / dscr, 2) if dscr > 0 else operating_cash_flow * 1.5
            elif cid == "PC-009":
                dscr = round(max(2.7, min(3.7, dscr)), 2)

            capex = round(revenue_ltm * base_capex_pct, 2)
            capex_pct = round(capex / revenue_ltm, 4) if revenue_ltm > 0 else 0
            fcf = round(ebitda_ltm - interest_expense - cash_taxes - capex - wc_change, 2)
            headcount = base_headcount + int(i * random.uniform(5, 20))
            ebitda_vs_uw = round(ebitda_ltm / entry_ebitda, 4) if entry_ebitda > 0 else 0

            # Equity is valued at the purchase multiple less net debt, floored at zero (an equity
            # holder cannot lose more than the cheque). The purchase price is entry debt plus the
            # equity cheque wherever the recorded entry EV does not cover both; using the entry EV
            # alone valued most positions at zero on day one and below zero after any decline.
            current_ev = round(ebitda_ltm * purchase_ev(c) / entry_ebitda, 2)
            equity_value = max(0.0, round(current_ev - net_debt, 2))

            rec = {
                "company_id": cid,
                "company_name": c["company_name"],
                "quarter": q,
                "quarter_end_date": qed,
                "revenue_ltm": round(revenue_ltm, 2),
                "revenue_qtr": round(revenue_qtr, 2),
                "revenue_growth_yoy": round(rev_growth_yoy, 4),
                "revenue_growth_qoq": round(rev_growth_qoq, 4),
                "ebitda_ltm": round(ebitda_ltm, 2),
                "ebitda_qtr": round(ebitda_qtr, 2),
                "ebitda_margin": round(ebitda_margin, 4),
                "ebitda_margin_change_qoq_bps": ebitda_margin_change_bps,
                "net_debt": round(net_debt, 2),
                "total_debt": round(total_debt, 2),
                "cash": round(cash, 2),
                "revolver_drawn": round(revolver_drawn, 2),
                "revolver_capacity": round(revolver_capacity, 2),
                "total_debt_ebitda": total_debt_ebitda,
                "net_debt_ebitda": net_debt_ebitda,
                "interest_expense_ltm": round(interest_expense, 2),
                "interest_coverage": interest_coverage,
                "total_debt_service": round(total_debt_service, 2),
                "operating_cash_flow": round(operating_cash_flow, 2),
                "dscr": dscr,
                "free_cash_flow": round(fcf, 2),
                "capex": round(capex, 2),
                "capex_as_pct_revenue": round(capex_pct, 4),
                "headcount": headcount,
                "top_customer_concentration_pct": round(top_cust, 4),
                "top_3_customer_concentration_pct": round(top3_cust, 4),
                "ebitda_vs_underwriting_pct": round(ebitda_vs_uw, 4),
                "status": status,
                "current_ev": current_ev,
                "equity_value": equity_value,
            }
            company_quarters.append(rec)
            prev_revenue = revenue_ltm
            prev_margin = ebitda_margin

        all_financials[cid] = company_quarters

    return all_financials


def fetch_reference_public_comps() -> dict[str, dict]:
    """Return optional public-company reference points for calibration.

    This keeps the generator deterministic and offline-safe. If later we wire in
    a real finance API, this function is the seam to swap.
    """
    return {
        "PC-001": {"reference_name": "TransDigm / aerospace aftermarket comps", "revenue_scale": 220.0, "ebitda_margin_range": (0.30, 0.37)},
        "PC-002": {"reference_name": "TEAM, MISTRAS-style industrial services comps", "revenue_scale": 170.0, "ebitda_margin_range": (0.05, 0.10)},
        "PC-003": {"reference_name": "regional fiber infrastructure comps", "revenue_scale": 110.0, "ebitda_margin_range": (0.32, 0.37)},
        "PC-005": {"reference_name": "defense electronics component comps", "revenue_scale": 125.0, "ebitda_margin_range": (0.15, 0.19)},
        "PC-009": {"reference_name": "MSP / cybersecurity services comps", "revenue_scale": 50.0, "ebitda_margin_range": (0.20, 0.24)},
    }

COMPANY_FINANCIALS = build_company_financials()


def save_parquet(df: pd.DataFrame, name: str):
    path = os.path.join(OUTPUT_DIR, f"{name}.parquet")
    # Convert naive datetime columns to UTC-aware timestamps to avoid timestamp_ntz
    # Delta table feature issues in Databricks DLT pipelines
    for col in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[col]):
            df[col] = pd.to_datetime(df[col], utc=True)
    df.to_parquet(path, engine="pyarrow", index=False,
                  coerce_timestamps="us", allow_truncated_timestamps=True)
    print(f"  -> {name}.parquet ({len(df)} rows, {len(df.columns)} cols)")
    return path


# =============================================================================
# BRONZE 01: SEI Fund Accounting
# Fund-level positions. Portfolio companies appear as holdings with market values
# derived from the financial model. Public securities fill the rest of the NAV.
# =============================================================================

def gen_01_sei_fund_accounting():
    print("Generating 01_sei_fund_accounting...")
    rows = []
    as_of = date(2026, 3, 31)
    current_q = "Q1 2026"

    for fund in FUNDS:
        fid = fund["fund_id"]
        acct_id = fund["sei_acct"]
        acct_name = fund["fund_name"]
        fund_companies = FUND_COMPANIES.get(fid, [])

        # Calculate total NAV from portfolio company equity values + public holdings
        total_pc_value = 0
        for c in fund_companies:
            fin = COMPANY_FINANCIALS[c["company_id"]]
            q_data = [f for f in fin if f["quarter"] == current_q]
            if q_data:
                total_pc_value += q_data[0]["equity_value"] * 1_000_000  # in dollars

        # Public holdings fill to a target NAV
        target_nav = total_pc_value * random.uniform(1.05, 1.15)  # PE + some public/cash
        public_allocation = target_nav - total_pc_value

        # Portfolio company positions
        for c in fund_companies:
            sec = COMPANY_SECURITY_MAP[c["company_id"]]
            fin = [f for f in COMPANY_FINANCIALS[c["company_id"]] if f["quarter"] == current_q][0]
            mv = round(fin["equity_value"] * 1_000_000, 2)
            cost = round(c["equity_invested"] * 1_000_000, 2)
            shares = 1_000_000  # PE = notional units

            rows.append({
                "ACCOUNT_ID": acct_id,
                "ACCOUNT_NAME": acct_name,
                "AS_OF_DATE": as_of,
                "SECURITY_ID": sec["cusip"],
                "CUSIP": sec["cusip"],
                "ISIN": sec["isin"],
                "TICKER": sec["ticker"],
                "SECURITY_DESC": sec["name"],
                "ASSET_CLASS": "Alternative",
                "SECURITY_TYPE": "Private Equity",
                "CURRENCY": "USD",
                "SHARES_UNITS": shares,
                "PRICE": round(mv / shares, 4),
                "PRICE_DATE": as_of,
                "MARKET_VALUE_LOCAL": mv,
                "MARKET_VALUE_BASE": mv,
                "COST_BASIS": cost,
                "UNREALIZED_GL": round(mv - cost, 2),
                "ACCRUED_INCOME": 0.0,
                "NAV_DATE": as_of,
                "TOTAL_NAV": round(target_nav, 2),
                "NAV_PER_SHARE": round(target_nav / 1_000_000, 4),
                "SHARES_OUTSTANDING": 1_000_000,
            })

        # Public market positions to fill the rest of the NAV
        n_public = random.randint(60, 80)
        selected_public = random.sample(PUBLIC_SECURITIES, min(n_public, len(PUBLIC_SECURITIES)))
        remaining = public_allocation
        for j, sec in enumerate(selected_public):
            if j == len(selected_public) - 1:
                mv = round(remaining, 2)
            else:
                mv = round(remaining * random.uniform(0.005, 0.04), 2)
                remaining -= mv

            is_fi = sec["asset_class"] == "Fixed Income"
            real_px = sec.get("real_price")
            if real_px:
                price = round(real_px, 4)
            else:
                price = round(random.uniform(10, 300) if not is_fi else random.uniform(85, 115), 4)
            shares = round(mv / price, 2) if price > 0 else 0
            cost = round(mv * random.uniform(0.7, 1.2), 2)

            rows.append({
                "ACCOUNT_ID": acct_id,
                "ACCOUNT_NAME": acct_name,
                "AS_OF_DATE": as_of,
                "SECURITY_ID": sec["cusip"],
                "CUSIP": sec["cusip"],
                "ISIN": sec["isin"],
                "TICKER": sec["ticker"],
                "SECURITY_DESC": sec["name"],
                "ASSET_CLASS": sec["asset_class"],
                "SECURITY_TYPE": sec["instrument_type"],
                "CURRENCY": "USD",
                "SHARES_UNITS": shares,
                "PRICE": price,
                "PRICE_DATE": as_of,
                "MARKET_VALUE_LOCAL": mv,
                "MARKET_VALUE_BASE": mv,
                "COST_BASIS": cost,
                "UNREALIZED_GL": round(mv - cost, 2),
                "ACCRUED_INCOME": round(random.uniform(0, 5000), 2) if is_fi else 0.0,
                "NAV_DATE": as_of,
                "TOTAL_NAV": round(target_nav, 2),
                "NAV_PER_SHARE": round(target_nav / 1_000_000, 4),
                "SHARES_OUTSTANDING": 1_000_000,
            })

    df = pd.DataFrame(rows)
    save_parquet(df, "01_sei_fund_accounting")
    return df


# =============================================================================
# BRONZE 02: Bloomberg Reference & Pricing
# All 500 securities from the shared universe + additional public securities
# =============================================================================

def gen_02_bloomberg_reference():
    print("Generating 02_bloomberg_reference...")
    rows = []
    pricing_date = date(2026, 3, 31)
    ratings_sp = ["AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-", "BB+", "BB", "B+", "B", "NR"]
    ratings_moody = ["Aaa", "Aa1", "Aa2", "Aa3", "A1", "A2", "A3", "Baa1", "Baa2", "Baa3", "Ba1", "Ba2", "B1", "B2", "NR"]
    exchanges = ["US", "UN", "UQ", "UA", "LN", "GR", "JP"]

    # All securities from our shared universe
    for sec in SECURITY_UNIVERSE:
        is_bond = sec["asset_class"] == "Fixed Income"
        is_pe = sec.get("is_portfolio_company", False)

        if is_pe:
            # PE holdings won't have Bloomberg pricing (they're private)
            # But they may appear in Bloomberg as corporate entities
            px = None
            mkt = "Equity"  # entity reference only
            sec_type = "Private"
        else:
            real_px = sec.get("real_price")
            if real_px:
                px = round(real_px, 4)
            else:
                px = round(random.uniform(10, 300) if not is_bond else random.uniform(85, 115), 4)
            mkt = "Corp" if is_bond else "Equity"
            sec_type = sec["instrument_type"]

        sp_idx = random.randint(0, len(ratings_sp) - 1)

        rows.append({
            "ID_BB_UNIQUE": sec["bb_unique"],
            "FIGI": sec["figi"],
            "COMPOSITE_FIGI": sec["figi"].replace("BBG", "BBG0"),
            "ID_ISIN": sec["isin"],
            "ID_CUSIP": sec["cusip"],
            "ID_SEDOL1": sec["sedol"],
            "TICKER": sec["ticker"],
            "NAME": sec["name"],
            "SECURITY_TYP": sec_type,
            "MARKET_SECTOR_DES": mkt,
            "CRNCY": "USD",
            "EXCH_CODE": random.choice(exchanges) if not is_pe else None,
            "COUNTRY_ISO": "US",
            "INDUSTRY_SECTOR": sec["sector"],
            "INDUSTRY_GROUP": f"{sec['sector']} Group {random.randint(1, 5)}",
            "INDUSTRY_SUBGROUP": sec.get("sub_sector", f"{sec['sector']} Sub {random.randint(1, 10)}"),
            "RTG_SP": sec.get("credit_rating_sp") or (ratings_sp[sp_idx] if is_bond else "NR"),
            "RTG_MOODY": sec.get("credit_rating_moody") or (ratings_moody[min(sp_idx, len(ratings_moody) - 1)] if is_bond else "NR"),
            "RTG_FITCH": sec.get("credit_rating_sp") or (ratings_sp[sp_idx] if is_bond else "NR"),
            "PX_LAST": px,
            "PX_BID": round(px - random.uniform(0.01, 0.50), 4) if px else None,
            "PX_ASK": round(px + random.uniform(0.01, 0.50), 4) if px else None,
            "PX_VOLUME": random.randint(10000, 50000000) if px and not is_bond else None,
            "PX_CLOSE_1D": round(px * (1 + random.uniform(-0.03, 0.03)), 4) if px else None,
            "CPN": sec.get("coupon"),
            "MATURITY": sec.get("maturity"),
            "YLD_YTM_MID": round(random.uniform(3.0, 9.0), 4) if is_bond else None,
            "PRICING_DATE": pricing_date,
        })

    # Add ~9500 more securities that only exist in Bloomberg (broader market)
    for i in range(9500):
        seq = 500 + i
        is_bond = random.random() < 0.35
        cusip = f"EXT{seq:06d}"
        px = round(random.uniform(10, 300) if not is_bond else random.uniform(85, 115), 4)
        sp_idx = random.randint(0, len(ratings_sp) - 1)
        sector = random.choice(["Energy", "Financials", "Technology", "Healthcare", "Industrials",
                                "Consumer Discretionary", "Consumer Staples", "Materials", "Utilities", "Real Estate"])

        rows.append({
            "ID_BB_UNIQUE": f"BB{seq:08d}",
            "FIGI": f"BBG{200000000 + seq:012d}",
            "COMPOSITE_FIGI": f"BBG0{200000000 + seq:011d}",
            "ID_ISIN": f"US{cusip}{random.randint(0, 9)}",
            "ID_CUSIP": cusip,
            "ID_SEDOL1": f"X{seq:07d}",
            "TICKER": ''.join(random.choices(string.ascii_uppercase, k=random.randint(2, 5))),
            "NAME": fake.company(),
            "SECURITY_TYP": "Corp Bond" if is_bond else random.choice(["Common Stock", "ETF", "Pfd Stock"]),
            "MARKET_SECTOR_DES": "Corp" if is_bond else "Equity",
            "CRNCY": "USD",
            "EXCH_CODE": random.choice(exchanges),
            "COUNTRY_ISO": "US",
            "INDUSTRY_SECTOR": sector,
            "INDUSTRY_GROUP": f"{sector} Group {random.randint(1, 5)}",
            "INDUSTRY_SUBGROUP": f"{sector} Sub {random.randint(1, 10)}",
            "RTG_SP": ratings_sp[sp_idx],
            "RTG_MOODY": ratings_moody[min(sp_idx, len(ratings_moody) - 1)],
            "RTG_FITCH": ratings_sp[sp_idx],
            "PX_LAST": px,
            "PX_BID": round(px - random.uniform(0.01, 0.50), 4),
            "PX_ASK": round(px + random.uniform(0.01, 0.50), 4),
            "PX_VOLUME": random.randint(10000, 50000000) if not is_bond else None,
            "PX_CLOSE_1D": round(px * (1 + random.uniform(-0.03, 0.03)), 4),
            "CPN": round(random.uniform(2.0, 8.0), 3) if is_bond else None,
            "MATURITY": fake.date_between(start_date="+1y", end_date="+30y") if is_bond else None,
            "YLD_YTM_MID": round(random.uniform(3.0, 9.0), 4) if is_bond else None,
            "PRICING_DATE": pricing_date,
        })

    df = pd.DataFrame(rows)
    save_parquet(df, "02_bloomberg_reference")
    return df


# =============================================================================
# BRONZE 03: Addepar Portfolios (wealth/advisory -- separate from PE funds)
# =============================================================================

def gen_03_addepar_portfolios():
    print("Generating 03_addepar_portfolios...")
    rows = []
    entity_types = ["PERSON_NODE", "FINANCIAL_ACCOUNT", "HOUSEHOLD", "TRUST"]
    account_types = ["Brokerage", "IRA", "401k", "Trust", "Advisory"]
    ownership_types = ["PERCENT_BASED", "SHARE_BASED", "VALUE_BASED"]
    strategies = ["Growth", "Balanced", "Income", "Conservative"]
    benchmarks = ["S&P 500", "Bloomberg Agg", "MSCI World", "Russell 2000"]
    advisors = [(f"ADV-{i:03d}", fake.name()) for i in range(1, 11)]
    as_of = date(2026, 3, 31)

    for i in range(200):
        adv = random.choice(advisors)
        strat = random.choice(strategies)
        total_val = round(random.uniform(500_000, 50_000_000), 2)
        eq_pct = round(random.uniform(0.20, 0.70), 4)
        fi_pct = round(random.uniform(0.10, 0.50), 4)
        cash_pct = round(random.uniform(0.02, 0.10), 4)
        alt_pct = round(1.0 - eq_pct - fi_pct - cash_pct, 4)
        if alt_pct < 0:
            alt_pct = 0.0
            total = eq_pct + fi_pct + cash_pct
            eq_pct = round(eq_pct / total, 4)
            fi_pct = round(fi_pct / total, 4)
            cash_pct = round(cash_pct / total, 4)

        rows.append({
            "entity_id": str(100000 + i),
            "entity_type": random.choice(entity_types),
            "display_name": fake.name(),
            "account_name": f"{fake.last_name()} {random.choice(['Family Trust', 'Retirement', 'Advisory'])} - {random.choice(['Schwab', 'Fidelity', 'Pershing'])}",
            "account_type": random.choice(account_types),
            "ownership_type": random.choice(ownership_types),
            "currency": "USD",
            "inception_date": fake.date_between(start_date="-10y", end_date="-1y"),
            "advisor_id": adv[0],
            "advisor_name": adv[1],
            "benchmark": random.choice(benchmarks),
            "total_value": total_val,
            "cost_basis": round(total_val * random.uniform(0.70, 0.95), 2),
            "time_weighted_return": round(random.uniform(-0.05, 0.25), 4),
            "net_contributions": round(random.uniform(-500_000, 2_000_000), 2),
            "strategy": strat,
            "asset_class_equity_pct": eq_pct,
            "asset_class_fixed_income_pct": fi_pct,
            "asset_class_cash_pct": cash_pct,
            "asset_class_alternatives_pct": alt_pct,
            "as_of_date": as_of,
            "firm_id": "FIRM-ICP-001",
        })

    df = pd.DataFrame(rows)
    save_parquet(df, "03_addepar_portfolios")
    return df


# =============================================================================
# BRONZE 04: GoldenSource Securities Master
# All 500 securities from shared universe + extras, with SCD Type 2 history
# =============================================================================

def gen_04_goldensource_securities():
    print("Generating 04_goldensource_securities...")
    rows = []
    statuses = ["Active", "Active", "Active", "Active", "Matured", "Suspended", "Delisted"]
    coupon_types = ["Fixed", "Floating", "Zero"]
    seniority = ["Senior Secured", "Senior Unsecured", "Subordinated"]
    data_sources = ["Bloomberg", "LSEG", "ICE", "Manual"]
    now = datetime(2026, 3, 31, 12, 0, 0)

    # All securities from shared universe
    for sec in SECURITY_UNIVERSE:
        is_bond = sec["asset_class"] == "Fixed Income"
        is_pe = sec.get("is_portfolio_company", False)
        is_current = True
        eff_date = fake.date_between(start_date="-5y", end_date="-1m")
        exp_date = date(9999, 12, 31)

        rows.append({
            "GS_SECURITY_ID": sec["gs_id"],
            "ISIN": sec["isin"],
            "CUSIP": sec["cusip"],
            "SEDOL": sec["sedol"],
            "FIGI": sec["figi"],
            "TICKER": sec["ticker"],
            "SECURITY_NAME": sec["name"],
            "SHORT_NAME": sec["name"][:20],
            "ASSET_CLASS": sec["asset_class"],
            "INSTRUMENT_TYPE": sec["instrument_type"],
            "INDUSTRY_SECTOR": sec["sector"],
            "INDUSTRY_GROUP": sec.get("sub_sector", f"Group {random.randint(1, 8)}"),
            "SECURITY_STATUS": "Active",
            "ISSUER_NAME": sec["name"].split()[0] + " Holdings",
            "ISSUER_LEI": ''.join(random.choices(string.ascii_uppercase + string.digits, k=20)),
            "COUNTRY_OF_ISSUANCE": "US",
            "CURRENCY": "USD",
            "EXCHANGE_CODE": random.choice(["XNYS", "XNAS", "XCHI", "XBOS"]) if not is_pe else "OTC",
            "CREDIT_RATING_SP": sec.get("credit_rating_sp"),
            "CREDIT_RATING_MOODY": sec.get("credit_rating_moody"),
            "CREDIT_RATING_FITCH": sec.get("credit_rating_sp"),
            "COUPON_RATE": sec.get("coupon"),
            "COUPON_TYPE": random.choice(coupon_types) if is_bond else None,
            "MATURITY_DATE": sec.get("maturity"),
            "ISSUE_DATE": fake.date_between(start_date="-10y", end_date="-1y") if is_bond else None,
            "SENIORITY": random.choice(seniority) if is_bond else None,
            "EFFECTIVE_DATE": eff_date,
            "EXPIRY_DATE": exp_date,
            "IS_CURRENT": is_current,
            "DATA_SOURCE": random.choice(data_sources),
            "LAST_UPDATED_DATE": now - timedelta(hours=random.randint(0, 720)),
            "GOLDEN_COPY_FLAG": True,
        })

    # Add historical versions for ~50 securities (SCD Type 2 demo)
    scd_candidates = random.sample(SECURITY_UNIVERSE[:14] + random.sample(PUBLIC_SECURITIES, 36), 50)
    for sec in scd_candidates:
        old_eff = fake.date_between(start_date="-5y", end_date="-1y")
        old_exp = fake.date_between(start_date=old_eff, end_date="-1m")
        old_sector = random.choice(["Energy", "Financials", "Technology", "Healthcare", "Industrials"])

        rows.append({
            "GS_SECURITY_ID": sec["gs_id"],
            "ISIN": sec["isin"],
            "CUSIP": sec["cusip"],
            "SEDOL": sec["sedol"],
            "FIGI": sec["figi"],
            "TICKER": sec["ticker"],
            "SECURITY_NAME": sec["name"],
            "SHORT_NAME": sec["name"][:20],
            "ASSET_CLASS": sec["asset_class"],
            "INSTRUMENT_TYPE": sec["instrument_type"],
            "INDUSTRY_SECTOR": old_sector,  # changed sector for SCD demo
            "INDUSTRY_GROUP": f"Old Group {random.randint(1, 5)}",
            "SECURITY_STATUS": "Active",
            "ISSUER_NAME": sec["name"].split()[0] + " Holdings",
            "ISSUER_LEI": ''.join(random.choices(string.ascii_uppercase + string.digits, k=20)),
            "COUNTRY_OF_ISSUANCE": "US",
            "CURRENCY": "USD",
            "EXCHANGE_CODE": random.choice(["XNYS", "XNAS"]),
            "CREDIT_RATING_SP": None,
            "CREDIT_RATING_MOODY": None,
            "CREDIT_RATING_FITCH": None,
            "COUPON_RATE": None,
            "COUPON_TYPE": None,
            "MATURITY_DATE": None,
            "ISSUE_DATE": None,
            "SENIORITY": None,
            "EFFECTIVE_DATE": old_eff,
            "EXPIRY_DATE": old_exp,
            "IS_CURRENT": False,
            "DATA_SOURCE": "Bloomberg",
            "LAST_UPDATED_DATE": datetime.combine(old_exp, datetime.min.time()),
            "GOLDEN_COPY_FLAG": False,
        })

    # Add ~9500 more securities (broader universe)
    for i in range(9500):
        seq = 500 + i
        is_bond = random.random() < 0.35
        cusip = f"EXT{seq:06d}"
        sector = random.choice(["Energy", "Financials", "Technology", "Healthcare", "Industrials", "Utilities", "Materials"])

        rows.append({
            "GS_SECURITY_ID": f"GS-{seq+1:07d}",
            "ISIN": f"US{cusip}{random.randint(0, 9)}",
            "CUSIP": cusip,
            "SEDOL": f"X{seq:07d}",
            "FIGI": f"BBG{200000000 + seq:012d}",
            "TICKER": ''.join(random.choices(string.ascii_uppercase, k=random.randint(2, 5))),
            "SECURITY_NAME": fake.company() + (" Corp Bond" if is_bond else " Inc"),
            "SHORT_NAME": fake.company()[:20],
            "ASSET_CLASS": "Fixed Income" if is_bond else random.choice(["Equity", "Derivative", "Fund"]),
            "INSTRUMENT_TYPE": "Corporate Bond" if is_bond else random.choice(["Common Stock", "ETF", "Option"]),
            "INDUSTRY_SECTOR": sector,
            "INDUSTRY_GROUP": f"Group {random.randint(1, 8)}",
            "SECURITY_STATUS": random.choice(statuses),
            "ISSUER_NAME": fake.company(),
            "ISSUER_LEI": ''.join(random.choices(string.ascii_uppercase + string.digits, k=20)),
            "COUNTRY_OF_ISSUANCE": "US",
            "CURRENCY": "USD",
            "EXCHANGE_CODE": random.choice(["XNYS", "XNAS", "XCHI", "XBOS"]),
            "CREDIT_RATING_SP": random.choice(["AAA", "AA", "A", "BBB", "BB", "B", "NR"]) if is_bond else None,
            "CREDIT_RATING_MOODY": random.choice(["Aaa", "Aa2", "A2", "Baa2", "Ba2", "B2", "NR"]) if is_bond else None,
            "CREDIT_RATING_FITCH": random.choice(["AAA", "AA", "A", "BBB", "BB", "B", "NR"]) if is_bond else None,
            "COUPON_RATE": round(random.uniform(2.0, 8.0), 3) if is_bond else None,
            "COUPON_TYPE": random.choice(coupon_types) if is_bond else None,
            "MATURITY_DATE": fake.date_between(start_date="+1y", end_date="+30y") if is_bond else None,
            "ISSUE_DATE": fake.date_between(start_date="-10y", end_date="-1y") if is_bond else None,
            "SENIORITY": random.choice(seniority) if is_bond else None,
            "EFFECTIVE_DATE": fake.date_between(start_date="-5y", end_date="-1m"),
            "EXPIRY_DATE": date(9999, 12, 31),
            "IS_CURRENT": True,
            "DATA_SOURCE": random.choice(data_sources),
            "LAST_UPDATED_DATE": now - timedelta(hours=random.randint(0, 720)),
            "GOLDEN_COPY_FLAG": random.random() < 0.85,
        })

    df = pd.DataFrame(rows)
    save_parquet(df, "04_goldensource_securities")
    return df


# =============================================================================
# BRONZE 05: Salesforce Deals
# =============================================================================

def gen_05_salesforce_deals():
    print("Generating 05_salesforce_deals...")
    rows = []
    stages = ["Sourced", "Initial Screen", "LOI/Term Sheet", "Due Diligence", "IC Approved", "Signed/Closed", "Passed", "Dead"]
    deal_types = ["Platform Buyout", "Add-On Acquisition", "Growth Equity", "Recapitalization"]
    lead_sources = ["Proprietary", "Broker", "Referral", "Management Approach"]
    sectors = ["Electrification", "Digital Infrastructure", "Onshoring"]

    # 14 portfolio companies as closed deals
    for i, c in enumerate(COMPANIES):
        fund = FUND_MAP[c["fund_id"]]
        rows.append({
            "Id": f"006{fake.bothify('???############')}",
            "Name": f"{c['company_name']} - Platform Buyout",
            "AccountId": f"001{fake.bothify('???############')}",
            "Account_Name": c["company_name"],
            "StageName": "Signed/Closed",
            "Amount": round(purchase_ev(c), 1) * 1_000_000,
            "CloseDate": c["entry_date"],
            "Probability": 100.0,
            "OwnerId": f"005{fake.bothify('???############')}",
            "Owner_Name": DEAL_TEAM[i % len(DEAL_TEAM)],
            "Type": "Platform Buyout",
            "LeadSource": random.choice(lead_sources),
            "ForecastCategoryName": "Closed",
            "Fund__c": fund["fund_name"],
            "Sector__c": c["sector"],
            "Entry_EV__c": round(purchase_ev(c), 1),
            "Entry_EBITDA_Multiple__c": round(purchase_ev(c) / c["entry_ebitda"], 1),
            "Equity_Check__c": c["equity_invested"],
            "Investment_Thesis__c": c["description"],
            "IC_Approval_Date__c": c["entry_date"] - timedelta(days=random.randint(14, 45)),
            "Deal_Source__c": random.choice(["Houlihan Lokey", "Lincoln International", "Baird", "Raymond James", "Proprietary"]),
            "CreatedDate": datetime.combine(c["entry_date"] - timedelta(days=random.randint(90, 180)), datetime.min.time()),
            "LastModifiedDate": datetime(2026, 3, 15, 10, 30, 0),
        })

    # Additional pipeline deals
    for i in range(36):
        stage = random.choice(stages[:6])
        sector = random.choice(sectors)
        ev = round(random.uniform(20, 150), 1)
        ebitda_mult = round(random.uniform(6, 12), 1)

        rows.append({
            "Id": f"006{fake.bothify('???############')}",
            "Name": f"{fake.company()} - {random.choice(deal_types)}",
            "AccountId": f"001{fake.bothify('???############')}",
            "Account_Name": fake.company(),
            "StageName": stage,
            "Amount": ev * 1_000_000,
            "CloseDate": fake.date_between(start_date="+1m", end_date="+18m"),
            "Probability": {"Sourced": 10, "Initial Screen": 20, "LOI/Term Sheet": 40, "Due Diligence": 60, "IC Approved": 85, "Signed/Closed": 100}.get(stage, 10),
            "OwnerId": f"005{fake.bothify('???############')}",
            "Owner_Name": random.choice(DEAL_TEAM),
            "Type": random.choice(deal_types),
            "LeadSource": random.choice(lead_sources),
            "ForecastCategoryName": {"Sourced": "Pipeline", "Initial Screen": "Pipeline", "LOI/Term Sheet": "Best Case", "Due Diligence": "Best Case", "IC Approved": "Commit", "Signed/Closed": "Closed"}.get(stage, "Pipeline"),
            "Fund__c": random.choice(FUNDS)["fund_name"],
            "Sector__c": sector,
            "Entry_EV__c": ev,
            "Entry_EBITDA_Multiple__c": ebitda_mult,
            "Equity_Check__c": round(ev * random.uniform(0.35, 0.55), 1),
            "Investment_Thesis__c": fake.sentence(nb_words=12),
            "IC_Approval_Date__c": fake.date_between(start_date="-3m", end_date="+6m") if stage in ("IC Approved", "Signed/Closed") else None,
            "Deal_Source__c": random.choice(["Houlihan Lokey", "Lincoln International", "Baird", "Raymond James", "William Blair", "Proprietary"]),
            "CreatedDate": datetime.combine(fake.date_between(start_date="-12m", end_date="-1m"), datetime.min.time()),
            "LastModifiedDate": datetime(2026, 3, random.randint(1, 31), random.randint(8, 18), random.randint(0, 59), 0),
        })

    df = pd.DataFrame(rows)
    save_parquet(df, "05_salesforce_deals")
    return df


# =============================================================================
# BRONZE 06: Charles River Positions (IBOR)
# Same shared universe securities. Portfolio companies + public holdings.
# =============================================================================

def gen_06_charles_river_positions():
    print("Generating 06_charles_river_positions...")
    rows = []
    gics_sectors = ["Energy", "Financials", "Technology", "Healthcare", "Industrials", "Materials", "Utilities"]
    price_sources = ["Bloomberg", "ICE", "Manual"]
    pos_date = date(2026, 3, 31)
    current_q = "Q1 2026"

    all_accounts = [(f["cr_acct"], f["fund_name"], f["fund_id"]) for f in FUNDS]
    all_accounts.append(("CR-005", "Ironshore CP Co-Invest I", None))

    for acct_code, acct_name, fid in all_accounts:
        fund_companies = FUND_COMPANIES.get(fid, []) if fid else []
        fund_nav = random.uniform(150_000_000, 500_000_000)

        # Portfolio company positions (for fund accounts)
        for c in fund_companies:
            sec = COMPANY_SECURITY_MAP[c["company_id"]]
            fin = [f for f in COMPANY_FINANCIALS[c["company_id"]] if f["quarter"] == current_q][0]
            mv = round(fin["equity_value"] * 1_000_000, 2)
            cost = round(c["equity_invested"] * 1_000_000, 2)
            qty = 1_000_000
            pct_nav = round(mv / fund_nav, 4)

            rows.append({
                "ACCOUNT_CODE": acct_code,
                "ACCOUNT_NAME": acct_name,
                "SECURITY_ID": sec["cusip"],
                "CUSIP": sec["cusip"],
                "ISIN": sec["isin"],
                "SEDOL": sec["sedol"],
                "TICKER": sec["ticker"],
                "SECURITY_DESC": sec["name"],
                "ASSET_CLASS": "Alternative",
                "INSTRUMENT_TYPE": "Private Equity",
                "POSITION_DATE": pos_date,
                "QUANTITY": qty,
                "MARKET_VALUE": mv,
                "COST_BASIS": cost,
                "UNREALIZED_PNL": round(mv - cost, 2),
                "REALIZED_PNL_YTD": 0.0,
                "ACCRUED_INTEREST": 0.0,
                "PRICE": round(mv / qty, 6),
                "PRICE_SOURCE": "Manual",
                "CURRENCY": "USD",
                "FX_RATE": 1.0,
                "MARKET_VALUE_BASE": mv,
                "PCT_OF_NAV": pct_nav,
                "SECTOR_CLASSIFICATION": sec["sector"],
                "CREDIT_RATING": None,
                "MATURITY_DATE": None,
                "DURATION": None,
                "YIELD": None,
                "COMPLIANCE_STATUS": "Compliant",
                "POSITION_SOURCE": "IBOR",
            })

        # Public market positions
        n_public = random.randint(150, 200)
        selected = random.sample(PUBLIC_SECURITIES, min(n_public, len(PUBLIC_SECURITIES)))
        for sec in selected:
            is_fi = sec["asset_class"] == "Fixed Income"
            real_px = sec.get("real_price")
            if real_px:
                price = round(real_px, 4)
            else:
                price = round(random.uniform(10, 400) if not is_fi else random.uniform(85, 110), 4)
            # Target each position at 0.1-2% of fund NAV so %NAV stays realistic
            target_mv = fund_nav * random.uniform(0.001, 0.02)
            qty = round(target_mv / price, 2) if price > 0 else 0
            mv = round(price * qty, 2)
            cost = round(mv * random.uniform(0.75, 1.15), 2)
            pct_nav = round(mv / fund_nav, 4)

            rows.append({
                "ACCOUNT_CODE": acct_code,
                "ACCOUNT_NAME": acct_name,
                "SECURITY_ID": sec["cusip"],
                "CUSIP": sec["cusip"],
                "ISIN": sec["isin"],
                "SEDOL": sec["sedol"],
                "TICKER": sec["ticker"],
                "SECURITY_DESC": sec["name"],
                "ASSET_CLASS": sec["asset_class"],
                "INSTRUMENT_TYPE": sec["instrument_type"],
                "POSITION_DATE": pos_date,
                "QUANTITY": qty,
                "MARKET_VALUE": mv,
                "COST_BASIS": cost,
                "UNREALIZED_PNL": round(mv - cost, 2),
                "REALIZED_PNL_YTD": round(random.uniform(-50000, 200000), 2),
                "ACCRUED_INTEREST": round(random.uniform(0, 10000), 2) if is_fi else 0.0,
                "PRICE": price,
                "PRICE_SOURCE": random.choice(price_sources),
                "CURRENCY": "USD",
                "FX_RATE": 1.0,
                "MARKET_VALUE_BASE": mv,
                "PCT_OF_NAV": pct_nav,
                "SECTOR_CLASSIFICATION": sec["sector"],
                "CREDIT_RATING": sec.get("credit_rating_sp") if is_fi else None,
                "MATURITY_DATE": sec.get("maturity") if is_fi else None,
                "DURATION": round(random.uniform(0.5, 15.0), 2) if is_fi else None,
                "YIELD": round(random.uniform(3.0, 9.0), 4) if is_fi else None,
                "COMPLIANCE_STATUS": random.choices(["Compliant", "Compliant", "Warning", "Breach"], weights=[85, 5, 7, 3])[0],
                "POSITION_SOURCE": "IBOR",
            })

    df = pd.DataFrame(rows)
    save_parquet(df, "06_charles_river_positions")
    return df


# =============================================================================
# BRONZE 07: Charles River Orders
# References securities from shared universe via CUSIP
# =============================================================================

def gen_07_charles_river_orders():
    print("Generating 07_charles_river_orders...")
    rows = []
    acct_map = [(f["cr_acct"], f["fund_name"]) for f in FUNDS] + [("CR-005", "Ironshore CP Co-Invest I")]
    sides = ["Buy", "Sell", "Short Sell", "Cover"]
    order_types = ["Market", "Limit", "Stop", "VWAP", "TWAP"]
    statuses = ["Filled", "Filled", "Filled", "Partially Filled", "New", "Cancelled", "Rejected"]
    venues = ["NYSE", "NASDAQ", "OTC", "Tradeweb", "MarketAxess"]
    base_ts = datetime(2026, 3, 1, 9, 30, 0)

    # Use securities from our shared universe for orders
    orderable_securities = PUBLIC_SECURITIES  # only trade public securities

    for i in range(300):
        acct = random.choice(acct_map)
        sec = random.choice(orderable_securities)
        is_block = random.random() < 0.15
        parent_id = None
        if is_block and i > 10:
            parent_candidates = [r["ORDER_ID"] for r in rows if r.get("PARENT_ORDER_ID") is None]
            if parent_candidates:
                parent_id = random.choice(parent_candidates[-10:])

        order_id = f"ORD-{i+1:06d}"
        status = random.choice(statuses)
        side = random.choice(sides)
        otype = random.choice(order_types)
        qty = round(random.uniform(100, 50000), 0)
        filled = qty if status == "Filled" else (round(qty * random.uniform(0.3, 0.9), 0) if status == "Partially Filled" else 0)
        remaining = qty - filled
        base_px = sec.get("real_price") or random.uniform(10, 300)
        limit_px = round(base_px * random.uniform(0.97, 1.03), 4) if otype in ("Limit", "Stop") else None
        avg_px = round(base_px * random.uniform(0.99, 1.01), 4) if filled > 0 else None
        gross = round(filled * avg_px, 2) if avg_px else 0
        commission = round(gross * 0.0003, 2) if gross > 0 else 0
        fees = round(gross * 0.00005, 2) if gross > 0 else 0
        net = round(gross - commission - fees, 2) if gross > 0 else 0

        order_ts = base_ts + timedelta(days=random.randint(0, 30), hours=random.randint(0, 7), minutes=random.randint(0, 59))
        sent_ts = order_ts + timedelta(seconds=random.randint(1, 30))
        first_fill = sent_ts + timedelta(seconds=random.randint(1, 120)) if filled > 0 else None
        last_fill = first_fill + timedelta(seconds=random.randint(0, 3600)) if first_fill else None
        settle = (order_ts + timedelta(days=2)).date()

        broker = random.choice(BROKERS)
        comp_check = "Passed" if random.random() < 0.90 else random.choice(["Failed", "Override"])

        rows.append({
            "ORDER_ID": order_id,
            "PARENT_ORDER_ID": parent_id,
            "ACCOUNT_CODE": acct[0],
            "ACCOUNT_NAME": acct[1],
            "SECURITY_ID": sec["cusip"],
            "CUSIP": sec["cusip"],
            "ISIN": sec["isin"],
            "TICKER": sec["ticker"],
            "SECURITY_DESC": sec["name"],
            "ASSET_CLASS": sec["asset_class"],
            "SIDE": side,
            "ORDER_TYPE": otype,
            "ORDER_QTY": qty,
            "FILLED_QTY": filled,
            "REMAINING_QTY": remaining,
            "LIMIT_PRICE": limit_px,
            "AVG_EXEC_PRICE": avg_px,
            "GROSS_AMOUNT": gross,
            "NET_AMOUNT": net,
            "COMMISSION": commission,
            "FEES": fees,
            "CURRENCY": "USD",
            "ORDER_STATUS": status,
            "ORDER_CREATED_TS": order_ts,
            "ORDER_SENT_TS": sent_ts,
            "FIRST_FILL_TS": first_fill,
            "LAST_FILL_TS": last_fill,
            "SETTLEMENT_DATE": settle,
            "BROKER_CODE": broker[0],
            "BROKER_NAME": broker[1],
            "TRADER": random.choice(TRADERS),
            "PORTFOLIO_MANAGER": random.choice(PORTFOLIO_MANAGERS),
            "ALLOCATION_STATUS": random.choice(["Pending", "Allocated", "Affirmed", "Settled"]) if status == "Filled" else "Pending",
            "FIX_EXEC_ID": f"FIX-{fake.bothify('########')}" if filled > 0 else None,
            "VENUE": random.choice(venues),
            "COMPLIANCE_CHECK": comp_check,
            "COMPLIANCE_RULE_ID": f"RULE-{random.randint(100, 999)}" if comp_check != "Passed" else None,
        })

    df = pd.DataFrame(rows)
    save_parquet(df, "07_charles_river_orders")
    return df


# =============================================================================
# BRONZE 08: Charles River Compliance
# References ORDER_IDs and SECURITY_IDs from shared universe
# =============================================================================

def gen_08_charles_river_compliance():
    print("Generating 08_charles_river_compliance...")
    rows = []
    check_types = ["Pre-Trade", "In-Trade", "Post-Execution", "Portfolio"]
    acct_map = [(f["cr_acct"], f["fund_name"]) for f in FUNDS] + [("CR-005", "Ironshore CP Co-Invest I")]
    rule_names = [
        "Max Single Issuer Concentration", "Min Credit Rating", "Sector Limit",
        "Max Position Size", "Liquidity Minimum", "Duration Limit",
        "Leverage Ratio Cap", "Cash Minimum", "Country Exposure Limit",
        "Prohibited Securities Check",
    ]
    rule_categories = ["Regulatory", "Investment Guideline", "Risk Limit", "Client Mandate"]
    regulations = ["SEC 1940 Act", "ERISA", "Client IPS", "Internal Policy"]
    severities = ["Critical", "High", "Medium", "Low"]
    results = ["Pass", "Pass", "Pass", "Pass", "Pass", "Pass", "Fail", "Warning", "Override"]
    base_ts = datetime(2026, 3, 1, 8, 0, 0)

    for i in range(500):
        check_type = random.choice(check_types)
        acct = random.choice(acct_map)
        sec = random.choice(SECURITY_UNIVERSE[:100])  # use securities from shared universe
        rule = random.choice(rule_names)
        result = random.choice(results)
        has_order = check_type in ("Pre-Trade", "In-Trade", "Post-Execution")

        limit_val = random.choice(["5%", "10%", "BBB-", "10% of NAV", "15%", "20%", "30 days", "2.0x"])
        actual_val = random.choice(["3.2%", "8.5%", "A-", "7.2% of NAV", "12%", "18%", "45 days", "1.8x"])

        ts = base_ts + timedelta(days=random.randint(0, 30), hours=random.randint(0, 10), minutes=random.randint(0, 59))

        override_by = None
        override_reason = None
        if result == "Override":
            override_by = random.choice(DEAL_TEAM)
            override_reason = random.choice([
                "Temporary allocation pending rebalance",
                "Pre-approved by CIO",
                "Within tolerance band per IC memo",
                "Transitional position - will unwind within 30 days",
            ])

        rows.append({
            "CHECK_ID": f"CHK-{i+1:06d}",
            "CHECK_TYPE": check_type,
            "CHECK_TIMESTAMP": ts,
            "ACCOUNT_CODE": acct[0],
            "ACCOUNT_NAME": acct[1],
            "ORDER_ID": f"ORD-{random.randint(1, 300):06d}" if has_order else None,
            "SECURITY_ID": sec["cusip"],
            "TICKER": sec["ticker"],
            "RULE_ID": f"RULE-{random.randint(100, 999)}",
            "RULE_NAME": rule,
            "RULE_CATEGORY": random.choice(rule_categories),
            "REGULATION": random.choice(regulations),
            "LIMIT_TYPE": random.choice(["Max", "Min", "Range", "Prohibited"]),
            "LIMIT_VALUE": limit_val,
            "ACTUAL_VALUE": actual_val,
            "RESULT": result,
            "SEVERITY": random.choice(severities),
            "OVERRIDE_BY": override_by,
            "OVERRIDE_REASON": override_reason,
            "RESOLUTION_STATUS": "Resolved" if result in ("Pass", "Override") else random.choice(["Resolved", "Open", "Escalated"]),
            "RESOLUTION_NOTES": fake.sentence() if result != "Pass" else None,
        })

    df = pd.DataFrame(rows)
    save_parquet(df, "08_charles_river_compliance")
    return df


# =============================================================================
# BRONZE 09: Extracted Financials (simulates Mosaic AI output from quarterly PDFs)
# This is the KEY bronze table that feeds gold_portfolio_kpis_quarterly
# =============================================================================

def gen_09_extracted_financials():
    print("Generating 09_extracted_financials...")
    rows = []

    for c in COMPANIES:
        cid = c["company_id"]
        for fin in COMPANY_FINANCIALS[cid]:
            doc_name = f"{c['company_name'].replace(' ', '_')}_financial_statement_{fin['quarter'].replace(' ', '_')}.pdf"
            rows.append({
                "company_id": cid,
                "company_name": c["company_name"],
                "quarter": fin["quarter"],
                "quarter_end_date": fin["quarter_end_date"],
                "revenue_ltm": fin["revenue_ltm"],
                "revenue_qtr": fin["revenue_qtr"],
                "revenue_growth_yoy": fin["revenue_growth_yoy"],
                "revenue_growth_qoq": fin["revenue_growth_qoq"],
                "ebitda_ltm": fin["ebitda_ltm"],
                "ebitda_qtr": fin["ebitda_qtr"],
                "ebitda_margin": fin["ebitda_margin"],
                "ebitda_margin_change_qoq_bps": fin["ebitda_margin_change_qoq_bps"],
                "net_debt": fin["net_debt"],
                "total_debt": fin["total_debt"],
                "cash": fin["cash"],
                "revolver_drawn": fin["revolver_drawn"],
                "revolver_capacity": fin["revolver_capacity"],
                "total_debt_ebitda": fin["total_debt_ebitda"],
                "net_debt_ebitda": fin["net_debt_ebitda"],
                "interest_expense_ltm": fin["interest_expense_ltm"],
                "interest_coverage": fin["interest_coverage"],
                "total_debt_service": fin["total_debt_service"],
                "operating_cash_flow": fin["operating_cash_flow"],
                "dscr": fin["dscr"],
                "free_cash_flow": fin["free_cash_flow"],
                "capex": fin["capex"],
                "capex_as_pct_revenue": fin["capex_as_pct_revenue"],
                "headcount": fin["headcount"],
                "top_customer_concentration_pct": fin["top_customer_concentration_pct"],
                "top_3_customer_concentration_pct": fin["top_3_customer_concentration_pct"],
                "ebitda_vs_underwriting_pct": fin["ebitda_vs_underwriting_pct"],
                "extraction_source": "document_extraction",
                "extraction_confidence": round(random.uniform(0.88, 0.99), 2),
                "source_document": doc_name,
                "source_page": random.randint(1, 5),
                "extracted_at": datetime.combine(fin["quarter_end_date"] + timedelta(days=random.randint(5, 20)), datetime.min.time()) + timedelta(hours=random.randint(8, 17)),
            })

    df = pd.DataFrame(rows)
    save_parquet(df, "09_extracted_financials")
    return df


# =============================================================================
# BRONZE 10: Extracted Covenants (simulates Mosaic AI output from compliance certs)
# =============================================================================

def gen_10_extracted_covenants():
    print("Generating 10_extracted_covenants...")
    rows = []

    covenant_templates = {
        "Maximum Total Leverage": {"type": "Maintenance", "direction": "max"},
        "Minimum Interest Coverage": {"type": "Maintenance", "direction": "min"},
        "Minimum FCCR": {"type": "Maintenance", "direction": "min"},
    }

    for c in COMPANIES:
        cid = c["company_id"]
        entry_lev = c["entry_leverage"]

        thresholds = {
            "Maximum Total Leverage": round(entry_lev + 0.75, 2),
            "Minimum Interest Coverage": 2.5,
            "Minimum FCCR": 1.10,
        }
        step_down = f"Steps to {round(thresholds['Maximum Total Leverage'] - 0.5, 2)}x by Q4 2026"

        for fin in COMPANY_FINANCIALS[cid]:
            q = fin["quarter"]
            qed = fin["quarter_end_date"]

            for cov_name, cov_info in covenant_templates.items():
                threshold = thresholds[cov_name]

                if cov_name == "Maximum Total Leverage":
                    tested = fin["total_debt_ebitda"]
                elif cov_name == "Minimum Interest Coverage":
                    tested = fin["interest_coverage"]
                else:
                    tested = fin["dscr"]

                tested = round(tested, 2)

                if cov_info["direction"] == "max":
                    headroom = round(threshold - tested, 2)
                    in_compliance = tested <= threshold
                else:
                    headroom = round(tested - threshold, 2)
                    in_compliance = tested >= threshold

                headroom_pct = round(abs(headroom) / threshold, 4) if threshold > 0 else 0

                if in_compliance:
                    comp_status = "Pass"
                else:
                    comp_status = "Breach"

                cure_available = cid in ("PC-002", "PC-003") and not in_compliance
                cure_ref = "Section 7.4" if cure_available else None

                notes = None
                if cid == "PC-002" and q == "Q1 2026" and cov_name == "Minimum Interest Coverage":
                    notes = "One-time maintenance event ($2.1M). Cure right available. Normalized headroom = 1.10x."
                elif cid == "PC-003" and q == "Q1 2026" and cov_name == "Minimum FCCR":
                    notes = "New term loan tranche drawn January 2026 increased debt service. EBITDA growth of 8% offset by higher principal payments."

                doc_name = f"{c['company_name'].replace(' ', '_')}_compliance_cert_{q.replace(' ', '_')}.pdf"

                rows.append({
                    "company_id": cid,
                    "company_name": c["company_name"],
                    "quarter": q,
                    "quarter_end_date": qed,
                    "covenant_name": cov_name,
                    "covenant_type": cov_info["type"],
                    "covenant_direction": cov_info["direction"],
                    "threshold": threshold,
                    "tested_value": tested,
                    "headroom": headroom,
                    "headroom_pct": headroom_pct,
                    "compliance_status": comp_status,
                    "step_down_schedule": step_down if cov_name == "Maximum Total Leverage" else None,
                    "source_document": doc_name,
                    "source_page": random.randint(1, 3),
                    "extraction_confidence": round(random.uniform(0.90, 0.99), 2),
                    "cure_right_available": cure_available,
                    "cure_right_reference": cure_ref,
                    "notes": notes,
                    "extracted_at": datetime.combine(qed + timedelta(days=random.randint(5, 20)), datetime.min.time()) + timedelta(hours=random.randint(8, 17)),
                })

    df = pd.DataFrame(rows)
    save_parquet(df, "10_extracted_covenants")
    return df


# =============================================================================
# BRONZE 11: Extracted Commentary (simulates NLP output from management letters)
# =============================================================================

def gen_11_extracted_commentary():
    print("Generating 11_extracted_commentary...")
    rows = []
    themes_positive = ["Revenue Growth", "New Contract Win", "Margin Expansion", "Market Share Gain", "Operational Efficiency"]
    themes_neutral = ["Management Transition", "Capex Acceleration", "Regulatory Update", "Market Conditions"]
    themes_negative = ["Customer Concentration", "Supply Chain Risk", "One-Time Charges", "Margin Compression", "Competitive Pressure"]

    recent_quarters = QUARTERS[-4:]

    for c in COMPANIES:
        cid = c["company_id"]
        for q in recent_quarters:
            qed = QUARTER_END_DATES[q]
            n_themes = random.randint(2, 4)
            used_themes = set()

            for _ in range(n_themes):
                if cid == "PC-001" and q == "Q1 2026":
                    pool = themes_negative + ["Customer Concentration"]
                elif cid == "PC-002" and q == "Q1 2026":
                    pool = themes_negative + ["One-Time Charges"]
                elif cid == "PC-003" and q == "Q1 2026":
                    pool = themes_neutral + ["Capex Acceleration"]
                elif cid == "PC-004":
                    pool = themes_positive
                else:
                    pool = themes_positive + themes_neutral + themes_negative

                theme = random.choice(pool)
                while theme in used_themes:
                    theme = random.choice(pool)
                used_themes.add(theme)

                if theme in themes_positive:
                    sentiment = "Positive"
                elif theme in themes_neutral:
                    sentiment = "Neutral"
                else:
                    sentiment = random.choice(["Negative", "Concerning"])

                # Scenario-specific excerpts
                if cid == "PC-002" and q == "Q1 2026" and theme == "One-Time Charges":
                    excerpt = "The one-time infrastructure maintenance event in Q1 2026 resulted in $2.1M of unplanned expenditure, temporarily reducing EBITDA coverage below covenant thresholds. Management expects normalization by Q2 2026."
                    sentiment = "Concerning"
                elif cid == "PC-001" and theme == "Customer Concentration":
                    excerpt = "Top two customers now represent approximately 62% of total revenue. Management is actively diversifying the customer base with three new contracts in onboarding."
                    sentiment = "Concerning"
                elif cid == "PC-003" and q == "Q1 2026" and theme == "Capex Acceleration":
                    excerpt = "Drew down new term loan tranche in January 2026 to fund data center expansion. Despite 8% EBITDA growth, the additional debt service has temporarily compressed the debt service coverage ratio."
                    sentiment = "Neutral"
                elif cid == "PC-004" and theme == "Revenue Growth":
                    excerpt = "Volta continues to exceed plan with 12%+ YoY revenue growth driven by strong EV charging infrastructure demand and new utility-scale storage contracts."
                    sentiment = "Positive"
                else:
                    excerpt = fake.paragraph(nb_sentences=2)

                doc_name = f"{c['company_name'].replace(' ', '_')}_mgmt_letter_{q.replace(' ', '_')}.pdf"

                rows.append({
                    "company_id": cid,
                    "company_name": c["company_name"],
                    "quarter": q,
                    "quarter_end_date": qed,
                    "theme": theme,
                    "sentiment": sentiment,
                    "confidence_score": round(random.uniform(0.82, 0.98), 2),
                    "source_text_excerpt": excerpt,
                    "source_document": doc_name,
                    "source_page": random.randint(1, 3),
                    "extracted_at": datetime.combine(qed + timedelta(days=random.randint(5, 20)), datetime.min.time()) + timedelta(hours=random.randint(8, 17)),
                })

    df = pd.DataFrame(rows)
    save_parquet(df, "11_extracted_commentary")
    return df


# =============================================================================
# BRONZE 12: Document Ingestion Log
# =============================================================================

def gen_12_document_ingestion_log():
    print("Generating 12_document_ingestion_log...")
    rows = []
    doc_types = ["Financial Statement", "Compliance Certificate", "Management Letter", "Credit Agreement"]
    analysts = ["Sarah Kim", "James Chen", "Maria Lopez", "David Park", "Rachel Nguyen"]

    for c in COMPANIES:
        for q in QUARTERS:
            for dt in doc_types:
                fn = f"{c['company_name'].replace(' ', '_')}_{dt.replace(' ', '_').lower()}_{q.replace(' ', '_')}.pdf"
                conf = round(random.uniform(0.78, 0.99), 2)
                needs_review = conf < 0.85
                reviewed = needs_review and random.random() < 0.8

                qed = QUARTER_END_DATES[q]
                ingest_ts = datetime.combine(qed + timedelta(days=random.randint(5, 25)), datetime.min.time()) + timedelta(hours=random.randint(8, 17))

                rows.append({
                    "company_id": c["company_id"],
                    "company_name": c["company_name"],
                    "quarter": q,
                    "doc_type": dt,
                    "file_name": fn,
                    "file_size_bytes": random.randint(50_000, 2_000_000),
                    "ingestion_timestamp": ingest_ts,
                    "classification_result": dt,
                    "extraction_status": "Completed" if conf >= 0.80 else random.choice(["Completed", "Pending Review"]),
                    "extraction_confidence": conf,
                    "kpis_extracted": random.randint(5, 25),
                    "human_review_required": needs_review,
                    "reviewed_by": random.choice(analysts) if reviewed else None,
                    "review_timestamp": ingest_ts + timedelta(hours=random.randint(2, 48)) if reviewed else None,
                })

    df = pd.DataFrame(rows)
    save_parquet(df, "12_document_ingestion_log")
    return df


# =============================================================================
# BRONZE 13: Quarterly Document Metadata Catalog
# Raw PDF/Excel document metadata - what arrived in Unity Catalog Volumes.
# The document_ingestion_log (12) tracks extraction pipeline status;
# this table tracks the source documents themselves.
# =============================================================================

def gen_13_quarterly_documents():
    print("Generating 13_quarterly_documents...")
    rows = []
    doc_types = [
        {"type": "Financial Statement", "format": "PDF", "typical_pages": (8, 25)},
        {"type": "Compliance Certificate", "format": "PDF", "typical_pages": (2, 6)},
        {"type": "Management Letter", "format": "PDF", "typical_pages": (3, 8)},
        {"type": "Credit Agreement", "format": "PDF", "typical_pages": (40, 120)},
    ]
    uploaders = ["[Reviewer]", "Laura Mitchell", "Tom Brennan", "Katie Park"]
    for c in COMPANIES:
        # Credit agreements are one-time per company (not quarterly)
        ca_type = doc_types[3]
        ca_date = c["entry_date"] + timedelta(days=random.randint(0, 5))
        fn_ca = f"{c['company_name'].replace(' ', '_')}_credit_agreement.pdf"
        rows.append({
            "document_id": f"DOC-{c['company_id']}-CA-001",
            "company_id": c["company_id"],
            "company_name": c["company_name"],
            "fund_id": c["fund_id"],
            "document_type": ca_type["type"],
            "file_name": fn_ca,
            "file_format": ca_type["format"],
            "file_size_bytes": random.randint(200_000, 5_000_000),
            "page_count": random.randint(*ca_type["typical_pages"]),
            "volume_path": f"/Volumes/bank_pmt/portfolio_monitor/doc_intel_quarterly_packages/{c['company_name'].replace(' ', '_')}/{fn_ca}",
            "quarter": "N/A",
            "reporting_period_end": ca_date,
            "received_date": ca_date,
            "uploaded_by": random.choice(uploaders),
            "upload_timestamp": datetime.combine(ca_date, datetime.min.time()) + timedelta(hours=random.randint(8, 17)),
            "source_channel": random.choice(["Email", "Secure Portal", "Deal Room"]),
            "document_status": "Processed",
            "checksum_sha256": fake.sha256(),
        })

        # Quarterly docs: financial statements, compliance certs, management letters
        for q in QUARTERS:
            qed = QUARTER_END_DATES[q]
            for dt in doc_types[:3]:  # Skip credit agreement (already handled)
                doc_num = len(rows) + 1
                fn = f"{c['company_name'].replace(' ', '_')}_{dt['type'].replace(' ', '_').lower()}_{q.replace(' ', '_')}.pdf"
                received = qed + timedelta(days=random.randint(15, 45))

                rows.append({
                    "document_id": f"DOC-{c['company_id']}-{q.replace(' ', '')}-{dt['type'][:2].upper()}",
                    "company_id": c["company_id"],
                    "company_name": c["company_name"],
                    "fund_id": c["fund_id"],
                    "document_type": dt["type"],
                    "file_name": fn,
                    "file_format": dt["format"],
                    "file_size_bytes": random.randint(50_000, 2_000_000),
                    "page_count": random.randint(*dt["typical_pages"]),
                    "volume_path": f"/Volumes/bank_pmt/portfolio_monitor/doc_intel_quarterly_packages/{c['company_name'].replace(' ', '_')}/{q.replace(' ', '_')}/{fn}",
                    "quarter": q,
                    "reporting_period_end": qed,
                    "received_date": received,
                    "uploaded_by": random.choice(uploaders),
                    "upload_timestamp": datetime.combine(received, datetime.min.time()) + timedelta(hours=random.randint(8, 17)),
                    "source_channel": random.choice(["Email", "Secure Portal", "IntraLinks"]),
                    "document_status": random.choice(["Processed", "Processed", "Processed", "Pending Extraction"]) if q == QUARTERS[-1] else "Processed",
                    "checksum_sha256": fake.sha256(),
                })

    df = pd.DataFrame(rows)
    save_parquet(df, "13_quarterly_documents")
    return df


# =============================================================================
# BRONZE 14: Seismic - Sales Enablement / Content Management
# Tracks pitch decks, IC memos, tearsheets, and deal materials shared with
# investors and deal teams.
# =============================================================================

def gen_14_seismic():
    print("Generating 14_seismic_content...")
    rows = []

    content_types = [
        {"type": "IC Memo", "category": "Deal Materials", "avg_views": 15},
        {"type": "Tearsheet", "category": "Investor Relations", "avg_views": 45},
        {"type": "Quarterly Update Deck", "category": "Investor Relations", "avg_views": 80},
        {"type": "Fund Overview", "category": "Fundraising", "avg_views": 120},
        {"type": "ESG Report", "category": "Compliance", "avg_views": 25},
        {"type": "Sector Thesis", "category": "Deal Materials", "avg_views": 35},
        {"type": "Due Diligence Summary", "category": "Deal Materials", "avg_views": 10},
        {"type": "Portfolio Company Profile", "category": "Investor Relations", "avg_views": 55},
        {"type": "Annual Letter", "category": "Investor Relations", "avg_views": 200},
        {"type": "Co-Investment Brief", "category": "Fundraising", "avg_views": 30},
    ]

    authors = DEAL_TEAM[:8]
    recent_quarters = QUARTERS[-4:]

    content_id = 1
    # Company-specific content
    for c in COMPANIES:
        for q in recent_quarters:
            qed = QUARTER_END_DATES[q]
            # Each company gets 2-4 pieces of content per quarter
            num_pieces = random.randint(2, 4)
            chosen_types = random.sample(content_types[:8], num_pieces)

            for ct in chosen_types:
                created = qed - timedelta(days=random.randint(5, 60))
                last_viewed = created + timedelta(days=random.randint(1, 90))
                views = max(1, int(random.gauss(ct["avg_views"], ct["avg_views"] * 0.3)))
                shares = max(0, int(views * random.uniform(0.05, 0.25)))

                rows.append({
                    "content_id": f"SEI-{content_id:06d}",
                    "title": f"{c['company_name']} - {ct['type']} - {q}",
                    "content_type": ct["type"],
                    "category": ct["category"],
                    "company_id": c["company_id"],
                    "company_name": c["company_name"],
                    "fund_id": c["fund_id"],
                    "author": random.choice(authors),
                    "created_date": created,
                    "last_modified_date": created + timedelta(days=random.randint(0, 10)),
                    "last_viewed_date": last_viewed,
                    "view_count": views,
                    "unique_viewers": max(1, int(views * random.uniform(0.3, 0.7))),
                    "share_count": shares,
                    "download_count": max(0, int(views * random.uniform(0.02, 0.15))),
                    "avg_time_spent_seconds": random.randint(30, 600),
                    "completion_rate": round(random.uniform(0.3, 1.0), 2),
                    "file_format": random.choice(["PDF", "PPTX", "PDF", "PPTX", "XLSX"]),
                    "file_size_bytes": random.randint(100_000, 15_000_000),
                    "status": "Published",
                    "workspace": "Ironshore Capital Partners",
                    "tags": ",".join(random.sample([c["sector"], c["sub_sector"], ct["category"], "Confidential"], k=random.randint(2, 3))),
                })
                content_id += 1

    # Fund-level content (not company-specific)
    for f in FUNDS:
        for q in recent_quarters:
            qed = QUARTER_END_DATES[q]
            for ct in [content_types[2], content_types[3], content_types[8]]:  # Quarterly deck, Fund overview, Annual letter
                created = qed - timedelta(days=random.randint(1, 20))
                views = max(1, int(random.gauss(ct["avg_views"], ct["avg_views"] * 0.3)))

                rows.append({
                    "content_id": f"SEI-{content_id:06d}",
                    "title": f"{f['fund_name']} - {ct['type']} - {q}",
                    "content_type": ct["type"],
                    "category": ct["category"],
                    "company_id": None,
                    "company_name": None,
                    "fund_id": f["fund_id"],
                    "author": random.choice(authors),
                    "created_date": created,
                    "last_modified_date": created + timedelta(days=random.randint(0, 5)),
                    "last_viewed_date": created + timedelta(days=random.randint(1, 60)),
                    "view_count": views,
                    "unique_viewers": max(1, int(views * random.uniform(0.4, 0.8))),
                    "share_count": max(0, int(views * random.uniform(0.1, 0.3))),
                    "download_count": max(0, int(views * random.uniform(0.05, 0.2))),
                    "avg_time_spent_seconds": random.randint(60, 900),
                    "completion_rate": round(random.uniform(0.4, 1.0), 2),
                    "file_format": random.choice(["PDF", "PPTX"]),
                    "file_size_bytes": random.randint(500_000, 20_000_000),
                    "status": "Published",
                    "workspace": "Ironshore Capital Partners",
                    "tags": ",".join([ct["category"], f["fund_name"].split()[-1]]),
                })
                content_id += 1

    df = pd.DataFrame(rows)
    save_parquet(df, "14_seismic_content")
    return df


# =============================================================================
# LEGACY 18: Legacy DW1 Historical Fund Performance (for Federation demo)
# =============================================================================

def gen_18_legacy_dw1():
    print("Generating 18_legacy_dw1_historical_fund_performance...")
    rows = []
    # Use SS-* (State Street) IDs to match gold.fund_performance.ACCOUNT_ID for cross-catalog JOIN
    legacy_funds = [
        ("SS-002", "Ironshore Capital Partners Fund II",  2019),
        ("SS-003", "Ironshore Capital Partners Fund III", 2021),
        ("SS-004", "Ironshore Capital Partners Fund IV",  2023),
    ]

    for fund_id, fund_name, vintage in legacy_funds:
        base_nav = random.uniform(100, 400) * 1_000_000  # dollar amounts matching gold scale
        base_irr = random.uniform(10, 20)
        base_moic = random.uniform(1.2, 2.0)
        base_called = random.uniform(200, 500) * 1_000_000

        # Generate quarterly dates from Q2 2022 through Q1 2026 (matching QUARTERS)
        q_dates = []
        for y in range(2022, 2027):
            for qn in range(1, 5):
                if y == 2022 and qn < 2:
                    continue  # start at Q2 2022
                if y == 2026 and qn > 1:
                    break  # stop at Q1 2026
                month = qn * 3
                day = 30 if month in (6, 9, 11) else (28 if month == 2 else 31)
                q_dates.append(date(y, month, day))

        for qi, rd in enumerate(q_dates):
            progress = (qi + 1) / len(q_dates)
            nav = round(base_nav * (1 + progress * 0.5), 2)
            irr = round(base_irr + progress * 5, 1)
            moic = round(base_moic + progress * 0.3, 2)
            called = round(base_called * (0.7 + progress * 0.3), 2)
            dist = round(called * progress * 0.4, 2)
            dpi = round(dist / called, 3) if called > 0 else 0

            rows.append({
                "fund_id": fund_id,
                "fund_name": fund_name,
                "vintage_year": vintage,
                "reporting_date": rd,
                "total_nav": nav,
                "net_irr": irr,
                "moic": moic,
                "dpi": dpi,
                "called_capital": called,
                "distributions": dist,
                "last_modified_at": datetime.combine(rd, datetime.min.time()) + timedelta(days=random.randint(1, 10), hours=random.randint(8, 17), minutes=random.randint(0, 59)),
            })

    df = pd.DataFrame(rows)
    save_parquet(df, "18_legacy_dw1_historical_fund_performance")
    return df


# =============================================================================
# LEGACY 19: Legacy DW2 Client Accounts (for Federation demo)
# =============================================================================

def gen_19_legacy_dw2():
    print("Generating 19_legacy_dw2_client_accounts...")
    rows = []
    client_types = ["Individual", "Family Office", "Institutional", "Endowment"]
    strategies = ["Growth", "Balanced", "Income"]
    statuses = ["Active", "Active", "Active", "Active", "Redeemed", "Pending"]
    advisors = [(f"ADV-{i:03d}", fake.name()) for i in range(1, 16)]
    # Use SS-* (State Street) IDs to match gold.fund_performance.ACCOUNT_ID
    fund_ids = ["SS-002", "SS-003", "SS-004"]

    for i in range(200):
        adv = random.choice(advisors)
        commitment = round(random.uniform(1_000_000, 50_000_000), 2)
        funded = round(commitment * random.uniform(0.5, 1.0), 2)
        dist = round(funded * random.uniform(0, 0.4), 2)

        onboard = fake.date_between(start_date="-8y", end_date="-6m")
        # Generate realistic PII for column masking demo
        ssn = f"{random.randint(100,999):03d}-{random.randint(10,99):02d}-{random.randint(1000,9999):04d}"
        tax_id = f"{random.randint(10,99):02d}-{random.randint(1000000,9999999):07d}"
        rows.append({
            "client_id": f"CLT-{i+1:05d}",
            "client_name": fake.name() if random.random() < 0.5 else fake.company(),
            "client_type": random.choice(client_types),
            "fund_id": random.choice(fund_ids),
            "commitment_amount": commitment,
            "funded_amount": funded,
            "distributions_received": dist,
            "aum": round(funded * random.uniform(0.8, 1.5), 2),
            "strategy": random.choice(strategies),
            "advisor_id": adv[0],
            "advisor_name": adv[1],
            "onboarding_date": onboard,
            "status": random.choice(statuses),
            "ssn": ssn,
            "tax_id": tax_id,
            "last_modified_at": datetime.combine(onboard, datetime.min.time()) + timedelta(days=random.randint(0, 365), hours=random.randint(8, 17), minutes=random.randint(0, 59)),
        })

    df = pd.DataFrame(rows)
    save_parquet(df, "19_legacy_dw2_client_accounts")
    return df


# =============================================================================
# MAIN
# =============================================================================

# =============================================================================
# Source alignment (see SOURCE_SYSTEMS.md)
# The generators above are kept in their original order so the random stream, and
# therefore every number in the PDFs and gold tables, stays identical. This step
# writes the feeds named after the firm's systems of record and removes the intermediate vendor files.
# =============================================================================

def align_to_source_systems():
    print("Aligning feeds to source systems...")
    read = lambda n: pd.read_parquet(os.path.join(OUTPUT_DIR, f"{n}.parquet"))

    abor = read("01_sei_fund_accounting")
    abor["ACCOUNT_ID"] = abor["ACCOUNT_ID"].str.replace("SEI-", "SS-", regex=False)
    save_parquet(abor, "01_state_street_abor")

    edm = read("04_goldensource_securities").rename(columns={"GS_SECURITY_ID": "EDM_SECURITY_ID"})
    edm["EDM_SECURITY_ID"] = edm["EDM_SECURITY_ID"].str.replace("GS-", "EDM-", regex=False)
    save_parquet(edm, "04_edm_security_master")

    deals = read("05_salesforce_deals").sort_values(["CreatedDate", "Id"]).reset_index(drop=True)
    leads = sorted(deals["Owner_Name"].unique())
    worker_id = {name: f"WD-{i + 1:05d}" for i, name in enumerate(leads)}
    issuers = pd.DataFrame({
        "ISSUER_RECORD_ID": [f"EDM-PI-{i + 1:04d}" for i in range(len(deals))],
        "RECORD_NAME": deals["Name"], "ISSUER_NAME": deals["Account_Name"],
        "PIPELINE_STAGE": deals["StageName"], "TRANSACTION_AMOUNT": deals["Amount"].astype(float),
        "CLOSE_DATE": deals["CloseDate"], "PROBABILITY": deals["Probability"],
        "DEAL_LEAD_WORKER_ID": deals["Owner_Name"].map(worker_id),
        "TRANSACTION_TYPE": deals["Type"], "ORIGINATION_CHANNEL": deals["LeadSource"],
        "FUND_NAME": deals["Fund__c"], "SECTOR": deals["Sector__c"], "ENTRY_EV": deals["Entry_EV__c"],
        "ENTRY_EBITDA_MULTIPLE": deals["Entry_EBITDA_Multiple__c"], "EQUITY_CHECK": deals["Equity_Check__c"],
        "INVESTMENT_THESIS": deals["Investment_Thesis__c"], "IC_APPROVAL_DATE": deals["IC_Approval_Date__c"],
        "INTERMEDIARY": deals["Deal_Source__c"], "CREATED_TS": deals["CreatedDate"],
        "LAST_UPDATED_TS": deals["LastModifiedDate"],
    })
    save_parquet(issuers, "05_edm_private_issuers")

    workers = pd.DataFrame({
        "WORKER_ID": [worker_id[n] for n in leads], "LEGAL_NAME": leads,
        "SUPERVISORY_ORG": "Investments", "COST_CENTER": "Private Credit",
        "JOB_FAMILY": "Investment Professional", "WORKER_STATUS": "Active",
        "EFFECTIVE_TS": pd.Timestamp("2026-03-31", tz="UTC"),
    })
    save_parquet(workers, "15_workday_workers")

    for n in ["01_sei_fund_accounting", "03_addepar_portfolios", "04_goldensource_securities",
              "05_salesforce_deals", "14_seismic_content"]:
        os.remove(os.path.join(OUTPUT_DIR, f"{n}.parquet"))


def main():
    print("=" * 60)
    print("Ironshore Capital Partners - Bronze Data Generation")
    print(f"Output: {OUTPUT_DIR}")
    print("=" * 60)
    print(f"\nShared Security Universe: {len(SECURITY_UNIVERSE)} securities")
    print(f"  - {len(PC_SECURITIES)} portfolio company securities")
    real_priced = sum(1 for s in PUBLIC_SECURITIES if s.get("real_price"))
    print(f"  - {len(PUBLIC_SECURITIES)} public market securities ({real_priced} with real Yahoo Finance prices)")
    print()

    # Bronze source system data
    print("--- Bronze Source Systems ---")
    gen_01_sei_fund_accounting()
    gen_02_bloomberg_reference()
    gen_03_addepar_portfolios()
    gen_04_goldensource_securities()
    gen_05_salesforce_deals()
    gen_06_charles_river_positions()
    gen_07_charles_river_orders()
    gen_08_charles_river_compliance()

    # Bronze extracted data (simulates Mosaic AI output)
    print("\n--- Bronze Extracted Data (Mosaic AI output) ---")
    gen_09_extracted_financials()
    gen_10_extracted_covenants()
    gen_11_extracted_commentary()
    gen_12_document_ingestion_log()

    # Quarterly document catalog + Seismic
    print("\n--- Additional Bronze Sources ---")
    gen_13_quarterly_documents()
    gen_14_seismic()

    # Legacy sources (for Federation demo)
    print("\n--- Legacy Sources (Federation) ---")
    gen_18_legacy_dw1()
    gen_19_legacy_dw2()

    align_to_source_systems()

    print("\n" + "=" * 60)
    print("DONE. All bronze data generated.")
    print("=" * 60)


if __name__ == "__main__":
    main()
