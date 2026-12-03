# Databricks notebook source
# MAGIC %md
# MAGIC # Covenant pressure model: batch scoring
# MAGIC
# MAGIC Scores every borrower for a quarter with the champion model and writes
# MAGIC `bank_pmt.portfolio_monitor.ml_credit_risk_predictions`.
# MAGIC
# MAGIC **Parameter:** `quarter`, for example `Q1 2026`, or `ALL` to rescore every quarter (use after a retrain).
# MAGIC
# MAGIC Scores are demonstration scores on synthetic data. Quarters that were used to train the champion are scored
# MAGIC in sample and are marked `in_training_sample`.

# COMMAND ----------

# DBTITLE 1,Parameters
import re

dbutils.widgets.text("quarter", "Q1 2026", "Scoring quarter")
quarter = dbutils.widgets.get("quarter").strip() or "ALL"
if quarter != "ALL" and not re.fullmatch(r"Q[1-4] \d{4}", quarter):
    raise ValueError(f"quarter must look like 'Q1 2026' or be ALL, got {quarter!r}")
print(f"Scoring quarter: {quarter}")

# COMMAND ----------

# DBTITLE 1,Load the champion and the features
import mlflow
import pandas as pd
from pyspark.sql import functions as F

CATALOG = "bank_pmt"
ML = f"{CATALOG}.portfolio_monitor.ml_"
MODEL_NAME = f"{ML}covenant_pressure_model"
MODEL_URI = f"models:/{MODEL_NAME}@champion"
FEATURE_TABLE = f"{ML}credit_risk_features"
PREDICTIONS_TABLE = f"{ML}credit_risk_predictions"
LABEL = "covenant_pressure_next_quarter"

mlflow.set_registry_uri("databricks-uc")
model = mlflow.pyfunc.load_model(MODEL_URI)
feature_columns = model.metadata.get_input_schema().input_names()
model_version = int(mlflow.MlflowClient().get_model_version_by_alias(MODEL_NAME, "champion").version)
print(f"Model: {MODEL_URI} (version {model_version}), {len(feature_columns)} features")

source = spark.table(FEATURE_TABLE)
if quarter != "ALL":
    source = source.filter(F.col("quarter") == quarter)
features = source.toPandas()
if features.empty:
    dbutils.notebook.exit(f"No feature rows for {quarter}")
for c in feature_columns:
    features[c] = pd.to_numeric(features[c], errors="coerce").astype("float64")

# COMMAND ----------

# DBTITLE 1,Score
scores = model.predict(features[feature_columns])
results = features[["company_id", "company_name", "quarter", "quarter_end_date", "sector", "fund_name", "current_status"]].copy()
results["risk_score"] = scores["risk_probability"].to_numpy()
results["risk_band"] = scores["risk_band"].to_numpy()
results["risk_rank"] = results.groupby("quarter")["risk_score"].rank(method="first", ascending=False).astype(int)
results["model_version"] = model_version
results["model_uri"] = MODEL_URI
results["scored_at"] = pd.Timestamp.now(tz="UTC")
# A quarter with a label was available to training, so its score is in sample.
results["in_training_sample"] = features[LABEL].notna().to_numpy()

print(results.sort_values(["quarter_end_date", "risk_rank"]).tail(14)[
    ["quarter", "risk_rank", "company_name", "current_status", "risk_score", "risk_band", "in_training_sample"]
].to_string(index=False))

# COMMAND ----------

# DBTITLE 1,Write predictions
schema = (
    "company_id STRING, company_name STRING, quarter STRING, quarter_end_date DATE, sector STRING, fund_name STRING, "
    "current_status STRING, risk_score DOUBLE, risk_band STRING, risk_rank INT, model_version INT, model_uri STRING, "
    "scored_at TIMESTAMP, in_training_sample BOOLEAN"
)
spark.sql(f"CREATE TABLE IF NOT EXISTS {PREDICTIONS_TABLE} ({schema})")
if "in_training_sample" not in spark.table(PREDICTIONS_TABLE).columns:
    spark.sql(f"ALTER TABLE {PREDICTIONS_TABLE} ADD COLUMNS (in_training_sample BOOLEAN)")
spark.sql(
    f"COMMENT ON TABLE {PREDICTIONS_TABLE} IS 'Covenant pressure model scores per borrower and quarter. "
    "Demonstration scores on synthetic data: not a probability of default, not calibrated. "
    "in_training_sample marks quarters the champion was trained on'"
)

results["quarter_end_date"] = pd.to_datetime(results["quarter_end_date"]).dt.date
spark.createDataFrame(results, schema=schema).createOrReplaceTempView("new_predictions")
spark.sql(f"""
    MERGE INTO {PREDICTIONS_TABLE} AS t
    USING new_predictions AS s
    ON t.company_id = s.company_id AND t.quarter = s.quarter
    WHEN MATCHED THEN UPDATE SET *
    WHEN NOT MATCHED THEN INSERT *
""")

summary = spark.sql(f"""
    SELECT model_version, count(DISTINCT quarter) AS quarters, count(*) AS rows_scored,
           sum(CASE WHEN in_training_sample THEN 0 ELSE 1 END) AS out_of_sample_rows
    FROM {PREDICTIONS_TABLE} GROUP BY model_version ORDER BY model_version
""")
display(summary)
