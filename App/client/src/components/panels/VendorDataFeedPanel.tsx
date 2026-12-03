import { useEffect, useRef, useState } from 'react'
import { ChevronRight } from 'lucide-react'
import { cn } from '@/lib/utils'
import { ResourceRow } from '@/components/shared/ResourceBadge'
import { useEvents, useFeeds, useMarket, useRecon, useSecurities, useSummary, etTime, fundTitle, type Feed } from './vendor-feeds/api'
import FeedWatchlist from './vendor-feeds/FeedWatchlist'
import FeedDetail from './vendor-feeds/FeedDetail'
import QuoteBoard from './vendor-feeds/QuoteBoard'
import EventTape from './vendor-feeds/EventTape'
import MarketStrip from './vendor-feeds/MarketStrip'
import BottomTabs, { type Tab } from './vendor-feeds/BottomTabs'
import LiveBar from './vendor-feeds/LiveBar'
import PricingDay from './vendor-feeds/PricingDay'
import DataPath from './vendor-feeds/DataPath'
import { LiveFeedProvider } from './vendor-feeds/live'
import { CadenceDot, TipProvider } from './vendor-feeds/InfoTip'

/** "A, B and C" from the fund names as filed. */
function fundList(names: string[]): string {
  const t = names.map(fundTitle)
  return t.length > 1 ? `${t.slice(0, -1).join(', ')} and ${t[t.length - 1]}` : t[0] ?? ''
}

export default function VendorDataFeedPanel() {
  return (
    <LiveFeedProvider>
      <TipProvider>
        <VendorDataFeed />
      </TipProvider>
    </LiveFeedProvider>
  )
}

function VendorDataFeed() {
  const feeds = useFeeds()
  const summary = useSummary()
  const market = useMarket()
  const events = useEvents()
  const securities = useSecurities()
  const [feedId, setFeedId] = useState<string | null>(null)
  const [securityId, setSecurityId] = useState<string | null>(null)
  const [tab, setTab] = useState<Tab>('Book')
  const recon = useRecon()
  const watchRef = useRef<HTMLDivElement>(null)
  const tabsRef = useRef<HTMLDivElement>(null)
  const openTab = (t: Tab) => { setTab(t); tabsRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }) }
  const openFeed = (id: string) => { setFeedId(id); watchRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }) }

  useEffect(() => {
    if (!feedId && feeds.data?.length) setFeedId(feeds.data[0].feed_id)
  }, [feeds.data, feedId])
  useEffect(() => {
    if (!securityId && securities.data?.length) {
      const first = securities.data.find((s) => s.status === 'EXCEPTION') ?? securities.data[0]
      setSecurityId(first.security_id)
    }
  }, [securities.data, securityId])

  const err = feeds.error ?? summary.error ?? securities.error
  if (err) return <p role="alert" className="rounded border border-red-400/20 bg-red-400/10 p-4 text-sm text-red-300">Vendor feed data could not load: {String(err)}</p>
  if (feeds.isLoading || securities.isLoading) {
    return <div className="flex h-64 items-center justify-center"><div className="h-8 w-8 animate-spin rounded-full border-2 border-signal-500 border-t-transparent" /></div>
  }

  const feed = feeds.data?.find((f) => f.feed_id === feedId) ?? null
  const s = summary.data

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h2 className="text-xl font-bold text-white">Vendor Data Feed</h2>
          <p className="mt-0.5 text-xs text-slate-400">
            Feed observability and market data for {s?.fund_names?.length ? fundList(s.fund_names) : 'the book'}: pricing, index, ratings and reference feeds into one golden copy. The reference data is on the Security Master page.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <ResourceRow types={['sql', 'live-pipeline', 'lakebase']} />
          {s && (
            <div className="glass-card flex items-center gap-5 border border-accent-400/20 px-4 py-2">
              <Stamp k="Pricing date" v={longDate(s.as_of_date)} />
              <Stamp k="Last ingest" v={`${etTime(s.last_ingest_ts, true)} ET`} />
              <Stamp k="Book as filed" v={s.nport_period} mono />
            </div>
          )}
        </div>
      </div>

      <LiveBar />

      {s && feeds.data && (
        <Attention feeds={feeds.data} asOfDate={s.as_of_date} exceptions={s.exceptions} challenges={s.open_challenges} committee={s.committee_priced}
          breaks={recon.data?.position_breaks.filter((b) => b.break_type !== 'TIMING').length}
          onFeed={openFeed} onTab={openTab} />
      )}

      <MarketStrip market={market.data} summary={s} />

      <div ref={watchRef} className="scroll-mt-4 grid gap-3 xl:grid-cols-[minmax(330px,25%)_1fr_minmax(320px,26%)]" style={{ height: 'min(560px, 62vh)' }}>
        <FeedWatchlist feeds={feeds.data ?? []} selected={feedId} onSelect={setFeedId} />
        <div className="grid min-h-0 grid-rows-[1fr_minmax(150px,34%)] gap-3">
          {feed ? <FeedDetail feed={feed} onSelectSecurity={setSecurityId} /> : <div className="glass-card" />}
          <EventTape events={events.data ?? []} feedFilter={feedId} onSelectSecurity={setSecurityId} />
        </div>
        <QuoteBoard securityId={securityId} onClose={() => setSecurityId(null)} />
      </div>

      <div ref={tabsRef} className="scroll-mt-4" style={{ height: 'min(520px, 60vh)' }}>
        <BottomTabs securities={securities.data ?? []} onSelectSecurity={setSecurityId} selectedSecurity={securityId} tab={tab} onTab={setTab} />
      </div>

      <PricingDay feeds={feeds.data ?? []} asOfDate={s?.as_of_date} />
      <details className="group">
        <summary className="flex cursor-pointer list-none items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400 hover:text-slate-200">
          <ChevronRight className="h-3.5 w-3.5 transition-transform group-open:rotate-90" />
          How this page works: data path, badges and sources
        </summary>
        <div className="mt-3 space-y-3">
          <DataPath />

          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[10px] text-slate-500">
            <span className="font-semibold text-slate-400">Update badges:</span>
            <span className="flex items-center gap-1"><CadenceDot k="factor" /> moves every second while streaming</span>
            <span className="flex items-center gap-1"><CadenceDot k="ice" /><CadenceDot k="trace" /><CadenceDot k="bval" /> streaming but slower</span>
            <span className="flex items-center gap-1"><CadenceDot k="eod" /><CadenceDot k="daily" /> end of day or daily</span>
            <span>Hover any badge for its expected frequency, and any value for its source, timestamps, path and calculation.</span>
          </p>

          <p className="text-[10px] text-slate-500">
            <span className="mr-1 rounded bg-sky-400/15 px-1 font-bold text-sky-300">PUBLIC</span>
            means real public data fetched daily by the ingest job, demo use only: SEC N-PORT holdings, US Treasury curve, ICE BofA indices via FRED, GLEIF, OpenFIGI, fund NAVs and the S&P 500 level.
            <span className="mx-1 rounded bg-slate-500/15 px-1 font-bold text-slate-400">SIM</span>
            means licensed feeds (ICE/IDC, Bloomberg BVAL, LSEG, PricingDirect, Markit, rating agencies, index constituents, the AAA municipal scale) simulated around those public anchors. No data on this page comes from those vendors. Rating actions, price challenges and committee prices are generated too, and so is the trading, settlement and cash activity behind the Reconciliation tab.
            <span className="mx-1 rounded bg-emerald-500/15 px-1 font-bold text-emerald-300">INTRADAY</span>
            sources are simulated at illustrative cadences and latencies (ICE CEP about once a minute per bond, TRACE prints reported up to 15 minutes after execution, hourly BVAL snapshots delivered about 15 minutes late, exchange trades and market factors every second or two), by one feed job that writes each message to Lakebase for this tape and through Zerobus Ingest to Delta, with no message bus in between; a micro-batch pipeline enriches the Delta copy. Delta is the governed record; Lakebase is a serving cache that can be rebuilt from it. Tolerances, SLA hours, the pricing-day timeline and the Marketplace options are illustrative demo assumptions. Intraday marks are indicative; the price of record is the 16:00 ET golden copy.
          </p>
        </div>
      </details>
    </div>
  )
}

const longDate = (d: string) => new Date(`${d}T12:00:00Z`).toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' })

function Stamp({ k, v, mono }: { k: string; v: string; mono?: boolean }) {
  return (
    <span className="flex flex-col">
      <span className="text-[10px] font-medium uppercase tracking-wider text-slate-400">{k}</span>
      <span className={cn('text-sm font-semibold text-white', mono && 'font-mono text-xs')}>{v}</span>
    </span>
  )
}

/** What needs a person today, each item opening the place to act on it. */
function Attention({ feeds, asOfDate, exceptions, challenges, committee, breaks, onFeed, onTab }: {
  feeds: Feed[]; asOfDate: string; exceptions: number; challenges: number; committee: number; breaks?: number
  onFeed: (id: string) => void; onTab: (t: Tab) => void
}) {
  // Only deliveries for the pricing date: a quarterly feed's last late file is not today's problem.
  const due = feeds.filter((f) => f.latest?.business_date === asOfDate)
  const problem = due.filter((f) => f.latest!.status && f.latest!.status !== 'DELIVERED')
  const tile = 'glass-card-hover px-3 py-2 text-left'
  return (
    <div className="grid grid-cols-1 gap-2 md:grid-cols-[minmax(0,2fr)_repeat(3,minmax(0,1fr))]">
      <div className={cn('glass-card px-3 py-2', problem.length && 'border border-amber-400/30')}>
        <div className="text-[9px] uppercase tracking-wider text-slate-500">Feeds not on time for the pricing date · {problem.length} of {due.length} due</div>
        {problem.length === 0 ? <div className="mt-1 text-xs text-emerald-400">Every feed delivered.</div> : (
          <ul className="mt-1 space-y-0.5 text-[11px]">
            {problem.map((f) => (
              <li key={f.feed_id}>
                <button onClick={() => onFeed(f.feed_id)} className="text-left hover:underline">
                  <span className={cn('mr-1.5 font-mono text-[10px] font-semibold', f.latest!.status === 'MISSING' ? 'text-red-400' : 'text-amber-300')}>{f.latest!.status}</span>
                  <span className="text-white">{f.feed_name}</span>
                  {f.source_type === 'SIMULATED' && <span className="ml-1 rounded bg-slate-500/15 px-1 text-[9px] font-bold text-slate-400">SIM</span>}
                  <span className="text-slate-400"> · {f.latest!.status === 'LATE' && (f.latest!.minutes_vs_sla ?? 0) > 0 ? `${Math.round(f.latest!.minutes_vs_sla!)} min late` : f.latest!.detail ?? ''}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
      <button className={tile} onClick={() => onTab('Price exceptions')}>
        <div className="text-[9px] uppercase tracking-wider text-slate-500">Price exceptions <span className="normal-case">(SIM)</span></div>
        <div className={cn('font-mono text-lg font-semibold', exceptions ? 'text-red-400' : 'text-white')}>{exceptions}</div>
        <div className="text-[10px] text-slate-500">securities with a vendor price outside tolerance or stale; {committee} priced by committee</div>
      </button>
      <button className={tile} onClick={() => onTab('Challenges')}>
        <div className="text-[9px] uppercase tracking-wider text-slate-500">Open price challenges <span className="normal-case">(SIM)</span></div>
        <div className={cn('font-mono text-lg font-semibold', challenges ? 'text-amber-300' : 'text-white')}>{challenges}</div>
        <div className="text-[10px] text-slate-500">with the vendors, awaiting an answer</div>
      </button>
      <button className={tile} onClick={() => onTab('Reconciliation')}>
        <div className="text-[9px] uppercase tracking-wider text-slate-500">Position breaks <span className="normal-case">(SIM)</span></div>
        <div className={cn('font-mono text-lg font-semibold', breaks ? 'text-amber-300' : 'text-white')}>{breaks ?? '-'}</div>
        <div className="text-[10px] text-slate-500">IBOR vs custody, not settlement timing</div>
      </button>
    </div>
  )
}
