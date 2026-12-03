# Databricks notebook source
# MAGIC %md
# MAGIC # Total Credit Exposure: public + private, reconciled, as known at any date
# MAGIC
# MAGIC Second source file of the **Ironshore | Portfolio Monitor Lakehouse** pipeline.
# MAGIC
# MAGIC * **Bronze**: Auto Loader from the EDM legal-entity master, Charles River IBOR credit positions,
# MAGIC   State Street loan administration (every delivery, including restatements), Charles River concentration
# MAGIC   rules, the published report register and executed credit-agreement amendments.
# MAGIC * **Silver**: bitemporal loan-admin history (`known_from` / `known_to`), effective-dated sponsor control and an
# MAGIC   explainable entity resolution (LEI, then CUSIP issuer prefix, then normalised legal name).
# MAGIC * **Gold**: one exposure row per position or facility per as-of date, with sponsor, IBOR vs administrator
# MAGIC   reconciliation and data-quality expectations. `exposure/setup_exposure.sql` adds the governed metric view and the
# MAGIC   `credit_exposure_as_known(as_of, known_at)` table function that reproduces any published report.

# COMMAND ----------

from pyspark import pipelines as dp
from pyspark.sql import functions as F
from pyspark.sql.functions import col, lit, when
from pyspark.sql.window import Window

CATALOG = "bank_pmt"
BRONZE, SILVER, GOLD = (f"{CATALOG}.portfolio_monitor.{s}_" for s in ("bronze", "silver", "gold"))
LANDING = f"/Volumes/{CATALOG}/portfolio_monitor/bronze_landing"

# COMMAND ----------
# MAGIC %md
# MAGIC ## Bronze: source feeds as delivered

# COMMAND ----------

FEEDS = {
    "edm_legal_entities": "EDM legal-entity master: borrowers, sponsors and other issuers with LEI and CUSIP issuer prefix",
    "edm_entity_relationships": "EDM effective-dated sponsor control relationships (valid_from / valid_to)",
    "charles_river_credit_positions": "Charles River IBOR credit positions: public bonds and syndicated loans plus private facilities",
    "state_street_loan_admin": "State Street loan administration (ABOR) facility balances, one row per delivery incl. restatements",
    "charles_river_concentration_limits": "Charles River compliance rules: borrower and sponsor funded-exposure limits",
    "reporting_report_register": "Published total credit exposure reports with the figures as issued",
    "edm_credit_agreement_amendments": "Executed credit-agreement amendments with the first test period they apply to",
    "ops_recon_break_reviews": "Investment Operations break log: owner, review status and resolution per IBOR vs ABOR break",
    "edm_entity_match_decisions": "EDM steward decisions on entity matches that did not come from an LEI (Confirmed, Rejected, Pending)",
}


def _bronze(feed: str, comment: str):
    @dp.table(name=f"{BRONZE}{feed}", comment=comment)
    def _t():
        return (
            spark.readStream.format("cloudFiles")
            .option("cloudFiles.format", "parquet")
            .option("cloudFiles.inferColumnTypes", "true")
            .option("rescuedDataColumn", "_rescued_data")
            .load(f"{LANDING}/{feed}/")
            .withColumn("_ingested_at", F.current_timestamp())
            .withColumn("_source_file", F.col("_metadata.file_path"))
        )


for _feed, _comment in FEEDS.items():
    _bronze(_feed, _comment)

# COMMAND ----------
# MAGIC %md
# MAGIC ## Silver: bitemporal history, effective-dated sponsors, entity resolution

# COMMAND ----------

def _norm(c):
    """Normalised legal name: upper case, punctuation removed, common abbreviations expanded, legal suffixes dropped."""
    s = F.upper(c)
    s = F.regexp_replace(s, r"[^A-Z0-9 ]", " ")
    s = F.regexp_replace(s, r"\bR F\b", "RF")
    for short, full in {"INDL": "INDUSTRIAL", "SVCS": "SERVICES", "SVC": "SERVICES", "HLDGS": "HOLDINGS", "SYS": "SYSTEMS",
                        "PWR": "POWER", "NETWKS": "NETWORKS", "TECH": "TECHNOLOGY"}.items():
        s = F.regexp_replace(s, rf"\b{short}\b", full)
    s = F.regexp_replace(s, r"\b(INC|LLC|CORP|CORPORATION|CO|LP|L P|LTD|HOLDINGS)\b", " ")
    return F.trim(F.regexp_replace(s, r"\s+", " "))


@dp.materialized_view(name=f"{SILVER}legal_entities", comment="EDM legal entities with normalised name used for matching")
@dp.expect_or_fail("entity_id_present", "entity_id IS NOT NULL")
@dp.expect("lei_present", "lei IS NOT NULL")
def silver_legal_entities():
    return (
        spark.read.table(f"{BRONZE}edm_legal_entities")
        .withColumn("name_key", _norm(col("legal_name")))
        .drop("_rescued_data", "_source_file")
    )


@dp.materialized_view(name=f"{SILVER}entity_relationships", comment="Effective-dated sponsor control (valid_to NULL = current)")
@dp.expect("valid_window", "valid_to IS NULL OR valid_to >= valid_from")
def silver_entity_relationships():
    return spark.read.table(f"{BRONZE}edm_entity_relationships").drop("_rescued_data", "_source_file")


@dp.materialized_view(
    name=f"{SILVER}loan_admin_history",
    comment="Bitemporal State Street facility balances. as_of_date = business date; known_from/known_to = when Ironshore knew it",
)
@dp.expect_or_fail("facility_present", "facility_id IS NOT NULL")
@dp.expect("funded_within_commitment", "funded_usd_m <= commitment_usd_m + 0.005")
@dp.expect("delivered_after_business_date", "known_from >= CAST(as_of_date AS TIMESTAMP)")
def silver_loan_admin_history():
    versions = Window.partitionBy("facility_id", "as_of_date")
    return (
        spark.read.table(f"{BRONZE}state_street_loan_admin")
        .withColumn("known_from", col("delivered_at"))
        .withColumn("known_to", F.lead("known_from").over(versions.orderBy("known_from")))
        .withColumn("is_restated", F.count("*").over(versions) > 1)
        .withColumn("is_current_version", col("known_to").isNull())
        .drop("_rescued_data", "_source_file")
    )


@dp.materialized_view(name=f"{SILVER}credit_positions", comment="Charles River IBOR credit positions with issuer key fields")
@dp.expect_or_fail("position_present", "position_id IS NOT NULL")
@dp.expect("issuer_identified", "issuer_lei IS NOT NULL OR cusip IS NOT NULL OR cr_issuer_name IS NOT NULL")
def silver_credit_positions():
    return spark.read.table(f"{BRONZE}charles_river_credit_positions").drop("_rescued_data", "_source_file")


@dp.materialized_view(
    name=f"{SILVER}entity_resolution",
    comment="Every source issuer reference resolved to an EDM entity, with method, evidence and confidence. Similar names with a different LEI are kept apart and listed for review.",
)
@dp.expect("resolved", "entity_id IS NOT NULL")
def silver_entity_resolution():
    ents = spark.read.table(f"{SILVER}legal_entities")
    pos = spark.read.table(f"{SILVER}credit_positions")
    adm = spark.read.table(f"{SILVER}loan_admin_history")

    refs = (
        pos.select(lit("Charles River IBOR").alias("source_system"), col("cr_issuer_name").alias("source_name"),
                   col("issuer_lei").alias("source_lei"), F.substring("cusip", 1, 6).alias("source_cusip6"),
                   F.coalesce("cusip", "loanx_id", "facility_id").alias("source_ref"))
        .unionByName(
            adm.select(lit("State Street loan admin").alias("source_system"), col("borrower_name").alias("source_name"),
                       col("borrower_lei").alias("source_lei"), lit(None).cast("string").alias("source_cusip6"),
                       col("admin_borrower_id").alias("source_ref")))
        .distinct()
        .withColumn("source_key", _norm(col("source_name")))
    )

    e = ents.select("entity_id", "legal_name", "lei", "cusip6", "name_key", "entity_type")
    by_lei = refs.join(e.alias("a"), refs.source_lei == col("a.lei"), "left").select(refs["*"], col("a.entity_id").alias("lei_hit"))
    by_cusip = by_lei.join(e.alias("b"), by_lei.source_cusip6 == col("b.cusip6"), "left").select(by_lei["*"], col("b.entity_id").alias("cusip_hit"))
    by_name = by_cusip.join(e.alias("c"), by_cusip.source_key == col("c.name_key"), "left").select(by_cusip["*"], col("c.entity_id").alias("name_hit"))

    resolved = (
        by_name
        .withColumn("entity_id", F.coalesce("lei_hit", "cusip_hit", "name_hit"))
        .withColumn("match_method", when(col("lei_hit").isNotNull(), "LEI")
                    .when(col("cusip_hit").isNotNull(), "CUSIP issuer prefix")
                    .when(col("name_hit").isNotNull(), "Normalised legal name")
                    .otherwise("Unresolved"))
        .withColumn("match_confidence", when(col("lei_hit").isNotNull(), 1.0).when(col("cusip_hit").isNotNull(), 0.97)
                    .when(col("name_hit").isNotNull(), 0.9).otherwise(0.0))
        .withColumn("match_evidence", when(col("lei_hit").isNotNull(), F.concat(lit("LEI "), col("source_lei")))
                    .when(col("cusip_hit").isNotNull(), F.concat(lit("CUSIP prefix "), col("source_cusip6")))
                    .when(col("name_hit").isNotNull(), F.concat(lit("Name key "), col("source_key")))
                    .otherwise(lit(None)))
        .drop("lei_hit", "cusip_hit", "name_hit")
    )

    # Near-miss evidence: other entities whose name key starts with the same two words but did NOT match.
    words2 = lambda c: F.concat_ws(" ", F.slice(F.split(c, " "), 1, 2))
    near = (
        resolved.alias("r")
        .join(e.alias("n"), (words2(col("r.source_key")) == words2(col("n.name_key"))) & (col("r.entity_id") != col("n.entity_id")), "left")
        .groupBy([col(f"r.{c}") for c in resolved.columns])
        .agg(F.array_sort(F.collect_set(F.when(col("n.entity_id").isNotNull(), F.concat_ws(": ", col("n.entity_id"), col("n.legal_name"))))).alias("similar_not_linked"))
    )
    return near.join(e.select("entity_id", col("legal_name").alias("resolved_legal_name"), col("entity_type").alias("resolved_entity_type")), "entity_id", "left")


@dp.materialized_view(
    name=f"{SILVER}entity_match_review",
    comment=(
        "Review queue for entity resolution: every match that did not come from an LEI (the LEI is authoritative; look-alikes are kept as evidence), "
        "with the EDM steward decision. review_status = Confirmed, Rejected, Pending (steward has it) or Needs decision (never reviewed, or resolution changed since)."
    ),
)
@dp.expect("non_lei_matches_reviewed", "review_status IN ('Confirmed', 'Rejected')")
def silver_entity_match_review():
    er = spark.read.table(f"{SILVER}entity_resolution")
    dec = (
        spark.read.table(f"{BRONZE}edm_entity_match_decisions")
        .select("source_system", "source_ref", "candidate_entity_id", "decision_id", "decision", "reviewer", "decided_at", col("note").alias("decision_note"))
    )
    queue = er.filter(col("match_method") != "LEI")
    j = queue.join(dec, (queue.source_system == dec.source_system) & (queue.source_ref == dec.source_ref), "left").select(queue["*"], dec.candidate_entity_id, dec.decision_id, dec.decision, dec.reviewer, dec.decided_at, dec.decision_note)
    return (
        j.withColumn("review_status", when(col("decision").isNull(), "Needs decision")
                     .when(col("decision") == "Pending", "Pending")
                     .when((col("decision") == "Confirmed") & (col("candidate_entity_id") != col("entity_id")), "Needs decision")
                     .otherwise(col("decision")))
        .withColumn("review_reason", when(col("match_method") == "Unresolved", "No identifier matched")
                    .otherwise(F.concat(lit("Matched by "), F.lower(col("match_method")), lit(", no LEI from source"))))
        .drop("decision")
    )


# COMMAND ----------
# MAGIC %md
# MAGIC ## Gold: exposure, reconciliation, data product

# COMMAND ----------

def _sponsor_for(df, date_col: str):
    """Attach the sponsor in control on date_col (effective-dated)."""
    rel = spark.read.table(f"{SILVER}entity_relationships").filter("relationship_type = 'SPONSOR_CONTROL'")
    ents = spark.read.table(f"{SILVER}legal_entities").select(col("entity_id").alias("_sp_id"), col("short_name").alias("sponsor_name"))
    j = df.join(rel, (df.entity_id == rel.child_entity_id) & (df[date_col] >= rel.valid_from)
                & (rel.valid_to.isNull() | (df[date_col] <= rel.valid_to)), "left")
    return j.join(ents, j.parent_entity_id == ents._sp_id, "left").select(df["*"], col("parent_entity_id").alias("sponsor_entity_id"), "sponsor_name")


@dp.materialized_view(
    name=f"{GOLD}credit_exposure",
    comment=(
        "Total credit exposure data product: one row per public position or private facility per as-of date, current knowledge. "
        "funded_exposure_usd_m = market value for public positions, administrator funded balance for private facilities. "
        "undrawn is reported separately and never added to funded exposure. Owner: Credit Risk Data (Investments)."
    ),
    cluster_by=["as_of_date", "entity_id"],
)
@dp.expect_or_fail("entity_resolved", "entity_id IS NOT NULL")
@dp.expect("sponsor_known_for_borrowers", "entity_type <> 'Borrower' OR sponsor_name IS NOT NULL")
@dp.expect("non_negative_funded", "funded_exposure_usd_m >= 0")
def gold_credit_exposure():
    er = spark.read.table(f"{SILVER}entity_resolution").select("source_system", "source_ref", "entity_id", "match_method", "match_confidence")
    ents = spark.read.table(f"{SILVER}legal_entities").select("entity_id", col("short_name").alias("borrower_name"), "legal_name", "entity_type", "sector", "pm_company_id")
    pos = spark.read.table(f"{SILVER}credit_positions")
    adm = spark.read.table(f"{SILVER}loan_admin_history").filter("is_current_version")

    public = (
        pos.filter("book = 'Public'")
        .join(er.filter("source_system = 'Charles River IBOR'"), F.coalesce(pos.cusip, pos.loanx_id) == er.source_ref, "left")
        .select("as_of_date", "book", "entity_id", "match_method", "match_confidence",
                col("position_id").alias("exposure_id"), col("account_code"), col("account_name"),
                "instrument_type", "seniority", "coupon_desc", "maturity_date", F.coalesce("cusip", "loanx_id").alias("security_id"),
                lit(None).cast("string").alias("facility_id"),
                col("market_value_usd_m").alias("funded_exposure_usd_m"), lit(0.0).alias("undrawn_usd_m"),
                col("par_usd_m"), col("price"),
                lit(None).cast("double").alias("ibor_funded_usd_m"), lit(None).cast("double").alias("admin_funded_usd_m"),
                lit("Not applicable").alias("recon_status"), lit(None).cast("timestamp").alias("admin_delivered_at"),
                lit(False).alias("admin_restated"))
    )

    ibor_priv = pos.filter("book = 'Private'").select("facility_id", "as_of_date", col("funded_usd_m").alias("ibor_funded"), "account_code", "maturity_date", "coupon_desc")
    private = (
        adm.join(er.filter("source_system = 'State Street loan admin'"), adm.admin_borrower_id == er.source_ref, "left")
        .join(ibor_priv, ["facility_id", "as_of_date"], "left")
        .withColumn("recon_diff", F.round(col("ibor_funded") - col("funded_usd_m"), 2))
        .select("as_of_date", lit("Private").alias("book"), "entity_id", "match_method", "match_confidence",
                F.concat_ws("-", lit("SSL"), "facility_id", F.date_format("as_of_date", "yyyyMMdd")).alias("exposure_id"),
                F.coalesce(col("account_code"), F.regexp_replace("fund_code", "SS", "CR")).alias("account_code"),
                col("fund_name").alias("account_name"), col("facility_type").alias("instrument_type"), "seniority",
                "coupon_desc", "maturity_date", lit(None).cast("string").alias("security_id"), "facility_id",
                col("funded_usd_m").alias("funded_exposure_usd_m"), col("undrawn_usd_m"),
                col("commitment_usd_m").alias("par_usd_m"), lit(100.0).alias("price"),
                col("ibor_funded").alias("ibor_funded_usd_m"), col("funded_usd_m").alias("admin_funded_usd_m"),
                when(col("ibor_funded").isNull(), "Missing in IBOR")
                .when(F.abs(col("recon_diff")) < 0.01, "Matched")
                .when(F.abs(col("recon_diff")) < 0.5, "Timing difference")
                .otherwise("Break").alias("recon_status"),
                col("known_from").alias("admin_delivered_at"), col("is_restated").alias("admin_restated"))
    )

    out = public.unionByName(private).join(ents, "entity_id", "left")
    out = _sponsor_for(out, "as_of_date")
    return out.withColumn("commitment_exposure_usd_m", col("funded_exposure_usd_m") + col("undrawn_usd_m")).withColumn(
        "recon_break_usd_m", when(col("recon_status").isin("Break", "Timing difference"), F.round(col("ibor_funded_usd_m") - col("admin_funded_usd_m"), 2)).otherwise(0.0)
    )


@dp.materialized_view(
    name=f"{GOLD}exposure_recon_breaks",
    comment="IBOR (Charles River) vs ABOR (State Street loan admin) funded-balance differences on private facilities, with the Investment Operations owner, review status and resolution",
)
@dp.expect("break_has_owner", "assigned_to IS NOT NULL")
def gold_exposure_recon_breaks():
    breaks = (
        spark.read.table(f"{GOLD}credit_exposure")
        .filter("book = 'Private' AND recon_status <> 'Matched'")
        .select("as_of_date", "facility_id", "borrower_name", "sponsor_name", "account_name", "instrument_type",
                "ibor_funded_usd_m", "admin_funded_usd_m", "recon_break_usd_m", "recon_status", "admin_delivered_at")
    )
    log = spark.read.table(f"{BRONZE}ops_recon_break_reviews").select(
        "facility_id", "as_of_date", "break_id", "opened_at", "assigned_to", "review_status", "resolved_at", "resolution_note")
    out = breaks.join(log, ["facility_id", "as_of_date"], "left")
    # opened_at = when Operations logged the break, else the administrator delivery that revealed it. Age is derived at
    # query time (resolved_at or today minus opened_at) so it never goes stale between pipeline updates.
    return (
        out.withColumn("review_status", F.coalesce("review_status", lit("Unassigned")))
        .withColumn("opened_at", F.coalesce("opened_at", "admin_delivered_at"))
    )


@dp.materialized_view(name=f"{GOLD}exposure_report_register", comment="Published total credit exposure reports, figures as issued")
def gold_exposure_report_register():
    return spark.read.table(f"{BRONZE}reporting_report_register").drop("_rescued_data", "_source_file", "_ingested_at")


@dp.materialized_view(name=f"{GOLD}concentration_limits", comment="Charles River borrower and sponsor funded-exposure limits")
def gold_concentration_limits():
    return spark.read.table(f"{BRONZE}charles_river_concentration_limits").drop("_rescued_data", "_source_file", "_ingested_at")


@dp.materialized_view(name=f"{GOLD}credit_agreement_amendments", comment="Executed amendments; they apply prospectively from effective_for_periods_from")
def gold_credit_agreement_amendments():
    return spark.read.table(f"{BRONZE}edm_credit_agreement_amendments").drop("_rescued_data", "_source_file", "_ingested_at")
