import { ExternalLink } from 'lucide-react'
import { databricksLinks as links, liveStreamDeployed, runtimeConfig } from '@/lib/databricksLinks'

const getResources = () => ({
  sql: {
    label: 'DB SQL',
    href: links.sqlWarehouse,
    color: 'text-blue-400/60',
    bg: 'bg-blue-400/[0.06]',
    border: 'border-blue-400/10',
  },
  pipeline: {
    label: 'Lakeflow SDP',
    href: links.pipeline,
    color: 'text-amber-400/60',
    bg: 'bg-amber-400/[0.06]',
    border: 'border-amber-400/10',
  },
  'model-serving': {
    label: 'Model Serving',
    href: links.modelServing,
    color: 'text-purple-400/60',
    bg: 'bg-purple-400/[0.06]',
    border: 'border-purple-400/10',
  },
  genie: {
    label: 'Genie One',
    href: links.genie,
    color: 'text-emerald-400/60',
    bg: 'bg-emerald-400/[0.06]',
    border: 'border-emerald-400/10',
  },
  dashboard: {
    label: 'AI/BI dashboard',
    href: links.dashboard,
    color: 'text-rose-400/60',
    bg: 'bg-rose-400/[0.06]',
    border: 'border-rose-400/10',
  },
  volume: {
    label: 'UC Volume',
    href: links.volumeRoot,
    color: 'text-slate-400/60',
    bg: 'bg-slate-400/[0.06]',
    border: 'border-slate-400/10',
  },
  'batch-scoring': {
    label: 'Batch Scoring Job',
    href: links.batchScoringJob,
    color: 'text-emerald-400/60',
    bg: 'bg-emerald-400/[0.06]',
    border: 'border-emerald-400/10',
  },
  'quant-analytics': {
    label: 'Stress Analytics Job',
    href: links.quantAnalyticsJob,
    color: 'text-amber-400/60',
    bg: 'bg-amber-400/[0.06]',
    border: 'border-amber-400/10',
  },
  'live-pipeline': {
    label: 'Zerobus feed job',
    href: links.liveFeedJob,
    color: 'text-emerald-400/60',
    bg: 'bg-emerald-400/[0.06]',
    border: 'border-emerald-400/10',
  },
  lakebase: {
    label: 'Lakebase',
    href: links.lakebase,
    color: 'text-sky-400/60',
    bg: 'bg-sky-400/[0.06]',
    border: 'border-sky-400/10',
  },
  'vendor-feeds-job': {
    label: 'Vendor Feeds Job',
    href: links.vendorFeedsJob,
    color: 'text-emerald-400/60',
    bg: 'bg-emerald-400/[0.06]',
    border: 'border-emerald-400/10',
  },
  'gold-covenants': {
    label: 'Gold Table',
    href: links.goldCovenants,
    color: 'text-teal-400/60',
    bg: 'bg-teal-400/[0.06]',
    border: 'border-teal-400/10',
  },
  'covenant-metrics': {
    label: 'Metric view: covenant_metrics',
    href: links.covenantMetrics,
    color: 'text-teal-400/60',
    bg: 'bg-teal-400/[0.06]',
    border: 'border-teal-400/10',
  },
  'portfolio-metrics': {
    label: 'Metric view: portfolio_metrics',
    href: links.portfolioMetrics,
    color: 'text-teal-400/60',
    bg: 'bg-teal-400/[0.06]',
    border: 'border-teal-400/10',
  },
  'fund-metrics': {
    label: 'Metric view: fund_metrics',
    href: links.fundMetrics,
    color: 'text-teal-400/60',
    bg: 'bg-teal-400/[0.06]',
    border: 'border-teal-400/10',
  },
} as const)

type ResourceType = keyof ReturnType<typeof getResources>

export default function ResourceBadge({ type }: { type: ResourceType }) {
  const r = getResources()[type]
  const configured: Partial<Record<ResourceType, boolean>> = {
    sql: Boolean(runtimeConfig.warehouse_id),
    pipeline: Boolean(runtimeConfig.pipeline_id),
    'model-serving': Boolean(runtimeConfig.model_serving_endpoint),
    dashboard: Boolean(runtimeConfig.dashboard_id),
    'batch-scoring': Boolean(runtimeConfig.jobs?.batch_scoring),
    'quant-analytics': Boolean(runtimeConfig.jobs?.quant_analytics),
    'vendor-feeds-job': Boolean(runtimeConfig.jobs?.vendor_feeds),
    'live-pipeline': liveStreamDeployed(),
    lakebase: liveStreamDeployed(),
  }
  // A resource that is not configured in this deployment is not shown.
  if (configured[type] === false) return null
  return (
    <a
      href={r.href}
      target="_blank"
      rel="noopener noreferrer"
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-medium tracking-wide transition-opacity hover:opacity-100 opacity-50 ${r.color} ${r.bg} ${r.border}`}
    >
      {r.label}
      <ExternalLink className="h-2.5 w-2.5" />
    </a>
  )
}

export function ResourceRow({ types }: { types: ResourceType[] }) {
  return (
    <div className="flex items-center gap-1.5">
      {types.map((t) => (
        <ResourceBadge key={t} type={t} />
      ))}
    </div>
  )
}
