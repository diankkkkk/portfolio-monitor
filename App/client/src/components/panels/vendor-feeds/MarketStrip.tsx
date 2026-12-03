import { useMemo } from 'react'
import { cn } from '@/lib/utils'
import { type Market, type Row, type Summary } from './api'
import { useFlash, flashClass, useLive, type LiveQuote } from './live'
import { CadenceDot, SimChip, Tip, TipCard, clockRows } from './InfoTip'
import { type CadenceKey } from './api'

interface Tick { label: string; value: string; change: number | null; unit: string; title: string; live?: boolean; src: string; asof: string; eod?: string; q?: LiveQuote }

const LIVE_KEY: Record<string, string> = { 'UST 2Y': 'UST2Y', 'UST 10Y': 'UST10Y', 'UST 30Y': 'UST30Y', 'IG OAS': 'BAMLC0A0CM', 'HY OAS': 'BAMLH0A0HYM2' }

function last2(rows: Row[], pick: (r: Row) => boolean, key = 'value'): [number, number] | null {
  const s = rows.filter(pick)
  if (s.length < 2) return null
  return [Number(s[s.length - 1][key]), Number(s[s.length - 2][key])]
}

export default function MarketStrip({ market, summary }: { market?: Market; summary?: Summary }) {
  const live = useLive()
  const eodTicks = useMemo<Tick[]>(() => {
    if (!market) return []
    const out: Tick[] = []
    const latest = market.curve.filter((r) => r.series === 'latest')
    const t10 = last2(market.tsy10, () => true)
    for (const tenor of ['2 Yr', '10 Yr', '30 Yr']) {
      const r = latest.find((x) => x.tenor === tenor)
      if (r) out.push({ label: `UST ${tenor.replace(' Yr', 'Y')}`, value: Number(r.yield_pct).toFixed(2), change: tenor === '10 Yr' && t10 ? (t10[0] - t10[1]) * 100 : null, unit: 'bp', title: `US Treasury par yield, ${r.date}`, src: 'TREASURY', asof: String(r.date), eod: Number(r.yield_pct).toFixed(3) })
    }
    for (const [id, label] of [['BAMLC0A0CM', 'IG OAS'], ['BAMLH0A0HYM2', 'HY OAS'], ['BAMLH0A3HYC', 'CCC OAS']]) {
      const p = last2(market.oas, (r) => r.series_id === id)
      if (p) out.push({ label, value: `${Math.round(p[0] * 100)}`, change: Math.round((p[0] - p[1]) * 100), unit: 'bp', title: `ICE BofA via FRED (${id})`, src: 'FRED', asof: String(market.oas.filter((r) => r.series_id === id).slice(-1)[0]?.date ?? ''), eod: `${Math.round(p[0] * 100)}` })
    }
    // AAA municipal scale, 10 year: yield, day change and the ratio to the Treasury of the same tenor
    const muni = market.muni.filter((r) => Number(r.tenor_years) === 10)
    if (muni.length) {
      const [prev, last] = muni.length > 1 ? muni.slice(-2) : [null, muni[0]]
      out.push({ label: 'AAA Muni 10Y', value: Number(last.yield_pct).toFixed(2), change: prev ? (Number(last.yield_pct) - Number(prev.yield_pct)) * 100 : null, unit: 'bp',
        title: `Simulated AAA municipal scale, ${last.date}: ${Number(last.ratio_pct).toFixed(0)}% of the 10 year Treasury`, src: 'MUNI', asof: String(last.date) })
    }
    const navs = new Map<string, Row[]>()
    for (const r of market.navs) navs.set(r.ticker, [...(navs.get(r.ticker) ?? []), r])
    for (const tk of ['^GSPC', 'AHITX', 'FHIGX', 'AMRMX']) {
      const rows = (navs.get(tk) ?? []).sort((a, b) => (a.date < b.date ? -1 : 1))
      if (rows.length >= 1) {
        const a = Number(rows[rows.length - 1].close)
        const b = rows.length > 1 ? Number(rows[rows.length - 2].close) : null
        const index = rows[0].kind === 'index_level'
        out.push({ label: index ? rows[0].name : tk, value: a.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }), change: b ? ((a - b) / b) * 100 : null, unit: '%',
          title: `${rows[0].name} ${index ? 'close' : 'NAV'}, ${rows[rows.length - 1].date}`, src: index ? 'INDEX' : 'NAV', asof: String(rows[rows.length - 1].date) })
      }
    }
    return out
  }, [market])
  // While streaming, UST and OAS show the real-time factor and its move since the EOD anchor.
  const ticks = eodTicks.map((t) => {
    const q = live.streaming && LIVE_KEY[t.label] ? live.market(LIVE_KEY[t.label]) : null
    if (!q) return t
    const isOas = t.label.includes('OAS')
    return { ...t, live: true, q, value: isOas ? q.price.toFixed(1) : q.price.toFixed(3), change: (q.price - q.eod_price) * (isOas ? 1 : 100), title: `${t.title}. Simulated intraday factor, move since EOD in bp` }
  })

  return (
    <div className="glass-card flex items-stretch overflow-x-auto font-mono text-[11px]">
      <div className="flex flex-shrink-0 items-center gap-2 border-r border-white/5 px-3 py-2">
        <span className="relative flex h-2 w-2">
          {live.streaming && <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-sky-400 opacity-60" />}
          <span className="relative inline-flex h-2 w-2 rounded-full bg-sky-400" />
        </span>
        <span className="font-sans text-[10px] font-semibold uppercase tracking-wider text-sky-300">{live.streaming ? 'Simulated intraday' : 'Market close'}</span>
      </div>
      {ticks.map((t) => {
        const cad: CadenceKey = t.live ? 'factor' : 'daily'
        const tip = () => t.q ? (
          <TipCard title={`${t.label} intraday (simulated)`} value={t.value} source="MKT" path="hot" cadence="factor"
            rows={[...clockRows(t.q), ['EOD anchor', `${t.eod} on ${t.asof} (${t.src === 'TREASURY' ? 'treasury.gov par curve' : `FRED ${t.title.match(/\((\w+)\)/)?.[1] ?? ''}`}, real)`],
              ['Change', `${(t.change ?? 0) >= 0 ? '+' : ''}${(t.change ?? 0).toFixed(2)} bp since EOD`]]}
            note="Simulated intraday path around the real close. Drives every bond's model fair value through rate and spread duration." />
        ) : (
          <TipCard title={t.label} value={t.value} source={t.src} path={t.src === 'MUNI' ? 'eod' : 'public'} cadence="daily"
            rows={[['As of', `${t.asof} close`], t.src === 'MUNI' && ['Ratio', t.title.split(': ')[1]], t.change != null && ['Change', `${t.change > 0 ? '+' : ''}${t.change.toFixed(t.unit === '%' ? 2 : 0)}${t.unit === '%' ? '%' : ' bp'} vs prior day`]]}
            note={LIVE_KEY[t.label] ? 'Real daily close. After Go live a simulated intraday path ticks every second.' : undefined} />
        )
        return (
        <Tip key={t.label} content={tip}>
        <div className="flex flex-shrink-0 cursor-help items-baseline gap-1.5 border-r border-white/5 px-3 py-2">
          <CadenceDot k={cad} inline />
          <span className="font-sans text-[10px] text-slate-500">{t.label}{(t.live || t.src === 'MUNI') && <SimChip />}</span>
          <Flash live={!!t.live} value={t.q?.price ?? null} text={t.value} />
          {t.change != null && (
            <span className={cn(t.change > 0 ? 'text-emerald-400' : t.change < 0 ? 'text-red-400' : 'text-slate-500')}>
              {t.change > 0 ? '▲' : t.change < 0 ? '▼' : '•'}
              {Math.abs(t.change).toFixed(t.unit === '%' ? 2 : t.live ? 1 : 0)}
              {t.unit === '%' ? '%' : ''}
            </span>
          )}
        </div>
        </Tip>
        )
      })}
      {summary && (
        <div className="ml-auto flex flex-shrink-0 items-center gap-4 px-3 py-2 font-sans text-[10px] text-slate-400">
          <CadenceDot k="eod" />
          <span>Book <b className="font-mono text-slate-200">{summary.securities}</b> securities</span>
          <span>Priced <b className="font-mono text-emerald-300">{summary.priced}</b></span>
          <span>Exceptions <b className="font-mono text-red-300">{summary.exceptions}</b></span>
          <span>Open challenges <b className="font-mono text-amber-300">{summary.open_challenges}</b></span>
        </div>
      )}
    </div>
  )
}

function Flash({ live, value, text }: { live: boolean; value: number | null; text: string }) {
  const f = useFlash(live ? value : null)
  return <span className={cn('rounded px-0.5', live ? 'text-emerald-300 font-semibold' : 'text-slate-100', flashClass(f))}>{text}</span>
}
