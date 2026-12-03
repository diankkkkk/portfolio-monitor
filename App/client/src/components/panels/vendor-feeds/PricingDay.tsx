import { useEffect, useMemo, useState } from 'react'
import { cn } from '@/lib/utils'
import { type CadenceKey, type Feed, STATUS_TONE, basisLabel, etTime, landingPath, slaLabel } from './api'
import { clock, lag, useLive, type SourceStat } from './live'
import { CadenceDot, SimChip, Tip, TipCard } from './InfoTip'

/**
 * How fresh is each price, and where are we in the pricing day.
 * Top: an illustrative NAV strike day in ET, with checkpoints and today's EOD file arrivals.
 * Bottom: the simulated intraday sources with their illustrative cadence and latency (measured figures when the stream runs).
 * Checkpoint times, cadences, latencies and SLA hours are demo assumptions, except the scheduled EOD job run.
 */

const DAY_START = 7
const DAY_END = 22

interface Checkpoint { h: number; label: string; detail: string; tone: string; scheduled?: boolean }
const CHECKPOINTS: Checkpoint[] = [
  { h: 9.5, label: 'Open', detail: 'US equity open; TRACE dissemination runs 08:00 to 18:30 ET', tone: 'bg-slate-400' },
  { h: 15, label: '15:00', detail: 'Bond market close (SIFMA recommended); ICE 3pm evaluation snap', tone: 'bg-slate-400' },
  { h: 16, label: 'NAV strike 16:00', detail: 'Fund valuation time. Every evaluated price is as of 16:00 ET', tone: 'bg-red-500' },
  { h: 18, label: 'NAV sign-off', detail: 'Tolerance review and NAV release to the fund accountant', tone: 'bg-amber-500' },
  { h: 19, label: 'Nasdaq MFQS', detail: 'NAV dissemination; Nasdaq accepts NAVs until 20:00 ET', tone: 'bg-amber-500' },
  { h: 21.5, label: 'Lakehouse EOD run', detail: 'vendor_feeds_job builds the golden copy for the pricing date', tone: 'bg-emerald-600', scheduled: true },
]

interface SourceSpec {
  id: string
  name: string
  what: string
  cadence: string
  latency: string
  delivery: string
  role: 'Factor' | 'Mark' | 'Evidence'
  live: boolean
  cad: CadenceKey
}
const SOURCES: SourceSpec[] = [
  { id: 'MKT', name: 'UST and credit spreads', what: 'UST 2/5/10/30Y, IG and HY OAS', cadence: 'tick', latency: 'sub-second', delivery: 'Bloomberg B-PIPE / ICE Consolidated Feed', role: 'Factor', live: true, cad: 'factor' },
  { id: 'EXCH', name: 'Exchange trades', what: 'Listed equities and preferreds', cadence: 'tick', latency: 'sub-second', delivery: 'Consolidated tape via market data vendor', role: 'Mark', live: true, cad: 'exch' },
  { id: 'ICE', name: 'ICE CEP', what: 'Continuous Evaluated Pricing, IG, HY, securitized', cadence: 'about 1 per bond per minute', latency: 'seconds', delivery: 'ICE API / APEX', role: 'Mark', live: true, cad: 'ice' },
  { id: 'TRACE', name: 'FINRA TRACE', what: 'Corporate bond prints, IG and HY', cadence: 'as trades report', latency: 'up to 15 min after execution', delivery: 'FINRA BTDS via vendor', role: 'Evidence', live: true, cad: 'trace' },
  { id: 'BVAL', name: 'BVAL intraday', what: 'Hourly snapshot, as of the top of the hour', cadence: 'hourly', latency: 'about 15 to 20 min', delivery: 'Bloomberg Data License', role: 'Mark', live: true, cad: 'bval' },
  { id: 'EOD', name: 'LSEG, PricingDirect, loans', what: 'LSEG, J.P. Morgan PricingDirect, Markit and LPC loans, broker quotes', cadence: 'end of day', latency: 'evening of T', delivery: 'SFTP files', role: 'Mark', live: false, cad: 'eod' },
  { id: 'RTG', name: 'Ratings and index files', what: 'S&P, Moody\'s, Fitch, ICE BofA and Bloomberg constituents', cadence: 'daily', latency: 'overnight to 06:00 T+1', delivery: 'SFTP files', role: 'Evidence', live: false, cad: 'daily' },
]

const ROLE_TONE: Record<SourceSpec['role'], string> = {
  Factor: 'bg-sky-400/15 text-sky-300',
  Mark: 'bg-emerald-500/15 text-emerald-300',
  Evidence: 'bg-amber-400/15 text-amber-300',
}

function etHour(d: Date): number {
  const p = new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', hour: 'numeric', minute: 'numeric', hour12: false }).formatToParts(d)
  const h = Number(p.find((x) => x.type === 'hour')?.value ?? 0) % 24
  const m = Number(p.find((x) => x.type === 'minute')?.value ?? 0)
  return h + m / 60
}

function tsHour(ts: string | null): number | null {
  if (!ts) return null
  return etHour(new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(ts) ? ts : `${ts}Z`))
}

const pct = (h: number) => `${(Math.min(Math.max(h, DAY_START), DAY_END) - DAY_START) / (DAY_END - DAY_START) * 100}%`

function useNow(ms = 30_000) {
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), ms)
    return () => clearInterval(t)
  }, [ms])
  return now
}

export default function PricingDay({ feeds, asOfDate }: { feeds: Feed[]; asOfDate?: string }) {
  const live = useLive()
  const now = useNow()
  const nowH = etHour(now)
  const today = now.toLocaleDateString('en-CA', { timeZone: 'America/New_York' })
  const pricingFeeds = useMemo(() => feeds.filter((f) => f.category === 'Pricing' && f.sla_hour_et != null), [feeds])
  const stat = useMemo(() => new Map<string, SourceStat>((live.stats.sources ?? []).map((s) => [s.source, s])), [live.stats.sources])

  const todayRow = (f: Feed) => f.history.find((d) => d.business_date === today) ?? null
  const weekday = new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', weekday: 'short' }).format(now)
  const weekend = weekday === 'Sat' || weekday === 'Sun'
  const phase = weekend ? 'Weekend: markets closed, no NAV strike today; the stream runs on demand for the demo'
    : nowH < 9.5 ? 'Pre-market: yesterday\'s golden copy is the price of record'
    : nowH < 16 ? 'Market hours: intraday marks are indicative; the price of record is still yesterday\'s 16:00 ET golden copy'
      : nowH < 19 ? 'Strike window: in production, vendors deliver 16:00 ET evaluations for tonight\'s NAV'
        : 'After the strike: today\'s NAV is struck; golden copy builds in the evening run'

  return (
    <div className="glass-card overflow-hidden">
      <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-white/5 px-3 py-2">
        <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-300">Pricing day · ET · illustrative timeline</h3>
        <span className="text-[10px] text-slate-400">{phase}. Golden copy on file: <b className="font-mono text-slate-200">{asOfDate ?? 'n/a'}</b>.</span>
      </div>

      <div className="px-3 pb-2 pt-6">
        <div className="relative h-14">
          <div className="absolute inset-x-0 top-6 h-px bg-white/10" />
          <div className="absolute top-5 h-[3px] rounded bg-emerald-500/30" style={{ left: pct(9.5), width: `calc(${pct(16)} - ${pct(9.5)})` }} title="Market hours" />
          {Array.from({ length: DAY_END - DAY_START + 1 }, (_, i) => DAY_START + i).map((h) => (
            <span key={h} className="absolute top-8 -translate-x-1/2 font-mono text-[9px] text-slate-600" style={{ left: pct(h) }}>{String(h).padStart(2, '0')}</span>
          ))}
          {CHECKPOINTS.map((c, i) => (
            <Tip key={c.label} content={<TipCard title={c.label} cadence="eod" rows={[['Time', `${slaLabel(c.h)} ET`], ['What', c.detail], ['Basis', c.scheduled ? 'Scheduled job run in this workspace' : 'Illustrative timeline, a demo assumption']]} />}>
            <div className="group absolute top-0 -translate-x-1/2 cursor-help px-1" style={{ left: pct(c.h) }}>
              <div className={cn('mx-auto h-4 w-[2px]', c.tone)} style={{ marginTop: 16 }} />
              <span className={cn('absolute left-1/2 -translate-x-1/2 whitespace-nowrap text-[9px] font-semibold text-slate-300', i % 2 ? '-top-1' : '-top-4')}>{c.label}</span>
            </div>
            </Tip>
          ))}
          {pricingFeeds.map((f) => {
            const d = todayRow(f)
            const exp = f.sla_hour_et as number
            const arr = d?.status === 'DELIVERED' || d?.status === 'LATE' || d?.status === 'PARTIAL' ? tsHour(d.arrival_ts) : null
            const at = arr ?? exp
            const tone = STATUS_TONE[d?.status ?? 'PENDING']
            return (
              <Tip key={f.feed_id} content={<TipCard title={f.feed_name} value={d?.status ?? 'no row'} cadence="eod" path="eod"
                rows={[['Vendor', `${f.vendor} (${f.source_type === 'REAL' ? 'real' : 'simulated'})`], ['SLA (illustrative)', `${slaLabel(exp)} ET`], ['Arrived', d?.arrival_ts ? `${etTime(d.arrival_ts)} ET (${basisLabel(d.arrival_basis)})` : 'not yet'],
                  d?.minutes_vs_sla != null && ['vs SLA', `${d.minutes_vs_sla > 0 ? '+' : ''}${Math.round(d.minutes_vs_sla)} min`], d && ['Rows', `${d.row_count.toLocaleString()}${d.expected_rows ? ` of ${d.expected_rows.toLocaleString()} expected` : ''}`], d?.detail && ['Detail', d.detail], !!landingPath(f) && ['Lands in', landingPath(f)]]} />}>
              <span
                className={cn('absolute top-[21px] h-2 w-2 -translate-x-1/2 rotate-45 cursor-help border border-surface-1', arr == null && 'opacity-50')}
                style={{ left: pct(at), background: tone.bar }}
              />
              </Tip>
            )
          })}
          {nowH >= DAY_START && nowH <= DAY_END && (
            <div className="absolute -top-2 bottom-0 -translate-x-1/2" style={{ left: pct(nowH) }}>
              <div className="h-full w-px bg-accent-400" />
              <span className="absolute -bottom-1 left-1 whitespace-nowrap rounded bg-accent-400/15 px-1 font-mono text-[9px] font-bold text-accent-300">now {etTime(now.toISOString())}</span>
            </div>
          )}
        </div>
        <div className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-[9px] text-slate-500">
          <span><span className="mr-1 inline-block h-2 w-2 rotate-45" style={{ background: STATUS_TONE.PENDING.bar }} />EOD pricing file, at its illustrative SLA until it lands today (arrival times modeled unless marked fetched)</span>
          <span><span className="mr-1 inline-block h-[3px] w-4 rounded bg-emerald-500/30 align-middle" />market hours 09:30 to 16:00 (the simulated stream runs on demand)</span>
          <span>{weekend ? `Today ${today} is not a business day, no EOD price files are due` : <>Today {today}: {pricingFeeds.filter((f) => ['DELIVERED', 'LATE', 'PARTIAL'].includes(todayRow(f)?.status ?? '')).length} of {pricingFeeds.length} EOD price files in</>}</span>
        </div>
      </div>

      <div className="overflow-x-auto border-t border-white/5">
        <table className="w-full whitespace-nowrap text-[10.5px]">
          <thead className="text-[9px] uppercase tracking-wider text-slate-500">
            <tr>
              {['Source', 'Role', 'Covers', 'Cadence (illustrative)', 'Source latency (illustrative)', 'Stream: updates/min', 'Stream: last update', 'Stream: source lag p50 / max', 'Stream: to Lakebase p50'].map((h, i) => (
                <th key={h} className={cn('px-2 py-1 text-left font-semibold', i >= 5 && 'text-right')}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody className="font-mono">
            {SOURCES.map((s) => {
              const st = stat.get(s.id)
              const on = live.streaming && s.live
              const statRows = (what: string, how: string) => <TipCard title={`${s.name}: ${what}`} source={s.id === 'EOD' || s.id === 'RTG' ? undefined : s.id} path="telemetry" cadence="telemetry"
                rows={[['How', how], st && ['Window', `last 60 s · ${st.instruments} instruments`], !on && ['Now', s.live ? 'Stream is off' : 'EOD file only, never intraday']]} />
              return (
                <tr key={s.id} className="border-t border-white/[0.04]">
                  <Tip content={<TipCard title={s.name} cadence={s.cad} rows={[['Covers', s.what], ['Production', s.delivery], ['Here', s.live ? 'Simulated by the feed job at an illustrative cadence, written to Lakebase and through Zerobus Ingest to Delta' : 'Simulated EOD rows generated by vendor_feeds_job. No file is landed.'], ['Role', s.role]]} />}>
                    <td className="px-2 py-1 font-sans font-semibold text-slate-200"><CadenceDot k={s.cad} inline className="mr-1" />{s.name}<SimChip /></td>
                  </Tip>
                  <Tip content={<TipCard title={s.role} rows={[['Meaning', s.role === 'Factor' ? 'Moves every price but is not a security mark' : s.role === 'Mark' ? 'Can set the golden copy, in hierarchy order, if inside tolerance' : 'Supports challenges and fair value, never used directly as a price']]} />}>
                    <td className="px-2 py-1"><span className={cn('rounded px-1 font-sans text-[8px] font-bold uppercase', ROLE_TONE[s.role])}>{s.role}</span></td>
                  </Tip>
                  <td className="max-w-[220px] truncate px-2 py-1 font-sans text-slate-400" title={s.what}>{s.what}</td>
                  <td className="px-2 py-1 font-sans text-slate-300"><CadenceDot k={s.cad} className="mr-1" />{s.cadence}</td>
                  <td className="px-2 py-1 font-sans text-slate-300">{s.latency}</td>
                  <Tip content={statRows('updates per minute', 'Rows from this source committed to Lakebase live.ticks in the last 60 s. Refreshed every 2 s.')}>
                    <td className="px-2 py-1 text-right text-slate-200">{on ? (st ? st.n.toLocaleString() : s.id === 'BVAL' ? 'at :15' : 'n/a') : <Off live={s.live} />}</td>
                  </Tip>
                  <Tip content={statRows('last update', 'Seconds since the newest row from this source reached Lakebase, and the as-of time of the newest price.')}>
                    <td className="px-2 py-1 text-right text-slate-200">{on ? (st?.age_s != null ? <>{lag(st.age_s)} ago{st.last_asof ? <span className="text-slate-500"> · as of {clock(st.last_asof).slice(0, 8)}</span> : null}</> : 'n/a') : <Off live={s.live} />}</td>
                  </Tip>
                  <Tip content={statRows('source lag', 'Published time minus as-of time, median and max over the last 60 s. TRACE prints report after execution; BVAL snapshots deliver 15 to 20 min after their hour.')}>
                    <td className="px-2 py-1 text-right text-slate-200">{on ? (st ? `${lag(st.src_p50_s)} / ${lag(st.src_max_s)}` : 'n/a') : <Off live={s.live} />}</td>
                  </Tip>
                  <Tip content={statRows('pipeline latency', 'Lakebase commit time (Postgres clock) minus publish time (feed job clock), median over 60 s: the 50 ms write batch and the Postgres commit. The app hop is not included.')}>
                    <td className="px-2 py-1 text-right text-emerald-300">{on ? (st?.pipe_p50_ms != null ? `${Math.round(st.pipe_p50_ms)} ms` : 'n/a') : <Off live={s.live} />}</td>
                  </Tip>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <p className="border-t border-white/5 px-3 py-1.5 text-[9px] text-slate-500">
        Every source in this table is simulated. Cadence and source latency are illustrative demo assumptions; the Stream columns are measured from Lakebase while the stream runs.
        Factor: moves every price but is not a security mark. Mark: a price that can feed the golden copy. Evidence: supports challenges and fair value, never used directly.
        Source lag is as-of time to published time (a TRACE print is reported after execution, a BVAL snapshot is delivered after its as-of hour). To Lakebase is published to committed.
        Intraday marks are indicative. The price of record is the 16:00 ET golden copy.
      </p>
    </div>
  )
}

function Off({ live }: { live: boolean }) {
  return <span className="font-sans text-slate-600">{live ? 'stream off' : 'EOD file'}</span>
}
