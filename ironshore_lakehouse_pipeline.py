# Databricks notebook source
# MAGIC %md
# MAGIC # Ironshore Capital Partners Portfolio Monitor: Lakeflow Declarative Pipeline
# MAGIC
# MAGIC **Medallion Architecture: Bronze → Silver → Gold**
# MAGIC
# MAGIC Ingests synthetic feeds shaped like a credit manager's systems of record (Charles River OMS,
# MAGIC State Street ABOR, Bloomberg, the in-house EDM, Workday) and unstructured private-markets
# MAGIC quarterly packages (PDFs) into consumption-ready gold tables powering the Portfolio Monitor app.
# MAGIC See SOURCE_SYSTEMS.md for the mapping.
# MAGIC
# MAGIC **Cross-source enrichment at every layer:** the EDM security master is the canonical join hub.
# MAGIC State Street, Bloomberg and Charles River all enrich against it. The EDM private-issuer record
# MAGIC (sector, fund, entry terms) propagates to every gold table. Covenant tests for the latest quarter are read
# MAGIC from the compliance certificate PDFs with `ai_parse_document` and `ai_extract`; earlier quarters, the financial
# MAGIC statements and the management letters use a generated fixture that ties out to the same PDFs. Either way the
# MAGIC pipeline itself computes headroom and Pass/Breach from the threshold and the tested ratio.
# MAGIC
# MAGIC **Catalog:** `bank_pmt`
# MAGIC **Schema:** `portfolio_monitor` (layer prefix in the table name: `bronze_`, `silver_`, `gold_`, `ml_`, `doc_intel_`)

# COMMAND ----------

from pyspark import pipelines as dp
from pyspark.sql import functions as F
from pyspark.sql.functions import col, expr, lit, when, coalesce, current_timestamp
import json

from pyspark.sql.window import Window

CATALOG = "bank_pmt"

# Landing zone paths (UC Volumes)
LANDING = f"/Volumes/{CATALOG}/portfolio_monitor/bronze_landing"
DOC_VOLUME = f"/Volumes/{CATALOG}/portfolio_monitor/doc_intel_quarterly_packages"

# Compliance certificates for this quarter are read from the PDFs (ai_parse_document + ai_extract).
# Earlier quarters come from the generated covenant fixture. Moving the quarter forward means a full
# refresh of bronze.extracted_covenants_ai and silver.covenant_definitions.
AI_EXTRACTED_QUARTER = "Q1 2026"

# COMMAND ----------
# MAGIC %md
# MAGIC ## Bronze Layer: Raw Ingestion (As-Is from Source Systems)

# COMMAND ----------
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# BRONZE: Structured Source Ingestion via Auto Loader
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@dp.table(
    name=f"{CATALOG}.portfolio_monitor.bronze_state_street_abor",
    comment="State Street custody and accounting book of record (ABOR): daily positions, NAV, market values (SFTP file)",
    cluster_by=["AS_OF_DATE"],
)
def bronze_state_street_abor():
    return (
        spark.readStream.format("cloudFiles")
        .option("cloudFiles.format", "parquet")
        .option("cloudFiles.inferColumnTypes", "true")
        .option("rescuedDataColumn", "_rescued_data")
        .load(f"{LANDING}/state_street_abor/")
        .withColumn("_ingested_at", current_timestamp())
        .withColumn("_source_file", F.col("_metadata.file_path"))
    )


@dp.table(
    name=f"{CATALOG}.portfolio_monitor.bronze_bloomberg_reference",
    comment="Bloomberg DL+ reference data and pricing: 10K securities",
    cluster_by=["PRICING_DATE"],
)
def bronze_bloomberg_reference():
    return (
        spark.readStream.format("cloudFiles")
        .option("cloudFiles.format", "parquet")
        .option("cloudFiles.inferColumnTypes", "true")
        .option("rescuedDataColumn", "_rescued_data")
        .load(f"{LANDING}/bloomberg_reference/")
        .withColumn("_ingested_at", current_timestamp())
        .withColumn("_source_file", F.col("_metadata.file_path"))
    )


@dp.table(
    name=f"{CATALOG}.portfolio_monitor.bronze_edm_security_master",
    comment="In-house EDM: security master golden copy with SCD history",
    cluster_by=["EFFECTIVE_DATE"],
)
def bronze_edm_security_master():
    return (
        spark.readStream.format("cloudFiles")
        .option("cloudFiles.format", "parquet")
        .option("cloudFiles.inferColumnTypes", "true")
        .option("rescuedDataColumn", "_rescued_data")
        .load(f"{LANDING}/edm_security_master/")
        .withColumn("_ingested_at", current_timestamp())
        .withColumn("_source_file", F.col("_metadata.file_path"))
    )


@dp.table(
    name=f"{CATALOG}.portfolio_monitor.bronze_edm_private_issuers",
    comment="In-house EDM: private-markets issuer and transaction reference (sector, fund, entry terms)",
    cluster_by=["LAST_UPDATED_TS"],
)
def bronze_edm_private_issuers():
    return (
        spark.readStream.format("cloudFiles")
        .option("cloudFiles.format", "parquet")
        .option("cloudFiles.inferColumnTypes", "true")
        .option("rescuedDataColumn", "_rescued_data")
        .load(f"{LANDING}/edm_private_issuers/")
        .withColumn("_ingested_at", current_timestamp())
        .withColumn("_source_file", F.col("_metadata.file_path"))
    )


@dp.table(
    name=f"{CATALOG}.portfolio_monitor.bronze_workday_workers",
    comment="Workday HCM worker extract: investment professionals referenced as deal leads",
    cluster_by=["EFFECTIVE_TS"],
)
def bronze_workday_workers():
    return (
        spark.readStream.format("cloudFiles")
        .option("cloudFiles.format", "parquet")
        .option("cloudFiles.inferColumnTypes", "true")
        .option("rescuedDataColumn", "_rescued_data")
        .load(f"{LANDING}/workday_workers/")
        .withColumn("_ingested_at", current_timestamp())
        .withColumn("_source_file", F.col("_metadata.file_path"))
    )


@dp.table(
    name=f"{CATALOG}.portfolio_monitor.bronze_charles_river_positions",
    comment="Charles River OMS: IBOR positions per fund account",
    cluster_by=["POSITION_DATE"],
)
def bronze_charles_river_positions():
    return (
        spark.readStream.format("cloudFiles")
        .option("cloudFiles.format", "parquet")
        .option("cloudFiles.inferColumnTypes", "true")
        .option("rescuedDataColumn", "_rescued_data")
        .load(f"{LANDING}/charles_river_positions/")
        .withColumn("_ingested_at", current_timestamp())
        .withColumn("_source_file", F.col("_metadata.file_path"))
    )


@dp.table(
    name=f"{CATALOG}.portfolio_monitor.bronze_charles_river_orders",
    comment="Charles River OMS: trade orders, executions, allocations",
    cluster_by=["ORDER_CREATED_TS"],
)
def bronze_charles_river_orders():
    return (
        spark.readStream.format("cloudFiles")
        .option("cloudFiles.format", "parquet")
        .option("cloudFiles.inferColumnTypes", "true")
        .option("rescuedDataColumn", "_rescued_data")
        .load(f"{LANDING}/charles_river_orders/")
        .withColumn("_ingested_at", current_timestamp())
        .withColumn("_source_file", F.col("_metadata.file_path"))
    )


@dp.table(
    name=f"{CATALOG}.portfolio_monitor.bronze_charles_river_compliance",
    comment="Charles River OMS: pre/post-trade compliance checks",
    cluster_by=["CHECK_TIMESTAMP"],
)
def bronze_charles_river_compliance():
    return (
        spark.readStream.format("cloudFiles")
        .option("cloudFiles.format", "parquet")
        .option("cloudFiles.inferColumnTypes", "true")
        .option("rescuedDataColumn", "_rescued_data")
        .load(f"{LANDING}/charles_river_compliance/")
        .withColumn("_ingested_at", current_timestamp())
        .withColumn("_source_file", F.col("_metadata.file_path"))
    )


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# BRONZE: Quarterly package catalog and extraction fixture
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@dp.table(
    name=f"{CATALOG}.portfolio_monitor.bronze_quarterly_documents",
    comment="Document catalog: metadata for all quarterly package PDFs in UC Volumes",
    cluster_by=["quarter"],
)
def bronze_quarterly_documents():
    return (
        spark.readStream.format("cloudFiles")
        .option("cloudFiles.format", "parquet")
        .option("cloudFiles.inferColumnTypes", "true")
        .load(f"{LANDING}/quarterly_documents/")
        .withColumn("_ingested_at", current_timestamp())
        .withColumn("_source_file", F.col("_metadata.file_path"))
    )


@dp.table(
    name=f"{CATALOG}.portfolio_monitor.bronze_extracted_financials",
    comment="Generated financial extraction fixture; not the result of live document extraction",
    cluster_by=["quarter"],
)
def bronze_extracted_financials():
    return (
        spark.readStream.format("cloudFiles")
        .option("cloudFiles.format", "parquet")
        .option("cloudFiles.inferColumnTypes", "true")
        .load(f"{LANDING}/extracted_financials/")
        .withColumn("_ingested_at", current_timestamp())
        .withColumn("_source_file", F.col("_metadata.file_path"))
    )


@dp.table(
    name=f"{CATALOG}.portfolio_monitor.bronze_extracted_covenants",
    comment=("Generated covenant fixture for quarters before the AI-extracted quarter: threshold, tested ratio and the result "
             "stated on the certificate, as printed in the compliance certificate PDFs. Not the result of live extraction. "
             "Headroom and Pass/Breach are computed in silver.covenant_definitions"),
    cluster_by=["quarter"],
)
def bronze_extracted_covenants():
    return (
        spark.readStream.format("cloudFiles")
        .option("cloudFiles.format", "parquet")
        .option("cloudFiles.inferColumnTypes", "true")
        .load(f"{LANDING}/extracted_covenants/")
        .withColumn("_ingested_at", current_timestamp())
        .withColumn("_source_file", F.col("_metadata.file_path"))
    )


@dp.table(
    name=f"{CATALOG}.portfolio_monitor.bronze_extracted_commentary",
    comment="Generated management commentary fixture (themes, sentiment, verbatim excerpts); not the result of live document extraction",
    cluster_by=["quarter"],
)
def bronze_extracted_commentary():
    return (
        spark.readStream.format("cloudFiles")
        .option("cloudFiles.format", "parquet")
        .option("cloudFiles.inferColumnTypes", "true")
        .load(f"{LANDING}/extracted_commentary/")
        .withColumn("_ingested_at", current_timestamp())
        .withColumn("_source_file", F.col("_metadata.file_path"))
    )


@dp.table(
    name=f"{CATALOG}.portfolio_monitor.bronze_document_ingestion_log",
    comment="Generated document log fixture: one row per quarterly document with prepared review fields; not the result of live classification or extraction",
    cluster_by=["quarter"],
)
def bronze_document_ingestion_log():
    return (
        spark.readStream.format("cloudFiles")
        .option("cloudFiles.format", "parquet")
        .option("cloudFiles.inferColumnTypes", "true")
        .load(f"{LANDING}/document_ingestion_log/")
        .withColumn("_ingested_at", current_timestamp())
        .withColumn("_source_file", F.col("_metadata.file_path"))
    )


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# BRONZE: Compliance certificates read from the PDFs (Document AI)
# Auto Loader picks up each certificate once; ai_parse_document lays out the pages and ai_extract
# reads Schedule 1 (requirement, actual ratio, stated result per covenant), the cure right and the
# leverage step-down, with a confidence score and a page citation per field. The other extraction
# tables above are still a generated fixture, and their table comments say so.
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

COVENANT_NAMES = ["Maximum Total Leverage", "Minimum Interest Coverage", "Minimum Debt Service Coverage"]
CERTIFICATE_SCHEMA = json.dumps({
    "borrower": {"type": "string", "description": "Legal name of the Borrower"},
    "test_period_end": {"type": "string", "description": "Last day of the Test Period, YYYY-MM-DD"},
    "cure_right_section": {"type": "string", "description": (
        "Section of the Credit Agreement under which the Borrower says it will exercise a Cure Right, "
        "for example Section 7.4. Null if the certificate does not exercise a Cure Right")},
    "leverage_step_down": {"type": "number", "description": (
        "Total Leverage Ratio the maximum steps down to, the number before :1.00. Null if no step-down is stated")},
    "step_down_period_end": {"type": "string", "description": (
        "Test Period end date from which the step-down applies, YYYY-MM-DD. Null if none")},
    "covenants": {"type": "array", "description": "Every row of the covenant compliance table in Schedule 1", "items": {
        "type": "object", "properties": {
            "covenant": {"type": "enum", "labels": COVENANT_NAMES},
            "section": {"type": "string"},
            "requirement": {"type": "number", "description": "Required ratio in the Requirement column, the number before :1.00"},
            "actual": {"type": "number", "description": "Actual ratio in the Actual column, the number before :1.00"},
            "in_compliance": {"type": "boolean", "description": "In compliance? column: Yes = true, No = false"},
        }}},
    # Notes are a separate list keyed by the covenant they name: read inside each table row, a note
    # could land on the wrong covenant.
    "borrower_notes": {"type": "array", "description": (
        "Each line below the covenant table that starts with Borrower note (covenant name):"), "items": {
        "type": "object", "properties": {
            "covenant": {"type": "enum", "labels": COVENANT_NAMES,
                         "description": "The covenant named in the parentheses after Borrower note"},
            "text": {"type": "string", "description": "The text after the colon, verbatim"},
        }}},
})
CERTIFICATE_INSTRUCTIONS = ("Officer-signed quarterly compliance certificate from a borrower to its lenders under a "
                            "credit agreement. Covenant figures are in Schedule 1.")
assert "'" not in CERTIFICATE_SCHEMA + CERTIFICATE_INSTRUCTIONS  # both are inlined as SQL string literals


@dp.table(
    name=f"{CATALOG}.portfolio_monitor.bronze_extracted_covenants_ai",
    comment=("Compliance certificates read from the PDFs in the quarterly_packages volume with ai_parse_document and "
             "ai_extract: one row per certificate, the parsed document and the extracted Schedule 1 fields with "
             "per-field confidence scores and page citations"),
)
def bronze_extracted_covenants_ai():
    glob = f"*_compliance_cert_{AI_EXTRACTED_QUARTER.replace(' ', '_')}.pdf"
    return (
        spark.readStream.format("cloudFiles")
        .option("cloudFiles.format", "binaryFile")
        .option("pathGlobFilter", glob)
        .load(f"{DOC_VOLUME}/compliance_certificates/")
        .select(
            col("_metadata.file_name").alias("source_document"),
            col("path").alias("source_path"),
            col("modificationTime").alias("file_modified_at"),
            expr("ai_parse_document(content, map('version', '2.0'))").alias("parsed"),
        )
        .withColumn("extracted", expr(
            f"ai_extract(parsed, '{CERTIFICATE_SCHEMA}', map('version', '2.1', 'enableConfidenceScores', 'true', "
            f"'enableCitations', 'true', 'instructions', '{CERTIFICATE_INSTRUCTIONS}'))"))
        .withColumn("parse_error", expr("parsed:error_status::string"))
        .withColumn("extraction_error", expr("extracted:error_message::string"))
        .withColumn("extracted_at", current_timestamp())
        .withColumn("_ingested_at", current_timestamp())
    )


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# DOCUMENT INTELLIGENCE: every lender package PDF, parsed once, as searchable page text
# Auto Loader parses each new PDF in the volume (all four document types, every quarter) with
# ai_parse_document. The page table is what lets Genie One answer "what does the statement say":
# the extracted KPI tables only hold figures.
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@dp.table(
    name=f"{CATALOG}.portfolio_monitor.doc_intel_parsed_documents",
    comment=("Every lender package PDF in the quarterly_packages volume (financial statements, compliance certificates, "
             "management letters, credit agreements) parsed with ai_parse_document: one row per file, layout elements "
             "with page ids. Read the text from document_pages"),
)
def parsed_documents():
    return (
        spark.readStream.format("cloudFiles")
        .option("cloudFiles.format", "binaryFile")
        .option("pathGlobFilter", "*.pdf")
        .load(f"{DOC_VOLUME}/")
        .select(
            col("_metadata.file_name").alias("file_name"),
            col("path").alias("source_path"),
            col("modificationTime").alias("file_modified_at"),
            expr("ai_parse_document(content, map('version', '2.0'))").alias("parsed"),
        )
        .withColumn("parse_error", expr("parsed:error_status::string"))
        .withColumn("parsed_at", current_timestamp())
    )


PAGE_ELEMENTS = "array<struct<type:string,content:string,bbox:array<struct<page_id:int>>>>"


@dp.materialized_view(
    name=f"{CATALOG}.portfolio_monitor.doc_intel_document_pages",
    comment=("Full text of every page of every lender package PDF, read from the PDF with ai_parse_document: quarterly "
             "financial statements (statement of operations, balance sheet, cash flow and debt service, key credit "
             "statistics), compliance certificates (covenant calculations, defaults, cure rights, borrower notes), "
             "management letters (management discussion of results and outlook) and credit agreements. One row per page "
             "with company, quarter and document type. Use this table to quote or summarise what a document says. "
             "Amounts in the documents are in USD thousands; tables are HTML. All borrowers are fictional"),
    cluster_by=["company_name", "quarter"],
    schema="""
        document_id STRING COMMENT 'Document id from the quarterly package catalog',
        company_id STRING COMMENT 'Portfolio company id (PC-nnn)',
        company_name STRING COMMENT 'Borrower (portfolio company) name, for example Redfield Industrial Services',
        quarter STRING COMMENT 'Reporting quarter, for example Q1 2026. N/A for credit agreements',
        reporting_period_end DATE COMMENT 'Last day of the reporting period',
        document_type STRING COMMENT 'Financial Statement, Compliance Certificate, Management Letter or Credit Agreement',
        file_name STRING COMMENT 'PDF file name in the quarterly_packages volume',
        page_number INT COMMENT 'Page number in the PDF, from 1',
        page_count INT COMMENT 'Pages in the PDF',
        page_text STRING COMMENT 'Text of the page as parsed, in reading order, without running headers and footers. Tables are HTML. Amounts in USD thousands unless the page says otherwise',
        source_path STRING COMMENT 'Volume path of the PDF',
        parsed_at TIMESTAMP COMMENT 'When ai_parse_document read the file'
    """,
)
def document_pages():
    docs = (
        spark.read.table(f"{CATALOG}.portfolio_monitor.bronze_quarterly_documents")
        .dropDuplicates(["file_name"])
        .select("document_id", "company_id", "company_name", "quarter",
                col("reporting_period_end").cast("date").alias("reporting_period_end"),
                "document_type", col("file_name").alias("_doc"))
    )
    pages = (
        spark.read.table(f"{CATALOG}.portfolio_monitor.doc_intel_parsed_documents")
        .filter("parse_error IS NULL")
        .dropDuplicates(["file_name"])
        .withColumn("els", F.from_json(expr("parsed:document:elements::string"), PAGE_ELEMENTS))
        .withColumn("page_ids", F.from_json(expr("parsed:document:pages::string"), "array<struct<id:int>>"))
        .withColumn("page_count", F.size("page_ids"))
        .withColumn("page", F.explode("page_ids"))
        .withColumn("page_number", col("page.id") + 1)
        .withColumn("page_text", expr(
            "array_join(transform(filter(els, e -> e.bbox[0].page_id = page.id "
            "AND e.type NOT IN ('page_header', 'page_footer', 'page_number')), e -> e.content), '\\n\\n')"))
    )
    return (
        pages.join(docs, pages["file_name"] == docs["_doc"])
        .select("document_id", "company_id", "company_name", "quarter", "reporting_period_end", "document_type",
                "file_name", col("page_number").cast("int"), col("page_count").cast("int"), "page_text",
                "source_path", "parsed_at")
    )

# COMMAND ----------
# MAGIC %md
# MAGIC ## Silver Layer: Cleansed, Validated, Cross-Source Enriched

# COMMAND ----------
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SILVER: EDM Security Master: SCD Type 2 (THE CANONICAL JOIN HUB)
# Every silver table that touches a security joins back to this master via CUSIP.
# The in-house EDM publishes the golden copy of security reference.
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

dp.create_streaming_table(
    name=f"{CATALOG}.portfolio_monitor.silver_securities_master",
    comment="EDM security master: SCD Type 2 history tracking. The canonical security reference used to join positions, pricing, orders, and compliance across all source systems.",
)

dp.create_auto_cdc_flow(
    target=f"{CATALOG}.portfolio_monitor.silver_securities_master",
    source=f"{CATALOG}.portfolio_monitor.bronze_edm_security_master",
    keys=["EDM_SECURITY_ID"],
    sequence_by=col("LAST_UPDATED_DATE"),
    stored_as_scd_type=2,
    except_column_list=["_ingested_at", "_source_file", "_rescued_data"],
)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SILVER: Fund Accounting: State Street ABOR enriched with the EDM security master
# Cross-source join: State Street positions + EDM master for issuer/sector/golden copy
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@dp.materialized_view(
    name=f"{CATALOG}.portfolio_monitor.silver_fund_accounting",
    comment="State Street ABOR fund accounting enriched with the EDM security master via CUSIP",
    cluster_by=["AS_OF_DATE", "ACCOUNT_ID"],
)
def silver_fund_accounting():
    abor = (
        spark.read.table(f"{CATALOG}.portfolio_monitor.bronze_state_street_abor")
        .filter("_rescued_data IS NULL")
        .dropDuplicates(["ACCOUNT_ID", "SECURITY_ID", "AS_OF_DATE"])
    )
    edm = (
        spark.read.table(f"{CATALOG}.portfolio_monitor.silver_securities_master")
        .filter(col("IS_CURRENT") == True)
    )

    return (
        abor.join(edm, abor["CUSIP"] == edm["CUSIP"], "left")
        .select(
            abor["ACCOUNT_ID"], abor["ACCOUNT_NAME"], abor["AS_OF_DATE"],
            abor["SECURITY_ID"], abor["CUSIP"], abor["ISIN"], abor["TICKER"],
            abor["SECURITY_DESC"], abor["ASSET_CLASS"], abor["SECURITY_TYPE"],
            abor["CURRENCY"], abor["SHARES_UNITS"], abor["PRICE"], abor["PRICE_DATE"],
            abor["MARKET_VALUE_LOCAL"], abor["MARKET_VALUE_BASE"],
            abor["COST_BASIS"], abor["UNREALIZED_GL"], abor["ACCRUED_INCOME"],
            abor["NAV_DATE"], abor["TOTAL_NAV"], abor["NAV_PER_SHARE"],
            abor["SHARES_OUTSTANDING"],
            # EDM enrichment
            edm["EDM_SECURITY_ID"],
            edm["SECURITY_NAME"].alias("edm_security_name"),
            edm["INDUSTRY_SECTOR"].alias("edm_industry_sector"),
            edm["ISSUER_NAME"].alias("edm_issuer_name"),
            edm["GOLDEN_COPY_FLAG"],
            # Reconciliation flag: does this State Street position exist in the EDM?
            when(edm["EDM_SECURITY_ID"].isNotNull(), "MATCHED")
            .otherwise("UNMATCHED").alias("master_match_status"),
            abor["_ingested_at"],
        )
    )


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SILVER: Reference Pricing: Bloomberg enriched with EDM + quality flags
# Cross-source join: Bloomberg pricing + EDM master attributes
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@dp.materialized_view(
    name=f"{CATALOG}.portfolio_monitor.silver_reference_pricing",
    comment="Bloomberg pricing enriched with EDM master data via CUSIP join",
    cluster_by=["PRICING_DATE"],
)
def silver_reference_pricing():
    bb = (
        spark.read.table(f"{CATALOG}.portfolio_monitor.bronze_bloomberg_reference")
        .filter("_rescued_data IS NULL")
        .dropDuplicates(["ID_BB_UNIQUE", "PRICING_DATE"])
    )
    edm = (
        spark.read.table(f"{CATALOG}.portfolio_monitor.silver_securities_master")
        .filter(col("IS_CURRENT") == True)
    )

    return (
        bb.join(edm, bb["ID_CUSIP"] == edm["CUSIP"], "left")
        .select(
            bb["ID_BB_UNIQUE"], bb["FIGI"], bb["COMPOSITE_FIGI"],
            bb["ID_ISIN"], bb["ID_CUSIP"], bb["ID_SEDOL1"],
            bb["TICKER"], bb["NAME"], bb["SECURITY_TYP"], bb["MARKET_SECTOR_DES"],
            bb["CRNCY"], bb["EXCH_CODE"], bb["COUNTRY_ISO"],
            bb["INDUSTRY_SECTOR"], bb["INDUSTRY_GROUP"], bb["INDUSTRY_SUBGROUP"],
            bb["RTG_SP"], bb["RTG_MOODY"], bb["RTG_FITCH"],
            bb["PX_LAST"], bb["PX_BID"], bb["PX_ASK"], bb["PX_VOLUME"],
            bb["PX_CLOSE_1D"], bb["CPN"], bb["MATURITY"], bb["YLD_YTM_MID"],
            bb["PRICING_DATE"],
            # EDM enrichment
            edm["EDM_SECURITY_ID"],
            edm["SECURITY_NAME"].alias("edm_security_name"),
            edm["ASSET_CLASS"].alias("edm_asset_class"),
            edm["INSTRUMENT_TYPE"].alias("edm_instrument_type"),
            edm["ISSUER_NAME"].alias("edm_issuer_name"),
            edm["GOLDEN_COPY_FLAG"],
            # Price quality flags
            when(
                (bb["PX_LAST"].isNotNull()) & (bb["PX_CLOSE_1D"].isNotNull())
                & (F.abs((bb["PX_LAST"] - bb["PX_CLOSE_1D"]) / bb["PX_CLOSE_1D"]) > 0.20),
                "OUTLIER",
            ).when(
                (bb["PRICING_DATE"].isNotNull())
                & (F.datediff(F.current_date(), bb["PRICING_DATE"]) > 3),
                "STALE",
            ).when(
                bb["PX_LAST"].isNull(), "NO_PRICE"
            ).otherwise("VALID").alias("price_quality_flag"),
            bb["_ingested_at"],
        )
    )


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SILVER: Positions: Charles River enriched with EDM + Bloomberg pricing
# 3-WAY CROSS-SOURCE JOIN: CR positions + EDM master + Bloomberg pricing
# Price variance detection: CR price vs Bloomberg price
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@dp.materialized_view(
    name=f"{CATALOG}.portfolio_monitor.silver_positions",
    comment="Charles River positions enriched with EDM master data and Bloomberg pricing via CUSIP",
    cluster_by=["POSITION_DATE", "ACCOUNT_CODE"],
)
def silver_positions():
    pos = (
        spark.read.table(f"{CATALOG}.portfolio_monitor.bronze_charles_river_positions")
        .filter("_rescued_data IS NULL")
    )
    edm = (
        spark.read.table(f"{CATALOG}.portfolio_monitor.silver_securities_master")
        .filter(col("IS_CURRENT") == True)
    )
    bb = (
        spark.read.table(f"{CATALOG}.portfolio_monitor.bronze_bloomberg_reference")
        .filter("_rescued_data IS NULL")
        .dropDuplicates(["ID_CUSIP", "PRICING_DATE"])
    )

    return (
        pos
        .join(edm, pos["CUSIP"] == edm["CUSIP"], "left")
        .join(bb, pos["CUSIP"] == bb["ID_CUSIP"], "left")
        .select(
            pos["ACCOUNT_CODE"], pos["ACCOUNT_NAME"], pos["SECURITY_ID"],
            pos["CUSIP"], pos["ISIN"], pos["SEDOL"], pos["TICKER"],
            pos["SECURITY_DESC"], pos["ASSET_CLASS"], pos["INSTRUMENT_TYPE"],
            pos["POSITION_DATE"],
            pos["QUANTITY"].cast("decimal(18,4)").alias("quantity"),
            pos["MARKET_VALUE"].cast("decimal(18,2)").alias("market_value"),
            pos["COST_BASIS"].cast("decimal(18,2)").alias("cost_basis"),
            pos["UNREALIZED_PNL"].cast("decimal(18,2)").alias("unrealized_pnl"),
            pos["REALIZED_PNL_YTD"].cast("decimal(18,2)").alias("realized_pnl_ytd"),
            pos["ACCRUED_INTEREST"].cast("decimal(18,2)").alias("accrued_interest"),
            pos["PRICE"].cast("decimal(18,6)").alias("price"),
            pos["PRICE_SOURCE"], pos["CURRENCY"],
            pos["MARKET_VALUE_BASE"].cast("decimal(18,2)").alias("market_value_base"),
            pos["PCT_OF_NAV"].cast("decimal(8,4)").alias("pct_of_nav"),
            pos["SECTOR_CLASSIFICATION"], pos["CREDIT_RATING"],
            pos["MATURITY_DATE"],
            pos["DURATION"].cast("decimal(8,4)").alias("duration"),
            pos["YIELD"].cast("decimal(8,4)").alias("yield_val"),
            pos["COMPLIANCE_STATUS"], pos["POSITION_SOURCE"],
            # EDM enrichment
            edm["EDM_SECURITY_ID"],
            edm["SECURITY_NAME"].alias("edm_security_name"),
            edm["ISSUER_NAME"].alias("edm_issuer_name"),
            edm["INDUSTRY_SECTOR"].alias("edm_industry_sector"),
            edm["INDUSTRY_GROUP"].alias("edm_industry_group"),
            edm["CREDIT_RATING_SP"].alias("edm_credit_rating"),
            edm["GOLDEN_COPY_FLAG"],
            # Bloomberg pricing enrichment
            bb["PX_LAST"].alias("bb_last_price"),
            bb["PX_BID"].alias("bb_bid"),
            bb["PX_ASK"].alias("bb_ask"),
            bb["PRICING_DATE"].alias("bb_pricing_date"),
            # Price variance detection: CR price vs Bloomberg price
            when(
                bb["PX_LAST"].isNotNull() & pos["PRICE"].isNotNull() & (pos["PRICE"] > 0),
                (F.abs(pos["PRICE"] - bb["PX_LAST"]) / pos["PRICE"]).cast("decimal(8,4)"),
            ).alias("price_variance_pct"),
            when(
                bb["PX_LAST"].isNotNull() & pos["PRICE"].isNotNull() & (pos["PRICE"] > 0)
                & (F.abs(pos["PRICE"] - bb["PX_LAST"]) / pos["PRICE"] > 0.05),
                "PRICE_MISMATCH",
            ).when(
                edm["EDM_SECURITY_ID"].isNull(), "NO_MASTER_MATCH"
            ).otherwise("CLEAN").alias("enrichment_status"),
            pos["_ingested_at"],
        )
    )


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SILVER: Orders: Charles River enriched with EDM + compliance aggregation
# 3-WAY CROSS-SOURCE JOIN: CR orders + EDM master + compliance checks
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@dp.materialized_view(
    name=f"{CATALOG}.portfolio_monitor.silver_orders",
    comment="Charles River orders enriched with EDM master and compliance check results",
    cluster_by=["SETTLEMENT_DATE", "ORDER_STATUS"],
)
def silver_orders():
    ord_df = (
        spark.read.table(f"{CATALOG}.portfolio_monitor.bronze_charles_river_orders")
        .filter("_rescued_data IS NULL")
    )
    edm = (
        spark.read.table(f"{CATALOG}.portfolio_monitor.silver_securities_master")
        .filter(col("IS_CURRENT") == True)
    )
    # Aggregate compliance checks per order
    comp_agg = (
        spark.read.table(f"{CATALOG}.portfolio_monitor.bronze_charles_river_compliance")
        .filter("_rescued_data IS NULL")
        .filter(col("ORDER_ID").isNotNull())
        .groupBy("ORDER_ID")
        .agg(
            F.count("*").alias("compliance_checks_count"),
            F.sum(when(col("RESULT") == "Fail", 1).otherwise(0)).alias("compliance_failures"),
            when(
                F.sum(when((col("RESULT") == "Fail") & (col("SEVERITY") == "Critical"), 1).otherwise(0)) > 0,
                "Critical Fail",
            ).when(
                F.sum(when(col("RESULT") == "Fail", 1).otherwise(0)) > 0, "Fail"
            ).when(
                F.sum(when(col("RESULT") == "Warning", 1).otherwise(0)) > 0, "Warning"
            ).when(
                F.sum(when(col("RESULT") == "Override", 1).otherwise(0)) > 0, "Override"
            ).otherwise("Pass").alias("compliance_worst_result"),
        )
    )

    return (
        ord_df
        .join(edm, ord_df["CUSIP"] == edm["CUSIP"], "left")
        .join(comp_agg, ord_df["ORDER_ID"] == comp_agg["ORDER_ID"], "left")
        .select(
            ord_df["ORDER_ID"], ord_df["PARENT_ORDER_ID"],
            ord_df["ACCOUNT_CODE"], ord_df["ACCOUNT_NAME"],
            ord_df["SECURITY_ID"], ord_df["CUSIP"], ord_df["ISIN"],
            ord_df["TICKER"], ord_df["SECURITY_DESC"], ord_df["ASSET_CLASS"],
            ord_df["SIDE"], ord_df["ORDER_TYPE"],
            ord_df["ORDER_QTY"].cast("decimal(18,4)").alias("order_qty"),
            ord_df["FILLED_QTY"].cast("decimal(18,4)").alias("filled_qty"),
            ord_df["REMAINING_QTY"].cast("decimal(18,4)").alias("remaining_qty"),
            ord_df["LIMIT_PRICE"].cast("decimal(18,6)").alias("limit_price"),
            ord_df["AVG_EXEC_PRICE"].cast("decimal(18,6)").alias("avg_exec_price"),
            ord_df["GROSS_AMOUNT"].cast("decimal(18,2)").alias("gross_amount"),
            ord_df["NET_AMOUNT"].cast("decimal(18,2)").alias("net_amount"),
            ord_df["COMMISSION"].cast("decimal(18,2)").alias("commission"),
            ord_df["FEES"].cast("decimal(18,2)").alias("fees"),
            ord_df["CURRENCY"], ord_df["ORDER_STATUS"],
            ord_df["ORDER_CREATED_TS"], ord_df["ORDER_SENT_TS"],
            ord_df["FIRST_FILL_TS"], ord_df["LAST_FILL_TS"],
            ord_df["SETTLEMENT_DATE"],
            ord_df["BROKER_CODE"], ord_df["BROKER_NAME"],
            ord_df["TRADER"], ord_df["PORTFOLIO_MANAGER"],
            ord_df["ALLOCATION_STATUS"], ord_df["FIX_EXEC_ID"], ord_df["VENUE"],
            ord_df["COMPLIANCE_CHECK"], ord_df["COMPLIANCE_RULE_ID"],
            # EDM enrichment
            edm["EDM_SECURITY_ID"],
            edm["SECURITY_NAME"].alias("edm_security_name"),
            edm["INDUSTRY_SECTOR"].alias("edm_industry_sector"),
            edm["GOLDEN_COPY_FLAG"],
            # Execution quality metrics
            when(
                ord_df["FILLED_QTY"] == ord_df["ORDER_QTY"], lit(1.0)
            ).when(
                ord_df["FILLED_QTY"] > 0,
                (ord_df["FILLED_QTY"] / ord_df["ORDER_QTY"]).cast("decimal(6,4)"),
            ).otherwise(lit(0.0)).alias("fill_rate"),
            when(
                ord_df["LIMIT_PRICE"].isNotNull() & ord_df["AVG_EXEC_PRICE"].isNotNull(),
                ((ord_df["AVG_EXEC_PRICE"] - ord_df["LIMIT_PRICE"]) / ord_df["LIMIT_PRICE"]).cast("decimal(8,6)"),
            ).alias("price_improvement"),
            # Compliance summary
            comp_agg["compliance_worst_result"],
            comp_agg["compliance_checks_count"],
            comp_agg["compliance_failures"],
            ord_df["_ingested_at"],
        )
    )


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SILVER: Compliance Checks: Charles River enriched with the EDM
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@dp.materialized_view(
    name=f"{CATALOG}.portfolio_monitor.silver_compliance_checks",
    comment="Charles River compliance checks enriched with the EDM security details",
    cluster_by=["CHECK_TIMESTAMP", "RESULT"],
)
def silver_compliance_checks():
    chk = (
        spark.read.table(f"{CATALOG}.portfolio_monitor.bronze_charles_river_compliance")
        .filter("_rescued_data IS NULL")
    )
    edm = (
        spark.read.table(f"{CATALOG}.portfolio_monitor.silver_securities_master")
        .filter(col("IS_CURRENT") == True)
    )

    return (
        chk.join(edm, chk["SECURITY_ID"] == edm["CUSIP"], "left")
        .select(
            chk["CHECK_ID"], chk["CHECK_TYPE"], chk["CHECK_TIMESTAMP"],
            chk["ACCOUNT_CODE"], chk["ACCOUNT_NAME"], chk["ORDER_ID"],
            chk["SECURITY_ID"], chk["TICKER"],
            chk["RULE_ID"], chk["RULE_NAME"], chk["RULE_CATEGORY"],
            chk["REGULATION"], chk["LIMIT_TYPE"],
            chk["LIMIT_VALUE"], chk["ACTUAL_VALUE"],
            chk["RESULT"], chk["SEVERITY"],
            chk["OVERRIDE_BY"], chk["OVERRIDE_REASON"],
            chk["RESOLUTION_STATUS"], chk["RESOLUTION_NOTES"],
            # EDM enrichment
            edm["EDM_SECURITY_ID"],
            edm["SECURITY_NAME"].alias("edm_security_name"),
            edm["INDUSTRY_SECTOR"].alias("edm_industry_sector"),
            # Action classification
            when(
                (chk["RESULT"] == "Fail") & chk["SEVERITY"].isin("Critical", "High"), "ESCALATE"
            ).when(
                chk["RESULT"] == "Fail", "REVIEW"
            ).when(
                chk["RESULT"] == "Warning", "MONITOR"
            ).when(
                chk["RESULT"] == "Override", "AUDIT"
            ).otherwise("OK").alias("action_required"),
            chk["_ingested_at"],
        )
    )


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SILVER: Portfolio Companies: SCD Type 2 (KEY DEMO PROOF POINT)
# Tracks historical changes to company attributes: sector reclassification,
# credit rating changes, status changes. Uses EDM as the master feed.
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

# Step 1: Clean the EDM feed for portfolio company securities only
@dp.table(
    name=f"{CATALOG}.portfolio_monitor.silver_portfolio_companies_cdc_clean",
    comment="Cleaned EDM portfolio company records: filtered to PE holdings, validated",
    cluster_by=["EFFECTIVE_DATE"],
)
@dp.expect("valid_company_id", "company_id IS NOT NULL")
@dp.expect("valid_name", "company_name IS NOT NULL")
def silver_portfolio_companies_cdc_clean():
    return (
        spark.readStream.table(f"{CATALOG}.portfolio_monitor.bronze_edm_security_master")
        .filter("_rescued_data IS NULL")
        .filter("INSTRUMENT_TYPE = 'Private Equity'")
        # EDM uses EDM-PC-0001 format; normalize to PC-001 to match extracted data
        .withColumn(
            "company_id",
            F.format_string("PC-%03d", F.regexp_extract(col("EDM_SECURITY_ID"), r"(\d+)$", 1).cast("int")),
        )
        .select(
            "company_id",
            col("SECURITY_NAME").alias("company_name"),
            col("INDUSTRY_SECTOR").alias("sector"),
            col("INDUSTRY_GROUP").alias("sub_sector"),
            col("CREDIT_RATING_SP").alias("credit_rating"),
            col("SECURITY_STATUS").alias("status"),
            col("COUNTRY_OF_ISSUANCE").alias("country"),
            col("CURRENCY"),
            "EFFECTIVE_DATE",
            "IS_CURRENT",
            "_ingested_at",
        )
    )


# Step 2: SCD Type 2 via AUTO CDC
dp.create_streaming_table(
    name=f"{CATALOG}.portfolio_monitor.silver_portfolio_companies",
    comment="SCD Type 2 portfolio company master: full history of attribute changes",
)

dp.create_auto_cdc_flow(
    target=f"{CATALOG}.portfolio_monitor.silver_portfolio_companies",
    source=f"{CATALOG}.portfolio_monitor.silver_portfolio_companies_cdc_clean",
    keys=["company_id"],
    sequence_by=col("EFFECTIVE_DATE"),
    stored_as_scd_type=2,
    track_history_column_list=["sector", "credit_rating", "status"],
    except_column_list=["_ingested_at", "EFFECTIVE_DATE", "IS_CURRENT"],
)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SILVER: Workday workers (restricted HR enclave: only non-sensitive worker attributes)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@dp.table(
    name=f"{CATALOG}.portfolio_monitor.silver_workers",
    comment="Workday workers: investment professionals referenced as deal leads (no compensation or benefits data)",
    table_properties={"contains_pii": "true"},
)
@dp.expect("valid_worker_id", "worker_id IS NOT NULL")
def silver_workers():
    return (
        spark.readStream.table(f"{CATALOG}.portfolio_monitor.bronze_workday_workers")
        .filter("_rescued_data IS NULL")
        .dropDuplicates(["WORKER_ID", "EFFECTIVE_TS"])
        .select(
            col("WORKER_ID").alias("worker_id"),
            col("LEGAL_NAME").alias("worker_name"),
            col("SUPERVISORY_ORG").alias("supervisory_org"),
            col("COST_CENTER").alias("cost_center"),
            col("JOB_FAMILY").alias("job_family"),
            col("WORKER_STATUS").alias("worker_status"),
            col("EFFECTIVE_TS").alias("effective_ts"),
            "_ingested_at",
        )
    )


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SILVER: Private issuers (EDM private-markets issuer and transaction reference)
# Deal lead resolved from Workday by worker id.
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@dp.materialized_view(
    name=f"{CATALOG}.portfolio_monitor.silver_private_issuers",
    comment="EDM private-markets issuer and transaction reference, with deal lead from Workday",
    cluster_by=["close_date"],
)
@dp.expect("valid_record_id", "issuer_record_id IS NOT NULL")
@dp.expect("valid_stage", "stage IS NOT NULL")
def silver_private_issuers():
    pi = (
        spark.read.table(f"{CATALOG}.portfolio_monitor.bronze_edm_private_issuers")
        .filter("_rescued_data IS NULL")
        .dropDuplicates(["ISSUER_RECORD_ID", "LAST_UPDATED_TS"])
    )
    wk = spark.read.table(f"{CATALOG}.portfolio_monitor.silver_workers").select("worker_id", "worker_name")
    return (
        pi.join(wk, pi["DEAL_LEAD_WORKER_ID"] == wk["worker_id"], "left")
        .withColumn(
            "lifecycle_stage",
            when(col("PIPELINE_STAGE") == "Signed/Closed", "Closed")
            .when(col("PIPELINE_STAGE").isin("IC Approved", "LOI/Term Sheet", "Due Diligence"), "Active")
            .when(col("PIPELINE_STAGE").isin("Passed", "Dead"), "Inactive")
            .otherwise("Early Stage"),
        )
        .select(
            col("ISSUER_RECORD_ID").alias("issuer_record_id"),
            col("RECORD_NAME").alias("record_name"),
            col("ISSUER_NAME").alias("issuer_name"),
            col("PIPELINE_STAGE").alias("stage"),
            col("TRANSACTION_AMOUNT").cast("decimal(18,2)").alias("transaction_amount"),
            col("CLOSE_DATE").alias("close_date"),
            col("PROBABILITY").cast("decimal(5,1)").alias("probability"),
            col("DEAL_LEAD_WORKER_ID").alias("deal_lead_worker_id"),
            col("worker_name").alias("deal_lead"),
            col("TRANSACTION_TYPE").alias("transaction_type"),
            col("ORIGINATION_CHANNEL").alias("origination_channel"),
            col("FUND_NAME").alias("fund_name"),
            col("SECTOR").alias("sector"),
            col("ENTRY_EV").cast("decimal(18,2)").alias("entry_ev"),
            col("ENTRY_EBITDA_MULTIPLE").cast("decimal(6,2)").alias("entry_ebitda_multiple"),
            col("EQUITY_CHECK").cast("decimal(18,2)").alias("equity_check"),
            col("INVESTMENT_THESIS").alias("investment_thesis"),
            col("IC_APPROVAL_DATE").alias("ic_approval_date"),
            col("INTERMEDIARY").alias("deal_source"),
            col("CREATED_TS").alias("created_ts"),
            col("LAST_UPDATED_TS").alias("last_updated_ts"),
            "lifecycle_stage", "_ingested_at",
        )
    )


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SILVER: Portfolio KPIs (Extracted, Validated, Confidence-Scored, Risk-Flagged)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@dp.table(
    name=f"{CATALOG}.portfolio_monitor.silver_portfolio_kpis",
    comment="Borrower financial KPIs from the extraction fixture, with expectations that every reported ratio recomputes from its components, plus risk flags",
    cluster_by=["quarter", "company_id"],
)
@dp.expect("valid_company", "company_id IS NOT NULL")
@dp.expect("valid_quarter", "quarter IS NOT NULL")
@dp.expect("positive_revenue", "revenue_ltm > 0")
@dp.expect("positive_ebitda", "ebitda_ltm > 0")
@dp.expect("leverage_ties_to_components", "abs(total_debt_ebitda - total_debt / ebitda_ltm) <= 0.01")
@dp.expect("net_debt_ties_to_components", "abs(net_debt - (total_debt - cash)) <= 0.02")
@dp.expect("coverage_ties_to_components", "abs(interest_coverage - ebitda_ltm / interest_expense_ltm) <= 0.01")
@dp.expect("margin_ties_to_components", "abs(ebitda_margin - ebitda_ltm / revenue_ltm) <= 0.0001")
@dp.expect("dscr_ties_to_components", "abs(dscr - operating_cash_flow / total_debt_service) <= 0.01")
def silver_portfolio_kpis():
    return (
        spark.readStream.table(f"{CATALOG}.portfolio_monitor.bronze_extracted_financials")
        .dropDuplicates(["company_id", "quarter"])
        .withColumn(
            "confidence_tier",
            when(col("extraction_confidence") >= 0.95, "High")
            .when(col("extraction_confidence") >= 0.85, "Medium")
            .otherwise("Low: review required"),
        )
        .withColumn(
            "human_review_required",
            col("extraction_confidence") < 0.85,
        )
        # Risk flags derived from extracted data
        .withColumn("high_leverage_flag", col("total_debt_ebitda") > 4.5)
        .withColumn("low_coverage_flag", col("interest_coverage") < 2.5)
        .withColumn("low_dscr_flag", col("dscr") < 1.25)
        .withColumn("concentration_risk_flag", col("top_customer_concentration_pct") > 0.30)
        .withColumn("margin_decline_flag", col("ebitda_margin_change_qoq_bps") < -200)
        .select(
            "company_id", "company_name", "quarter", "quarter_end_date",
            "revenue_ltm", "revenue_qtr", "revenue_growth_yoy", "revenue_growth_qoq",
            "ebitda_ltm", "ebitda_qtr", "ebitda_margin", "ebitda_margin_change_qoq_bps",
            "net_debt", "total_debt", "cash", "revolver_drawn", "revolver_capacity",
            "total_debt_ebitda", "net_debt_ebitda", "interest_expense_ltm",
            "interest_coverage", "total_debt_service", "operating_cash_flow",
            "dscr", "free_cash_flow", "capex", "capex_as_pct_revenue",
            "headcount", "top_customer_concentration_pct",
            "top_3_customer_concentration_pct", "ebitda_vs_underwriting_pct",
            "extraction_source", "extraction_confidence",
            "confidence_tier", "human_review_required",
            "high_leverage_flag", "low_coverage_flag", "low_dscr_flag",
            "concentration_risk_flag", "margin_decline_flag",
            "source_document", "source_page", "extracted_at", "_ingested_at",
        )
    )


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SILVER: Covenant Definitions (one row per covenant test)
# Two flows into one table: the AI-extracted certificates for AI_EXTRACTED_QUARTER and the fixture
# for earlier quarters. The pipeline computes headroom and Pass/Breach from threshold and tested
# value; the result printed on the certificate is kept as stated_in_compliance and must agree.
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

COVENANT_TEST_COLUMNS = [
    "company_id", "company_name", "quarter", "quarter_end_date",
    "covenant_name", "covenant_type", "covenant_direction",
    "threshold", "tested_value", "headroom", "headroom_pct",
    "compliance_status", "stated_in_compliance", "severity", "headroom_category",
    "step_down_schedule", "source_document", "source_page",
    "extraction_method", "extraction_confidence", "cure_right_available",
    "cure_right_reference", "notes", "extracted_at", "_ingested_at",
]


def _covenant_test(df):
    """Run the covenant test: headroom against the threshold, Pass/Breach, severity, headroom band."""
    headroom = F.round(
        when(col("covenant_direction") == "max", col("threshold") - col("tested_value"))
        .otherwise(col("tested_value") - col("threshold")), 2)
    return (
        df.withColumn("headroom", headroom)
        .withColumn("headroom_pct", F.round(col("headroom") / col("threshold"), 4))
        .withColumn("compliance_status", when(col("headroom") >= 0, "Pass").otherwise("Breach"))
        .withColumn(
            "severity",
            when((col("compliance_status") == "Breach") & ~col("cure_right_available"), "CRITICAL")
            .when(col("compliance_status") == "Breach", "WARNING")
            .when(col("headroom_pct") < 0.10, "WATCH")
            .otherwise("OK"),
        )
        .withColumn(
            "headroom_category",
            when(col("headroom_pct") < 0, "Breach")
            .when(col("headroom_pct") < 0.10, "Tight")
            .when(col("headroom_pct") < 0.25, "Adequate")
            .otherwise("Comfortable"),
        )
        .select(*COVENANT_TEST_COLUMNS)
    )


dp.create_streaming_table(
    name=f"{CATALOG}.portfolio_monitor.silver_covenant_definitions",
    comment=("Covenant tests, one row per company, quarter and covenant. Threshold and tested ratio come from the compliance "
             "certificate: read from the PDF with ai_extract for the latest quarter (extraction_method = ai_extract), from "
             "the generated fixture before that (extraction_method = fixture). The pipeline computes headroom and "
             "compliance_status (Pass when headroom >= 0); stated_in_compliance is the result printed on the certificate"),
    cluster_by=["quarter", "company_id"],
    expect_all={
        "valid_company": "company_id IS NOT NULL",
        "valid_covenant": "covenant_name IS NOT NULL",
        "valid_threshold": "threshold IS NOT NULL AND threshold > 0",
        "valid_tested_value": "tested_value IS NOT NULL",
        "certificate_agrees_with_test": "stated_in_compliance = (compliance_status = 'Pass')",
        "extraction_confident": "extraction_method <> 'ai_extract' OR extraction_confidence >= 0.9",
    },
)


@dp.append_flow(target=f"{CATALOG}.portfolio_monitor.silver_covenant_definitions", name="covenant_tests_ai_extracted")
def covenant_tests_ai_extracted():
    docs = (
        spark.read.table(f"{CATALOG}.portfolio_monitor.bronze_quarterly_documents")
        .filter("document_type = 'Compliance Certificate'")
        .select(col("file_name").alias("_doc"), "company_id", "company_name", "quarter",
                col("reporting_period_end").cast("date").alias("quarter_end_date"))
        .dropDuplicates(["_doc"])
    )
    certs = (
        spark.readStream.table(f"{CATALOG}.portfolio_monitor.bronze_extracted_covenants_ai")
        .filter("extraction_error IS NULL")
        .withColumn("r", expr("extracted:response"))
        .withColumn("c", F.explode(expr("cast(r:covenants AS array<variant>)")))
    )
    step_down_end = expr("to_date(r:step_down_period_end:value::string)")
    return _covenant_test(
        certs.join(docs, certs["source_document"] == docs["_doc"])
        .select(
            "company_id", "company_name", "quarter", "quarter_end_date", "source_document", "extracted_at", "_ingested_at",
            expr("c:covenant:value::string").alias("covenant_name"),
            lit("Maintenance").alias("covenant_type"),
            when(expr("c:covenant:value::string") == "Maximum Total Leverage", "max").otherwise("min").alias("covenant_direction"),
            expr("c:requirement:value::double").alias("threshold"),
            expr("c:actual:value::double").alias("tested_value"),
            expr("c:in_compliance:value::boolean").alias("stated_in_compliance"),
            expr("filter(cast(r:borrower_notes AS array<variant>), n -> n:covenant:value::string = c:covenant:value::string)[0]"
                 ":text:value::string").alias("notes"),
            # A cure right applies to a breached covenant when the certificate exercises one.
            # (A JSON null inside a variant is not SQL NULL until cast, so test the cast value.)
            (~expr("c:in_compliance:value::boolean") & expr("r:cure_right_section:value::string IS NOT NULL")).alias("cure_right_available"),
            when(~expr("c:in_compliance:value::boolean"), expr("r:cure_right_section:value::string")).alias("cure_right_reference"),
            when((expr("c:covenant:value::string") == "Maximum Total Leverage") & expr("r:leverage_step_down:value::double IS NOT NULL"),
                 F.format_string("Steps to %.2fx by Q%d %d", expr("r:leverage_step_down:value::double"),
                                 F.quarter(step_down_end), F.year(step_down_end))).alias("step_down_schedule"),
            # Page of the cited Actual value, and the lowest confidence of the three fields the test uses.
            expr("element_at(cast(extracted:metadata:citations AS array<variant>), "
                 "c:actual:citation_ids[0]::int + 1):bbox[0]:page_id::int + 1").cast("long").alias("source_page"),
            F.least(expr("c:requirement:confidence_score::double"), expr("c:actual:confidence_score::double"),
                    expr("c:in_compliance:confidence_score::double")).alias("extraction_confidence"),
            lit("ai_extract").alias("extraction_method"),
        )
        .dropDuplicates(["company_id", "quarter", "covenant_name"])
    )


@dp.append_flow(target=f"{CATALOG}.portfolio_monitor.silver_covenant_definitions", name="covenant_tests_fixture")
def covenant_tests_fixture():
    return _covenant_test(
        spark.readStream.table(f"{CATALOG}.portfolio_monitor.bronze_extracted_covenants")
        .filter(col("quarter") != AI_EXTRACTED_QUARTER)
        .dropDuplicates(["company_id", "quarter", "covenant_name"])
        # The fixture's result column is what the certificate prints; the pipeline reruns the test itself.
        # Its prepared headroom, page, confidence and timestamp are not used.
        .withColumn("stated_in_compliance", col("compliance_status") == "Pass")
        .withColumn("source_page", lit(None).cast("long"))
        .withColumn("extraction_method", lit("fixture"))
        .withColumn("extraction_confidence", lit(None).cast("double"))
        .withColumn("extracted_at", lit(None).cast("timestamp"))
    )


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SILVER: Management Commentary (prepared themes, grouped and scored)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@dp.table(
    name=f"{CATALOG}.portfolio_monitor.silver_mgmt_commentary",
    comment="Management commentary themes from the fixture, with a sentiment score and a topic category per theme",
    cluster_by=["quarter", "company_id"],
)
@dp.expect("valid_company", "company_id IS NOT NULL")
@dp.expect("valid_theme", "theme IS NOT NULL")
@dp.expect("valid_sentiment", "sentiment IN ('Positive', 'Neutral', 'Negative', 'Concerning')")
def silver_mgmt_commentary():
    return (
        spark.readStream.table(f"{CATALOG}.portfolio_monitor.bronze_extracted_commentary")
        .dropDuplicates(["company_id", "quarter", "theme"])
        .withColumn(
            "sentiment_score",
            when(col("sentiment") == "Positive", 1.0)
            .when(col("sentiment") == "Neutral", 0.5)
            .when(col("sentiment") == "Negative", -0.5)
            .when(col("sentiment") == "Concerning", -1.0)
            .otherwise(0.0),
        )
        .withColumn(
            "theme_category",
            when(col("theme").isin("Revenue Growth", "New Contract Win", "Market Share Gain"), "Growth")
            .when(col("theme").isin("Margin Expansion", "Margin Compression", "Operational Efficiency", "One-Time Charges"), "Profitability")
            .when(col("theme").isin("Customer Concentration", "Supply Chain Risk", "Competitive Pressure"), "Risk")
            .when(col("theme") == "Capex Acceleration", "Investment")
            .when(col("theme").isin("Management Transition", "Regulatory Update"), "Governance")
            .when(col("theme") == "Market Conditions", "Market")
            .otherwise("Other"),
        )
        .select(
            "company_id", "company_name", "quarter", "quarter_end_date",
            "theme", "sentiment", "confidence_score", "sentiment_score",
            "theme_category", "source_text_excerpt", "source_document",
            "source_page", "extracted_at", "_ingested_at",
        )
    )


# COMMAND ----------
# MAGIC %md
# MAGIC ## Gold Layer: Consumption-Ready Tables (Powers the Portfolio Monitor Hub)
# MAGIC
# MAGIC Every gold table enriches with the EDM private-issuer record (sector, fund_name) and the Workday deal lead
# MAGIC so the app never needs to do joins at query time.

# COMMAND ----------

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Helper: EDM private-issuer reference (used by all gold tables)
# Closed transactions = portfolio companies: provides sector, fund_name, deal_team_lead (Workday)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def _deal_ref():
    """Deduplicated closed-transaction reference for gold-layer enrichment."""
    return (
        spark.read.table(f"{CATALOG}.portfolio_monitor.silver_private_issuers")
        .filter("stage = 'Signed/Closed'")
        .dropDuplicates(["issuer_name"])
        .select(
            col("issuer_name").alias("_ref_company_name"),
            "sector", "fund_name", "deal_lead",
            "entry_ev", "equity_check", "investment_thesis",
            "close_date", "deal_source",
        )
    )


def _company_status():
    """Monitoring status per company and quarter, derived from that quarter's covenant tests.

    Action Required: at least one breached test. Watch: no breach, and at least one passing test
    with headroom under 10 percent (severity WATCH). On Track: every test passes with 10 percent or more.
    """
    return (
        spark.read.table(f"{CATALOG}.portfolio_monitor.silver_covenant_definitions")
        .groupBy(col("company_id").alias("_st_company_id"), col("quarter").alias("_st_quarter"))
        .agg(
            F.sum(when(col("compliance_status") == "Breach", 1).otherwise(0)).alias("_breached"),
            F.sum(when(col("severity") == "WATCH", 1).otherwise(0)).alias("_watch"),
        )
        .select(
            "_st_company_id", "_st_quarter",
            when(col("_breached") > 0, "Action Required")
            .when(col("_watch") > 0, "Watch")
            .otherwise("On Track").alias("status"),
        )
    )


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# GOLD: Portfolio KPIs Quarterly
# All companies x all KPIs enriched with deal metadata + risk flags
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@dp.materialized_view(
    name=f"{CATALOG}.portfolio_monitor.gold_portfolio_kpis_quarterly",
    comment=("Borrower financial KPIs per portfolio company and quarter, with deal metadata, risk flags and the monitoring "
             "status from that quarter's covenant tests. Money columns are USD millions (the PDFs print USD thousands: "
             "149.52 here is 149,520 in the statement). Ratios ending _pct or named margin or growth are fractions "
             "(0.35 = 35%). The figures come from a generated fixture that ties out to the financial statement PDFs; "
             "for the wording of a statement read portfolio_monitor.doc_intel_document_pages"),
    cluster_by=["quarter", "company_id"],
    schema="""
        company_id STRING COMMENT 'Portfolio company id (PC-nnn)',
        company_name STRING COMMENT 'Borrower name',
        quarter STRING COMMENT 'Reporting quarter, for example Q1 2026',
        quarter_end_date DATE COMMENT 'Last day of the quarter',
        sector STRING COMMENT 'Sector from the EDM private issuer record',
        fund_name STRING COMMENT 'Fund that holds the loan',
        deal_team_lead STRING COMMENT 'Deal team lead',
        revenue_ltm DOUBLE COMMENT 'Net revenue, last twelve months, USD millions',
        revenue_qtr DOUBLE COMMENT 'Net revenue for the quarter, USD millions',
        revenue_growth_yoy DOUBLE COMMENT 'Quarterly revenue growth vs the same quarter a year earlier, fraction (0.011 = 1.1%)',
        revenue_growth_qoq DOUBLE COMMENT 'LTM revenue growth vs the previous quarter, fraction',
        ebitda_ltm DOUBLE COMMENT 'Consolidated EBITDA as defined in the credit agreement (after permitted add-backs), last twelve months, USD millions',
        ebitda_qtr DOUBLE COMMENT 'Consolidated EBITDA for the quarter, USD millions',
        ebitda_margin DOUBLE COMMENT 'LTM EBITDA / LTM revenue, fraction (0.375 = 37.5%)',
        ebitda_margin_change_qoq_bps BIGINT COMMENT 'Change in LTM EBITDA margin vs the previous quarter, basis points',
        net_debt DOUBLE COMMENT 'Total debt less cash, USD millions',
        total_debt DOUBLE COMMENT 'Term loan plus revolver borrowings, USD millions',
        cash DOUBLE COMMENT 'Cash and cash equivalents, USD millions',
        revolver_drawn DOUBLE COMMENT 'Revolver borrowings, USD millions',
        revolver_capacity DOUBLE COMMENT 'Undrawn revolver availability, USD millions',
        leverage DOUBLE COMMENT 'Total debt / LTM EBITDA, times (x)',
        net_leverage DOUBLE COMMENT 'Net debt / LTM EBITDA, times (x)',
        interest_expense_ltm DOUBLE COMMENT 'Interest expense, last twelve months, USD millions',
        interest_coverage DOUBLE COMMENT 'LTM EBITDA / LTM interest expense, times (x)',
        total_debt_service DOUBLE COMMENT 'LTM interest plus scheduled principal, USD millions',
        operating_cash_flow DOUBLE COMMENT 'Operating cash flow before interest, last twelve months, USD millions',
        dscr DOUBLE COMMENT 'Debt service coverage: operating cash flow / total debt service, times (x)',
        free_cash_flow DOUBLE COMMENT 'Free cash flow after interest and capex, last twelve months, USD millions',
        capex DOUBLE COMMENT 'Capital expenditures, last twelve months, USD millions',
        capex_as_pct_revenue DOUBLE COMMENT 'LTM capex / LTM revenue, fraction',
        headcount BIGINT COMMENT 'Employees at quarter end',
        top_customer_concentration_pct DOUBLE COMMENT 'Largest customer share of LTM revenue, fraction (0.35 = 35%)',
        top_3_customer_concentration_pct DOUBLE COMMENT 'Top three customers share of LTM revenue, fraction',
        ebitda_vs_underwriting_pct DOUBLE COMMENT 'LTM EBITDA / EBITDA in the underwriting case, ratio (1.03 = 3% above underwriting)',
        status STRING COMMENT 'On Track, Watch or Action Required, computed from the covenant tests of the quarter (gold.covenant_compliance)',
        extraction_source STRING COMMENT 'generated_fixture: figures are a prepared fixture that ties out to the PDF, not read from it',
        extraction_confidence DOUBLE COMMENT 'Prepared confidence of the fixture, not measured',
        confidence_tier STRING COMMENT 'High, Medium or Low: review required, from extraction_confidence',
        source_document STRING COMMENT 'Financial statement PDF the figures tie out to; its text is in document_intelligence.document_pages',
        source_page BIGINT COMMENT 'Page of source_document (prepared)',
        high_leverage_flag BOOLEAN COMMENT 'Leverage above 4.5x (monitoring flag, not a covenant)',
        low_coverage_flag BOOLEAN COMMENT 'Interest coverage below 2.5x (monitoring flag, not a covenant)',
        low_dscr_flag BOOLEAN COMMENT 'DSCR below 1.25x (monitoring flag, not a covenant)',
        concentration_risk_flag BOOLEAN COMMENT 'Largest customer above 30% of revenue',
        margin_decline_flag BOOLEAN COMMENT 'EBITDA margin down more than 200 bps on the quarter'
    """,
)
def gold_portfolio_kpis_quarterly():
    kpis = spark.read.table(f"{CATALOG}.portfolio_monitor.silver_portfolio_kpis")
    deals = _deal_ref()
    st = _company_status()

    return (
        kpis.join(deals, kpis["company_name"] == deals["_ref_company_name"], "left")
        .join(st, (kpis["company_id"] == st["_st_company_id"]) & (kpis["quarter"] == st["_st_quarter"]), "left")
        .select(
            kpis["company_id"], kpis["company_name"], kpis["quarter"],
            kpis["quarter_end_date"],
            deals["sector"], deals["fund_name"],
            deals["deal_lead"].alias("deal_team_lead"),
            kpis["revenue_ltm"], kpis["revenue_qtr"],
            kpis["revenue_growth_yoy"], kpis["revenue_growth_qoq"],
            kpis["ebitda_ltm"], kpis["ebitda_qtr"],
            kpis["ebitda_margin"], kpis["ebitda_margin_change_qoq_bps"],
            kpis["net_debt"], kpis["total_debt"], kpis["cash"],
            kpis["revolver_drawn"], kpis["revolver_capacity"],
            kpis["total_debt_ebitda"].alias("leverage"),
            kpis["net_debt_ebitda"].alias("net_leverage"),
            kpis["interest_expense_ltm"],
            kpis["interest_coverage"], kpis["total_debt_service"],
            kpis["operating_cash_flow"], kpis["dscr"],
            kpis["free_cash_flow"], kpis["capex"], kpis["capex_as_pct_revenue"],
            kpis["headcount"],
            kpis["top_customer_concentration_pct"],
            kpis["top_3_customer_concentration_pct"],
            kpis["ebitda_vs_underwriting_pct"],
            coalesce(st["status"], lit("Not tested")).alias("status"), kpis["extraction_source"],
            kpis["extraction_confidence"], kpis["confidence_tier"],
            kpis["source_document"], kpis["source_page"],
            # Risk flags from silver
            kpis["high_leverage_flag"], kpis["low_coverage_flag"],
            kpis["low_dscr_flag"], kpis["concentration_risk_flag"],
            kpis["margin_decline_flag"],
        )
    )


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# GOLD: Covenant Compliance
# Covenant name, threshold, tested value, headroom, status: enriched with deal metadata
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@dp.materialized_view(
    name=f"{CATALOG}.portfolio_monitor.gold_covenant_compliance",
    comment=("Covenant tests with headroom, Pass/Breach (computed by the pipeline), cure rights and how the figures were "
             "read (extraction_method ai_extract with its confidence, or fixture): enriched with deal metadata"),
    cluster_by=["quarter", "company_id"],
)
def gold_covenant_compliance():
    covs = spark.read.table(f"{CATALOG}.portfolio_monitor.silver_covenant_definitions")
    deals = _deal_ref()
    st = _company_status()

    return (
        covs.join(deals, covs["company_name"] == deals["_ref_company_name"], "left")
        .join(st, (covs["company_id"] == st["_st_company_id"]) & (covs["quarter"] == st["_st_quarter"]), "left")
        .select(
            covs["company_id"], covs["company_name"],
            deals["sector"], deals["fund_name"],
            covs["quarter"], covs["quarter_end_date"],
            covs["covenant_name"], covs["covenant_type"], covs["covenant_direction"],
            covs["threshold"], covs["tested_value"],
            covs["headroom"], covs["headroom_pct"],
            covs["compliance_status"], covs["severity"], covs["headroom_category"],
            covs["cure_right_available"], covs["cure_right_reference"],
            covs["source_document"], covs["source_page"], covs["step_down_schedule"],
            covs["extraction_confidence"], covs["notes"],
            covs["extraction_method"], covs["stated_in_compliance"],
            # Company-level monitoring status for the quarter, so company counts can be governed measures.
            st["status"].alias("company_status"),
        )
    )


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# GOLD: Portfolio Health Scorecard
# Aggregated health status per company: joins KPIs + covenants + commentary + positions + deals
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@dp.materialized_view(
    name=f"{CATALOG}.portfolio_monitor.gold_portfolio_health_scorecard",
    comment="Portfolio health scorecard: composite risk score, covenant status, sentiment per company per quarter",
    cluster_by=["quarter", "company_id"],
)
def gold_portfolio_health_scorecard():
    kpis = spark.read.table(f"{CATALOG}.portfolio_monitor.silver_portfolio_kpis")
    covenants = spark.read.table(f"{CATALOG}.portfolio_monitor.silver_covenant_definitions")
    commentary = spark.read.table(f"{CATALOG}.portfolio_monitor.silver_mgmt_commentary")
    deals = _deal_ref()
    st = _company_status()

    # Previous quarter leverage for QoQ change
    w_prev = Window.partitionBy("company_id").orderBy("quarter_end_date")
    kpis_with_prev = (
        kpis
        .withColumn("prev_leverage", F.lag("total_debt_ebitda", 1).over(w_prev))
        .withColumn("leverage_change_qoq",
                     (col("total_debt_ebitda") - col("prev_leverage")).cast("decimal(8,2)"))
    )

    # Aggregate covenant status per company/quarter
    cov_agg = (
        covenants
        .groupBy("company_id", "quarter")
        .agg(
            F.count("*").alias("covenants_tested"),
            F.sum(when(col("compliance_status") == "Pass", 1).otherwise(0)).alias("covenants_passed"),
            F.sum(when(col("compliance_status") == "Breach", 1).otherwise(0)).alias("breach_count"),
            F.sum(when(col("compliance_status") == "Waiver", 1).otherwise(0)).alias("waiver_count"),
            F.min("headroom").alias("min_covenant_headroom"),
        )
        .withColumn(
            "covenant_status",
            when(col("breach_count") > 0, "Breach")
            .when(col("waiver_count") > 0, "Waiver")
            .otherwise("Pass"),
        )
    )

    # Aggregate commentary sentiment per company/quarter
    sent_agg = (
        commentary
        .groupBy("company_id", "quarter")
        .agg(
            F.avg("sentiment_score").alias("avg_sentiment_score"),
        )
        .withColumn(
            "mgmt_sentiment",
            when(col("avg_sentiment_score") >= 0.5, "Positive")
            .when(col("avg_sentiment_score") >= -0.25, "Neutral")
            .otherwise("Negative"),
        )
    )

    # Build scorecard by joining KPIs + covenant summary + sentiment + deal metadata
    scorecard = (
        kpis_with_prev
        .join(cov_agg, ["company_id", "quarter"], "left")
        .join(sent_agg, ["company_id", "quarter"], "left")
        .join(deals, kpis_with_prev["company_name"] == deals["_ref_company_name"], "left")
        .join(st, (kpis_with_prev["company_id"] == st["_st_company_id"]) & (kpis_with_prev["quarter"] == st["_st_quarter"]), "left")
        .withColumn(
            "composite_risk_score",
            (
                # Leverage component (0-25): >4.5x = 25, <3.5x = 0
                when(col("total_debt_ebitda") > 4.5, 25)
                .when(col("total_debt_ebitda") > 3.5, 10)
                .otherwise(0)
                # Coverage component (0-25): <2.5x IC = 25, <3.0x = 10
                + when(col("interest_coverage") < 2.5, 25)
                  .when(col("interest_coverage") < 3.0, 10)
                  .otherwise(0)
                # DSCR component (0-20): <1.25x = 20, <1.5x = 8
                + when(coalesce(col("dscr"), lit(0)) < 1.25, 20)
                  .when(coalesce(col("dscr"), lit(0)) < 1.5, 8)
                  .otherwise(0)
                # Covenant status (0-20): breach = 20
                + when(coalesce(col("covenant_status"), lit("Pass")) == "Breach", 20)
                  .otherwise(0)
                # Sentiment (0-10): negative = 10
                + when(coalesce(col("mgmt_sentiment"), lit("Neutral")) == "Negative", 10)
                  .otherwise(0)
            ).cast("int"),
        )
        .select(
            "company_id", kpis_with_prev["company_name"],
            kpis_with_prev["quarter"],
            coalesce(deals["sector"], lit("Unclassified")).alias("sector"),
            coalesce(deals["fund_name"], lit("Unassigned")).alias("fund_name"),
            coalesce(st["status"], lit("Not tested")).alias("status"),
            "composite_risk_score",
            coalesce(col("covenant_status"), lit("N/A")).alias("covenant_status"),
            coalesce(col("covenants_tested"), lit(0)).alias("covenants_tested"),
            coalesce(col("covenants_passed"), lit(0)).alias("covenants_passed"),
            kpis_with_prev["revenue_ltm"],
            kpis_with_prev["revenue_growth_yoy"],
            kpis_with_prev["ebitda_ltm"], kpis_with_prev["ebitda_margin"],
            kpis_with_prev["ebitda_margin_change_qoq_bps"],
            kpis_with_prev["total_debt_ebitda"],
            coalesce(col("leverage_change_qoq"), lit(0)).alias("leverage_change_qoq"),
            kpis_with_prev["interest_coverage"], kpis_with_prev["dscr"],
            kpis_with_prev["free_cash_flow"],
            kpis_with_prev["top_customer_concentration_pct"],
            kpis_with_prev["ebitda_vs_underwriting_pct"],
            coalesce(col("min_covenant_headroom"), lit(0)).alias("min_covenant_headroom"),
            coalesce(col("mgmt_sentiment"), lit("N/A")).alias("mgmt_sentiment"),
            kpis_with_prev["extraction_confidence"].alias("extraction_confidence_avg"),
            deals["deal_lead"].alias("deal_team_lead"),
            deals["entry_ev"], deals["equity_check"].alias("equity_invested"),
            deals["investment_thesis"].alias("description"),
            kpis_with_prev["confidence_tier"],
        )
    )

    return scorecard


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# GOLD: Fund Performance
# NAV, MOIC, PE/public split: calculated from State Street ABOR fund accounting
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@dp.materialized_view(
    name=f"{CATALOG}.portfolio_monitor.gold_fund_performance",
    comment="Fund performance: NAV, PE/public split and MOIC from State Street ABOR fund accounting",
    cluster_by=["AS_OF_DATE"],
)
def gold_fund_performance():
    abor = spark.read.table(f"{CATALOG}.portfolio_monitor.silver_fund_accounting")

    # Fund-level NAV
    fund_nav = (
        abor
        .groupBy("ACCOUNT_ID", "ACCOUNT_NAME", "AS_OF_DATE")
        .agg(
            F.max("TOTAL_NAV").alias("total_nav"),
            F.max("NAV_PER_SHARE").alias("nav_per_share"),
            F.max("SHARES_OUTSTANDING").alias("shares_outstanding"),
            F.count("*").alias("num_positions"),
            F.sum("MARKET_VALUE_LOCAL").alias("total_market_value"),
            F.sum("COST_BASIS").alias("total_cost_basis"),
            F.sum("UNREALIZED_GL").alias("total_unrealized_gl"),
        )
    )

    # PE holdings specifically (Alternative asset class)
    pe = (
        abor.filter("ASSET_CLASS = 'Alternative'")
        .groupBy("ACCOUNT_ID")
        .agg(
            F.count("*").alias("num_pe_holdings"),
            F.sum("MARKET_VALUE_LOCAL").alias("pe_market_value"),
            F.sum("COST_BASIS").alias("pe_cost_basis"),
            F.sum("UNREALIZED_GL").alias("pe_unrealized_gl"),
        )
    )

    # Public market positions
    pub = (
        abor.filter("ASSET_CLASS != 'Alternative'")
        .groupBy("ACCOUNT_ID")
        .agg(
            F.count("*").alias("num_public_holdings"),
            F.sum("MARKET_VALUE_LOCAL").alias("public_market_value"),
            F.sum(when(col("ASSET_CLASS") == "Equity", col("MARKET_VALUE_LOCAL")).otherwise(0)).alias("equity_value"),
            F.sum(when(col("ASSET_CLASS") == "Fixed Income", col("MARKET_VALUE_LOCAL")).otherwise(0)).alias("fixed_income_value"),
        )
    )

    return (
        fund_nav
        .join(pe, "ACCOUNT_ID", "left")
        .join(pub, "ACCOUNT_ID", "left")
        .select(
            "ACCOUNT_ID",
            col("ACCOUNT_NAME").alias("fund_name"),
            "AS_OF_DATE",
            "total_nav", "nav_per_share", "shares_outstanding",
            "num_positions", "total_market_value",
            "total_cost_basis", "total_unrealized_gl",
            # PE allocation
            "num_pe_holdings", "pe_market_value", "pe_cost_basis", "pe_unrealized_gl",
            (col("pe_market_value") / col("total_nav")).cast("decimal(6,4)").alias("pe_allocation_pct"),
            # Public allocation
            "num_public_holdings", "public_market_value", "equity_value", "fixed_income_value",
            (col("public_market_value") / col("total_nav")).cast("decimal(6,4)").alias("public_allocation_pct"),
            # MOIC from PE holdings (market value / cost basis)
            (col("pe_market_value") / col("pe_cost_basis")).cast("decimal(6,2)").alias("pe_moic"),
        )
    )


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# GOLD: Position Intelligence: Cross-Source Data Quality & Reconciliation
# Joins Charles River positions + Bloomberg pricing + EDM master
# + compliance checks + State Street ABOR into a single governed view.
# KEY DEMO TABLE: IBOR (Charles River) vs ABOR (State Street) reconciliation with
# EDM master and Bloomberg pricing.
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@dp.materialized_view(
    name=f"{CATALOG}.portfolio_monitor.gold_position_intelligence",
    comment="Cross-source position intelligence: Charles River IBOR positions + State Street ABOR + Bloomberg pricing + EDM master + compliance",
    cluster_by=["POSITION_DATE", "ACCOUNT_CODE"],
)
def gold_position_intelligence():
    pos = spark.read.table(f"{CATALOG}.portfolio_monitor.silver_positions")
    chk = spark.read.table(f"{CATALOG}.portfolio_monitor.silver_compliance_checks")
    abor = spark.read.table(f"{CATALOG}.portfolio_monitor.silver_fund_accounting")
    pq = spark.read.table(f"{CATALOG}.portfolio_monitor.silver_reference_pricing")

    # Compliance summary per security
    comp_agg = (
        chk.groupBy("SECURITY_ID")
        .agg(
            F.count("*").alias("compliance_total_checks"),
            F.sum(when(col("RESULT") == "Pass", 1).otherwise(0)).alias("compliance_passed"),
            F.sum(when(col("RESULT") == "Fail", 1).otherwise(0)).alias("compliance_failed"),
            F.sum(when(col("RESULT") == "Warning", 1).otherwise(0)).alias("compliance_warnings"),
            F.sum(when(col("RESULT") == "Override", 1).otherwise(0)).alias("compliance_overrides"),
            F.max(when(col("action_required") == "ESCALATE", 1).otherwise(0)).alias("compliance_has_escalation"),
            F.max("CHECK_TIMESTAMP").alias("latest_check_timestamp"),
        )
    )

    # State Street ABOR position per fund, security and date (IBOR vs ABOR reconciliation)
    abor_pos = (
        abor.select(
            col("ACCOUNT_NAME").alias("_abor_account_name"),
            col("SECURITY_ID").alias("_abor_security_id"),
            col("AS_OF_DATE").alias("_abor_date"),
            col("ACCOUNT_ID").alias("abor_account_id"),
            col("SHARES_UNITS").cast("decimal(18,4)").alias("abor_quantity"),
            col("MARKET_VALUE_LOCAL").cast("decimal(18,2)").alias("abor_market_value"),
        )
        .dropDuplicates(["_abor_account_name", "_abor_security_id", "_abor_date"])
    )

    # Bloomberg price quality per CUSIP
    pq_dedup = (
        pq.select(
            col("ID_CUSIP").alias("_pq_cusip"),
            col("price_quality_flag"),
            col("RTG_SP").alias("bbg_rating_sp"),
            col("RTG_MOODY").alias("bbg_rating_moody"),
            col("MARKET_SECTOR_DES").alias("bbg_market_sector"),
        )
        .dropDuplicates(["_pq_cusip"])
    )

    enriched = (
        pos
        .join(comp_agg, pos["SECURITY_ID"] == comp_agg["SECURITY_ID"], "left")
        .join(
            abor_pos,
            (pos["ACCOUNT_NAME"] == abor_pos["_abor_account_name"])
            & (pos["SECURITY_ID"] == abor_pos["_abor_security_id"])
            & (pos["POSITION_DATE"] == abor_pos["_abor_date"]),
            "left",
        )
        .join(pq_dedup, pos["CUSIP"] == pq_dedup["_pq_cusip"], "left")
    )

    return (
        enriched.select(
            pos["ACCOUNT_CODE"], pos["ACCOUNT_NAME"],
            pos["SECURITY_ID"], pos["CUSIP"], pos["TICKER"],
            pos["SECURITY_DESC"], pos["ASSET_CLASS"], pos["INSTRUMENT_TYPE"],
            pos["POSITION_DATE"],
            pos["quantity"], pos["market_value"], pos["cost_basis"],
            pos["unrealized_pnl"],
            pos["price"].alias("cr_price"),
            pos["PRICE_SOURCE"].alias("cr_price_source"),
            pos["CURRENCY"], pos["pct_of_nav"],
            pos["SECTOR_CLASSIFICATION"],
            pos["CREDIT_RATING"].alias("cr_credit_rating"),
            # EDM
            pos["EDM_SECURITY_ID"], pos["edm_security_name"],
            pos["edm_issuer_name"], pos["edm_industry_sector"],
            pos["edm_credit_rating"], pos["GOLDEN_COPY_FLAG"],
            # Bloomberg
            pos["bb_last_price"], pos["bb_bid"], pos["bb_ask"],
            pos["bb_pricing_date"], pos["price_variance_pct"],
            pq_dedup["price_quality_flag"].alias("bbg_price_quality"),
            pq_dedup["bbg_rating_sp"], pq_dedup["bbg_rating_moody"],
            pq_dedup["bbg_market_sector"],
            # Compliance
            coalesce(comp_agg["compliance_total_checks"], lit(0)).alias("compliance_total_checks"),
            coalesce(comp_agg["compliance_passed"], lit(0)).alias("compliance_passed"),
            coalesce(comp_agg["compliance_failed"], lit(0)).alias("compliance_failed"),
            coalesce(comp_agg["compliance_warnings"], lit(0)).alias("compliance_warnings"),
            coalesce(comp_agg["compliance_overrides"], lit(0)).alias("compliance_overrides"),
            coalesce(comp_agg["compliance_has_escalation"], lit(0)).alias("compliance_has_escalation"),
            comp_agg["latest_check_timestamp"],
            # State Street ABOR reconciliation
            abor_pos["abor_account_id"], abor_pos["abor_quantity"], abor_pos["abor_market_value"],
            when(
                abor_pos["abor_market_value"].isNotNull() & (F.abs(pos["market_value"]) > 0),
                (F.abs(pos["market_value"] - abor_pos["abor_market_value"]) / F.abs(pos["market_value"])).cast("decimal(8,4)"),
            ).alias("abor_break_pct"),
            when(abor_pos["abor_market_value"].isNull(), "NOT_IN_ABOR")
            .when(
                F.abs(pos["market_value"] - abor_pos["abor_market_value"]) <= F.abs(pos["market_value"]) * 0.005,
                "MATCHED",
            ).otherwise("BREAK").alias("abor_recon_status"),
            # Enrichment status
            pos["enrichment_status"],
            # Source coverage
            when(
                pos["EDM_SECURITY_ID"].isNotNull() & pos["bb_last_price"].isNotNull() & comp_agg["compliance_total_checks"].isNotNull(),
                "FULL",
            ).when(
                pos["EDM_SECURITY_ID"].isNotNull()
                & (pos["bb_last_price"].isNotNull() | comp_agg["compliance_total_checks"].isNotNull()),
                "PARTIAL",
            ).when(
                pos["EDM_SECURITY_ID"].isNotNull(), "MASTER_ONLY"
            ).otherwise("CR_ONLY").alias("source_coverage"),
            # Source flags
            when(pos["EDM_SECURITY_ID"].isNotNull(), 1).otherwise(0).alias("has_edm"),
            when(pos["bb_last_price"].isNotNull(), 1).otherwise(0).alias("has_bloomberg"),
            when(comp_agg["compliance_total_checks"].isNotNull(), 1).otherwise(0).alias("has_compliance"),
            when(abor_pos["abor_market_value"].isNotNull(), 1).otherwise(0).alias("has_state_street"),
            # Data quality score (0-100)
            (
                when(pos["EDM_SECURITY_ID"].isNotNull(), 25).otherwise(0)
                + when(pos["bb_last_price"].isNotNull(), 25).otherwise(0)
                + when(pos["GOLDEN_COPY_FLAG"] == "Y", 15).otherwise(0)
                + when(pq_dedup["price_quality_flag"] == "VALID", 10).otherwise(0)
                + when(
                    comp_agg["compliance_total_checks"].isNotNull() & (comp_agg["compliance_failed"] == 0), 15
                ).when(comp_agg["compliance_total_checks"].isNotNull(), 5).otherwise(0)
                + when(abor_pos["abor_market_value"].isNotNull(), 10).otherwise(0)
            ).cast("int").alias("data_quality_score"),
        )
    )


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# GOLD: Portfolio Companies (Master Entity)
# EDM private-issuer reference + SCD2 attributes + latest quarter KPIs
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@dp.materialized_view(
    name=f"{CATALOG}.portfolio_monitor.gold_portfolio_companies",
    comment=("Portfolio company profile, one row per company: what the business does (description, sector, sub_sector, "
             "country), the EDM legal entity and LEI, the sponsor in control today, deal terms (fund, entry date, entry EV and "
             "equity in USD millions, deal source, deal team lead) and the latest quarter KPIs from the lender packages "
             "(revenue, EBITDA and free cash flow LTM in USD millions, leverage and coverage as multiples, headcount). "
             "Private companies carry no public credit rating, so credit_rating is NULL. status comes from covenant tests. "
             "entity_id joins to credit_exposure. Demonstration data."),
    cluster_by=["company_id"],
)
def gold_portfolio_companies():
    deals = _deal_ref()
    scd2 = (
        spark.read.table(f"{CATALOG}.portfolio_monitor.silver_portfolio_companies")
        .filter(col("__END_AT").isNull())
    )
    # Latest quarter KPIs per company
    kpis = spark.read.table(f"{CATALOG}.portfolio_monitor.silver_portfolio_kpis")
    w_latest = Window.partitionBy("company_id").orderBy(col("quarter_end_date").desc())
    latest_kpis = (
        kpis
        .withColumn("_rn", F.row_number().over(w_latest))
        .filter(col("_rn") == 1)
        .drop("_rn")
    )
    st = _company_status()
    # EDM legal entity and the sponsor in control today (from the exposure notebook in this pipeline)
    ents = spark.read.table(f"{CATALOG}.portfolio_monitor.silver_legal_entities")
    borrowers = ents.filter("entity_type = 'Borrower'").select(
        col("pm_company_id").alias("_le_company_id"), col("entity_id").alias("entity_id"),
        col("legal_name"), col("lei"),
    )
    sponsors = (
        spark.read.table(f"{CATALOG}.portfolio_monitor.silver_entity_relationships")
        .filter("relationship_type = 'SPONSOR_CONTROL' AND valid_to IS NULL")
        .join(ents.select(col("entity_id").alias("_sp_id"), col("short_name").alias("sponsor_name")),
              col("parent_entity_id") == col("_sp_id"))
        .select(col("child_entity_id").alias("_sp_child"), "sponsor_name")
    )

    return (
        deals
        .join(scd2, deals["_ref_company_name"] == scd2["company_name"], "left")
        .join(borrowers, scd2["company_id"] == borrowers["_le_company_id"], "left")
        .join(sponsors, borrowers["entity_id"] == sponsors["_sp_child"], "left")
        .join(latest_kpis, deals["_ref_company_name"] == latest_kpis["company_name"], "left")
        .join(st, (latest_kpis["company_id"] == st["_st_company_id"]) & (latest_kpis["quarter"] == st["_st_quarter"]), "left")
        .select(
            scd2["company_id"],
            deals["_ref_company_name"].alias("company_name"),
            deals["sector"], deals["fund_name"],
            deals["deal_lead"].alias("deal_team_lead"),
            deals["entry_ev"],
            deals["equity_check"].alias("equity_invested"),
            deals["entry_ev"].alias("entry_enterprise_value"),
            deals["close_date"].alias("entry_date"),
            deals["deal_source"], deals["investment_thesis"].alias("description"),
            # SCD2 attributes
            scd2["credit_rating"], scd2["sub_sector"], scd2["country"],
            col("__START_AT").alias("scd2_valid_from"),
            # EDM legal entity and sponsor
            borrowers["entity_id"], borrowers["legal_name"], borrowers["lei"], sponsors["sponsor_name"],
            # Latest quarter KPIs
            latest_kpis["quarter"].alias("latest_quarter"),
            latest_kpis["revenue_ltm"].alias("latest_revenue_ltm"),
            latest_kpis["ebitda_ltm"].alias("latest_ebitda_ltm"),
            latest_kpis["ebitda_margin"].alias("latest_ebitda_margin"),
            latest_kpis["total_debt_ebitda"].alias("latest_leverage"),
            latest_kpis["interest_coverage"].alias("latest_interest_coverage"),
            latest_kpis["dscr"].alias("latest_dscr"),
            latest_kpis["free_cash_flow"].alias("latest_fcf"),
            latest_kpis["headcount"].alias("latest_headcount"),
            latest_kpis["ebitda_vs_underwriting_pct"],
            coalesce(st["status"], lit("Not tested")).alias("status"),
            # Holding period
            (F.datediff(F.current_date(), deals["close_date"]) / 365.25).cast("decimal(4,1)").alias("years_held"),
        )
    )


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# GOLD: Management Commentary Themes: enriched with deal metadata
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@dp.materialized_view(
    name=f"{CATALOG}.portfolio_monitor.gold_mgmt_commentary_themes",
    comment="Management commentary themes with sentiment: enriched with deal metadata",
    cluster_by=["quarter", "company_id"],
)
def gold_mgmt_commentary_themes():
    comm = spark.read.table(f"{CATALOG}.portfolio_monitor.silver_mgmt_commentary")
    deals = _deal_ref()

    return (
        comm.join(deals, comm["company_name"] == deals["_ref_company_name"], "left")
        .select(
            comm["company_id"], comm["company_name"],
            deals["sector"], deals["fund_name"],
            deals["deal_lead"].alias("deal_team_lead"),
            comm["quarter"], comm["quarter_end_date"],
            comm["theme"], comm["sentiment"], comm["confidence_score"],
            comm["source_text_excerpt"], comm["source_document"], comm["source_page"],
            comm["theme_category"], comm["sentiment_score"],
        )
    )


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# GOLD: Document Ingestion Log: enriched with deal metadata + processing stage
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@dp.materialized_view(
    name=f"{CATALOG}.portfolio_monitor.gold_document_ingestion_log",
    comment=("Quarterly document log with deal metadata. For compliance certificates read with ai_extract "
             "(extraction_method = ai_extract) status, confidence (lowest field confidence) and field count come from that "
             "run. For every other document they are prepared fixture fields, not measured. This table is processing "
             "metadata only: the text of each document is in portfolio_monitor.doc_intel_document_pages"),
    cluster_by=["quarter", "company_id"],
)
def gold_document_ingestion_log():
    dl = spark.read.table(f"{CATALOG}.portfolio_monitor.bronze_document_ingestion_log")
    deals = _deal_ref()
    ai = (
        spark.read.table(f"{CATALOG}.portfolio_monitor.silver_covenant_definitions")
        .filter("extraction_method = 'ai_extract'")
        .groupBy(col("source_document").alias("_ai_doc"))
        .agg(F.min("extraction_confidence").alias("_ai_conf"), F.count("*").alias("_ai_fields"),
             F.max("extracted_at").alias("_ai_at"))
    )
    is_ai = col("_ai_doc").isNotNull()
    confidence = when(is_ai, col("_ai_conf")).otherwise(dl["extraction_confidence"])
    review = when(is_ai, col("_ai_conf") < 0.9).otherwise(dl["human_review_required"])

    return (
        dl.join(deals, dl["company_name"] == deals["_ref_company_name"], "left")
        .join(ai, dl["file_name"] == col("_ai_doc"), "left")
        .select(
            dl["company_id"], dl["company_name"],
            deals["sector"], deals["fund_name"],
            dl["quarter"], dl["doc_type"], dl["file_name"], dl["file_size_bytes"],
            dl["ingestion_timestamp"].cast("timestamp").alias("ingestion_timestamp"),
            dl["classification_result"],
            when(is_ai, when(review, "Pending Review").otherwise("Completed"))
            .otherwise(dl["extraction_status"]).alias("extraction_status"),
            confidence.alias("extraction_confidence"),
            when(is_ai, col("_ai_fields")).otherwise(dl["kpis_extracted"]).alias("kpis_extracted"),
            review.alias("human_review_required"),
            when(is_ai, lit(None).cast("string")).otherwise(dl["reviewed_by"]).alias("reviewed_by"),
            when(is_ai, lit(None).cast("timestamp")).otherwise(dl["review_timestamp"].cast("timestamp")).alias("review_timestamp"),
            when(is_ai, "ai_extract").otherwise("fixture").alias("extraction_method"),
            col("_ai_at").alias("extracted_at"),
            # Confidence tier
            when(confidence >= 0.95, "High")
            .when(confidence >= 0.85, "Medium")
            .when(confidence.isNotNull(), "Low: review required").alias("confidence_tier"),
            # Review stage
            when(is_ai, when(review, "Awaiting Review").otherwise("AI extracted"))
            .when(dl["extraction_status"] == "Pending Review", "Awaiting Review")
            .when(dl["reviewed_by"].isNotNull(), "Human-Verified")
            .otherwise("Auto-Processed").alias("processing_stage"),
        )
    )


# COMMAND ----------
# MAGIC %md
# MAGIC ## ML Layer: Credit Risk Feature Engineering
# MAGIC
# MAGIC Features derived from gold tables. Model training, batch scoring and the app's on-demand
# MAGIC scoring all read this one table.
# MAGIC
# MAGIC Includes: QoQ deltas, rolling 4Q averages, deviation-from-rolling signals,
# MAGIC consecutive deterioration trends, covenant proximity, FCF delta, and the label
# MAGIC `covenant_pressure_next_quarter`: 1 when the company has a covenant in breach or within
# MAGIC 10 percent of its limit in the following quarter (status Watch or Action Required).

# COMMAND ----------
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# ML: Credit Risk Features (Feature Store)
# Consumes from gold.portfolio_kpis_quarterly + gold.covenant_compliance
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@dp.materialized_view(
    name=f"{CATALOG}.portfolio_monitor.ml_credit_risk_features",
    comment="Credit risk features per company and quarter: QoQ deltas, rolling 4Q averages, consecutive trends, covenant proximity. Label covenant_pressure_next_quarter = 1 when the next quarter has a covenant in breach or within 10 percent of its limit",
    cluster_by=["quarter", "company_id"],
)
def ml_credit_risk_features():
    kpis = spark.read.table(f"{CATALOG}.portfolio_monitor.gold_portfolio_kpis_quarterly")
    covs = spark.read.table(f"{CATALOG}.portfolio_monitor.gold_covenant_compliance")

    w = Window.partitionBy("company_id").orderBy("quarter_end_date")
    w4 = Window.partitionBy("company_id").orderBy("quarter_end_date").rowsBetween(-3, 0)

    kpi_features = (
        kpis
        # QoQ deltas
        .withColumn("leverage_delta_qoq", col("leverage") - F.lag("leverage", 1).over(w))
        .withColumn("margin_delta_qoq", col("ebitda_margin") - F.lag("ebitda_margin", 1).over(w))
        .withColumn("interest_coverage_delta_qoq", col("interest_coverage") - F.lag("interest_coverage", 1).over(w))
        .withColumn("dscr_delta_qoq", col("dscr") - F.lag("dscr", 1).over(w))
        .withColumn("fcf_delta_qoq", col("free_cash_flow") - F.lag("free_cash_flow", 1).over(w))
        # Rolling 4Q averages
        .withColumn("margin_rolling_4q_avg", F.avg("ebitda_margin").over(w4))
        .withColumn("leverage_rolling_4q_avg", F.avg("leverage").over(w4))
        .withColumn("interest_coverage_rolling_4q_avg", F.avg("interest_coverage").over(w4))
        .withColumn("dscr_rolling_4q_avg", F.avg("dscr").over(w4))
        # Deviation from rolling average (signal: current vs trend)
        .withColumn("leverage_vs_rolling_avg", col("leverage") - F.avg("leverage").over(w4))
        .withColumn("margin_vs_rolling_avg", col("ebitda_margin") - F.avg("ebitda_margin").over(w4))
        # Consecutive deterioration trends (explicit multi-quarter check)
        .withColumn("_lev_inc", when(col("leverage_delta_qoq") > 0, 1).otherwise(0))
        .withColumn("_lev_inc_prev1", F.lag("_lev_inc", 1).over(w))
        .withColumn("_lev_inc_prev2", F.lag("_lev_inc", 2).over(w))
        .withColumn("_lev_inc_prev3", F.lag("_lev_inc", 3).over(w))
        .withColumn("consecutive_leverage_increases",
                    col("_lev_inc") + coalesce(col("_lev_inc_prev1"), lit(0))
                    + coalesce(col("_lev_inc_prev2"), lit(0))
                    + coalesce(col("_lev_inc_prev3"), lit(0)))
        .withColumn("_mar_dec", when(col("margin_delta_qoq") < 0, 1).otherwise(0))
        .withColumn("_mar_dec_prev1", F.lag("_mar_dec", 1).over(w))
        .withColumn("_mar_dec_prev2", F.lag("_mar_dec", 2).over(w))
        .withColumn("_mar_dec_prev3", F.lag("_mar_dec", 3).over(w))
        .withColumn("consecutive_margin_declines",
                    col("_mar_dec") + coalesce(col("_mar_dec_prev1"), lit(0))
                    + coalesce(col("_mar_dec_prev2"), lit(0))
                    + coalesce(col("_mar_dec_prev3"), lit(0)))
        .withColumn("_dscr_dec", when(col("dscr_delta_qoq") < 0, 1).otherwise(0))
        .withColumn("_dscr_dec_prev1", F.lag("_dscr_dec", 1).over(w))
        .withColumn("_dscr_dec_prev2", F.lag("_dscr_dec", 2).over(w))
        .withColumn("consecutive_dscr_declines",
                    col("_dscr_dec") + coalesce(col("_dscr_dec_prev1"), lit(0))
                    + coalesce(col("_dscr_dec_prev2"), lit(0)))
        # Revenue growth volatility
        .withColumn("revenue_growth_volatility_4q",
                    F.stddev("revenue_growth_qoq").over(w4))
        # Label: covenant in breach or within 10 percent of its limit next quarter.
        # Null for the latest quarter (no following quarter yet). status is derived from covenant tests.
        .withColumn("next_quarter_status", F.lead("status", 1).over(w))
        .withColumn("covenant_pressure_next_quarter",
                    when(col("next_quarter_status").isNull(), lit(None).cast("int"))
                    .when(col("next_quarter_status").isin("Watch", "Action Required"), 1)
                    .otherwise(0))
    )

    # Covenant proximity features
    cov_features = (
        covs
        .groupBy("company_id", "quarter")
        .agg(
            F.min("headroom").alias("min_covenant_headroom"),
            F.min("headroom_pct").alias("min_covenant_headroom_pct"),
            F.sum(when(col("headroom_pct") < 0.15, 1).otherwise(0)).alias("covenants_near_breach"),
            F.sum(when(col("compliance_status") == "Breach", 1).otherwise(0)).alias("covenant_breach_count"),
            F.max(when(col("cure_right_available") == True, 1).otherwise(0)).alias("has_cure_right"),
        )
    )

    return (
        kpi_features
        .join(cov_features, ["company_id", "quarter"], "left")
        .select(
            # Keys
            "company_id", "quarter", kpi_features["quarter_end_date"],
            # Context
            kpi_features["company_name"], kpi_features["sector"], kpi_features["fund_name"],
            # Raw KPIs
            "revenue_ltm", "revenue_growth_yoy", "revenue_growth_qoq",
            "ebitda_ltm", "ebitda_margin", "leverage", "net_leverage",
            "interest_coverage", "dscr", "free_cash_flow",
            "capex_as_pct_revenue",
            "top_customer_concentration_pct", "top_3_customer_concentration_pct",
            "ebitda_vs_underwriting_pct",
            # QoQ deltas
            "leverage_delta_qoq", "margin_delta_qoq",
            "interest_coverage_delta_qoq", "dscr_delta_qoq", "fcf_delta_qoq",
            # Rolling averages
            "margin_rolling_4q_avg", "leverage_rolling_4q_avg",
            "interest_coverage_rolling_4q_avg", "dscr_rolling_4q_avg",
            # Deviation from rolling average
            "leverage_vs_rolling_avg", "margin_vs_rolling_avg",
            # Trend indicators
            "consecutive_leverage_increases", "consecutive_margin_declines",
            "consecutive_dscr_declines",
            # Revenue volatility
            "revenue_growth_volatility_4q",
            # Covenant proximity
            coalesce(col("min_covenant_headroom"), lit(0)).alias("min_covenant_headroom"),
            coalesce(col("min_covenant_headroom_pct"), lit(0)).alias("min_covenant_headroom_pct"),
            coalesce(col("covenants_near_breach"), lit(0)).alias("covenants_near_breach"),
            coalesce(col("covenant_breach_count"), lit(0)).alias("covenant_breach_count"),
            coalesce(col("has_cure_right"), lit(0)).alias("has_cure_right"),
            # Risk flags from silver
            kpi_features["high_leverage_flag"], kpi_features["low_coverage_flag"],
            kpi_features["low_dscr_flag"], kpi_features["concentration_risk_flag"],
            kpi_features["margin_decline_flag"],
            # Current status + label
            kpi_features["status"].alias("current_status"),
            "covenant_pressure_next_quarter",
        )
        .na.fill(0, ["min_covenant_headroom", "min_covenant_headroom_pct",
                      "covenants_near_breach", "covenant_breach_count", "has_cure_right"])
    )
