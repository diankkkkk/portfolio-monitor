# Databricks notebook source
# MAGIC %md
# MAGIC # Covenant pressure model: training
# MAGIC
# MAGIC **Question the model answers:** will this borrower have a covenant in breach, or within 10 percent of its
# MAGIC limit, next quarter?
# MAGIC
# MAGIC **Label:** `covenant_pressure_next_quarter` in `bank_pmt.portfolio_monitor.ml_credit_risk_features`. It is derived
# MAGIC in the pipeline from covenant tests, not set by hand.
# MAGIC
# MAGIC **Model:** regularised logistic regression on ratio and trend features. The panel is small (14 borrowers,
# MAGIC 16 quarters, about a dozen positive labels), so a linear model is the defensible choice and every coefficient
# MAGIC can be read.
# MAGIC
# MAGIC **Validation:** walk forward, out of time. For each test quarter the model is fitted only on earlier quarters.
# MAGIC Results are reported next to a simple rule (the borrower is already under covenant pressure this quarter), so
# MAGIC the lift over that rule is visible.
# MAGIC
# MAGIC **Limits:** the data is synthetic. The score is a demonstration of the MLflow, Unity Catalog and Model Serving
# MAGIC workflow. It is not a probability of default and it is not calibrated.

# COMMAND ----------

# DBTITLE 1,Setup
import mlflow
import numpy as np
import pandas as pd
import sklearn
import matplotlib.pyplot as plt
from mlflow.models.signature import ModelSignature
from mlflow.types.schema import ColSpec, Schema
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

CATALOG = "bank_pmt"
ML = f"{CATALOG}.portfolio_monitor.ml_"
FEATURE_TABLE = f"{ML}credit_risk_features"
MODEL_NAME = f"{ML}covenant_pressure_model"
METRICS_TABLE = f"{ML}credit_risk_model_metrics"
IMPORTANCE_TABLE = f"{ML}credit_risk_feature_importance"

LABEL = "covenant_pressure_next_quarter"
LABEL_DEFINITION = (
    "1 when the borrower has a covenant in breach or within 10 percent of its limit in the following quarter "
    "(status Watch or Action Required), else 0"
)
RED, YELLOW = 0.40, 0.15  # score bands; RED is also the flag threshold used in validation
MIN_TRAIN_POSITIVES = 2

# Ratio and trend features only. Absolute size (revenue, EBITDA, cash flow in USD) and customer concentration are
# left out: in a 14 borrower panel they are constant per borrower and would let the model memorise the name.
FEATURES = [
    "revenue_growth_yoy", "revenue_growth_qoq", "ebitda_margin", "leverage", "net_leverage",
    "interest_coverage", "dscr", "capex_as_pct_revenue", "ebitda_vs_underwriting_pct",
    "leverage_delta_qoq", "margin_delta_qoq", "interest_coverage_delta_qoq", "dscr_delta_qoq",
    "margin_rolling_4q_avg", "leverage_rolling_4q_avg", "interest_coverage_rolling_4q_avg", "dscr_rolling_4q_avg",
    "leverage_vs_rolling_avg", "margin_vs_rolling_avg",
    "consecutive_leverage_increases", "consecutive_margin_declines", "consecutive_dscr_declines",
    "revenue_growth_volatility_4q",
    "min_covenant_headroom_pct", "covenants_near_breach", "covenant_breach_count", "has_cure_right",
    "high_leverage_flag", "low_coverage_flag", "low_dscr_flag", "margin_decline_flag",
]

mlflow.set_registry_uri("databricks-uc")
_user = spark.sql("SELECT current_user()").first()[0]
experiment = mlflow.set_experiment(f"/Users/{_user}/ironshore_portfolio_covenant_pressure")
print(f"Feature table: {FEATURE_TABLE}\nModel: {MODEL_NAME}\nExperiment: {experiment.name}")

# COMMAND ----------

# DBTITLE 1,Load the feature table
df = spark.table(FEATURE_TABLE).toPandas()
df["quarter_end_date"] = pd.to_datetime(df["quarter_end_date"])
for c in FEATURES:
    df[c] = pd.to_numeric(df[c], errors="coerce").astype("float64")
df = df.sort_values(["quarter_end_date", "company_id"]).reset_index(drop=True)

labelled = df[df[LABEL].notna()].copy()
labelled[LABEL] = labelled[LABEL].astype(int)
unlabelled_quarters = sorted(df.loc[df[LABEL].isna(), "quarter"].unique())

print(f"Rows: {len(df)}; labelled: {len(labelled)}; positives: {int(labelled[LABEL].sum())}")
print(f"Quarters without a label yet (no following quarter): {unlabelled_quarters}")
print("\nPositive labels by quarter:")
print(labelled.groupby("quarter_end_date")[LABEL].agg(["sum", "count"]).to_string())

# COMMAND ----------

# DBTITLE 1,Walk-forward validation (out of time)
def new_pipeline():
    # Missing trend values (a borrower's first quarter has no prior quarter) are set to 0, meaning no change.
    return make_pipeline(
        SimpleImputer(strategy="constant", fill_value=0.0),
        StandardScaler(),
        LogisticRegression(C=0.3, class_weight="balanced", max_iter=5000),
    )


folds = []
for quarter_end in sorted(labelled["quarter_end_date"].unique()):
    train = labelled[labelled["quarter_end_date"] < quarter_end]
    test = labelled[labelled["quarter_end_date"] == quarter_end]
    if train[LABEL].sum() < MIN_TRAIN_POSITIVES:
        continue  # not enough history to fit
    fitted = new_pipeline().fit(train[FEATURES], train[LABEL])
    folds.append(test.assign(score=fitted.predict_proba(test[FEATURES])[:, 1]))

oot = pd.concat(folds, ignore_index=True)
oot["flagged"] = oot["score"] >= RED
oot["already_under_pressure"] = oot["current_status"].isin(["Watch", "Action Required"])
positives = oot[oot[LABEL] == 1]
onsets = positives[~positives["already_under_pressure"]]  # borrower was On Track when scored


def precision_recall(flag_col):
    flagged = oot[oot[flag_col]]
    precision = float(flagged[LABEL].mean()) if len(flagged) else None
    recall = float(positives[flag_col].mean()) if len(positives) else None
    return precision, recall


test_precision, test_recall = precision_recall("flagged")
baseline_precision, baseline_recall = precision_recall("already_under_pressure")
both_classes = oot[LABEL].nunique() == 2
test_auc = float(roc_auc_score(oot[LABEL], oot["score"])) if both_classes else None
test_ap = float(average_precision_score(oot[LABEL], oot["score"])) if both_classes else None

test_quarters = oot.sort_values("quarter_end_date")["quarter"].unique()
print(f"Test window: {test_quarters[0]} to {test_quarters[-1]} ({len(test_quarters)} quarters)")
print(f"Test rows: {len(oot)}; positives: {len(positives)} from {positives['company_id'].nunique()} borrowers")
print(f"Model, flag at score >= {RED}: precision {test_precision}, recall {test_recall}, AUC {test_auc}, average precision {test_ap}")
print(f"Rule, already under covenant pressure this quarter: precision {baseline_precision}, recall {baseline_recall}")
print(f"Onsets (borrower was On Track when scored): {len(onsets)}; flagged by the model: {int(onsets['flagged'].sum())}")
print("\nPositives and their out-of-time scores:")
print(positives[["company_name", "quarter", "current_status", "score", "flagged"]].to_string(index=False))
print("\nFlagged but did not come under pressure:")
print(oot[oot["flagged"] & (oot[LABEL] == 0)][["company_name", "quarter", "current_status", "score"]].to_string(index=False))

# COMMAND ----------

# DBTITLE 1,Fit the champion on all labelled quarters and register it
class CovenantPressureModel(mlflow.pyfunc.PythonModel):
    """Feature vector in, score and band out. Batch scoring and Model Serving both call this.

    The model signature requires every level feature. Only the change features that do not exist in a
    borrower's first quarter may be omitted or null; the fitted pipeline treats those as no change,
    exactly as it did in training. A request that leaves out a required feature is rejected.
    """

    def __init__(self, pipeline, feature_columns, red, yellow):
        self.pipeline = pipeline
        self.feature_columns = feature_columns
        self.red = red
        self.yellow = yellow

    def predict(self, context, model_input, params=None):
        import numpy as np
        import pandas as pd

        X = model_input.reindex(columns=self.feature_columns).astype("float64")
        score = self.pipeline.predict_proba(X)[:, 1]
        band = np.where(score >= self.red, "Red", np.where(score >= self.yellow, "Yellow", "Green"))
        return pd.DataFrame({"risk_probability": score, "risk_band": band})


champion = new_pipeline().fit(labelled[FEATURES], labelled[LABEL])
wrapped = CovenantPressureModel(champion, FEATURES, RED, YELLOW)
# Optional inputs: features that are null somewhere in the feature table (first-quarter changes). All others are required.
OPTIONAL_FEATURES = [c for c in FEATURES if df[c].isna().any()]
print(f"Optional features ({len(OPTIONAL_FEATURES)}): {OPTIONAL_FEATURES}")
signature = ModelSignature(
    inputs=Schema([ColSpec("double", c, required=c not in OPTIONAL_FEATURES) for c in FEATURES]),
    outputs=Schema([ColSpec("double", "risk_probability"), ColSpec("string", "risk_band")]),
)
input_example = labelled[FEATURES].fillna(0.0).head(2)

# Contribution of each feature to the log-odds: coefficient times standardised value.
imputer, scaler, logit = champion.named_steps.values()
standardised = scaler.transform(imputer.transform(labelled[FEATURES]))
importance = (
    pd.DataFrame({
        "feature": FEATURES,
        "coefficient": logit.coef_[0],
        "mean_abs_contribution": np.abs(standardised * logit.coef_[0]).mean(axis=0),
    })
    .sort_values("mean_abs_contribution", ascending=False)
    .reset_index(drop=True)
)
importance["importance_rank"] = importance.index + 1

training_quarters = labelled.sort_values("quarter_end_date")["quarter"].unique()
# How concentrated the positive labels are. With a small panel, most positives can come from one borrower;
# the model card states this so the validation numbers are read with that in mind.
positives_by_borrower = labelled.loc[labelled[LABEL] == 1, "company_id"].value_counts()
test_positives_by_borrower = positives["company_id"].value_counts()
metrics = {
    "labelled_rows": len(labelled),
    "labelled_positives": int(labelled[LABEL].sum()),
    "positive_borrowers": int(len(positives_by_borrower)),
    "positives_from_largest_borrower": int(positives_by_borrower.iloc[0]) if len(positives_by_borrower) else 0,
    "test_quarter_count": int(len(test_quarters)),
    "test_positive_borrowers": int(len(test_positives_by_borrower)),
    "test_positives_from_largest_borrower": int(test_positives_by_borrower.iloc[0]) if len(test_positives_by_borrower) else 0,
    "n_features": len(FEATURES),
    "test_rows": len(oot),
    "test_positives": len(positives),
    "test_onsets": len(onsets),
    "test_onsets_flagged": int(onsets["flagged"].sum()),
}
optional = {
    "test_auc": test_auc, "test_average_precision": test_ap,
    "test_precision": test_precision, "test_recall": test_recall,
    "baseline_precision": baseline_precision, "baseline_recall": baseline_recall,
}

with mlflow.start_run(run_name="covenant_pressure_logistic") as run:
    mlflow.log_params({
        "algorithm": "LogisticRegression", "C": 0.3, "class_weight": "balanced",
        "label": LABEL, "validation": "walk-forward, out of time", "flag_threshold": RED,
        "training_quarters": f"{training_quarters[0]} to {training_quarters[-1]}",
        "test_quarters": f"{test_quarters[0]} to {test_quarters[-1]}",
    })
    mlflow.log_metrics({**metrics, **{k: v for k, v in optional.items() if v is not None}})
    mlflow.log_table(oot[["company_id", "company_name", "quarter", "current_status", LABEL, "score", "flagged"]],
                     "out_of_time_scores.json")
    mlflow.log_table(importance, "feature_contributions.json")

    fig, ax = plt.subplots(figsize=(8, 6))
    top = importance.head(12).iloc[::-1]
    ax.barh(top["feature"], top["coefficient"], color=np.where(top["coefficient"] >= 0, "#b45309", "#0f766e"))
    ax.set_title("Standardised coefficients, top 12 by contribution")
    ax.axvline(0, color="grey", linewidth=0.8)
    plt.tight_layout()
    mlflow.log_figure(fig, "coefficients.png")
    plt.close(fig)

    mlflow.pyfunc.log_model(
        artifact_path="model",
        python_model=wrapped,
        signature=signature,
        input_example=input_example,
        pip_requirements=[
            f"scikit-learn=={sklearn.__version__}", f"pandas=={pd.__version__}", f"numpy=={np.__version__}",
        ],
        registered_model_name=MODEL_NAME,
    )
    RUN_ID = run.info.run_id

client = mlflow.MlflowClient()
MODEL_VERSION = max(int(v.version) for v in client.search_model_versions(f"name='{MODEL_NAME}'") if v.run_id == RUN_ID)
client.set_registered_model_alias(MODEL_NAME, "champion", MODEL_VERSION)
client.update_registered_model(
    MODEL_NAME,
    description=(
        "Scores whether a borrower will have a covenant in breach or within 10 percent of its limit next quarter. "
        "Logistic regression on ratio and trend features from portfolio_monitor.ml_credit_risk_features. "
        "Trained on synthetic data to demonstrate the workflow; not a probability of default and not calibrated."
    ),
)
print(f"Registered {MODEL_NAME} version {MODEL_VERSION} as champion (run {RUN_ID})")

# COMMAND ----------

# DBTITLE 1,Publish the model card tables
card = pd.DataFrame([{
    "model_name": MODEL_NAME,
    "model_version": MODEL_VERSION,
    "algorithm": "Logistic regression (L2, balanced class weights)",
    "mlflow_run_id": RUN_ID,
    "mlflow_experiment_id": experiment.experiment_id,
    "trained_at": pd.Timestamp.now(tz="UTC"),
    "label_definition": LABEL_DEFINITION,
    "validation_method": "Walk forward, out of time: each test quarter is scored by a model fitted on earlier quarters only",
    "training_quarters": f"{training_quarters[0]} to {training_quarters[-1]}",
    "out_of_sample_quarters": ", ".join(unlabelled_quarters),
    "test_quarters": f"{test_quarters[0]} to {test_quarters[-1]}",
    "flag_threshold": RED,
    "baseline_rule": "Borrower is already under covenant pressure this quarter (Watch or Action Required)",
    **metrics,
    **optional,
}])
card_schema = (
    "model_name STRING, model_version INT, algorithm STRING, mlflow_run_id STRING, mlflow_experiment_id STRING, "
    "trained_at TIMESTAMP, label_definition STRING, validation_method STRING, training_quarters STRING, "
    "out_of_sample_quarters STRING, test_quarters STRING, flag_threshold DOUBLE, baseline_rule STRING, "
    "labelled_rows INT, labelled_positives INT, n_features INT, test_rows INT, test_positives INT, "
    "test_onsets INT, test_onsets_flagged INT, test_auc DOUBLE, test_average_precision DOUBLE, "
    "test_precision DOUBLE, test_recall DOUBLE, baseline_precision DOUBLE, baseline_recall DOUBLE, "
    "positive_borrowers INT, positives_from_largest_borrower INT, test_quarter_count INT, "
    "test_positive_borrowers INT, test_positives_from_largest_borrower INT"
)
card = card.astype(object).where(card.notna(), None)
(spark.createDataFrame(card.to_dict("records"), schema=card_schema)
 .write.mode("append").option("mergeSchema", "true").saveAsTable(METRICS_TABLE))

importance.insert(0, "model_version", MODEL_VERSION)
spark.createDataFrame(
    importance,
    schema="model_version INT, feature STRING, coefficient DOUBLE, mean_abs_contribution DOUBLE, importance_rank INT",
).write.mode("append").saveAsTable(IMPORTANCE_TABLE)

spark.sql(f"COMMENT ON TABLE {METRICS_TABLE} IS 'Model card for the covenant pressure model: one row per registered version with its label, validation method and out-of-time results next to a simple rule'")
spark.sql(f"COMMENT ON TABLE {IMPORTANCE_TABLE} IS 'Standardised coefficients and mean absolute contribution to the log-odds per feature, per model version'")

display(spark.table(METRICS_TABLE).orderBy("model_version", ascending=False).limit(1))
display(spark.table(IMPORTANCE_TABLE).filter(f"model_version = {MODEL_VERSION}").orderBy("importance_rank").limit(12))

# COMMAND ----------

# DBTITLE 1,Latest quarter, scored by the champion (out of sample)
latest = df[df["quarter"].isin(unlabelled_quarters)].copy()
scored = pd.concat([latest[["company_name", "quarter", "current_status"]].reset_index(drop=True),
                    wrapped.predict(None, latest[FEATURES])], axis=1)
print(scored.sort_values("risk_probability", ascending=False).to_string(index=False))
