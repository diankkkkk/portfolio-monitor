import { useState } from 'react'
import { databricksLinks as links } from '@/lib/databricksLinks'
import {
  ExternalLink,
  ShieldCheck,
  AlertTriangle,
  MessageSquareText,
  FileText,
  TrendingUp,
  TrendingDown,
  X,
} from 'lucide-react'
import {
  ResponsiveContainer,
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ReferenceLine,
  BarChart,
  Bar,
  Cell,
} from 'recharts'
import { useCovenants, useCommentary, useCovenantHistory, useSelectedQuarter, useCovenantSummary } from '@/hooks/useDataQuery'
import { useAppState } from '@/context/AppStateContext'
import { extractionLabel, formatRatio, parseNormalizedHeadroom, statusStyle } from '@/lib/utils'
import { CovenantRow, Commentary } from '@/types'
import QuarterSelector from '@/components/shared/QuarterSelector'
import ChartTooltip from '@/components/shared/ChartTooltip'
import { ResourceRow } from '@/components/shared/ResourceBadge'
import CovenantStress from '@/components/panels/CovenantStress'

function QoQBadge({ value }: { value?: number }) {
  if (value == null) return null
  const isPositive = value > 0
  const Icon = isPositive ? TrendingUp : TrendingDown
  const color = value === 0 ? 'text-slate-400 bg-slate-400/10' : isPositive ? 'text-emerald-400 bg-emerald-400/10' : 'text-red-400 bg-red-400/10'
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium ${color}`}>
      <Icon className="h-2.5 w-2.5" />
      {isPositive ? '+' : ''}{value.toFixed(2)}x
    </span>
  )
}

function CompanyDrawer({
  companyId,
  companyName,
  quarter,
  covenants,
  commentary,
  onClose,
  onViewSource,
}: {
  companyId: string
  companyName: string
  quarter: string
  covenants: CovenantRow[]
  commentary: Commentary[]
  onClose: () => void
  onViewSource: (fileName: string, quarter: string) => void
}) {
  const { data: history, isLoading: historyLoading } = useCovenantHistory(companyId)
  const companyCovs = covenants.filter((c) => c.company_id === companyId)
  const companyCommentary = commentary.filter((c) => c.company_id === companyId)

  const COVENANT_COLORS = ['var(--is-primary)', 'var(--is-series-2)', 'var(--is-series-3)', 'var(--is-muted)', 'var(--is-series-2)']

  const SENTIMENT_STYLE: Record<string, { text: string; bg: string }> = {
    Positive: { text: 'text-emerald-400', bg: 'bg-emerald-400/10' },
    Neutral: { text: 'text-slate-400', bg: 'bg-slate-400/10' },
    Negative: { text: 'text-amber-400', bg: 'bg-amber-400/10' },
    Concerning: { text: 'text-red-400', bg: 'bg-red-400/10' },
  }

  // Build history chart data
  const historyByQuarter = (() => {
    if (!history?.length) return { data: [], types: [] as string[] }
    const types = [...new Set(history.map((h) => h.covenant_name))]
    const qNum = (q: string) => { const m = q.match(/Q(\d)\s*(\d{4})/); return m ? parseInt(m[2]) * 10 + parseInt(m[1]) : 0 }
    const quarters = [...new Set(history.map((h) => h.quarter))].sort((a, b) => qNum(a) - qNum(b))
    const data = quarters.map((q) => {
      const row: Record<string, any> = { quarter: q }
      for (const t of types) {
        const match = history.find((h) => h.quarter === q && h.covenant_name === t)
        row[t] = match ? Number(match.headroom) : null
      }
      return row
    })
    return { data, types }
  })()

  // Collect unique source documents for this company
  const sourceDocs = [...new Map(
    companyCovs
      .filter((c) => c.source_document)
      .map((c) => [c.source_document!, c] as const)
  ).values()]

  return (
    <div className="fixed inset-0 z-[100] flex items-center justify-center bg-black/60 backdrop-blur-sm animate-fade-in p-4 sm:p-6" onClick={onClose}>
      <div className="glass-card w-full max-w-7xl max-h-[90vh] overflow-hidden flex flex-col relative shadow-2xl border border-white/20" onClick={(e) => e.stopPropagation()}>
        {/* Header */}
        <div className="flex items-center justify-between border-b border-white/10 px-6 py-4 bg-surface-1/50">
          <div className="flex items-center gap-3">
            <h3 className="text-lg font-semibold text-white">{companyName}</h3>
            <span className="px-2 py-0.5 rounded-md bg-white/5 text-xs text-slate-400 border border-white/10">{companyId}</span>
            <span className="text-xs text-slate-500">{quarter}</span>
          </div>
          <button onClick={onClose} className="rounded-full p-1.5 hover:bg-white/10 text-slate-400 hover:text-white transition-colors">
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Content */}
        <div className="overflow-y-auto flex-1">
          <div className="grid grid-cols-1 gap-0 lg:grid-cols-12 min-h-full">
            {/* Left Col: Covenants */}
            <div className="lg:col-span-4 border-r border-white/5 p-6 space-y-5">
              <div className="flex items-center justify-between">
                <p className="text-xs font-medium uppercase tracking-wider text-slate-400">Current Quarter Covenants</p>
                <a href={links.goldCovenants} target="_blank" rel="noreferrer" className="flex items-center gap-1.5 text-[10px] text-slate-400 hover:text-accent-400 transition-colors">
                  <span className="font-mono">gold.covenant_compliance</span>
                  <ExternalLink className="h-3 w-3" />
                </a>
              </div>
              {companyCovs.map((c, i) => {
                const s = statusStyle(c.status)
                const normHeadroom = parseNormalizedHeadroom(c.notes)
                return (
                  <div key={i} className={`rounded-xl border p-4 ${s.border} ${s.bg}`}>
                    <div className="flex items-center justify-between mb-3">
                      <span className="text-sm font-medium text-white">{c.covenant_name}</span>
                      <span className={`text-xs font-medium px-2 py-0.5 rounded-full ${s.text} ${s.bg} ${s.border} border`}>{c.status}</span>
                    </div>
                    <div className="grid grid-cols-3 gap-4 text-xs">
                      <div>
                        <span className="text-slate-500 block mb-1">Threshold</span>
                        <p className="font-mono text-slate-300">{formatRatio(c.threshold)}</p>
                      </div>
                      <div>
                        <span className="text-slate-500 block mb-1">Actual</span>
                        <p className="font-mono text-slate-300">{formatRatio(c.actual_value)}</p>
                      </div>
                      <div>
                        <span className="text-slate-500 block mb-1">Headroom</span>
                        <p className={`font-mono ${Number(c.headroom) < 0 ? 'text-red-400 font-medium' : 'text-slate-300'}`}>
                          {formatRatio(c.headroom)}
                        </p>
                      </div>
                    </div>
                    <div className="flex items-center gap-2 mt-3 flex-wrap">
                      {c.headroom_qoq != null && <QoQBadge value={c.headroom_qoq} />}
                      {c.cure_right_available && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-cyan-400/10 px-2 py-0.5 text-[10px] font-medium text-cyan-400 border border-cyan-400/20">
                          <ShieldCheck className="h-3 w-3" />
                          {c.cure_right_reference || 'Cure Right'}
                        </span>
                      )}
                      {normHeadroom != null && (
                        <span className="text-xs text-cyan-400 font-medium bg-cyan-400/10 px-2 py-0.5 rounded border border-cyan-400/20" title={c.notes ?? ''}>
                          Adj: {normHeadroom.toFixed(2)}x
                        </span>
                      )}
                    </div>
                    {c.notes && (
                      <div className="mt-3 flex items-start gap-2 rounded-lg bg-white/[0.03] px-3 py-2 border border-white/5">
                        <AlertTriangle className="h-3.5 w-3.5 text-amber-400 mt-0.5 shrink-0" />
                        <p className="text-xs text-slate-400 leading-relaxed">{c.notes}</p>
                      </div>
                    )}
                  </div>
                )
              })}
            </div>

            {/* Middle Col: Commentary & Docs */}
            <div className="lg:col-span-3 border-r border-white/5 p-6 space-y-6">
              {/* Management Commentary */}
              {companyCommentary.length > 0 && (
                <div className="space-y-4">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <MessageSquareText className="h-4 w-4 text-amber-400" />
                      <p className="text-xs font-medium uppercase tracking-wider text-slate-400">Management Commentary</p>
                    </div>
                    <span title="Themes and sentiment are prepared fixture fields. The text is a verbatim excerpt from the management letter." className="rounded-full border border-white/10 bg-white/[0.03] px-2 py-0.5 text-[10px] text-slate-400 shrink-0">Prepared fixture</span>
                  </div>
                  <div className="space-y-3">
                    {companyCommentary.map((c, i) => {
                      const ss = SENTIMENT_STYLE[c.sentiment] ?? SENTIMENT_STYLE['Neutral']
                      return (
                        <div key={i} className="rounded-xl border border-white/5 bg-white/[0.02] p-4">
                          <div className="flex items-center justify-between mb-2">
                            <span className="text-sm font-medium text-slate-200">{c.theme}</span>
                            <span className={`inline-block rounded-full px-2 py-0.5 text-[10px] font-medium ${ss.text} ${ss.bg}`}>
                              {c.sentiment}
                            </span>
                          </div>
                          <p className="text-xs text-slate-400 leading-relaxed">{c.summary}</p>
                        </div>
                      )
                    })}
                  </div>
                </div>
              )}

              {/* Source Documents */}
              {sourceDocs.length > 0 && (
                <div className="space-y-4 pt-2">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <FileText className="h-4 w-4 text-slate-400" />
                      <p className="text-xs font-medium uppercase tracking-wider text-slate-400">Source Documents</p>
                    </div>
                    <a href={links.volumeRoot} target="_blank" rel="noreferrer" className="flex items-center gap-1.5 text-[10px] text-slate-400 hover:text-accent-400 transition-colors" title="Open the quarterly_packages volume in Catalog Explorer">
                      <span className="font-mono">UC Volume</span>
                      <ExternalLink className="h-3 w-3" />
                    </a>
                  </div>
                  <div className="space-y-2.5">
                    {sourceDocs.map((c, i) => (
                      <button
                        key={i}
                        onClick={() => { onClose(); onViewSource(c.source_document!, c.quarter); }}
                        className="w-full text-left rounded-xl border border-white/5 bg-white/[0.02] p-4 hover:border-accent-400/30 hover:bg-accent-400/[0.04] transition-colors group"
                      >
                        <div className="flex items-center justify-between">
                          <div className="flex items-center gap-2 min-w-0">
                            <FileText className="h-4 w-4 text-slate-400 shrink-0 group-hover:text-accent-400 transition-colors" />
                            <span className="text-sm text-slate-300 truncate group-hover:text-white transition-colors">
                              {c.source_document!.replace(/\.pdf$/i, '')}
                            </span>
                          </div>
                          <div className="flex items-center gap-1.5 text-xs text-slate-500 group-hover:text-accent-400 shrink-0 ml-2 transition-colors">
                            <span>View Source</span>
                            <ExternalLink className="h-3.5 w-3.5" />
                          </div>
                        </div>
                        {(c.extraction_method === 'ai_extract' || c.extraction_confidence != null) && (
                          <p className="mt-2 pl-6 text-[10px] text-slate-500" title={extractionLabel(c.extraction_method, c.extraction_confidence).title}>
                            {extractionLabel(c.extraction_method, c.extraction_confidence).text}
                          </p>
                        )}
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>

            {/* Right Col: History chart */}
            <div className="lg:col-span-5 p-6 flex flex-col">
              <p className="text-xs font-medium uppercase tracking-wider text-slate-400 mb-4">Headroom Trend (All Quarters)</p>
              {historyByQuarter.data.length > 0 ? (
                <div className="flex-1 min-h-[350px]">
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={historyByQuarter.data} margin={{ left: -10, right: 20, top: 5, bottom: 5 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="var(--is-rule)" />
                      <XAxis dataKey="quarter" tick={{ fontSize: 11, fill: 'var(--is-muted)' }} tickMargin={10} />
                      <YAxis tickFormatter={(v) => formatRatio(v)} tick={{ fontSize: 11, fill: 'var(--is-muted)' }} tickMargin={10} />
                      <ReferenceLine y={0} stroke="var(--is-red)" strokeDasharray="4 4" strokeWidth={2} label={{ value: 'Breach Limit', position: 'insideBottomRight', fontSize: 10, fill: 'var(--is-red)', offset: 10 }} />
                      <Tooltip 
                        formatter={(v) => formatRatio(Number(v))} 
                        contentStyle={{ backgroundColor: 'var(--is-tooltip)', border: '1px solid var(--is-rule-strong)', borderRadius: '8px' }}
                      />
                      <Legend wrapperStyle={{ fontSize: 11, paddingTop: '10px' }} />
                      {historyByQuarter.types.map((t, i) => (
                        <Line
                          key={t}
                          type="monotone"
                          dataKey={t}
                          stroke={COVENANT_COLORS[i % COVENANT_COLORS.length]}
                          strokeWidth={2.5}
                          dot={{ r: 4, strokeWidth: 2 }}
                          activeDot={{ r: 6, strokeWidth: 0 }}
                          connectNulls
                        />
                      ))}
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              ) : historyLoading ? (
                <div className="flex flex-1 items-center justify-center">
                  <div className="h-8 w-8 animate-spin rounded-full border-2 border-accent-400/20 border-t-accent-400/60" />
                </div>
              ) : (
                <p className="flex flex-1 items-center justify-center text-xs text-slate-500">No covenant history for this company.</p>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}


/* ── Main Panel ────────────────────────────────────────────────────── */

export default function CovenantsPanel() {
  const { navigateToDocument } = useAppState()
  const [quarter, setSelectedQuarter] = useSelectedQuarter()

  const { data: covenants, isLoading, error } = useCovenants(quarter)
  const { data: summary, isError: summaryFailed } = useCovenantSummary(quarter)
  const { data: commentary } = useCommentary(quarter)
  const [expandedRowId, setExpandedRowId] = useState<string | null>(null)
  const [statusFilter, setStatusFilter] = useState<'Breach' | 'Watch' | 'Pass' | null>(null)

  if (isLoading) {
    return (
      <div className="space-y-6 animate-fade-in">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-1.5">
            {[1, 2, 3].map((i) => (
              <div key={i} className="h-5 w-24 animate-pulse rounded-full bg-white/5" />
            ))}
          </div>
          <div className="h-8 w-28 animate-pulse rounded-lg bg-white/5" />
        </div>
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="glass-card p-5">
              <div className="h-3 w-24 animate-pulse rounded bg-white/5 mb-2" />
              <div className="h-8 w-10 animate-pulse rounded bg-white/[0.08] mb-3" />
              <div className="space-y-1.5">
                {[1, 2].map((j) => (
                  <div key={j} className="h-2.5 w-36 animate-pulse rounded bg-white/5" />
                ))}
              </div>
            </div>
          ))}
        </div>
        <div className="glass-card p-5">
          <div className="h-4 w-48 animate-pulse rounded bg-white/[0.08] mb-4" />
          <div className="h-[320px] animate-pulse rounded-lg bg-white/[0.02] flex items-center justify-center">
            <div className="h-8 w-8 animate-spin rounded-full border-2 border-accent-400/20 border-t-accent-400/60" />
          </div>
        </div>
      </div>
    )
  }

  if (error instanceof Error) {
    return (
      <div className="glass-card border border-red-500/20 bg-red-500/5 p-4">
        <p className="text-sm text-red-300">{error.message}</p>
      </div>
    )
  }

  const rows = covenants ?? []
  // Watch = passing test with <10% headroom (severity WATCH). Same rules as gold.covenant_metrics.
  const isWatch = (r: { status: string; severity: string }) => r.status === 'Pass' && r.severity === 'WATCH'
  const breaches = rows.filter((r) => r.status === 'Breach')
  const watches = rows.filter(isWatch)
  const passes = rows.filter((r) => r.status === 'Pass' && !isWatch(r))
  // The cards show the governed measures only. If the metric view cannot be read they show n/a, never a browser count.
  const measure = (v?: number) => (v == null ? 'n/a' : v)
  const breachedTests = measure(summary?.breached_tests)
  const companiesInBreach = measure(summary?.companies_in_breach)
  const watchTests = measure(summary?.watch_tests)
  const passingTests = measure(summary?.passing_tests)
  const totalTests = measure(summary?.covenant_tests)
  const rank = (r: { status: string; severity: string }) => (r.status === 'Breach' ? 0 : isWatch(r) ? 1 : 2)
  // Put the credit decisions first, regardless of the API's source-record order.
  const shownStatus = (r: { status: string; severity: string }) => (isWatch(r) ? 'Watch' : r.status)
  const orderedRows = [...rows].filter((r) => !statusFilter || shownStatus(r) === statusFilter).sort((a, b) =>
    rank(a) - rank(b)
    || Number(a.headroom_pct ?? a.headroom) - Number(b.headroom_pct ?? b.headroom)
    || a.company_name.localeCompare(b.company_name)
  )

  const nameMap: Record<string, string> = {}
  for (const r of rows) nameMap[r.company_id] = r.company_name

  // Headroom chart data
  const headroomData = rows
    .map((r) => ({
      label: `${r.company_name} | ${r.covenant_name}`,
      headroom: Number(r.headroom),
      fill: r.status === 'Breach' ? 'var(--is-red)' : isWatch(r) ? 'var(--is-amber-solid)' : 'var(--is-green-solid)',
    }))
    .sort((a, b) => a.headroom - b.headroom)

  function handleRowClick(id: string) {
    setExpandedRowId((prev) => (prev === id ? null : id))
  }

  return (
    <div className="space-y-6 animate-fade-in">
      <div className="flex items-center justify-between">
        <ResourceRow types={['covenant-metrics', 'gold-covenants', 'sql', 'pipeline']} />
        <QuarterSelector value={quarter} onChange={setSelectedQuarter} />
      </div>

      {summaryFailed && (
        <div className="glass-card border border-red-500/20 bg-red-500/5 px-4 py-2.5 text-xs text-red-300">
          The covenant metric view is unavailable right now, so the cards below show n/a.
        </div>
      )}

      {/* Summary Cards */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
        <div className={`glass-card p-5 border-red-500/20 flex flex-col justify-between ${statusFilter === 'Breach' ? 'ring-1 ring-accent-400' : ''}`}>
          <button type="button" aria-pressed={statusFilter === 'Breach'} onClick={() => setStatusFilter((f) => (f === 'Breach' ? null : 'Breach'))} className="text-left" title="Show these tests in the table below">
            <p className="text-xs font-medium uppercase tracking-wider text-red-400">Breached Tests</p>
            <p className="mt-1 text-3xl font-bold text-red-400">{breachedTests}</p>
            <p className="mt-1 text-[11px] text-red-300/70">across {companiesInBreach} {companiesInBreach === 1 ? 'company' : 'companies'}</p>
          </button>
          <div className="mt-4 pt-4 border-t border-red-500/10">
            <a href={links.covenantMetrics} target="_blank" rel="noreferrer" className="flex items-center gap-1.5 text-xs text-slate-400 hover:text-accent-400 transition-colors">
              <span className="font-mono text-[10px]">MEASURE(breached_tests) · gold.covenant_metrics</span>
              <ExternalLink className="h-3 w-3" />
            </a>
          </div>
        </div>

        <div className={`glass-card p-5 border-amber-500/20 flex flex-col justify-between ${statusFilter === 'Watch' ? 'ring-1 ring-accent-400' : ''}`}>
          <button type="button" aria-pressed={statusFilter === 'Watch'} onClick={() => setStatusFilter((f) => (f === 'Watch' ? null : 'Watch'))} className="text-left" title="Show these tests in the table below">
            <p className="text-xs font-medium uppercase tracking-wider text-amber-400">Watch tests (&lt;10% headroom)</p>
            <p className="mt-1 text-3xl font-bold text-amber-400">{watchTests}</p>
          </button>
          <div className="mt-4 pt-4 border-t border-amber-500/10">
            <a href={links.covenantMetrics} target="_blank" rel="noreferrer" className="flex items-center gap-1.5 text-xs text-slate-400 hover:text-accent-400 transition-colors">
              <span className="font-mono text-[10px]">MEASURE(watch_tests) · gold.covenant_metrics</span>
              <ExternalLink className="h-3 w-3" />
            </a>
          </div>
        </div>

        <div className={`glass-card p-5 border-emerald-500/20 flex flex-col justify-between ${statusFilter === 'Pass' ? 'ring-1 ring-accent-400' : ''}`}>
          <button type="button" aria-pressed={statusFilter === 'Pass'} onClick={() => setStatusFilter((f) => (f === 'Pass' ? null : 'Pass'))} className="text-left" title="Show these tests in the table below">
            <p className="text-xs font-medium uppercase tracking-wider text-emerald-400">Passing</p>
            <p className="mt-1 text-3xl font-bold text-emerald-400">{passingTests}</p>
          </button>
          <div className="mt-4 pt-4 border-t border-emerald-500/10">
            <a href={links.covenantMetrics} target="_blank" rel="noreferrer" className="flex items-center gap-1.5 text-xs text-slate-400 hover:text-accent-400 transition-colors">
              <span className="font-mono text-[10px]">MEASURE(passing_tests) · gold.covenant_metrics</span>
              <ExternalLink className="h-3 w-3" />
            </a>
          </div>
        </div>

        <div className="glass-card p-5 border-slate-500/20 flex flex-col justify-between">
          <div>
            <p className="text-xs font-medium uppercase tracking-wider text-slate-400">Total Tested</p>
            <p className="mt-1 text-3xl font-bold text-slate-300">{totalTests}</p>
          </div>
          <div className="mt-4 pt-4 border-t border-slate-500/10">
            <a href={links.covenantMetrics} target="_blank" rel="noreferrer" className="flex items-center gap-1.5 text-xs text-slate-400 hover:text-accent-400 transition-colors">
              <span className="font-mono text-[10px]">MEASURE(covenant_tests) · gold.covenant_metrics</span>
              <ExternalLink className="h-3 w-3" />
            </a>
          </div>
        </div>
      </div>


      {/* Covenant detail table */}
      <div className="glass-card overflow-hidden">
        <div className="border-b border-white/5 px-5 py-3 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <h3 className="text-sm font-semibold text-white">Covenant detail{quarter && `, ${quarter}`}</h3>
            {statusFilter && (
              <button onClick={() => setStatusFilter(null)} className="rounded-full bg-accent-400/10 px-2 py-0.5 text-[10px] text-accent-400 hover:bg-accent-400/20">
                {statusFilter === 'Pass' ? 'Passing' : statusFilter} only · {orderedRows.length} of {rows.length} · Clear filter
              </button>
            )}
          </div>
          <span className="text-[10px] text-slate-500">Breaches first · select a card to filter · click a row to inspect</span>
        </div>
        <div className="overflow-x-auto max-h-[420px] overflow-y-auto">
          <table className="w-full text-left text-sm">
            <thead className="sticky top-0 z-10 bg-surface-1">
              <tr className="border-b border-white/5 text-xs uppercase tracking-wider text-slate-400">
                <th className="px-5 py-3 font-medium">Company</th>
                <th className="px-5 py-3 font-medium">Covenant</th>
                <th className="px-5 py-3 font-medium text-right">Threshold</th>
                <th className="px-5 py-3 font-medium text-right">Actual</th>
                <th className="px-5 py-3 font-medium text-right">Headroom</th>
                <th className="px-5 py-3 font-medium text-center">QoQ</th>
                <th className="px-5 py-3 font-medium text-center">Status</th>
                <th className="px-5 py-3 font-medium text-center">Source</th>
              </tr>
            </thead>
            <tbody>
              {orderedRows.map((r, i) => {
                const displayStatus = isWatch(r) ? 'Watch' : r.status
                const s = statusStyle(displayStatus)
                const isSelected = expandedRowId === r.company_id
                const normHeadroom = parseNormalizedHeadroom(r.notes)
                return (
                  <tr
                    key={i}
                    className={`border-b border-white/[0.03] cursor-pointer transition-colors ${
                      isSelected ? 'bg-white/[0.04]' : 'hover:bg-white/[0.02]'
                    }`}
                    onClick={() => handleRowClick(r.company_id)}
                  >
                    <td className="px-5 py-2.5 font-medium text-white text-xs">
                      {r.company_name}
                    </td>
                    <td className="px-5 py-2.5 text-slate-300">
                      <div className="text-xs">{r.covenant_name}</div>
                      <div className="flex items-center gap-1.5 mt-0.5">
                        <span className="text-[10px] text-slate-500">{r.covenant_type}</span>
                        {r.cure_right_available && (
                          <span
                            className="inline-flex items-center gap-0.5 rounded-full bg-cyan-400/10 px-1.5 py-0 text-[9px] font-medium text-cyan-400"
                            title={r.cure_right_reference ?? 'Cure right available'}
                          >
                            <ShieldCheck className="h-2.5 w-2.5" />
                            {r.cure_right_reference || 'Cure Right'}
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-5 py-2.5 text-right font-mono text-xs text-slate-300">{formatRatio(r.threshold)}</td>
                    <td className="px-5 py-2.5 text-right font-mono text-xs text-slate-300">{formatRatio(r.actual_value)}</td>
                    <td className="px-5 py-2.5 text-right font-mono text-xs">
                      <span className={Number(r.headroom) < 0 ? 'text-red-400' : 'text-slate-300'}>
                        {formatRatio(r.headroom)}
                      </span>
                      {normHeadroom != null && (
                        <div className="text-[10px] text-cyan-400 font-medium mt-0.5" title={r.notes ?? ''}>
                          Adj: {normHeadroom.toFixed(2)}x
                        </div>
                      )}
                    </td>
                    <td className="px-5 py-2.5 text-center">
                      <QoQBadge value={r.headroom_qoq} />
                    </td>
                    <td className="px-5 py-2.5 text-center">
                      <span className={`status-pill ${s.text} ${s.bg} ${s.border}`}>{displayStatus}</span>
                    </td>
                    <td className="px-5 py-2.5 text-center">
                      <div className="inline-flex flex-col items-center gap-0.5">
                        <span className="inline-flex items-center gap-1 text-[10px] text-slate-400" title={r.source_document ?? `Compliance Certificate ${r.quarter}`}>
                          <FileText className="h-3 w-3" />
                          {r.source_document ? r.source_document.replace(/\.pdf$/i, '').slice(0, 24) : 'Cert'}
                        </span>
                        {(r.extraction_method === 'ai_extract' || r.extraction_confidence != null) && (
                          <span className="text-[9px] font-mono text-slate-500" title={extractionLabel(r.extraction_method, r.extraction_confidence).title}>
                            {extractionLabel(r.extraction_method, r.extraction_confidence).text}
                          </span>
                        )}
                      </div>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>
      {/* Company detail drawer */}
      {expandedRowId && nameMap[expandedRowId] && (
        <CompanyDrawer
          companyId={expandedRowId}
          companyName={nameMap[expandedRowId]}
          quarter={quarter}
          covenants={rows}
          commentary={commentary ?? []}
          onClose={() => setExpandedRowId(null)}
          onViewSource={(fileName, q) => { setExpandedRowId(null); navigateToDocument({ fileName, quarter: q }); }}
        />
      )}


      <CovenantStress quarter={quarter} />

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
      {/* Headroom Chart */}
      <div className="glass-card p-5 h-[380px] flex flex-col">
        <h3 className="mb-1 text-sm font-semibold text-white">Covenant headroom, all companies (sorted)</h3>
        <p className="mb-4 text-[11px] text-slate-500">Negative headroom indicates a covenant breach</p>
        <div className="flex-1 -mx-2">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={headroomData} layout="horizontal" margin={{ top: 10, right: 10, left: -20, bottom: 40 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--is-rule)" vertical={false} />
              <XAxis 
                type="category" 
                dataKey="label" 
                tick={{ fontSize: 9 }} 
                angle={-45} 
                textAnchor="end" 
                height={60} 
                interval={0}
                tickFormatter={(val) => {
                  if (!val) return '';
                  // Shorten "Company | Covenant" to fit the axis
                  const parts = val.split(' | ');
                  if (parts.length === 2) {
                    const company = parts[0].length > 10 ? parts[0].substring(0, 8) + '..' : parts[0];
                    const cov = parts[1].includes('Leverage') ? 'Lev' : parts[1].includes('Interest') ? 'ICR' : parts[1].includes('FCCR') ? 'FCCR' : 'Cov';
                    return `${company} - ${cov}`;
                  }
                  return val.length > 12 ? val.substring(0, 10) + '..' : val;
                }}
              />
              <YAxis type="number" tickFormatter={(v) => formatRatio(v)} tick={{ fontSize: 10 }} />
              <Tooltip
                content={({ active, payload, label }) => (
                  <ChartTooltip active={active} payload={payload as any} label={label} formatter={(v) => formatRatio(v)} />
                )}
              />
              <ReferenceLine y={0} stroke="var(--is-red)" strokeDasharray="4 4" />
              <Bar dataKey="headroom" name="Headroom" radius={[4, 4, 0, 0]}>
                {headroomData.map((d, i) => (
                  <Cell key={i} fill={d.fill} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* Management Context for flagged companies */}
      {(() => {
        const flaggedIds = new Set([
          ...breaches.map((b) => b.company_id),
          ...watches.map((w) => w.company_id),
        ])
        const relevantCommentary = (commentary ?? []).filter(
          (c) => flaggedIds.has(c.company_id)
        )
        if (relevantCommentary.length === 0) return null

        const SENTIMENT_STYLE: Record<string, { text: string; bg: string }> = {
          Positive: { text: 'text-emerald-400', bg: 'bg-emerald-400/10' },
          Neutral: { text: 'text-slate-400', bg: 'bg-slate-400/10' },
          Negative: { text: 'text-amber-400', bg: 'bg-amber-400/10' },
          Concerning: { text: 'text-red-400', bg: 'bg-red-400/10' },
        }

        return (
          <div className="glass-card overflow-hidden h-[380px] flex flex-col">
            <div className="border-b border-white/5 px-5 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3 shrink-0">
              <div className="flex items-center gap-2">
                <MessageSquareText className="h-4 w-4 text-amber-400" />
                <h3 className="text-sm font-semibold text-white">
                  Management context for flagged companies
                </h3>
              </div>
              <div className="flex items-center gap-4">
                <span className="text-[10px] text-slate-500 hidden xl:inline">
                  {relevantCommentary.length} themes from {flaggedIds.size} companies
                </span>
                <span title="Themes and sentiment are prepared fixture fields. The text is a verbatim excerpt from the management letter." className="rounded-full border border-white/10 bg-white/[0.03] px-2 py-0.5 text-[10px] text-slate-400 shrink-0">Prepared fixture</span>
              </div>
            </div>
            <div className="overflow-x-auto overflow-y-auto flex-1">
              <table className="w-full text-left text-sm">
                <thead className="sticky top-0 bg-surface-1">
                  <tr className="border-b border-white/5 text-xs uppercase tracking-wider text-slate-400">
                    <th className="px-5 py-3 font-medium">Company</th>
                    <th className="px-5 py-3 font-medium">Theme</th>
                    <th className="px-5 py-3 font-medium text-center">Sentiment</th>
                    <th className="px-5 py-3 font-medium">Management Commentary</th>
                  </tr>
                </thead>
                <tbody>
                  {relevantCommentary.map((c, i) => {
                    const ss = SENTIMENT_STYLE[c.sentiment] ?? SENTIMENT_STYLE['Neutral']
                    return (
                      <tr key={i} className="border-b border-white/[0.03] hover:bg-white/[0.02]">
                        <td className="px-5 py-2.5">
                          <div className="font-medium text-white text-xs">{c.company_name ?? c.company_id}</div>
                        </td>
                        <td className="px-5 py-2.5 text-xs text-slate-300">{c.theme}</td>
                        <td className="px-5 py-2.5 text-center">
                          <span className={`inline-block rounded-full px-2 py-0.5 text-[10px] font-medium ${ss.text} ${ss.bg}`}>
                            {c.sentiment}
                          </span>
                        </td>
                        <td className="px-5 py-2.5 text-xs text-slate-400 max-w-sm">{c.summary}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )
      })()}
      </div>
    </div>
  )
}
