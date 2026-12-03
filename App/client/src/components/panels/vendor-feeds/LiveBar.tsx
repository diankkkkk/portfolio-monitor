import { useEffect, useState } from 'react'
import { AlertTriangle, Check, Loader2, Play, Square, Zap } from 'lucide-react'
import { cn } from '@/lib/utils'
import { useLive } from './live'
import { CadenceDot, Tip, TipCard } from './InfoTip'
import { type CadenceKey, type PathKey } from './api'

const fmtBp = (v: number | null | undefined) => (v == null ? 'n/a' : `${v > 0 ? '+' : ''}${v.toFixed(1)}`)
const STARTING = ['QUEUED', 'CREATED', 'WAITING_FOR_RESOURCES', 'INITIALIZING', 'SETTING_UP_TABLES', 'RESETTING']
const PIPES = [
  { k: 'feed', name: 'Feed job', what: 'Simulated vendors. Each message goes to Lakebase (hot path) and through Zerobus Ingest to Delta bronze' },
  { k: 'record', name: 'Record pipeline', what: 'Delta bronze → micro-batch → silver (enriched)' },
] as const
/** Stop is held back briefly after Go live: the button sits where Go live was, so a double click must not stop it. */
const STOP_GUARD_MS = 20_000

/** Control and telemetry strip for the real-time tick stream. */
export default function LiveBar() {
  const live = useLive()
  const p = live.pipeline.pipelines
  const states = PIPES.map((x) => ({ ...x, s: p?.[x.k]?.state, u: p?.[x.k]?.update_state }))
  const up = states.filter((x) => x.s === 'RUNNING' && x.u === 'RUNNING').length
  const anyActive = states.some((x) => x.s === 'RUNNING' || STARTING.includes(x.u ?? ''))
  const starting = !live.streaming && (live.pipeline.want === true || anyActive)
  const stopping = states.some((x) => x.s === 'STOPPING') && live.pipeline.want === false
  const s = live.stats
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [])
  const guard = live.startedAt > 0 && now - live.startedAt < STOP_GUARD_MS
  const elapsed = live.startedAt ? Math.round((now - live.startedAt) / 1000) : null
  const problem = live.pipeline.problem ?? null
  const notice = !live.streaming && !starting ? live.pipeline.notice ?? null : null

  if (!live.available) {
    return (
      <div className="glass-card flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-1.5 text-[10px] text-slate-400">
        <span className="h-2 w-2 rounded-full bg-slate-600" />
        <span className="font-semibold uppercase tracking-wider">Intraday stream not deployed here</span>
        <span className="text-slate-500">
          Prices below are the 16:00 ET golden copy. The simulated intraday stream (feed job, Zerobus Ingest, Lakebase) is not deployed in this workspace.
        </span>
      </div>
    )
  }

  return (
    <div className={cn('glass-card flex flex-wrap items-center gap-x-4 gap-y-1 px-3 py-1.5 font-mono text-[10.5px]', live.streaming && 'border-emerald-400/20')}>
      <div className="flex items-center gap-2 font-sans">
        <span className="relative flex h-2 w-2">
          {live.streaming && <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-60" />}
          <span className={cn('relative inline-flex h-2 w-2 rounded-full', live.streaming ? 'bg-emerald-400' : starting && problem ? 'bg-red-500' : starting ? 'bg-amber-400' : 'bg-slate-600')} />
        </span>
        <span className={cn('text-[10px] font-semibold uppercase tracking-wider', live.streaming ? 'text-emerald-300' : starting && problem ? 'text-red-400' : starting ? 'text-amber-300' : 'text-slate-400')}>
          {live.streaming ? 'Streaming · SIM' : stopping ? 'Stopping' : starting && problem ? `Start failed, ${up}/${PIPES.length} up` : starting ? `Starting stream ${up}/${PIPES.length}` : 'Intraday stream off'}
        </span>
        <span className="text-[10px] text-slate-500">
          <Zap className="mr-0.5 inline h-3 w-3 text-accent-400" />
          Simulated feeds → Lakebase serving cache → app, and → Zerobus Ingest → Delta, the governed record.
        </span>
      </div>

      {live.streaming ? (
        <>
          <Kv k="updates/s" v={s.tps?.toFixed(0) ?? 'n/a'} cadence="telemetry" tip={{ title: 'Updates per second', body: 'Rows committed to Lakebase live.ticks in the last 5 s, divided by 5. All intraday sources together.', path: 'telemetry' }} />
          <Kv k="publish→Lakebase p50" v={s.p50_ms != null ? `${s.p50_ms.toFixed(0)} ms` : 'n/a'} tone="text-emerald-300" cadence="telemetry" tip={{ title: 'Hot-path latency, median', body: 'Lakebase commit time (ingested_at, stamped by a Postgres trigger) minus the publish time (event_ts, stamped by the simulated feed handler), last 5 s. Two different clocks, so a few ms of skew is possible. Covers the feed job\'s 50 ms write batch and the Postgres commit. It does not include the app hop: a 400 ms poll and a 250 ms screen refresh.', path: 'telemetry' }} />
          <Kv k="p99" v={s.p99_ms != null ? `${s.p99_ms.toFixed(0)} ms` : 'n/a'} cadence="telemetry" tip={{ title: 'Hot-path latency, 99th percentile', body: 'Same measure and clocks as p50, 99th percentile over the last 5 s. Excludes the app hop.', path: 'telemetry' }} />
          <Kv k="UST intraday" v={`${fmtBp(s.rate_bp)} bp`} tone={(s.rate_bp ?? 0) > 0 ? 'text-red-400' : 'text-emerald-400'} cadence="factor" tip={{ title: 'Treasury rate move since EOD', body: 'Intraday rate factor on the latest tick, bp versus the EOD curve. Positive = yields up = bond prices down. Drives every bond\'s model fair value through its rate duration.', path: 'hot', source: 'MKT' }} />
          <Kv k="IG OAS intraday" v={`${fmtBp(s.spread_bp)} bp`} tone={(s.spread_bp ?? 0) > 0 ? 'text-red-400' : 'text-emerald-400'} cadence="factor" tip={{ title: 'IG credit spread move since EOD', body: 'Intraday spread factor on the latest tick, bp versus the EOD ICE BofA IG OAS. HY moves 3x and distressed 7x this (spread beta).', path: 'hot', source: 'MKT' }} />
          <Kv k="seq" v={s.seq?.toLocaleString() ?? 'n/a'} cadence="stream" tip={{ title: 'Message sequence number', body: 'Highest seq committed. Assigned by the feed job and carried to Lakebase and to Delta, which is how the two are compared row by row.', path: 'telemetry' }} />
        </>
      ) : starting ? (
        <span className="flex items-center gap-3 font-sans text-[10px] text-slate-400">
          {states.map((x) => {
            const ok = x.s === 'RUNNING' && x.u === 'RUNNING'
            const bad = !ok && (x.u === 'FAILED' || x.u === 'CANCELED' || x.s === 'FAILED')
            return (
              <Tip key={x.k} content={<TipCard title={x.name} rows={[['Does', x.what], ['State', `${x.s ?? 'n/a'} / ${x.u ?? 'n/a'}`]]} note="Serverless compute starts in about 60 to 90 s. The tape fills once the feed job runs; silver follows once the record pipeline runs." />}>
                <span className="flex items-center gap-1">
                  {ok ? <Check className="h-3 w-3 text-emerald-400" /> : bad && problem ? <AlertTriangle className="h-3 w-3 text-red-400" /> : <Loader2 className="h-3 w-3 animate-spin text-amber-300" />}
                  <span className={ok ? 'text-emerald-300' : bad && problem ? 'text-red-300' : 'text-slate-300'}>{x.name}</span>
                  {!ok && <span className="font-mono text-[9px] text-slate-500">{(x.u ?? x.s ?? '').toLowerCase().replace(/_/g, ' ')}</span>}
                </span>
              </Tip>
            )
          })}
          <span className="text-slate-500">serverless start usually 60 to 90 s{elapsed != null ? ` · ${elapsed}s` : ''}</span>
        </span>
      ) : (
        <span className="font-sans text-[10px] text-slate-500">
          Prices below are the 16:00 ET golden copy. Go live to stream simulated market factors and exchange trades (every second), ICE CEP (each bond about once a minute), TRACE prints and hourly BVAL snapshots.
        </span>
      )}

      <div className="ml-auto flex items-center gap-2 font-sans">
        {live.error && <span className="max-w-[320px] truncate text-[10px] text-red-300" title={live.error}>{live.error}</span>}
        {!live.connected && <span className="text-[10px] text-amber-300">reconnecting...</span>}
        {live.streaming || starting ? (
          <button
            onClick={live.stop}
            disabled={live.busy || stopping || guard}
            title={guard ? 'Available in a few seconds, so a double click on Go live cannot stop the stream' : 'Cancel the feed job and stop the record pipeline. The server also stops them after 10 minutes with no viewers or 90 minutes of runtime.'}
            className="flex items-center gap-1 rounded border border-white/10 px-2 py-0.5 text-[10px] font-semibold text-slate-300 hover:bg-white/5 disabled:opacity-40"
          >
            {live.busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Square className="h-3 w-3" />} Stop stream
          </button>
        ) : (
          <button onClick={live.start} disabled={live.busy || stopping} className="flex items-center gap-1 rounded bg-emerald-600/80 px-2 py-0.5 text-[10px] font-semibold text-white hover:bg-emerald-500 disabled:opacity-50">
            {live.busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Play className="h-3 w-3" />} Go live
          </button>
        )}
      </div>
      {problem && (live.streaming || starting) && (
        <p role="alert" className="flex basis-full items-start gap-1 rounded border border-red-400/20 bg-red-400/10 px-2 py-1 font-sans text-[10px] text-red-300">
          <AlertTriangle className="mt-px h-3 w-3 flex-shrink-0" /> {problem}
        </p>
      )}
      {notice && (
        <p role="status" className="basis-full rounded border border-amber-400/20 bg-amber-400/10 px-2 py-1 font-sans text-[10px] text-amber-300">{notice}</p>
      )}
    </div>
  )
}

function Kv({ k, v, tone, cadence, tip }: { k: string; v: string; tone?: string; cadence: CadenceKey; tip: { title: string; body: string; path: PathKey; source?: string } }) {
  return (
    <Tip content={<TipCard title={tip.title} value={v} source={tip.source ?? 'PIPE'} path={tip.path} cadence={cadence} rows={[['How', tip.body]]} />}>
      <span className="flex cursor-help items-baseline gap-1">
        <CadenceDot k={cadence} inline />
        <span className="font-sans text-[9px] uppercase tracking-wider text-slate-500">{k}</span>
        <span className={tone ?? 'text-slate-200'}>{v}</span>
      </span>
    </Tip>
  )
}
