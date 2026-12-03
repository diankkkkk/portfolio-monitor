import { useQuery } from '@tanstack/react-query'

const STALE = 60_000

async function get<T>(url: string): Promise<T> {
  const res = await fetch(url)
  const payload = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(payload.error ?? payload.detail ?? `Request failed (${res.status})`)
  return payload as T
}

export type Row = Record<string, any>

export interface Delivery {
  feed_id: string
  business_date: string
  status: 'DELIVERED' | 'LATE' | 'PARTIAL' | 'MISSING' | 'PENDING'
  arrival_ts: string | null
  expected_ts: string
  minutes_vs_sla: number | null
  row_count: number
  expected_rows: number | null
  schema_drift: boolean
  detail: string | null
  /**
   * fetched: arrival_ts is the time the ingest run really fetched the public source.
   * filing_date: the SEC filing date is real, the time of day is not recorded.
   * modeled: a simulated arrival time. `observed` is the value written by older job runs, whose times were
   * modeled too, so it is shown as modeled.
   */
  arrival_basis: 'fetched' | 'filing_date' | 'modeled' | 'observed'
}

export const basisLabel = (b: Delivery['arrival_basis'] | null | undefined): string =>
  b === 'fetched' ? 'fetched by the ingest job' : b === 'filing_date' ? 'SEC filing date, time of day not recorded' : 'modeled'

export interface Feed {
  feed_id: string
  vendor: string
  feed_name: string
  category: string
  delivery_method: string
  sla_hour_et: number | null
  cadence: string
  source_type: 'REAL' | 'SIMULATED'
  marketplace_alternative: string | null
  landing_path: string | null
  latest: Delivery | null
  next: Delivery | null
  history: Delivery[]
  on_time_pct: number | null
  exceptions_today: number
  open_challenges: number
  dq_failed: number
}

export interface Summary {
  as_of_date: string
  securities: number
  priced: number
  exceptions: number
  committee_priced: number
  fallback_priced: number
  open_challenges: number
  avg_days_to_resolve: number | null
  challenges_won: number
  challenges_resolved: number
  /** The anchor funds whose N-PORT holdings make up the book. */
  fund_names: string[]
  /** Reporting periods of the filings the book comes from, for example "2026-06-30 and 2026-08-31". */
  nport_period: string
  last_ingest_ts: string
}

export interface SecurityRow {
  security_id: string
  display_ticker: string
  issuer_name: string
  /** Tickers of the anchor funds that hold the security, comma separated. */
  funds: string
  asset_cat: string
  liq_class: string
  sp_rating: string | null
  moodys_rating: string | null
  fitch_rating: string | null
  split_ig_hy: boolean
  nport_value_usd: number
  nport_pct_nav: number
  fair_value_level: string | null
  primary_vendor: string
  index_membership: string | null
  golden_price: number | null
  prev_price: number | null
  golden_source: string
  method: string
  status: string
  issues: string | null
  n_vendors: number
  dispersion: number
  tolerance: number
  open_challenges: number
  consensus_price: number | null
  as_of_date: string
  dur_rate: number
  dur_spread: number
}

export interface FeedEvent {
  event_ts: string
  business_date: string
  feed_id: string
  event_type: string
  severity: 'OK' | 'INFO' | 'WARN' | 'ERROR'
  security_id: string | null
  message: string
  vendor: string | null
  feed_name: string | null
  source_type?: 'REAL' | 'SIMULATED' | null
}

/** Landing folder of a feed. Only public feeds are fetched into the volume; simulated feeds have no file. */
export function landingPath(f: Pick<Feed, 'feed_id' | 'source_type' | 'landing_path'>): string | null {
  if (f.source_type !== 'REAL' || !f.landing_path) return null
  // Exchange closes come from the Yahoo fetch, which lands under yahoo_prices.
  return f.feed_id === 'vendor_exch' ? f.landing_path.replace(/vendor_exch$/, 'yahoo_prices') : f.landing_path
}

/** True where the vendor name and price on screen are simulated. EOD exchange closes are public data; every intraday tick is simulated. */
export const isSimVendor = (vendor: string | null | undefined, intraday = false): boolean =>
  !!vendor && vendor !== 'GOLDEN' && (intraday || vendor !== 'EXCH')

const q = <T,>(key: unknown[], url: string, enabled = true) =>
  // eslint-disable-next-line react-hooks/rules-of-hooks
  useQuery<T>({ queryKey: ['vf', ...key], queryFn: () => get<T>(url), staleTime: STALE, enabled })

export const useFeeds = () => q<Feed[]>(['feeds'], '/api/vendor-feeds/feeds')
export const useSummary = () => q<Summary>(['summary'], '/api/vendor-feeds/summary')
export interface Market { curve: Row[]; oas: Row[]; tsy10: Row[]; navs: Row[]; muni: Row[] }
export const useMarket = () => q<Market>(['market'], '/api/vendor-feeds/market')
export const useFeedData = (feedId: string | null) =>
  q<Row[]>(['feed-data', feedId], `/api/vendor-feeds/feeds/${feedId}/data`, !!feedId)
export const useSecurities = () => q<SecurityRow[]>(['securities'], '/api/vendor-feeds/securities')
export const useSecurity = (id: string | null) =>
  q<{ master: Row; prices: Row[]; golden: Row[]; challenges: Row[]; exceptions: Row[]; rating_actions: Row[] }>(
    ['security', id], `/api/vendor-feeds/securities/${id}`, !!id)
export const useEvents = () => q<FeedEvent[]>(['events'], '/api/vendor-feeds/events?limit=400')
export const useChallenges = () => q<{ stats: Row; rows: Row[] }>(['challenges'], '/api/vendor-feeds/challenges')
export const useExceptions = () => q<Row[]>(['exceptions'], '/api/vendor-feeds/exceptions')
export const useRatings = () => q<{ actions: Row[]; splits: Row[] }>(['ratings'], '/api/vendor-feeds/ratings')
export const useDq = () => q<Row[]>(['dq'], '/api/vendor-feeds/dq')
export const useFidelity = () => q<Row[]>(['fidelity'], '/api/vendor-feeds/fidelity')

/** Cash reconciliation of one fund, with its position break counts. */
export interface ReconFund {
  fund_ticker: string
  fund_name: string
  as_of_date: string
  opening_date: string
  ibor_balance_usd: number
  custody_balance_usd: number
  difference_usd: number
  open_items: number
  explained_usd: number
  unexplained_usd: number
  activity_rows: number
  positions: number
  position_breaks: number
  aged_breaks: number
  break_value_usd: number | null
}

export const useRecon = () => q<{ funds: ReconFund[]; position_breaks: Row[]; cash_activity: Row[] }>(['recon'], '/api/vendor-feeds/recon')

/** Reconciliation break types, in plain words. */
export const BREAK_LABEL: Record<string, string> = {
  TIMING: 'Trade date vs settlement', FAILED_TRADE: 'Failed trade', PAYDOWN_FACTOR: 'Paydown factor', PARTIAL_CALL: 'Partial call',
  SECURITY_NOT_SET_UP: 'Security not set up', PRICE_DIFFERENCE: 'Price difference', COUPON_NOT_RECEIVED: 'Coupon not received',
  DIVIDEND_NOT_RECEIVED: 'Dividend not received', FEE_NOT_BOOKED: 'Fee not booked', FLOW_ESTIMATE: 'Flow estimate vs final',
}

/** Timestamps are stored as UTC without zone; show them in New York time. */
export function etTime(ts: string | null | undefined, withDate = false): string {
  if (!ts) return 'n/a'
  const d = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(ts) ? ts : `${ts}Z`)
  return d.toLocaleString('en-US', {
    timeZone: 'America/New_York', hour: '2-digit', minute: '2-digit', hour12: false,
    ...(withDate ? { month: 'short', day: 'numeric' } : {}),
  })
}

export function slaLabel(h: number | null): string {
  if (h == null) return 'n/a'
  const nextDay = h >= 24
  const hh = Math.floor(h % 24)
  const mm = Math.round((h % 1) * 60)
  return `${String(hh).padStart(2, '0')}:${String(mm).padStart(2, '0')}${nextDay ? ' T+1' : ''}`
}

export const STATUS_TONE: Record<string, { dot: string; text: string; bar: string }> = {
  DELIVERED: { dot: 'bg-emerald-400', text: 'text-emerald-400', bar: 'var(--is-green-solid)' },
  LATE: { dot: 'bg-amber-400', text: 'text-amber-400', bar: 'var(--is-amber-solid)' },
  PARTIAL: { dot: 'bg-orange-400', text: 'text-orange-400', bar: 'var(--is-orange)' },
  MISSING: { dot: 'bg-red-500', text: 'text-red-400', bar: 'var(--is-red)' },
  PENDING: { dot: 'bg-slate-500', text: 'text-slate-400', bar: 'var(--is-muted)' },
}

export const VENDOR_COLORS: Record<string, string> = {
  ICE: 'var(--is-link)', BVAL: 'var(--is-amber-solid)', LSEG: 'var(--is-purple)', PDIR: 'var(--is-green-solid)', MARKIT: 'var(--is-magenta)', LPC: 'var(--is-purple)',
  BROKER: 'var(--is-red)', EXCH: 'var(--is-muted)', GOLDEN: 'var(--is-primary)', TRACE: 'var(--is-orange)', MKT: 'var(--is-series-2)',
}

export const VENDOR_NAMES: Record<string, string> = {
  ICE: 'ICE (IDC)', BVAL: 'Bloomberg BVAL', LSEG: 'LSEG Refinitiv', PDIR: 'PricingDirect', MARKIT: 'Markit Loans',
  LPC: 'LSEG LPC', BROKER: 'Broker quote', EXCH: 'Exchange close', GOLDEN: 'Golden copy', LA_PVC: 'Pricing committee (simulated)',
  TRACE: 'FINRA TRACE', MKT: 'Market factors',
}

/** Fund names as filed with the SEC are sometimes all capitals; show them in title case. */
export const fundTitle = (name: string): string =>
  name.toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase()).replace(/\bInc\b\.?/, 'Inc.')

export const fmtPx = (v: unknown, d = 3) => (v == null || Number.isNaN(Number(v)) ? 'n/a' : Number(v).toFixed(d))

// glossary for hover explanations (InfoTip.tsx)

/** Expected update frequency of a value. `fast` = visibly moves within seconds while the stream runs. */
export type CadenceKey = 'factor' | 'exch' | 'fair' | 'stream' | 'telemetry' | 'ice' | 'trace' | 'bval' | 'record' | 'eod' | 'daily' | 'static'
export const CADENCE: Record<CadenceKey, { short: string; label: string; expect: string; why: string; fast: boolean }> = {
  factor: { short: '1s', label: 'about every second', expect: '~1 update/s', why: 'UST yields and credit OAS tick continuously (B-PIPE style factor feed)', fast: true },
  exch: { short: '2s', label: 'every couple of seconds', expect: '~1 trade every 2 s per name', why: 'Listed equities and preferreds trade continuously on the consolidated tape', fast: true },
  fair: { short: '1s', label: 'about every second', expect: 'recomputed on every UST / OAS factor tick (~1/s)', why: 'Model value = EOD consensus moved by rate duration × UST move and spread duration × OAS move', fast: true },
  stream: { short: 'n/s', label: 'many times a second', expect: 'tens of rows per second across the book', why: 'All intraday sources merged, newest first', fast: true },
  telemetry: { short: '2s', label: 'every 2 seconds', expect: 'refreshed every 2 s from Lakebase', why: 'Rolling window over live.ticks computed by the app poller', fast: true },
  ice: { short: '~1m', label: 'about once a minute per bond', expect: '~1 evaluation per bond per minute on average, at random times, so one bond can wait 2 to 3 min (about 12 per second across the book)', why: 'Illustrative cadence for a continuous evaluated pricing feed: each bond is re-evaluated on a cycle, not per trade', fast: false },
  trace: { short: 'sparse', label: 'when a trade reports', expect: 'a few prints per minute across the book, each up to 15 min after execution', why: 'Most bonds do not trade every day; FINRA allows 15 minutes to report', fast: false },
  bval: { short: '1h', label: 'hourly', expect: 'one snapshot per hour, as of :00, delivered :15 to :20', why: 'Illustrative: the simulated BVAL feed publishes one snapshot per hour', fast: false },
  record: { short: '15s', label: 'every 15 seconds', expect: 'Delta stats re-queried every 15 s; bronze lands ~5 s after publish (Zerobus), silver every 30 s', why: 'Zerobus Ingest, a triggered micro-batch pipeline and a SQL warehouse query', fast: false },
  eod: { short: 'EOD', label: 'once a day', expect: 'once per business day (16:00 ET evaluations, built 21:30 ET)', why: 'Price of record in this demo; never changes intraday', fast: false },
  daily: { short: '1d', label: 'daily', expect: 'daily file or fetch', why: 'Reference, rating, index and public data arrive once a day', fast: false },
  static: { short: 'rare', label: 'rarely', expect: 'changes only with the N-PORT filing or reference data', why: 'Holdings and security terms', fast: false },
}

export type PathKey = 'hot' | 'record' | 'eod' | 'browser' | 'telemetry' | 'public' | 'nport' | 'events'
export const PATHS: Record<PathKey, string> = {
  hot: 'Hot path: simulated feed job → Lakebase live.ticks and live.quotes (tens of ms from publish to commit, on the feed job and Postgres clocks) → app SSE (adds a 400 ms poll and a 250 ms screen refresh). Lakebase is a serving cache that can be rebuilt from Delta.',
  record: 'Record path: feed job → Zerobus Ingest → Delta bronze.intraday_raw → micro-batch → silver.intraday_ticks (seconds). Delta is the governed record.',
  eod: 'EOD: vendor file → vendor_feeds_job (21:30 ET) → gold.golden_prices, the price of record',
  browser: 'Computed in the browser from values streamed on the hot path',
  telemetry: 'Lakebase live.ticks rolling window, computed by the app poller and pushed over SSE',
  public: 'Public source → daily ingest job → bronze → gold (Delta)',
  nport: 'SEC N-PORT filing → silver.security_master (Delta)',
  events: 'gold.feed_events (Delta), written by the EOD job; intraday breaches added from the hot path',
}

export const SOURCE_INFO: Record<string, { name: string; tag: 'PUBLIC' | 'SIM' | 'DERIVED'; note?: string }> = {
  MKT: { name: 'Market factors (UST yields, ICE BofA IG/HY OAS)', tag: 'SIM', note: 'Simulated intraday path around the real close (Treasury par curve and FRED ICE BofA). A factor moves prices; it is never a security mark.' },
  EXCH: { name: 'Exchange trades (consolidated tape)', tag: 'SIM', note: 'Simulated around the public Yahoo close (demo use only). For listed equity the exchange price is the primary mark.' },
  ICE: { name: 'ICE Continuous Evaluated Pricing', tag: 'SIM', note: 'Evaluated mark. Intraday marks are indicative; NAV uses the 16:00 ET evaluation.' },
  TRACE: { name: 'FINRA TRACE print', tag: 'SIM', note: 'Trade evidence, never a mark. Odd lots (< $100K) never raise breaches.' },
  BVAL: { name: 'Bloomberg BVAL hourly snapshot', tag: 'SIM', note: 'Evaluated mark, as of the top of the hour, delivered about 15 to 20 minutes later.' },
  LSEG: { name: 'LSEG Refinitiv evaluated price', tag: 'SIM' }, PDIR: { name: 'J.P. Morgan PricingDirect', tag: 'SIM' },
  MARKIT: { name: 'Markit loan price', tag: 'SIM' }, LPC: { name: 'LSEG LPC loan mark', tag: 'SIM' }, BROKER: { name: 'Broker quote', tag: 'SIM' },
  GOLDEN: { name: 'Golden copy (vendor_feeds_job)', tag: 'DERIVED', note: 'First vendor in the security\'s hierarchy that is inside tolerance of consensus and not stale; otherwise fallback, prior day or committee.' },
  LA_PVC: { name: 'Pricing committee fair value (simulated)', tag: 'SIM', note: 'Illustrative. Level 3 prices here are generated by the job, not set by a committee.' },
  INDICATIVE: { name: 'Indicative mark (browser, hot path)', tag: 'DERIVED', note: 'Same hierarchy rule as the golden copy over intraday marks (ICE, BVAL, exchange). Indicative only; the price of record stays the 16:00 ET golden copy.' },
  FAIR: { name: 'Model fair value', tag: 'DERIVED', note: 'EOD consensus moved by the intraday UST and OAS factors through the bond\'s rate and spread durations. Breach rule: |mark − fair value| > tolerance (ICE, BVAL, round-lot TRACE).' },
  TREASURY: { name: 'US Treasury par yield curve', tag: 'PUBLIC', note: 'Real public data, fetched daily from treasury.gov.' },
  FRED: { name: 'ICE BofA option-adjusted spreads via FRED', tag: 'PUBLIC', note: 'Real public data, fetched daily from FRED. Demo use only.' },
  NAV: { name: 'Fund NAV (Yahoo Finance)', tag: 'PUBLIC', note: 'Real published NAV, fetched daily. Demo use only.' },
  NPORT: { name: 'SEC N-PORT holdings', tag: 'PUBLIC', note: 'Real holdings of three public funds (American High-Income Trust, Fidelity Municipal Income, American Mutual) from their latest filings. Stand-in books, not Ironshore funds.' },
  INDEX: { name: 'Index level (Yahoo Finance)', tag: 'PUBLIC', note: 'Real daily close of the index, fetched daily. Demo use only.' },
  MUNI: { name: 'AAA municipal scale', tag: 'SIM', note: 'Simulated: an illustrative ratio to the real Treasury par curve per tenor. Not a licensed scale. Tax-exempt municipals are priced off it.' },
  PIPE: { name: 'Pipeline telemetry', tag: 'DERIVED' },
}

/** Illustrative tolerance per liquidity class, a demo assumption (absolute price points; equity is 1% of price). */
export const TOLERANCE_RULE: Record<string, string> = {
  IG: 'illustrative ±0.75 pt', HY: 'illustrative ±1.5 pt', DISTRESSED: 'illustrative ±3.0 pt', L3: 'illustrative ±3.0 pt', LOAN: 'illustrative ±1.0 pt',
  SECURITIZED: 'illustrative ±0.75 pt', EQUITY: 'illustrative ±1% of price', MUNI: 'illustrative ±0.75 pt', MUNI_HY: 'illustrative ±1.5 pt',
}
