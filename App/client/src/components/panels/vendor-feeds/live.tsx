import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { liveStreamDeployed } from '@/lib/databricksLinks'

/**
 * Intraday pricing sources: simulated feed job -> Lakebase (and Zerobus -> Delta) -> /api/vendor-feeds/live/stream (SSE).
 * Sources (the `vendor` field): MKT market factors, EXCH exchange trades, ICE continuous evaluated pricing,
 * TRACE corporate bond prints, BVAL hourly snapshots. Each row has three clocks: asof (price as-of time),
 * pub (published by the source) and ts (committed in Lakebase).
 * One EventSource per page; quotes are kept in a ref and published to React at most every FLUSH_MS.
 */

export type LiveSource = 'MKT' | 'EXCH' | 'ICE' | 'TRACE' | 'BVAL'
/** Sources that produce an evaluated or exchange mark. TRACE prints and market factors are evidence, not marks. */
export const MARK_SOURCES: string[] = ['ICE', 'BVAL', 'EXCH']

export interface LiveQuote {
  security_id: string
  vendor: string
  vendor_rank: number
  display_ticker: string
  liq_class: string
  price: number
  prev_price: number | null
  eod_price: number
  consensus: number
  tolerance: number | null
  breach: boolean
  n_ticks: number
  trade_size: number | null
  side: 'B' | 'S' | 'D' | null
  odd_lot: boolean | null
  asof: number
  pub: number
  ts: number
}

export interface SourceStat {
  source: string
  n: number
  instruments: number
  src_p50_s: number | null
  src_max_s: number | null
  pipe_p50_ms: number | null
  age_s: number | null
  last_asof: number | null
}

export interface LiveBreach {
  id: number
  seq: number
  security_id: string
  vendor: string
  display_ticker: string
  price: number
  consensus: number
  tolerance: number
  trade_size: number | null
  asof: number
  event_ts: number
  ts: number
}

export interface LiveStats {
  n?: number
  tps?: number
  p50_ms?: number | null
  p99_ms?: number | null
  age_s?: number | null
  rate_bp?: number | null
  spread_bp?: number | null
  seq?: number | null
  sources?: SourceStat[]
}

export interface LiveGolden {
  security_id: string
  price: number
  source: string
  eod_price: number
  breach: boolean
  asof: number
  ts: number
}

export interface Factors {
  /** UST 10Y move since EOD, bp */
  rate_bp: number
  /** IG OAS move since EOD, bp (HY and distressed scale it by their spread beta) */
  spread_bp: number
  asof: number
  ts: number
}

/** Spread beta to IG OAS by liquidity class, same map as the pipelines (vendor_feed_common.SPREAD_BETA). */
export const SPREAD_BETA: Record<string, number> = { IG: 1, HY: 3, DISTRESSED: 7, SECURITIZED: 0.8, EQUITY: 0, MARKET: 0 }

/**
 * True where the intraday stream models the security: corporate and securitized bonds, off Treasuries and corporate OAS.
 * Municipals, loans and Level 3 positions are priced at end of day only.
 */
export const hasIntradayModel = (liqClass: string): boolean => ['IG', 'HY', 'DISTRESSED', 'SECURITIZED'].includes(liqClass)

/** Model fair value now: EOD consensus moved by the live factors through rate and spread duration (as in enrich()). */
export function fairValue(f: Factors, eodConsensus: number, durRate: number, durSpread: number, liqClass: string): number {
  return eodConsensus - (durRate * f.rate_bp + durSpread * f.spread_bp * (SPREAD_BETA[liqClass] ?? 1)) / 100
}

export type PipelineState = 'UNKNOWN' | 'IDLE' | 'STARTING' | 'RUNNING' | 'STOPPING' | 'FAILED' | string

interface LiveCtx {
  /** False where the intraday stream is not deployed: nothing connects and Go live is not offered. */
  available: boolean
  connected: boolean
  streaming: boolean
  /** `problem`: a pipeline that failed to start or stay up. `notice`: why the server stopped the stream by itself. */
  pipeline: { state?: PipelineState; update_state?: string; want?: boolean | null; problem?: string | null; notice?: string | null; pipelines?: Record<'feed' | 'record', { state?: PipelineState; update_state?: string }> }
  stats: LiveStats
  error: string | null
  version: number
  quotes: Map<string, LiveQuote>
  bySecurity: (id: string) => LiveQuote[]
  market: (ticker: string) => LiveQuote | null
  golden: (id: string) => LiveGolden | null
  breaches: LiveBreach[]
  tape: LiveQuote[]
  /** Newest-first tape for one source; sparse sources (TRACE, BVAL) keep their own history. */
  tapeFor: (source: string) => LiveQuote[]
  /** Intraday factor moves since the EOD anchor, from the streamed MKT quotes (~1 update/s). */
  factors: () => Factors | null
  start: () => Promise<void>
  stop: () => Promise<void>
  busy: boolean
  /** ms epoch of the last Go live in this browser (0 after Stop) */
  startedAt: number
}

const Ctx = createContext<LiveCtx | null>(null)
const FLUSH_MS = 250
const TAPE = 120

export function LiveFeedProvider({ children }: { children: ReactNode }) {
  const quotes = useRef(new Map<string, LiveQuote>())
  const bySec = useRef(new Map<string, Map<string, LiveQuote>>())
  const tapeRef = useRef<LiveQuote[]>([])
  const tapeBySrc = useRef(new Map<string, LiveQuote[]>())
  const dirty = useRef(false)
  const [version, setVersion] = useState(0)
  const [connected, setConnected] = useState(false)
  const [stats, setStats] = useState<LiveStats>({})
  const [pipeline, setPipeline] = useState<LiveCtx['pipeline']>({})
  const [breaches, setBreaches] = useState<LiveBreach[]>([])
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [startedAt, setStartedAt] = useState(0)

  const apply = useCallback((all: LiveQuote[], toTape: boolean) => {
    // The poller re-sends rows at its time boundary; drop ones already applied.
    const rows = all.filter((q) => quotes.current.get(`${q.security_id}|${q.vendor}`)?.ts !== q.ts)
    for (const q of rows) {
      const k = `${q.security_id}|${q.vendor}`
      quotes.current.set(k, q)
      let m = bySec.current.get(q.security_id)
      if (!m) bySec.current.set(q.security_id, (m = new Map()))
      m.set(q.vendor, q)
    }
    if (toTape && rows.length) {
      tapeRef.current = [...rows.slice(-TAPE).reverse(), ...tapeRef.current].slice(0, TAPE)
      const grouped = new Map<string, LiveQuote[]>()
      for (const q of rows) grouped.set(q.vendor, [...(grouped.get(q.vendor) ?? []), q])
      for (const [src, qs] of grouped) tapeBySrc.current.set(src, [...qs.slice(-TAPE).reverse(), ...(tapeBySrc.current.get(src) ?? [])].slice(0, TAPE))
    }
    if (rows.length) dirty.current = true
  }, [])

  const available = liveStreamDeployed()

  useEffect(() => {
    if (!available) return
    const es = new EventSource('/api/vendor-feeds/live/stream')
    es.onopen = () => setConnected(true)
    es.onerror = () => setConnected(false)
    es.addEventListener('snapshot', (ev) => {
      const d = JSON.parse((ev as MessageEvent).data)
      quotes.current.clear()
      bySec.current.clear()
      tapeRef.current = []
      tapeBySrc.current.clear()
      // Seed per-source tapes from the latest quote per instrument so sparse sources are not empty on connect.
      apply(d.quotes ?? [], false)
      for (const q of [...(d.quotes ?? [])].sort((a: LiveQuote, b: LiveQuote) => b.ts - a.ts)) {
        const t = tapeBySrc.current.get(q.vendor) ?? []
        if (t.length < TAPE) tapeBySrc.current.set(q.vendor, [...t, q])
      }
      dirty.current = true
      setBreaches(d.breaches ?? [])
      setStats(d.stats ?? {})
      setPipeline(d.pipeline ?? {})
      setError(d.error ?? null)
    })
    es.addEventListener('delta', (ev) => {
      const d = JSON.parse((ev as MessageEvent).data)
      apply(d.quotes ?? [], true)
      if (d.breaches?.length) setBreaches((b) => [...b, ...d.breaches].slice(-60))
      if (d.stats) setStats(d.stats)
      if (d.pipeline) setPipeline(d.pipeline)
      setError(d.error ?? null)
    })
    const t = setInterval(() => {
      if (dirty.current) {
        dirty.current = false
        setVersion((v) => v + 1)
      }
    }, FLUSH_MS)
    return () => {
      clearInterval(t)
      es.close()
    }
  }, [apply, available])

  const call = useCallback(async (action: 'start' | 'stop') => {
    setBusy(true)
    try {
      const res = await fetch(`/api/vendor-feeds/live/${action}`, { method: 'POST' })
      const body = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(body.detail ?? body.error ?? `HTTP ${res.status}`)
      setPipeline(body)
      setStartedAt(action === 'start' ? Date.now() : 0)
      setError(null)
    } catch (e) {
      setError(String(e))
    } finally {
      setBusy(false)
    }
  }, [])

  const streaming = connected && !error && (stats.age_s ?? 99) < 5 && (stats.n ?? 0) > 0

  const value = useMemo<LiveCtx>(() => ({
    available, connected, streaming, pipeline, stats, error, version, busy, breaches, startedAt,
    quotes: quotes.current,
    tape: tapeRef.current,
    tapeFor: (source) => tapeBySrc.current.get(source) ?? [],
    bySecurity: (id) => [...(bySec.current.get(id)?.values() ?? [])],
    market: (ticker) => bySec.current.get(`MKT_${ticker}`)?.get('MKT') ?? null,
    golden: (id) => {
      // Indicative mark, same rule as the EOD golden copy over the intraday mark sources: first source in the
      // hierarchy whose quote is inside tolerance. The price of record stays the 16:00 ET EOD golden copy.
      const qs = [...(bySec.current.get(id)?.values() ?? [])].filter((q) => MARK_SOURCES.includes(q.vendor)).sort((a, b) => a.vendor_rank - b.vendor_rank)
      if (!qs.length) return null
      const pick = qs.find((q) => !q.breach) ?? qs[0]
      return { security_id: id, price: pick.price, source: pick.vendor, eod_price: pick.eod_price, breach: pick.breach, asof: pick.asof, ts: pick.ts }
    },
    factors: () => {
      const u = bySec.current.get('MKT_UST10Y')?.get('MKT')
      const ig = bySec.current.get('MKT_BAMLC0A0CM')?.get('MKT')
      if (!u || !ig) return null
      return { rate_bp: (u.price - u.eod_price) * 100, spread_bp: ig.price - ig.eod_price, asof: Math.max(u.asof, ig.asof), ts: Math.max(u.ts, ig.ts) }
    },
    start: () => call('start'),
    stop: () => call('stop'),
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }), [available, connected, streaming, pipeline, stats, error, version, busy, breaches, startedAt, call])

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useLive(): LiveCtx {
  const c = useContext(Ctx)
  if (!c) throw new Error('useLive outside LiveFeedProvider')
  return c
}

/** Flash green/red for a moment when a value changes. */
export function useFlash(value: number | null | undefined): '' | 'up' | 'down' {
  const prev = useRef(value)
  const [dir, setDir] = useState<'' | 'up' | 'down'>('')
  useEffect(() => {
    if (value == null || prev.current == null || value === prev.current) {
      prev.current = value
      return
    }
    setDir(value > prev.current ? 'up' : 'down')
    prev.current = value
    const t = setTimeout(() => setDir(''), 600)
    return () => clearTimeout(t)
  }, [value])
  return dir
}

export const flashClass = (d: '' | 'up' | 'down') =>
  d === 'up' ? 'bg-emerald-500/25 transition-none' : d === 'down' ? 'bg-red-500/25 transition-none' : 'transition-colors duration-700'

/** Human source latency: 0.4 s, 48 s, 17 min. */
export const lag = (s: number | null | undefined) =>
  s == null ? 'n/a' : s < 1 ? '<1 s' : s < 90 ? `${Math.round(s)} s` : `${Math.round(s / 60)} min`

const etDay = (ms: number) => new Date(ms).toLocaleDateString('en-US', { timeZone: 'America/New_York', month: 'short', day: 'numeric' })

/** Date prefix ('Nov 8 ') for a time that is not today in New York, so an older quote is never read as current. */
export const dayIfOld = (epoch: number) => (etDay(epoch * 1000) === etDay(Date.now()) ? '' : `${etDay(epoch * 1000)} `)

export const clock = (epoch: number) =>
  new Date(epoch * 1000).toLocaleTimeString('en-US', { timeZone: 'America/New_York', hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' }) +
  '.' + String(Math.floor((epoch % 1) * 1000)).padStart(3, '0')
