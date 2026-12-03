import { useMemo, useState } from 'react'
import { Bar, CartesianGrid, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis, Cell, LineChart, Legend } from 'recharts'
import { ExternalLink, FolderInput, Store } from 'lucide-react'
import { cn } from '@/lib/utils'
import { type Feed, type Row, STATUS_TONE, basisLabel, etTime, landingPath, slaLabel, useFeedData, useMarket } from './api'
import { SourceTag } from './FeedWatchlist'
import DataGrid from './DataGrid'
import { CadenceDot } from './InfoTip'

function SlaChart({ feed }: { feed: Feed }) {
  const data = feed.history.filter((d) => d.status !== 'PENDING').map((d) => ({
    date: d.business_date.slice(5),
    mins: d.minutes_vs_sla ?? (d.status === 'MISSING' ? 240 : null),
    rows: d.row_count,
    expected: d.expected_rows,
    status: d.status,
    drift: d.schema_drift,
    detail: d.detail,
  }))
  return (
    <ResponsiveContainer width="100%" height="100%">
      <ComposedChart data={data} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
        <CartesianGrid strokeDasharray="2 4" stroke="var(--is-rule)" vertical={false} />
        <XAxis dataKey="date" tick={{ fill: 'var(--is-muted)', fontSize: 9 }} interval="preserveStartEnd" minTickGap={18} />
        <YAxis yAxisId="m" tick={{ fill: 'var(--is-muted)', fontSize: 9 }} tickFormatter={(v) => `${v}m`} domain={[-150, 'auto']} />
        <YAxis yAxisId="r" orientation="right" tick={{ fill: 'var(--is-muted)', fontSize: 9 }} hide />
        <ReferenceLine yAxisId="m" y={0} stroke="var(--is-red)" strokeDasharray="4 3" label={{ value: 'SLA', fill: 'var(--is-red)', fontSize: 9, position: 'insideTopLeft' }} />
        <Tooltip
          content={({ active, payload, label }) => {
            if (!active || !payload?.length) return null
            const p = payload[0].payload
            return (
              <div className="rounded border border-white/10 bg-surface-1 px-2 py-1.5 font-mono text-[10px] shadow-xl">
                <div className="text-slate-300">{label} · <span className={STATUS_TONE[p.status].text}>{p.status}</span>{p.drift && <span className="text-purple-300"> · schema drift</span>}</div>
                <div className="text-slate-400">vs illustrative SLA: {p.status === 'MISSING' ? 'no file' : p.mins == null ? 'not scored, the time is when the ingest job fetched it' : `${p.mins > 0 ? '+' : ''}${Math.round(p.mins)} min (modeled)`}</div>
                <div className="text-slate-400">rows: {p.rows?.toLocaleString()}{p.expected ? ` / ${p.expected.toLocaleString()}` : ''}</div>
                {p.detail && <div className="max-w-[240px] whitespace-normal text-slate-500">{p.detail}</div>}
              </div>
            )
          }}
        />
        <Bar yAxisId="m" dataKey="mins" radius={[2, 2, 0, 0]} maxBarSize={10}>
          {data.map((d, i) => <Cell key={i} fill={d.drift ? 'var(--is-purple)' : STATUS_TONE[d.status].bar} fillOpacity={d.status === 'DELIVERED' ? 0.6 : 1} />)}
        </Bar>
        <Line yAxisId="r" dataKey="rows" stroke="var(--is-link)" strokeWidth={1.2} dot={false} type="stepAfter" />
      </ComposedChart>
    </ResponsiveContainer>
  )
}

function MarketChart({ feedId }: { feedId: string }) {
  const { data } = useMarket()
  const chart = useMemo(() => {
    if (!data) return { rows: [] as Row[], keys: [] as string[] }
    if (feedId === 'treasury_curve') {
      const tenors = [...new Set(data.curve.map((r) => r.tenor))]
      const rows = tenors.map((t) => {
        const l = data.curve.find((r) => r.tenor === t && r.series === 'latest')
        const m = data.curve.find((r) => r.tenor === t && r.series === 'month_ago')
        return { x: t.replace(' Mo', 'M').replace(' Yr', 'Y').replace('1.5 Month', '6W'), Latest: l?.yield_pct, '1M ago': m?.yield_pct }
      })
      return { rows, keys: ['Latest', '1M ago'] }
    }
    const by = new Map<string, Row>()
    for (const r of data.oas) {
      const k = String(r.date)
      by.set(k, { ...(by.get(k) ?? { x: k }), [r.series_id]: Math.round(Number(r.value) * 100) })
    }
    return { rows: [...by.values()].slice(-260), keys: ['BAMLC0A0CM', 'BAMLC0A4CBBB', 'BAMLH0A0HYM2'] }
  }, [data, feedId])
  const names: Record<string, string> = { BAMLC0A0CM: 'IG OAS', BAMLC0A4CBBB: 'BBB OAS', BAMLH0A0HYM2: 'HY OAS' }
  const colors = ['var(--is-link)', 'var(--is-purple)', 'var(--is-amber-solid)']
  return (
    <ResponsiveContainer width="100%" height="100%">
      <LineChart data={chart.rows} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
        <CartesianGrid strokeDasharray="2 4" stroke="var(--is-rule)" vertical={false} />
        <XAxis dataKey="x" tick={{ fill: 'var(--is-muted)', fontSize: 9 }} minTickGap={30} />
        <YAxis tick={{ fill: 'var(--is-muted)', fontSize: 9 }} domain={['auto', 'auto']} />
        <Tooltip contentStyle={{ background: 'var(--is-tooltip)', border: '1px solid var(--is-rule-strong)', fontSize: 10 }} />
        <Legend wrapperStyle={{ fontSize: 9 }} formatter={(v) => names[v] ?? v} />
        {chart.keys.map((k, i) => <Line key={k} dataKey={k} stroke={colors[i]} dot={feedId === 'treasury_curve'} strokeWidth={1.4} />)}
      </LineChart>
    </ResponsiveContainer>
  )
}

export default function FeedDetail({ feed, onSelectSecurity }: { feed: Feed; onSelectSecurity: (id: string) => void }) {
  const [view, setView] = useState<'health' | 'data'>('health')
  const { data: rows, isLoading } = useFeedData(view === 'data' ? feed.feed_id : null)
  const l = feed.latest
  const hasMarket = feed.feed_id === 'treasury_curve' || feed.feed_id === 'fred_ice_bofa'
  return (
    <div className="glass-card flex h-full flex-col overflow-hidden">
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-white/5 px-4 py-2.5">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <h3 className="truncate text-sm font-semibold text-white">{feed.feed_name}</h3>
            <SourceTag type={feed.source_type} />
            <CadenceDot k="daily" />
            {l && <span className={cn('text-[10px] font-semibold', STATUS_TONE[l.status].text)}>{l.status}</span>}
          </div>
          <div className="mt-0.5 flex flex-wrap gap-x-3 font-mono text-[10px] text-slate-500">
            <span>{feed.vendor}</span>
            <span>{feed.delivery_method}</span>
            <span>{feed.cadence}</span>
            <span>illustrative SLA {slaLabel(feed.sla_hour_et)} ET</span>
            {feed.on_time_pct != null && <span>on-time {feed.on_time_pct}%</span>}
            {l && <span>last {l.business_date} {etTime(l.arrival_ts)} ({basisLabel(l.arrival_basis)})</span>}
          </div>
        </div>
        <div className="flex rounded-md border border-white/10 p-0.5 text-[10px]">
          {(['health', 'data'] as const).map((v) => (
            <button key={v} onClick={() => setView(v)} className={cn('rounded px-2.5 py-1 font-semibold uppercase tracking-wider', view === v ? 'bg-accent-400/80 text-white' : 'text-slate-400 hover:text-white')}>
              {v === 'health' ? 'Feed health' : 'Data'}
            </button>
          ))}
        </div>
      </div>
      {view === 'health' ? (
        <div className="flex min-h-0 flex-1 flex-col gap-2 p-3">
          <div className={cn('grid min-h-0 flex-1 gap-3', hasMarket ? 'grid-cols-2' : 'grid-cols-1')}>
            <div className="flex min-h-0 flex-col">
              <div className="mb-1 text-[10px] uppercase tracking-wider text-slate-500">Arrival vs illustrative SLA (bars, minutes; modeled unless marked fetched) · row count (line) · last 30 business days</div>
              <div className="min-h-0 flex-1"><SlaChart feed={feed} /></div>
            </div>
            {hasMarket && (
              <div className="flex min-h-0 flex-col">
                <div className="mb-1 text-[10px] uppercase tracking-wider text-slate-500">{feed.feed_id === 'treasury_curve' ? 'Par curve: latest vs one month ago (%)' : 'ICE BofA option-adjusted spreads (bp)'}</div>
                <div className="min-h-0 flex-1"><MarketChart feedId={feed.feed_id} /></div>
              </div>
            )}
          </div>
          <div className="grid grid-cols-2 gap-2 text-[10px] lg:grid-cols-4">
            <Fact icon={<FolderInput className="h-3 w-3" />} label="Lands in" value={landingPath(feed)?.replace(/^\/Volumes\/[^/]+\//, '.../') ?? 'Simulated feed, no landing file'} mono={feed.source_type === 'REAL'} />
            <Fact label="Rows last file" value={l ? `${l.row_count.toLocaleString()}${l.expected_rows ? ` / ${l.expected_rows.toLocaleString()}` : ''}` : 'n/a'} mono />
            <Fact label="Exceptions / challenges" value={`${feed.exceptions_today} / ${feed.open_challenges} open`} mono />
            <Fact
              icon={<Store className="h-3 w-3" />}
              label="Marketplace (illustrative, not verified)"
              value={feed.marketplace_alternative ?? (feed.source_type === 'REAL' ? 'Public source, demo use only' : 'Direct vendor licence')}
            />
          </div>
          {l?.detail && l.status !== 'DELIVERED' && <div className="rounded border border-amber-400/20 bg-amber-400/5 px-2 py-1 text-[11px] text-amber-200">{l.detail}</div>}
        </div>
      ) : (
        <div className="min-h-0 flex-1">
          {isLoading ? <div className="p-4 text-xs text-slate-500">Loading rows...</div> : (
            <DataGrid rows={rows ?? []} onRowClick={(r) => r.security_id && onSelectSecurity(String(r.security_id))} />
          )}
        </div>
      )}
      <div className="flex items-center justify-between border-t border-white/5 px-4 py-1 text-[9px] text-slate-600">
        <span>{feed.source_type === 'REAL' ? 'Fetched from the public source by the ingest job, demo use only; raw file retained in the landing volume.' : 'Simulated layout and values, not data from this vendor; prices anchored on the SEC N-PORT prices of the funds and real Treasury and ICE BofA moves.'}</span>
        <ExternalLink className="h-3 w-3" />
      </div>
    </div>
  )
}

function Fact({ label, value, icon, mono }: { label: string; value: string; icon?: React.ReactNode; mono?: boolean }) {
  return (
    <div className="min-w-0 rounded border border-white/5 bg-white/[0.02] px-2 py-1">
      <div className="flex items-center gap-1 text-[9px] uppercase tracking-wider text-slate-500">{icon}{label}</div>
      <div className={cn('truncate text-slate-200', mono && 'font-mono')} title={value}>{value}</div>
    </div>
  )
}
