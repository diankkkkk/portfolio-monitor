import { useMemo, useState } from 'react'
import { cn } from '@/lib/utils'
import { type CadenceKey, TOLERANCE_RULE, VENDOR_COLORS, VENDOR_NAMES, fmtPx } from './api'
import { type LiveQuote, clock, dayIfOld, lag, useLive } from './live'
import { CadenceDot, SimChip, Tip, TipCard, clockRows } from './InfoTip'

const CAD: Record<string, CadenceKey> = { MKT: 'factor', EXCH: 'exch', ICE: 'ice', TRACE: 'trace', BVAL: 'bval' }

const SOURCES = ['All', 'ICE', 'TRACE', 'BVAL', 'EXCH', 'MKT'] as const
const SOURCE_LABEL: Record<string, string> = { ICE: 'ICE CEP', TRACE: 'TRACE', BVAL: 'BVAL snap', EXCH: 'Exchange', MKT: 'Market' }
const SIDE: Record<string, string> = { B: 'Cust buy', S: 'Cust sell', D: 'Dealer' }
const fmtSize = (v: number | null) => (v == null ? '' : v >= 1e6 ? `${(v / 1e6).toFixed(v >= 1e7 ? 0 : 1)}MM` : `${Math.round(v / 1e3)}K`)

/** Time & sales across intraday sources, with as-of and published times, plus the tolerance-breach blotter. */
export default function LiveTape({ onSelectSecurity }: { onSelectSecurity: (id: string) => void }) {
  const live = useLive()
  const [view, setView] = useState<'ticks' | 'breaches'>('ticks')
  const [src, setSrc] = useState<(typeof SOURCES)[number]>('All')
  const rows = useMemo(() => (src === 'All' ? live.tape : live.tapeFor(src)), [live.tape, live.version, src]) // eslint-disable-line react-hooks/exhaustive-deps
  const br = [...live.breaches].reverse()

  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-wrap items-center gap-1 px-3 py-1.5">
        {(['ticks', 'breaches'] as const).map((v) => (
          <button key={v} onClick={() => setView(v)} className={cn('rounded px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider', view === v ? 'bg-white/10 text-white' : 'text-slate-500 hover:text-slate-300')}>
            {v === 'ticks' ? 'Time & sales' : `Tolerance breaches (${live.breaches.length})`}
          </button>
        ))}
        {view === 'ticks' && (
          <span className="ml-2 flex gap-0.5 border-l border-white/10 pl-2">
            {SOURCES.map((s) => (
              <button key={s} onClick={() => setSrc(s)} className={cn('rounded px-1.5 py-0.5 text-[9px] font-semibold', src === s ? 'bg-white/10 text-white' : 'text-slate-500 hover:text-slate-300')} style={src !== s && s !== 'All' ? { color: VENDOR_COLORS[s] } : undefined}>
                {s === 'All' ? 'All' : <span className="inline-flex items-center gap-1">{SOURCE_LABEL[s]} <CadenceDot k={CAD[s]} /></span>}
              </button>
            ))}
          </span>
        )}
        <span className="ml-auto font-mono text-[10px] text-slate-500">
          {live.streaming ? <span className="inline-flex items-center gap-1"><CadenceDot k="stream" /> {live.stats.tps?.toFixed(0)} updates/s · simulated ticks, this session · newest first · Lakebase live.quotes</span> : 'Stream is off. Use Go live above to start the simulated feeds.'}
        </span>
      </div>
      <div className="min-h-0 flex-1 overflow-auto">
        <table className="w-full whitespace-nowrap font-mono text-[11px]">
          <thead className="sticky top-0 z-10 bg-surface-2 font-sans text-[9px] uppercase tracking-wider text-slate-400">
            {view === 'ticks' ? (
              <tr>{['As of ET', 'Published', 'Lag', 'Source', 'Symbol', 'Price', 'Chg', 'vs EOD', 'vs fair', 'Tol.', 'Trade', ''].map((h, i) => <th key={i} className={cn('px-2 py-1 text-left font-semibold', i >= 5 && i <= 9 && 'text-right')}>{h}</th>)}</tr>
            ) : (
              <tr>{['As of ET', 'Published', 'Source', 'Symbol', 'Price', 'Fair value', 'Off by', 'x Tol.', 'Size'].map((h, i) => <th key={i} className={cn('px-2 py-1 text-left font-semibold', i >= 4 && 'text-right')}>{h}</th>)}</tr>
            )}
          </thead>
          <tbody>
            {view === 'ticks'
              ? rows.map((q, i) => <TickRow key={`${q.security_id}-${q.vendor}-${q.ts}-${i}`} q={q} first={i === 0} onSelect={onSelectSecurity} />)
              : br.map((b) => (
                  <Tip key={b.id} content={<TipCard title={`${b.display_ticker} tolerance breach`} value={fmtPx(b.price)} source={b.vendor} path="hot" cadence={CAD[b.vendor]}
                    rows={[...clockRows({ asof: b.asof, pub: b.event_ts, ts: b.ts }, 'Breach logged'), ['Fair value', fmtPx(b.consensus)], ['Off by', `${(b.price - b.consensus).toFixed(3)} = ${(Math.abs(b.price - b.consensus) / b.tolerance).toFixed(1)}x tolerance ±${fmtPx(b.tolerance, 2)}`],
                      ['Rule', '|price − model fair value at as-of| > illustrative tolerance; ICE, BVAL and round-lot TRACE only'], ['Stored', 'Lakebase live.breaches (trigger on live.ticks) and Delta silver.intraday_ticks.breach']]} />}>
                  <tr onClick={() => onSelectSecurity(b.security_id)} className="cursor-pointer border-b border-white/[0.03] hover:bg-white/[0.05]">
                    <td className="px-2 py-[3px] text-slate-300">{dayIfOld(b.asof ?? b.event_ts)}{clock(b.asof ?? b.event_ts)}</td>
                    <td className="px-2 py-[3px] text-slate-500">{clock(b.event_ts)}</td>
                    <td className="px-2 py-[3px] font-sans" style={{ color: VENDOR_COLORS[b.vendor] }}>{SOURCE_LABEL[b.vendor] ?? b.vendor}<SimChip /></td>
                    <td className="px-2 py-[3px] font-semibold text-white">{b.display_ticker}</td>
                    <td className="px-2 py-[3px] text-right text-slate-100">{fmtPx(b.price)}</td>
                    <td className="px-2 py-[3px] text-right text-slate-400">{fmtPx(b.consensus)}</td>
                    <td className="px-2 py-[3px] text-right text-red-400">{`${b.price - b.consensus > 0 ? '+' : ''}${(b.price - b.consensus).toFixed(3)}`}</td>
                    <td className="px-2 py-[3px] text-right font-bold text-red-400">{(Math.abs(b.price - b.consensus) / b.tolerance).toFixed(1)}x</td>
                    <td className="px-2 py-[3px] text-right text-slate-400">{fmtSize(b.trade_size)}</td>
                  </tr>
                  </Tip>
                ))}
          </tbody>
        </table>
        {view === 'ticks' && !rows.length && <div className="p-4 text-xs text-slate-500">No updates yet{src === 'BVAL' ? '. BVAL snapshots are as of the top of each hour and land between :15 and :20.' : '.'}</div>}
      </div>
      <div className="border-t border-white/5 px-3 py-1 text-[9px] text-slate-500">
        Every row is a simulated tick, not data from the named source. Only ticks from the latest stream session are shown, with the date on any that are not from today. As of is when the price applies (trade execution, evaluation or snapshot hour). Published is when the source released it. Fair value is the model value at the as-of time.
        TRACE prints under $100K are odd lots and never raise breaches.
      </div>
    </div>
  )
}

function TickRow({ q, first, onSelect }: { q: LiveQuote; first: boolean; onSelect: (id: string) => void }) {
  const isMkt = q.vendor === 'MKT'
  const tick = q.prev_price != null ? q.price - q.prev_price : null
  const eod = q.price - q.eod_price
  const diff = q.price - q.consensus
  const d = isMkt ? 2 : 3
  const srcLag = q.pub - q.asof
  const tip = () => (
    <TipCard title={`${q.display_ticker} · ${VENDOR_NAMES[q.vendor] ?? q.vendor}`} value={fmtPx(q.price, isMkt ? 3 : d)} source={q.vendor} path="hot" cadence={CAD[q.vendor]}
      rows={[...clockRows(q),
        tick != null && ['Chg', `vs previous ${q.vendor} update ${fmtPx(q.prev_price, isMkt ? 3 : d)}`],
        ['vs EOD', `vs ${q.vendor} EOD ${fmtPx(q.eod_price, isMkt ? 3 : d)}`],
        !isMkt && ['vs fair', `price − model fair value at as-of ${fmtPx(q.consensus, d)}`],
        q.tolerance != null && ['Tolerance', `±${fmtPx(q.tolerance, 2)} (${TOLERANCE_RULE[q.liq_class] ?? q.liq_class})${q.breach ? ' · OUT OF TOLERANCE' : ''}`],
        q.vendor === 'TRACE' && ['Trade', `${q.trade_size?.toLocaleString() ?? 'n/a'} ${SIDE[q.side ?? ''] ?? ''}${q.odd_lot ? ', odd lot: never breaches' : ''}`],
      ]} />
  )
  return (
    <Tip content={tip}>
    <tr onClick={() => !isMkt && onSelect(q.security_id)} className={cn('border-b border-white/[0.03] hover:bg-white/[0.05]', !isMkt && 'cursor-pointer', q.breach && 'bg-red-500/[0.08]', first && 'animate-fade-in')}>
      <td className="px-2 py-[3px] text-slate-300">{dayIfOld(q.asof)}{clock(q.asof)}</td>
      <td className="px-2 py-[3px] text-slate-500">{clock(q.pub)}</td>
      <td className={cn('px-2 py-[3px]', srcLag > 120 ? 'text-amber-300' : 'text-slate-500')}>{lag(srcLag)}</td>
      <td className="px-2 py-[3px] font-sans" style={{ color: VENDOR_COLORS[q.vendor] }}><CadenceDot k={CAD[q.vendor]} inline className="mr-1" />{SOURCE_LABEL[q.vendor] ?? q.vendor}<SimChip /></td>
      <td className="px-2 py-[3px] font-semibold text-white">{q.display_ticker}</td>
      <td className="px-2 py-[3px] text-right text-slate-100">{fmtPx(q.price, isMkt ? (q.display_ticker.includes('OAS') ? 1 : 3) : d)}</td>
      <td className={cn('px-2 py-[3px] text-right', tick == null ? 'text-slate-600' : tick > 0 ? 'text-emerald-400' : tick < 0 ? 'text-red-400' : 'text-slate-500')}>
        {tick == null ? 'n/a' : `${tick > 0 ? '▲' : tick < 0 ? '▼' : ''}${isMkt ? `${Math.abs(q.display_ticker.includes('OAS') ? tick : tick * 100).toFixed(2)}bp` : Math.abs(tick).toFixed(d)}`}
      </td>
      <td className={cn('px-2 py-[3px] text-right', eod > 0 ? 'text-emerald-400/80' : 'text-red-400/80')}>
        {isMkt ? `${eod > 0 ? '+' : ''}${(q.display_ticker.includes('OAS') ? eod : eod * 100).toFixed(1)}bp` : `${eod > 0 ? '+' : ''}${eod.toFixed(d)}`}
      </td>
      <td className={cn('px-2 py-[3px] text-right', q.breach ? 'font-bold text-red-400' : 'text-slate-400')}>{isMkt ? '' : `${diff > 0 ? '+' : ''}${diff.toFixed(3)}`}</td>
      <td className="px-2 py-[3px] text-right text-slate-500">{q.tolerance != null ? `±${fmtPx(q.tolerance, 2)}` : ''}</td>
      <td className="px-2 py-[3px] font-sans text-slate-400">
        {q.vendor === 'TRACE' && q.trade_size != null && (
          <>
            {fmtSize(q.trade_size)} {SIDE[q.side ?? ''] ?? ''}
            {q.odd_lot && <span className="ml-1 rounded bg-slate-500/20 px-1 text-[8px] font-bold text-slate-400">ODD LOT</span>}
          </>
        )}
      </td>
      <td className="px-2 py-[3px]">{q.breach && <span className="rounded bg-red-500/20 px-1 font-sans text-[8px] font-bold text-red-300">OUT OF TOL</span>}</td>
    </tr>
    </Tip>
  )
}
