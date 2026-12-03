import { useMemo, useState } from 'react'
import {
  Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import { BarChart3, Table2 } from 'lucide-react'
import type { ChartSpec } from '@/lib/genieTable'

/** Brand series colours, then neutrals. */
const COLORS = ['var(--is-primary)', 'var(--is-series-2)', 'var(--is-series-4)', 'var(--is-series-3)', 'var(--is-series-5)', 'var(--is-muted)', 'var(--is-red)', 'var(--is-series-6)']
const TICK = { fontSize: 11, fill: 'var(--is-muted)' }

function compact(v: number): string {
  const a = Math.abs(v)
  if (a >= 1e9) return `${(v / 1e9).toFixed(1)}B`
  if (a >= 1e6) return `${(v / 1e6).toFixed(1)}M`
  if (a >= 1e4) return `${(v / 1e3).toFixed(0)}K`
  if (a >= 100) return v.toFixed(0)
  return Number(v.toFixed(2)).toString()
}

const full = (v: number) => v.toLocaleString('en-US', { maximumFractionDigits: 2 })

function ChartTip({ active, payload, label }: { active?: boolean; payload?: any[]; label?: string | number }) {
  if (!active || !payload?.length) return null
  return (
    <div className="rounded-md border border-[color:var(--is-rule)] bg-[color:var(--is-tooltip)] px-3 py-2 text-xs shadow-md">
      <p className="mb-1 font-medium text-[color:var(--is-ink)]">{label}</p>
      {payload.map((p) => (
        <p key={p.dataKey} style={{ color: p.color }}>{p.name}: {p.value == null ? '–' : full(Number(p.value))}</p>
      ))}
    </div>
  )
}

/**
 * A Genie One result table shown as a chart first, with a toggle to the data. `table` is the table
 * exactly as it renders without a chart. Series on a very different scale start hidden; click the
 * legend to show or hide any series.
 */
export default function GenieTableChart({ spec, table }: { spec: ChartSpec; table: React.ReactNode }) {
  const [view, setView] = useState<'chart' | 'table'>('chart')
  const [shown, setShown] = useState<Set<string>>(() => new Set(spec.initial))
  const colorOf = useMemo(() => new Map(spec.series.map((s, i) => [s.key, COLORS[i % COLORS.length]])), [spec])
  const toggle = (key: string) => setShown((prev) => {
    const next = new Set(prev)
    if (next.has(key) && next.size > 1) next.delete(key)
    else next.add(key)
    return next
  })

  const line = spec.kind === 'line'
  // Categories are names (funds, companies), so bars run horizontally with the names down the left.
  const longest = line ? 0 : Math.max(...spec.data.map((d) => String(d[spec.xKey] ?? '').length))
  const nameWidth = Math.min(250, 16 + Math.min(longest, 40) * 6)
  const shownBars = spec.series.filter((s) => shown.has(s.key)).length || 1
  const height = line ? 256 : Math.min(560, 64 + spec.data.length * Math.max(28, 14 * shownBars))
  const short = (v: string) => (v.length > 40 ? `${v.slice(0, 39)}…` : v)
  const legend = (
    <Legend
      verticalAlign="top"
      iconSize={10}
      wrapperStyle={{ fontSize: 11, cursor: 'pointer', paddingBottom: 8, lineHeight: '18px' }}
      onClick={(e: any) => e?.dataKey && toggle(String(e.dataKey))}
      formatter={(value: string, entry: any) => (
        <span style={{ color: shown.has(String(entry?.dataKey)) ? 'var(--is-body)' : 'var(--is-muted-2)' }}>{value}</span>
      )}
    />
  )
  const grid = <CartesianGrid strokeDasharray="3 3" stroke="var(--is-rule)" vertical={!line} horizontal={line} />
  const tooltip = <Tooltip content={<ChartTip />} cursor={{ fill: 'color-mix(in srgb, var(--is-primary) 5%, transparent)' }} />
  // Lines fit the data so a trend stays visible; bars keep a zero baseline (negatives included).
  const zero = ([min, max]: readonly [number, number]): [number, number] => [Math.min(0, min), Math.max(0, max)]

  return (
    <div className="genie-table genie-chart">
      <div className="genie-chart-bar" role="tablist" aria-label="Show result as">
        {(['chart', 'table'] as const).map((v) => (
          <button
            key={v}
            type="button"
            role="tab"
            aria-selected={view === v}
            onClick={() => setView(v)}
            className={view === v ? 'is-active' : undefined}
          >
            {v === 'chart' ? <BarChart3 className="h-3.5 w-3.5" /> : <Table2 className="h-3.5 w-3.5" />}
            {v === 'chart' ? 'Chart' : 'Data'}
          </button>
        ))}
      </div>
      {view === 'table' ? <div className="genie-chart-data">{table}</div> : (
        <div className="w-full px-2 pb-2" style={{ height }} role="img" aria-label={`Chart of ${spec.series.map((s) => s.label).join(', ')} by ${spec.xLabel}`}>
          <ResponsiveContainer width="100%" height="100%">
            {line ? (
              <LineChart data={spec.data} margin={{ top: 4, right: 16, left: 0, bottom: 4 }}>
                {grid}
                <XAxis dataKey={spec.xKey} tick={TICK} tickMargin={8} interval="preserveStartEnd" />
                <YAxis tick={TICK} tickFormatter={compact} width={48} domain={['auto', 'auto']} />
                {tooltip}
                {legend}
                {spec.series.map((s) => (
                  <Line key={s.key} dataKey={s.key} name={s.label} hide={!shown.has(s.key)} stroke={colorOf.get(s.key)}
                    strokeWidth={2} dot={spec.data.length <= 24 ? { r: 2.5 } : false} isAnimationActive={false} connectNulls />
                ))}
              </LineChart>
            ) : (
              <BarChart data={spec.data} layout="vertical" margin={{ top: 4, right: 20, left: 4, bottom: 4 }} barCategoryGap="20%">
                {grid}
                <XAxis type="number" tick={TICK} tickFormatter={compact} domain={zero} />
                <YAxis type="category" dataKey={spec.xKey} tick={TICK} width={nameWidth} interval={0} tickFormatter={short} />
                {tooltip}
                {legend}
                {spec.series.map((s) => (
                  <Bar key={s.key} dataKey={s.key} name={s.label} hide={!shown.has(s.key)} fill={colorOf.get(s.key)}
                    radius={[0, 2, 2, 0]} maxBarSize={22} isAnimationActive={false} />
                ))}
              </BarChart>
            )}
          </ResponsiveContainer>
        </div>
      )}
    </div>
  )
}
