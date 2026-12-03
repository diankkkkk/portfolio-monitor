export interface RuntimeConfig {
  app_name?: string
  host?: string
  warehouse_id?: string
  catalog?: string
  schema?: string
  jobs?: Record<string, number | string>
  alerts?: Record<string, string>
  pipeline_id?: string
  ai_pipeline_id?: string
  model_serving_endpoint?: string
  genie_one?: boolean
  metric_views?: string[]
  dashboard_id?: string
  capabilities?: Record<string, boolean>
  /** Vendor Data Feed intraday stream: the feed job, the record pipeline and the Lakebase project of the live tape. */
  feed_job_id?: string
  record_pipeline_id?: string
  lakebase_project?: string
  [key: string]: unknown
}

export let runtimeConfig: RuntimeConfig = {}

const enc = encodeURIComponent
const host = () => String(runtimeConfig.host ?? '').replace(/\/$/, '')
const url = (path: string) => `${host()}${path}`
const catalog = () => runtimeConfig.catalog ?? 'bank_pmt'
/** Every demo object lives in one Unity Catalog schema; the layer is a table-name prefix (gold_, silver_, ml_, ...). */
const schema = () => String(runtimeConfig.schema ?? 'portfolio_monitor')
const explore = (object: string) => url(`/explore/data/${enc(catalog())}/${enc(schema())}/${enc(object)}`)
const table = (layer: string, name: string) => explore(`${layer}_${name}`)
const volume = (name: string) => url(`/explore/data/volumes/${enc(catalog())}/${enc(schema())}/${enc(name)}`)
/** Unity Catalog volume that holds the quarterly lender packages (PDFs). */
const DOCUMENT_VOLUME = 'doc_intel_quarterly_packages'
const job = (key: string) => (runtimeConfig.jobs?.[key] ? url(`/jobs/${enc(String(runtimeConfig.jobs[key]))}`) : url('/jobs'))

/** Ids of the intraday stream's feed job and record pipeline; empty where the stream is not deployed. */
export const vendorStream = () => ({
  feed: runtimeConfig.feed_job_id ?? '',
  record: runtimeConfig.record_pipeline_id ?? '',
})

/** False where the intraday stream (Zerobus feed job, Lakebase) is not deployed. */
export const liveStreamDeployed = () => runtimeConfig.capabilities?.live_stream === true

export const databricksLinks = {
  get liveFeedJob() { return vendorStream().feed ? url(`/jobs/${enc(vendorStream().feed)}`) : url('/jobs') },
  get recordPipeline() { return vendorStream().record ? url(`/pipelines/${enc(vendorStream().record)}`) : url('/pipelines') },
  get lakebase() { return url(`/lakebase/projects/${enc(runtimeConfig.lakebase_project ?? 'ironshore-vendor-feeds-live')}`) },
  get sqlAlerts() { return url('/sql/alerts') },
  get workspace() { return host() || '/' },
  get pipeline() { return runtimeConfig.pipeline_id ? url(`/pipelines/${enc(runtimeConfig.pipeline_id)}`) : url('/pipelines') },
  get aiPipeline() { return runtimeConfig.ai_pipeline_id ? url(`/pipelines/${enc(runtimeConfig.ai_pipeline_id)}`) : url('/pipelines') },
  get modelServing() { return runtimeConfig.model_serving_endpoint ? url(`/ml/endpoints/${enc(runtimeConfig.model_serving_endpoint)}`) : url('/ml/endpoints') },
  /** Genie One spans every Genie space the user can access. */
  get genie() { return url('/one') },
  get dashboard() { return runtimeConfig.dashboard_id ? url(`/sql/dashboardsv3/${enc(runtimeConfig.dashboard_id)}/published`) : url('/sql/dashboards') },
  get sqlWarehouse() { return runtimeConfig.warehouse_id ? url(`/sql/warehouses/${enc(runtimeConfig.warehouse_id)}`) : url('/sql/warehouses') },
  /** Catalog Explorer page of the volume that holds the quarterly lender packages. */
  get volumeRoot() { return volume(DOCUMENT_VOLUME) },
  /** The /Volumes path of that volume, as SQL and the Files API address it. */
  get volumePath() { return `/Volumes/${catalog()}/${schema()}/${DOCUMENT_VOLUME}` },
  /** Published AI/BI dashboard on the governed metric views; null when none is configured. */
  get publishedDashboard() { return runtimeConfig.dashboard_id ? url(`/sql/dashboardsv3/${enc(runtimeConfig.dashboard_id)}/published`) : null },
  /** Catalog Explorer page of a governed metric view in the gold schema. */
  metricView: (name: string) => table('gold', name),
  /** Catalog Explorer page of the demo schema. */
  get schema() { return url(`/explore/data/${enc(catalog())}/${enc(schema())}`) },
  /** Catalog Explorer page of a Vendor Data Feed table (vf_<layer>_<name>). */
  feedTable: (layer: string, name: string) => explore(`vf_${layer}_${name}`),
  /** Catalog Explorer page of a volume in the demo schema. */
  volume,
  /** Legacy data warehouse snapshot tables (legacy_<name>). */
  legacyTable: (name: string) => explore(`legacy_${name}`),
  /** An MLflow run; falls back to the experiments list. */
  mlflowRun: (experimentId?: string | null, runId?: string | null) =>
    experimentId && runId ? url(`/ml/experiments/${enc(experimentId)}/runs/${enc(runId)}`) : url('/ml/experiments'),
  get batchScoringJob() { return job('batch_scoring') },
  get quantAnalyticsJob() { return job('quant_analytics') },
  get vendorFeedsJob() { return job('vendor_feeds') },
  get goldCovenants() { return table('gold', 'covenant_compliance') },
  get covenantMetrics() { return table('gold', 'covenant_metrics') },
  get portfolioMetrics() { return table('gold', 'portfolio_metrics') },
  get fundMetrics() { return table('gold', 'fund_metrics') },
  /** Catalog Explorer link for a table by layer prefix (bronze, silver, gold, ml). */
  table,
  /** Catalog Explorer page of any asset on the data catalog tab: table, view, volume, function or model. */
  asset: (kind: string, schema: string, name: string) => {
    const section = kind === 'VOLUME' ? 'volumes/' : kind === 'FUNCTION' ? 'functions/' : kind === 'MODEL' ? 'models/' : ''
    return url(`/explore/data/${section}${enc(runtimeConfig.catalog ?? 'bank_pmt')}/${enc(schema)}/${enc(name)}`)
  },
  /** Unity Catalog lineage graph for a table: upstream sources and downstream consumers. */
  lineage: (layer: string, name: string) => `${table(layer, name)}?activeTab=lineage`,
  /** A SQL alert by its runtime-config key; falls back to the alerts list. */
  alert: (key: string) => (runtimeConfig.alerts?.[key] ? url(`/sql/alerts-v2/${enc(runtimeConfig.alerts[key])}`) : url('/sql/alerts')),
  /** Databricks Apps page for an app in this workspace. */
  app: (name: string) => url(`/apps/${enc(name)}`),
  get goldScorecard() { return table('gold', 'portfolio_health_scorecard') },
  get goldPortfolioKpis() { return table('gold', 'portfolio_kpis_quarterly') },
  get goldFundPerformance() { return table('gold', 'fund_performance') },
  get goldClientAccounts() { return table('gold', 'client_accounts') },
}

export async function loadRuntimeConfig(): Promise<void> {
  const res = await fetch('/api/config')
  if (!res.ok) throw new Error(`Deployment configuration could not be loaded (${res.status})`)
  runtimeConfig = await res.json()
  if (!runtimeConfig.host || !runtimeConfig.catalog) {
    throw new Error('Deployment configuration is missing its workspace or catalog')
  }
}
