import { cn } from '@/lib/utils'
import { type Feed, STATUS_TONE, basisLabel, etTime, landingPath, slaLabel } from './api'
import { CadenceDot, Tip, TipCard } from './InfoTip'

const GROUPS = ['Pricing', 'Index', 'Ratings', 'Rates', 'Reference', 'Fund']

const SHORT: Record<string, string> = {
  vendor_ice: 'ICE (IDC)', vendor_bval: 'Bloomberg BVAL', vendor_lseg: 'LSEG Refinitiv', vendor_pdir: 'PricingDirect',
  vendor_markit: 'Markit loans', vendor_lpc: 'LSEG LPC loans', vendor_broker: 'Broker quotes', vendor_exch: 'Exchange closes',
  treasury_curve: 'UST par curve', fred_ice_bofa: 'ICE BofA indices', index_icebofa_const: 'ICE BofA constituents',
  index_bbg_const: 'Bloomberg Agg/MBS', rating_sp: 'S&P Ratings', rating_moodys: "Moody's", rating_fitch: 'Fitch',
  sec_nport: 'SEC N-PORT', gleif_lei: 'GLEIF LEI', openfigi: 'OpenFIGI', yahoo_prices: 'Fund NAVs',
  index_bbg_muni: 'Bloomberg Municipal', muni_aaa_scale: 'AAA muni scale', index_sp500_const: 'S&P 500 (proxy)',
}

export function SourceTag({ type }: { type: 'REAL' | 'SIMULATED' }) {
  return (
    <span
      title={type === 'REAL' ? 'Real public data fetched by the ingest job, demo use only' : 'Simulated licensed feed, anchored on real public data'}
      className={cn(
        'rounded px-1 py-px text-[8px] font-bold tracking-wider',
        type === 'REAL' ? 'bg-sky-400/15 text-sky-300' : 'bg-slate-500/15 text-slate-400',
      )}
    >
      {type === 'REAL' ? 'PUBLIC' : 'SIM'}
    </span>
  )
}

function Strip({ feed }: { feed: Feed }) {
  const h = feed.history.slice(-20)
  return (
    <div className="flex h-3 items-end gap-px" aria-hidden>
      {h.map((d) => (
        <span
          key={d.business_date}
          title={`${d.business_date} ${d.status}${d.detail ? `: ${d.detail}` : ''}`}
          className="w-[2px] flex-shrink-0 rounded-[1px]"
          style={{
            height: d.status === 'DELIVERED' ? '100%' : d.status === 'PENDING' ? '30%' : '100%',
            backgroundColor: d.schema_drift ? 'var(--is-purple)' : STATUS_TONE[d.status]?.bar,
            opacity: d.status === 'DELIVERED' ? 0.55 : 1,
          }}
        />
      ))}
    </div>
  )
}

export default function FeedWatchlist({ feeds, selected, onSelect }: { feeds: Feed[]; selected: string | null; onSelect: (id: string) => void }) {
  return (
    <div className="glass-card flex h-full flex-col overflow-hidden">
      <div className="flex items-center justify-between border-b border-white/5 px-3 py-2">
        <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-300">Feed watchlist</h3>
        <span className="flex items-center gap-1 text-[10px] text-slate-500"><CadenceDot k="daily" /> {feeds.length} feeds · ET</span>
      </div>
      <div className="grid grid-cols-[1fr_40px_44px_62px] gap-x-2 border-b border-white/5 px-3 py-1 text-[9px] uppercase tracking-wider text-slate-500">
        <span>Feed</span>
        <span className="text-right" title="Arrival time. Modeled unless the hover says fetched by the ingest job">Landed</span>
        <span className="text-right" title="SLA hours are illustrative demo assumptions">vs SLA</span>
        <span className="text-right">20d</span>
      </div>
      <div className="flex-1 overflow-y-auto">
        {GROUPS.map((g) => {
          const rows = feeds.filter((f) => f.category === g)
          if (!rows.length) return null
          return (
            <div key={g}>
              <div className="bg-white/[0.02] px-3 py-1 text-[9px] font-semibold uppercase tracking-[0.15em] text-slate-500">{g}</div>
              {rows.map((f) => {
                const l = f.latest
                const tone = STATUS_TONE[l?.status ?? 'PENDING']
                const mins = l?.minutes_vs_sla
                const issues = f.exceptions_today + f.open_challenges
                return (
                  <Tip key={f.feed_id} content={<TipCard title={f.feed_name} value={l?.status} cadence="daily" path={f.source_type === 'REAL' ? 'public' : 'eod'}
                    rows={[['Vendor', f.vendor], ['Data', f.source_type === 'REAL' ? 'Real public source, demo use only' : 'Simulated licensed feed, not data from this vendor'], ['Delivery', `${f.delivery_method}, ${f.cadence}`], ['SLA (illustrative)', `${slaLabel(f.sla_hour_et)} ET`],
                      l && ['Last file', `${l.business_date} ${l.arrival_ts ? `${etTime(l.arrival_ts)} ET` : ''} (${basisLabel(l.arrival_basis)})`], l?.minutes_vs_sla != null && ['vs SLA', `${l.minutes_vs_sla > 0 ? '+' : ''}${Math.round(l.minutes_vs_sla)} min`],
                      l && ['Rows', `${l.row_count.toLocaleString()}${l.expected_rows ? ` / ${l.expected_rows.toLocaleString()}` : ''}`], ['On time, 30d', f.on_time_pct != null ? `${f.on_time_pct}%` : 'n/a'], !!landingPath(f) && ['Lands in', landingPath(f)]]} />}>
                  <button
                    onClick={() => onSelect(f.feed_id)}
                    className={cn(
                      'grid w-full grid-cols-[1fr_40px_44px_62px] items-center gap-x-2 border-l-2 px-3 py-1.5 text-left font-mono text-[11px] transition-colors hover:bg-white/[0.04]',
                      selected === f.feed_id ? 'border-l-accent-400 bg-white/[0.06]' : 'border-l-transparent',
                    )}
                  >
                    <span className="flex min-w-0 items-center gap-1.5">
                      <span className={cn('h-1.5 w-1.5 flex-shrink-0 rounded-full', tone.dot, l?.status !== 'DELIVERED' && 'animate-pulse')} />
                      <span className="truncate font-sans text-slate-200" title={f.feed_name}>{SHORT[f.feed_id] ?? f.feed_name}</span>
                      <SourceTag type={f.source_type} />
                      {issues > 0 && (
                        <span className="rounded bg-red-500/15 px-1 text-[9px] font-bold text-red-300" title={`${f.exceptions_today} exceptions today, ${f.open_challenges} open challenges`}>
                          {issues}
                        </span>
                      )}
                    </span>
                    <span className="text-right text-slate-300">{l?.arrival_ts ? etTime(l.arrival_ts) : 'n/a'}</span>
                    <span className={cn('text-right', mins == null ? 'text-slate-500' : mins > 0 ? 'text-amber-400' : 'text-emerald-400')}>
                      {mins == null ? (l?.status === 'MISSING' ? 'MISS' : 'n/a') : mins > 0 ? `+${Math.round(mins)}m` : `${Math.round(mins)}m`}
                    </span>
                    <span className="flex justify-end overflow-hidden"><Strip feed={f} /></span>
                  </button>
                  </Tip>
                )
              })}
            </div>
          )
        })}
      </div>
      <div className="flex flex-wrap gap-x-3 gap-y-1 border-t border-white/5 px-3 py-1.5 text-[9px] text-slate-500">
        {(['DELIVERED', 'LATE', 'PARTIAL', 'MISSING'] as const).map((s) => (
          <span key={s} className="flex items-center gap-1"><span className="h-2 w-[3px]" style={{ background: STATUS_TONE[s].bar }} />{s.toLowerCase()}</span>
        ))}
        <span className="flex items-center gap-1"><span className="h-2 w-[3px] bg-purple-400" />schema drift</span>
      </div>
    </div>
  )
}
