import { useQuery } from '@tanstack/react-query'
import { ArrowRight, Database, Radio, Zap } from 'lucide-react'
import { cn } from '@/lib/utils'
import { lag, useLive } from './live'
import { CadenceDot, Tip, TipCard } from './InfoTip'
import { type PathKey } from './api'
import { vendorStream } from '@/lib/databricksLinks'

/** Job id, and the first block of a pipeline id as the Pipelines list shows it. */
const shortId = (key: 'feed' | 'record') => (key === 'feed' ? vendorStream().feed : vendorStream().record.slice(0, 8))

interface RecordStats {
  sources: { source: string; rows_today: number; instruments: number; breaches_today: number; publish_to_delta_p50_s: number | null }[]
  raw: { raw_rows?: number; freshness_s?: number | null; last_published_ts?: string | null }
  parity: { compared: number; matched: number; missing_in_lakebase: number }
}

const useRecord = (streaming: boolean, deployed: boolean) =>
  useQuery<RecordStats>({
    queryKey: ['vf', 'record'],
    queryFn: async () => {
      const r = await fetch('/api/vendor-feeds/live/record')
      const body = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(body.detail ?? body.error ?? `HTTP ${r.status}`)
      return body
    },
    enabled: deployed,
    refetchInterval: streaming ? 15_000 : false,
    staleTime: 10_000,
  })

/**
 * Wiring of the intraday feeds, with no message bus: one feed job writes each message twice. Hot: enriched straight
 * into Lakebase for the tape. Record: through Zerobus Ingest into Delta bronze (append-only), then a micro-batch
 * pipeline into silver (enriched). Delta is the governed record; Lakebase is a serving cache that can be rebuilt
 * from it. Same rows in both, compared by seq.
 */
export default function DataPath() {
  const live = useLive()
  const p: Partial<NonNullable<typeof live.pipeline.pipelines>> = live.pipeline.pipelines ?? {}
  const rec = useRecord(live.streaming, live.available)
  const r = rec.data
  const delta = r?.sources.length ? Math.max(...r.sources.map((s) => s.publish_to_delta_p50_s ?? 0)) : null
  const rows = r?.sources.reduce((a, s) => a + s.rows_today, 0)
  const parityOk = r && r.parity.compared > 0 && r.parity.matched === r.parity.compared

  // The card describes pipelines of the intraday stream; it has nothing to show where that is not deployed.
  if (!live.available) return null

  return (
    <div className="glass-card flex flex-wrap items-stretch gap-2 px-3 py-2 text-[10px]">
      <Node
        icon={<Radio className="h-3.5 w-3.5" />}
        title="Feed job · SIM"
        state={p.feed?.state}
        tip={{ title: 'Simulated vendor feed handlers', path: 'hot', rows: [['Job', `${shortId('feed')} · serverless Python, started by Go live`], ['Data', 'Simulated. No tick on this page comes from a vendor.'], ['Publishes', 'Illustrative cadences: MKT ~1/s per factor, EXCH ~0.5/s per name, ICE each bond about once a minute, TRACE ~0.25 prints/s, BVAL hourly at :15 to :19'], ['Feeds', 'mkt.factors, exch.trades, ice.cep, trace.prints, bval.snapshots (the feed column)'], ['Writes', 'each message to Lakebase and to Zerobus Ingest, with one seq'], ['Production', 'the vendors\' own APIs and feeds, for example B-PIPE, ICE CEP, FINRA BTDS, BVAL Data License']] }}
        lines={['ICE CEP, TRACE, BVAL, exchange, market factors', 'simulated feed handlers, no message bus']}
      />
      <div className="flex flex-col justify-center gap-1">
        <div className="flex items-center gap-2">
          <Arrow />
          <Node
            icon={<Zap className="h-3.5 w-3.5" />}
            title="Hot · direct write → Lakebase cache"
            state={p.feed?.state}
            tone="emerald"
            cadence="telemetry"
            tip={{ title: 'Hot path', path: 'hot', rows: [['Writer', `feed job ${shortId('feed')}, enriched in Python with the same formulas as silver`], ['Batch', 'upserts every 50 ms'], ['Writes', 'Lakebase live.ticks (20k-slot ring buffer); triggers keep live.quotes and live.breaches'], ['Role', 'Serving cache. It can be rebuilt from Delta, which is the governed record.'], ['Latency', live.streaming ? `p50 ${live.stats.p50_ms?.toFixed(0) ?? 'n/a'} ms, p99 ${live.stats.p99_ms?.toFixed(0) ?? 'n/a'} ms, last 5 s, publish to Lakebase commit` : 'stream off'], ['Clocks', 'Publish time is stamped by the feed job, commit time by Postgres. The app hop (400 ms poll, 250 ms screen refresh) is not included.'], ['Feeds', 'this page: tape, quotes, indicative marks, breaches']] }}
            lines={[
              'enriched in the feed job · 50 ms batches',
              live.streaming ? `publish → Lakebase p50 ${live.stats.p50_ms?.toFixed(0) ?? 'n/a'} ms, p99 ${live.stats.p99_ms?.toFixed(0) ?? 'n/a'} ms` : 'live tape, alerts, indicative marks',
            ]}
          />
        </div>
        <div className="flex items-center gap-2">
          <Arrow />
          <Node
            icon={<Database className="h-3.5 w-3.5" />}
            title="Record · Zerobus Ingest → Delta (governed record)"
            state={p.record?.state}
            tone="sky"
            cadence="record"
            tip={{ title: 'Record path', path: 'record', rows: [['Ingest', 'Zerobus Ingest from the feed job into bronze.intraday_raw (append-only; durable in ~150 ms, in the table in ~5 s)'], ['Pipeline', `${shortId('record')} · micro-batch bronze → silver.intraday_ticks (same formulas as the hot path). The app never starts it with a full refresh.`], ['Role', 'Governed record in Unity Catalog. Lakebase can be rebuilt from it.'], ['Rows today (UTC)', rows?.toLocaleString() ?? 'n/a'], ['publish → silver p50', `${lag(delta)} (silver is refreshed every 30 s; bronze lands in about 5 s)`], ['Bronze freshness', r ? `${lag(r.raw.freshness_s)} since the newest message Zerobus landed` : 'n/a'], ['Used for', 'durable record of the simulated stream, challenges, intraday history chart']] }}
            lines={[
              'Zerobus → bronze.intraday_raw (append-only) → silver.intraday_ticks',
              r ? `${rows?.toLocaleString() ?? 0} rows today (UTC) · bronze freshness ${lag(r.raw.freshness_s)} · publish → silver p50 ${lag(delta)}` : 'durable record: challenges, history',
            ]}
          />
        </div>
      </div>
      <Tip content={<TipCard title="Lakebase = Delta parity" value={r && r.parity.compared ? `${r.parity.matched}/${r.parity.compared}` : 'n/a'} path="record" cadence="record"
        rows={[['How', 'Delta silver rows published 30 s to 3 min ago, matched by seq to the Lakebase ring buffer; vendor, security, price, fair value and breach flag must be identical'], r && ['Not in ring', `${r.parity.missing_in_lakebase} (slot already overwritten)`], ['Refresh', 'every 15 s while streaming']]} />}>
      <div className="ml-auto flex min-w-[170px] cursor-help flex-col justify-center rounded border border-white/5 bg-white/[0.02] px-2 py-1">
        <div className="text-[9px] uppercase tracking-wider text-slate-500">Lakebase = Delta</div>
        {r && r.parity.compared > 0 ? (
          <div className={cn('font-mono text-[11px] font-semibold', parityOk ? 'text-emerald-300' : 'text-red-300')}>
            {r.parity.matched.toLocaleString()} / {r.parity.compared.toLocaleString()} rows identical
          </div>
        ) : (
          <div className="font-mono text-[11px] text-slate-500">{live.streaming ? 'checking...' : 'stream off'}</div>
        )}
        <div className="text-[9px] text-slate-500">last 3 min, by seq</div>
      </div>
      </Tip>
    </div>
  )
}

function Arrow() {
  return <ArrowRight className="h-3.5 w-3.5 flex-shrink-0 self-center text-slate-600" />
}

function Node({ icon, title, lines, state, tone, tip, cadence }: {
  icon: React.ReactNode; title: string; lines: string[]; state?: string; tone?: 'emerald' | 'sky'
  tip: { title: string; path: PathKey; rows: [string, string][] }; cadence?: 'telemetry' | 'record'
}) {
  const on = state === 'RUNNING'
  return (
    <Tip content={<TipCard title={tip.title} value={state} path={tip.path} cadence={cadence} rows={tip.rows} />}>
    <div className={cn('min-w-0 cursor-help rounded border px-2 py-1', tone === 'emerald' ? 'border-emerald-400/15 bg-emerald-400/[0.04]' : tone === 'sky' ? 'border-sky-400/15 bg-sky-400/[0.04]' : 'border-white/5 bg-white/[0.02]')}>
      <div className="flex items-center gap-1.5 font-semibold text-slate-200">
        <span className={tone === 'emerald' ? 'text-emerald-300' : tone === 'sky' ? 'text-sky-300' : 'text-slate-400'}>{icon}</span>
        {title}
        {state != null && <span className={cn('h-1.5 w-1.5 rounded-full', on ? 'bg-emerald-400' : 'bg-slate-600')} />}
        {cadence && <CadenceDot k={cadence} inline />}
      </div>
      {lines.map((l) => <div key={l} className="truncate text-[9.5px] text-slate-500">{l}</div>)}
    </div>
    </Tip>
  )
}
