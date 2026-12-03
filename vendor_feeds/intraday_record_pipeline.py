"""Record path: Delta bronze (written by Zerobus Ingest) -> silver, the durable intraday record (seconds of latency).

  vf_bronze_intraday_raw   every message the simulated feed handlers sent (live_feed_job.py), landed by Zerobus
                           Ingest. Created by setup/live_stream.py, not by this pipeline (Zerobus writes to an existing
                           managed table). Append-only. The data is simulated, so it is not a regulatory record.
  vf_silver_intraday_ticks enriched with enrich(), the same formulas the job used for the Lakebase row, so a row here
                           equals the Lakebase row for the same seq. Feeds history, breach analytics and challenges.

A triggered micro-batch pipeline that the app runs every 30 s while the stream is live; each update reads the bronze
rows that arrived since its checkpoint. The silver table sets
pipelines.reset.allowed=false, so a full refresh of this pipeline cannot truncate the record.
Expectations are warn-only: rows are kept and the counts go to the pipeline event log.
"""

from pyspark import pipelines as dp
from pyspark.sql import functions as F

from vendor_feed_common import enrich, universe

CAT = spark.conf.get("ironshore.live.catalog", "bank_pmt")
B = f"{CAT}.portfolio_monitor.vf_bronze_"
S = f"{CAT}.portfolio_monitor.vf_silver_"


@dp.table(
    name=f"{S}intraday_ticks",
    comment="Intraday vendor ticks, enriched (model fair value, tolerance, breach). Same rows as Lakebase live.ticks",
    cluster_by=["asof_date", "vendor", "security_id"],
    table_properties={"pipelines.reset.allowed": "false"},
)
@dp.expect("parsed", "seq IS NOT NULL AND price IS NOT NULL")
@dp.expect("keys_not_null", "security_id IS NOT NULL AND vendor IS NOT NULL")
@dp.expect("clocks_not_null", "asof_ts IS NOT NULL AND event_ts IS NOT NULL")
@dp.expect("fair_value_not_null", "consensus IS NOT NULL")
# Market factors (MKT) and exchange trades (EXCH) carry no breach rule; every evaluated mark and TRACE print needs a tolerance.
@dp.expect("tolerance_present", "vendor IN ('MKT', 'EXCH') OR tolerance > 0")
# Counts ICE, BVAL and round-lot TRACE rows outside tolerance of model fair value: the same rule as the breach flag.
@dp.expect("within_tolerance", "NOT breach")
def intraday_ticks():
    ref = universe(spark)
    return (
        enrich(spark.readStream.table(f"{B}intraday_raw"), ref)
        .withColumn("asof_date", F.to_date("asof_ts"))
        .withColumn("ingested_at", F.current_timestamp())
    )
