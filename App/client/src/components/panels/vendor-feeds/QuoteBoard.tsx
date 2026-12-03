import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { CartesianGrid, ComposedChart, Line, LineChart, ReferenceArea, ResponsiveContainer, Scatter, Tooltip, XAxis, YAxis } from 'recharts'
import { X } from 'lucide-react'
import { cn, formatCurrency } from '@/lib/utils'
import { TOLERANCE_RULE, VENDOR_COLORS, VENDOR_NAMES, fmtPx, isSimVendor, useSecurity } from './api'
import { MARK_SOURCES, SPREAD_BETA, clock, dayIfOld, fairValue, flashClass, hasIntradayModel, lag, useFlash, useLive } from './live'
import { useAppState } from '@/context/AppStateContext'
import { CadenceDot, SimChip, Tip, TipCard, clockRows } from './InfoTip'

const METHOD_LABEL: Record<string, string> = {
  PRIMARY: 'Primary vendor in hierarchy',
  FALLBACK_SECONDARY: 'Fallback: primary failed tolerance or was stale',
  PRIOR_DAY: 'Carried prior day: no clean vendor price',
  FAIR_VALUE_COMMITTEE: 'Level 3: pricing committee fair value (simulated)',
}

export default function QuoteBoard({ securityId, onClose }: { securityId: string | null; onClose: () => void }) {
  const { data, isLoading, error } = useSecurity(securityId)
  const live = useLive()
  const liveQuotes = securityId && live.streaming ? live.bySecurity(securityId) : []
  const liveGolden = securityId && live.streaming ? live.golden(securityId) : null
  const flash = useFlash(liveGolden?.price)
  const { navigateToSecurity } = useAppState()
  const factors = live.streaming ? live.factors() : null
  const [range, setRange] = useState<'eod' | 'intraday'>('eod')
  const intraday = useQuery<any[]>({
    queryKey: ['vf', 'record', securityId],
    queryFn: async () => {
      const r = await fetch(`/api/vendor-feeds/live/record/${securityId}?minutes=240`)
      if (!r.ok) throw new Error(`HTTP ${r.status}`)
      return r.json()
    },
    enabled: !!securityId && range === 'intraday',
    refetchInterval: range === 'intraday' ? 20_000 : false,
  })
  const lastPrint = liveQuotes.find((q) => q.vendor === 'TRACE') ?? null
  const nowS = Date.now() / 1000

  const { chart: eodChart, vendors, latest, golden } = useMemo(() => {
    if (!data) return { chart: [], vendors: [] as string[], latest: [] as any[], golden: null as any }
    const byDate = new Map<string, any>()
    for (const p of data.prices) {
      const k = String(p.as_of_date)
      byDate.set(k, { ...(byDate.get(k) ?? { date: k.slice(5) }), [p.vendor]: p.price })
    }
    for (const g of data.golden) {
      const k = String(g.as_of_date)
      const r = byDate.get(k) ?? { date: k.slice(5) }
      byDate.set(k, { ...r, GOLDEN: g.golden_price, lo: g.consensus_price - g.tolerance, hi: g.consensus_price + g.tolerance })
    }
    const vendors = [...new Set(data.prices.map((p) => p.vendor))]
    const lastDate = data.golden.length ? data.golden[data.golden.length - 1].as_of_date : null
    const golden = data.golden[data.golden.length - 1] ?? null
    const prevDate = data.golden.length > 1 ? data.golden[data.golden.length - 2].as_of_date : null
    const latest = vendors.map((v) => {
      const cur = data.prices.find((p) => p.vendor === v && p.as_of_date === lastDate)
      const prev = data.prices.find((p) => p.vendor === v && p.as_of_date === prevDate)
      return { vendor: v, price: cur?.price ?? null, prev: prev?.price ?? null, stale: cur?.stale_days ?? 0 }
    })
    return { chart: [...byDate.entries()].sort(([a], [b]) => (a < b ? -1 : 1)).map(([, v]) => v), vendors, latest, golden }
  }, [data])

  // Append the intraday quote as a live last point so the chart moves with the stream.
  const liveMap = new Map(liveQuotes.map((q) => [q.vendor, q]))
  const chart = liveQuotes.length
    ? [...eodChart, { date: 'now', ...Object.fromEntries(liveQuotes.map((q) => [q.vendor, q.price])), GOLDEN: liveGolden?.price }]
    : eodChart

  if (!securityId) {
    return (
      <div className="glass-card flex h-full items-center justify-center p-6 text-center text-xs text-slate-500">
        Pick a security in the book or a row in a price exception to see every vendor's price side by side.
      </div>
    )
  }
  if (isLoading) return <div className="glass-card flex h-full items-center justify-center text-xs text-slate-500">Loading quote...</div>
  if (error || !data) return <div className="glass-card p-4 text-xs text-red-300">Could not load security: {String(error)}</div>

  const m = data.master
  const hierarchy = String(m.primary_vendor ? m.vendor_hierarchy ?? '' : '').split('>').filter(Boolean)
  const cons = golden?.consensus_price
  const tol = golden?.tolerance ?? 0
  const isEq = m.liq_class === 'EQUITY'
  const d = isEq ? 2 : 3
  const durR = Number(m.dur_rate ?? 0), durS = Number(m.dur_spread ?? 0)
  const fv = factors && cons != null && hasIntradayModel(m.liq_class) ? fairValue(factors, cons, durR, durS, m.liq_class) : null
  const tolRule = TOLERANCE_RULE[m.liq_class]
  const markTip = () => liveGolden ? (
    <TipCard title={`${m.display_ticker} indicative mark`} value={fmtPx(liveGolden.price, d)} source="INDICATIVE" path="hot"
      cadence={liveGolden.source === 'EXCH' ? 'exch' : liveGolden.source === 'BVAL' ? 'bval' : 'ice'}
      rows={[['Picked', `${VENDOR_NAMES[liveGolden.source] ?? liveGolden.source}, rank ${hierarchy.indexOf(liveGolden.source) + 1} in ${hierarchy.join(' > ')}`],
        ['Rule', 'First intraday mark in the hierarchy inside tolerance of model fair value'], ...clockRows(liveGolden),
        ['EOD golden', `${fmtPx(golden?.golden_price, d)} on ${golden?.as_of_date}`]]} />
  ) : (
    <TipCard title={`${m.display_ticker} golden copy`} value={fmtPx(golden?.golden_price, d)} source="GOLDEN" path="eod" cadence="eod"
      rows={[['Pricing date', `${golden?.as_of_date}, 16:00 ET`], ['Method', METHOD_LABEL[golden?.method] ?? golden?.method], ['Set by', VENDOR_NAMES[golden?.golden_source] ?? golden?.golden_source],
        ['Hierarchy', hierarchy.join(' > ')], ['Consensus', `${fmtPx(cons, d)}, median of ${golden?.n_vendors} vendors`], ['Tolerance', tolRule]]} />
  )

  return (
    <div className="glass-card flex h-full flex-col overflow-hidden">
      <div className="flex items-start justify-between border-b border-white/5 px-3 py-2">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span className="font-mono text-sm font-bold text-white">{m.display_ticker}</span>
            <span className="rounded bg-white/5 px-1 text-[9px] text-slate-400">{m.liq_class}</span>
            {m.fair_value_level && <span className="rounded bg-white/5 px-1 text-[9px] text-slate-400">L{m.fair_value_level}</span>}
          </div>
          <div className="truncate text-[10px] text-slate-500" title={m.title}>{m.issuer_name} · {m.cusip ?? m.isin}</div>
        </div>
        <button onClick={onClose} className="rounded p-0.5 text-slate-500 hover:bg-white/5 hover:text-white" aria-label="Close quote"><X className="h-3.5 w-3.5" /></button>
      </div>

      <div className="flex items-baseline justify-between px-3 pt-2">
        <div>
          {liveGolden ? (
            <>
              <div className="flex items-center gap-1 text-[9px] uppercase tracking-wider text-emerald-400">Indicative mark · simulated · as of {dayIfOld(liveGolden.asof)}{clock(liveGolden.asof)} ET <CadenceDot k={liveGolden.source === 'EXCH' ? 'exch' : liveGolden.source === 'BVAL' ? 'bval' : 'ice'} /></div>
              <Tip content={markTip}><div className={cn('w-fit cursor-help rounded px-1 -mx-1 font-mono text-2xl font-bold text-white', flashClass(flash))}>{fmtPx(liveGolden.price, isEq ? 2 : 3)}</div></Tip>
              <div className="font-mono text-[10px] text-slate-500">
                EOD {fmtPx(golden?.golden_price, isEq ? 2 : 3)}{' '}
                <span className={liveGolden.price - (golden?.golden_price ?? liveGolden.price) >= 0 ? 'text-emerald-400' : 'text-red-400'}>
                  {(() => { const d = liveGolden.price - (golden?.golden_price ?? liveGolden.price); return `${d >= 0 ? '+' : ''}${d.toFixed(isEq ? 2 : 3)}` })()}
                </span>
              </div>
            </>
          ) : (
            <>
              <div className="flex items-center gap-1 text-[9px] uppercase tracking-wider text-slate-500">Golden copy · {golden?.as_of_date} <CadenceDot k="eod" /></div>
              <Tip content={markTip}><div className="w-fit cursor-help font-mono text-2xl font-bold text-white">{fmtPx(golden?.golden_price, isEq ? 2 : 3)}</div></Tip>
            </>
          )}
        </div>
        <div className="text-right text-[10px]">
          {liveGolden ? (
            <>
              <div className={cn('font-semibold', liveGolden.breach ? 'text-red-400' : 'text-emerald-400')}>{liveGolden.breach ? 'ALL OUT OF TOL' : 'STREAMING · SIM'}</div>
              <div className="text-slate-400">{VENDOR_NAMES[liveGolden.source] ?? liveGolden.source}<SimChip /></div>
            </>
          ) : (
            <>
              <div className={cn('font-semibold', golden?.status === 'EXCEPTION' ? 'text-red-400' : 'text-emerald-400')}>{golden?.status}</div>
              <div className="text-slate-400">{VENDOR_NAMES[golden?.golden_source] ?? golden?.golden_source}{isSimVendor(golden?.golden_source) && <SimChip />}</div>
            </>
          )}
        </div>
      </div>
      <div className="px-3 pb-1 text-[10px] text-slate-500">{liveGolden ? (liveGolden.source === hierarchy[0] ? METHOD_LABEL.PRIMARY : liveGolden.breach ? 'Every vendor outside tolerance: showing primary' : liveMap.has(hierarchy[0]) ? 'Fallback: primary outside tolerance right now' : 'Fallback: no intraday quote from the primary vendor in this session yet') + ' · intraday, simulated' : METHOD_LABEL[golden?.method] ?? golden?.method}{!liveGolden && golden?.issues ? ` · ${String(golden.issues).replace(/_/g, ' ').toLowerCase()}` : ''}</div>

      {fv != null && factors && (
        <Tip content={() => (
          <TipCard title={`${m.display_ticker} model fair value`} value={fmtPx(fv, d)} source="FAIR" path="browser" cadence="fair"
            rows={[['Formula', 'EOD consensus − (rate dur × ΔUST + spread dur × ΔIG OAS × beta) / 100'],
              ['Inputs', `${fmtPx(cons, d)} − (${durR.toFixed(2)} × ${factors.rate_bp.toFixed(2)} + ${durS.toFixed(2)} × ${factors.spread_bp.toFixed(2)} × ${SPREAD_BETA[m.liq_class] ?? 1}) / 100`],
              ['Factors as of', `${clock(factors.asof)} ET`], ['Breach band', `${fmtPx(fv - tol, d)} to ${fmtPx(fv + tol, d)} (${tolRule})`]]} />
        )}>
          <div className="mx-3 mb-1 flex cursor-help items-center justify-between rounded border border-emerald-400/20 bg-emerald-400/[0.04] px-2 py-0.5 font-mono text-[10px]">
            <span className="flex items-center gap-1 font-sans text-emerald-300"><CadenceDot k="fair" inline /> Model fair value</span>
            <FlashSpan className="font-semibold text-emerald-300" value={fv} digits={d} />
            <span className="text-slate-500">band ±{fmtPx(tol, 2)} · ΔUST {factors.rate_bp >= 0 ? '+' : ''}{factors.rate_bp.toFixed(1)}bp · ΔOAS {factors.spread_bp >= 0 ? '+' : ''}{factors.spread_bp.toFixed(1)}bp</span>
          </div>
        </Tip>
      )}

      <table className="mx-3 mb-1 font-mono text-[11px]">
        <thead>
          <tr className="text-[9px] uppercase tracking-wider text-slate-500">
            <th className="py-0.5 text-left font-sans">#</th>
            <th className="py-0.5 text-left font-sans">Vendor</th>
            <th className="py-0.5 text-right font-sans">Price</th>
            <th className="py-0.5 text-right font-sans">Chg</th>
            <th className="py-0.5 text-right font-sans">vs cons.</th>
          </tr>
        </thead>
        <tbody>
          {latest.sort((a, b) => hierarchy.indexOf(a.vendor) - hierarchy.indexOf(b.vendor)).map((eodQ) => {
            const lq = ['ICE', 'BVAL', 'EXCH'].includes(eodQ.vendor) ? liveMap.get(eodQ.vendor) : undefined
            // Live: price is the intraday tick, Chg is vs that vendor's EOD print, consensus moves with the market.
            const q = lq ? { ...eodQ, price: lq.price, prev: lq.eod_price } : eodQ
            const c = lq ? lq.consensus : cons
            const diff = q.price != null && c != null ? q.price - c : null
            const breach = lq ? lq.breach : diff != null && tol > 0 && Math.abs(diff) > tol
            const chg = q.price != null && q.prev != null ? q.price - q.prev : null
            const src = liveGolden ? liveGolden.source : golden?.golden_source
            return (
              <tr key={q.vendor} className={cn('border-t border-white/[0.04]', q.vendor === src && 'bg-white/[0.05]')}>
                <td className="py-0.5 text-slate-600" title={`Rank in this security's pricing hierarchy: ${hierarchy.join(' > ')}`}>{hierarchy.indexOf(q.vendor) + 1 || 'n/a'}</td>
                <td className="py-0.5 font-sans" style={{ color: VENDOR_COLORS[q.vendor] }}>
                  <CadenceDot k={lq ? (q.vendor === 'EXCH' ? 'exch' : q.vendor === 'BVAL' ? 'bval' : 'ice') : 'eod'} className="mr-1" />
                  {VENDOR_NAMES[q.vendor] ?? q.vendor}
                  {isSimVendor(q.vendor, !!lq) && <SimChip />}
                  {q.stale >= 3 && <span className="ml-1 rounded bg-amber-400/15 px-1 text-[8px] font-bold text-amber-300">STALE {q.stale}d</span>}
                  {liveGolden && (lq
                    ? <span className="ml-1 font-mono text-[8px] text-slate-500" title={`As of ${dayIfOld(lq.asof)}${clock(lq.asof)} ET, published ${clock(lq.pub)} ET`}>{dayIfOld(lq.asof)}{lag(nowS - lq.asof)} old</span>
                    : <span className="ml-1 text-[8px] text-slate-600">{MARK_SOURCES.includes(q.vendor) ? 'EOD, no intraday quote this session' : 'EOD only'}</span>)}
                </td>
                <Tip content={() => (
                  <TipCard title={`${VENDOR_NAMES[q.vendor] ?? q.vendor} price`} value={fmtPx(q.price, d)} source={q.vendor} path={lq ? 'hot' : 'eod'}
                    cadence={lq ? (q.vendor === 'EXCH' ? 'exch' : q.vendor === 'BVAL' ? 'bval' : 'ice') : 'eod'}
                    rows={lq ? [...clockRows(lq), ['Updates seen', `${lq.n_ticks} in live.quotes`], ['EOD print', fmtPx(lq.eod_price, d)]]
                      : [['Pricing date', `${golden?.as_of_date} (16:00 ET evaluation)`], q.stale > 0 && ['Stale', `unchanged ${q.stale} days`], ['Prior day', fmtPx(q.prev, d)]]} />
                )}>
                  <LivePx className="py-0.5 text-right text-slate-100" value={q.price} digits={isEq ? 2 : 3} />
                </Tip>
                <td className={cn('py-0.5 text-right', chg == null ? 'text-slate-600' : chg > 0 ? 'text-emerald-400' : chg < 0 ? 'text-red-400' : 'text-slate-500')}>
                  {chg == null ? 'n/a' : `${chg > 0 ? '+' : ''}${chg.toFixed(isEq ? 2 : 3)}`}
                </td>
                <Tip content={() => (
                  <TipCard title={lq ? 'Distance from model fair value' : 'Distance from EOD consensus'} value={diff == null ? 'n/a' : `${diff > 0 ? '+' : ''}${diff.toFixed(3)}`} path={lq ? 'hot' : 'eod'} cadence={lq ? (q.vendor === 'EXCH' ? 'exch' : 'ice') : 'eod'}
                    rows={[['How', lq ? `price ${fmtPx(q.price, d)} − fair value at its as-of time ${fmtPx(c, d)}` : `price ${fmtPx(q.price, d)} − median of vendors ${fmtPx(c, d)}`],
                      ['Tolerance', `±${fmtPx(tol, 2)} (${tolRule})`], ['Result', breach ? `OUT OF TOLERANCE (${diff != null && tol ? (Math.abs(diff) / tol).toFixed(1) : 'n/a'}x)` : 'inside tolerance']]} />
                )}>
                  <td className={cn('py-0.5 text-right', breach ? 'font-bold text-red-400' : 'text-slate-400')}>{diff == null ? 'n/a' : `${diff > 0 ? '+' : ''}${diff.toFixed(3)}`}</td>
                </Tip>
              </tr>
            )
          })}
        </tbody>
      </table>
      {lastPrint && (
        <Tip content={() => <TipCard title="Last TRACE print" value={fmtPx(lastPrint.price)} source="TRACE" path="hot" cadence="trace" rows={[...clockRows(lastPrint), ['Size', `${lastPrint.trade_size?.toLocaleString() ?? 'n/a'}${lastPrint.odd_lot ? ' (odd lot, never breaches)' : ''}`], ['vs fair value', `${(lastPrint.price - lastPrint.consensus).toFixed(3)}`]]} />}>
        <div className="mx-3 mb-1 flex cursor-help items-center justify-between rounded border border-white/5 bg-white/[0.02] px-2 py-0.5 font-mono text-[10px]">
          <span className="font-sans" style={{ color: 'var(--is-orange)' }}>Last TRACE print<SimChip /></span>
          <span className="text-slate-100">{fmtPx(lastPrint.price)}</span>
          <span className="text-slate-400">{lastPrint.trade_size != null ? (lastPrint.trade_size >= 1e6 ? `${(lastPrint.trade_size / 1e6).toFixed(1)}MM` : `${Math.round(lastPrint.trade_size / 1e3)}K`) : ''} {lastPrint.side === 'B' ? 'buy' : lastPrint.side === 'S' ? 'sell' : 'dealer'}</span>
          <span className="text-slate-500">exec {dayIfOld(lastPrint.asof)}{clock(lastPrint.asof).slice(0, 8)} · reported +{lag(lastPrint.pub - lastPrint.asof)}</span>
        </div>
        </Tip>
      )}
      <div className="px-3 text-[9px] text-slate-500" title="Consensus: median of the vendor prices (EOD) or the model fair value (live). Tolerance per liquidity class is an illustrative demo assumption. Dispersion: max minus min vendor price at EOD.">
        {liveQuotes.length > 0 && <span className="mr-1 text-emerald-400">Chg vs EOD print · intraday marks are indicative, NAV uses the 16:00 ET golden copy ·</span>}
        Consensus {fmtPx(liveQuotes[0]?.consensus ?? cons)} · illustrative tolerance ±{fmtPx(tol)} · dispersion {fmtPx(golden?.dispersion)} · {golden?.n_vendors} vendors
      </div>

      <div className="flex items-center gap-1 px-3 pt-1 text-[9px]">
        {/* The intraday record is written by the stream, so the tab is offered only where the stream is deployed. */}
        {(live.available ? (['eod', 'intraday'] as const) : (['eod'] as const)).map((k) => (
          <button key={k} onClick={() => setRange(k)} className={cn('rounded px-1.5 py-0.5 font-semibold uppercase tracking-wider', range === k ? 'bg-white/10 text-white' : 'text-slate-500 hover:text-slate-300')}>
            {k === 'eod' ? 'EOD history' : 'Intraday · Delta'}
          </button>
        ))}
        {range === 'intraday' && <span className="ml-auto text-slate-500">silver.intraday_ticks · last 4 h · {intraday.data?.length ?? 0} updates</span>}
      </div>
      <div className="min-h-[120px] flex-1 px-1 pt-1">
        {range === 'intraday' ? <IntradayChart rows={intraday.data ?? []} loading={intraday.isLoading} isEq={isEq} /> : (
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={chart} margin={{ top: 4, right: 6, left: -18, bottom: 0 }}>
            <CartesianGrid strokeDasharray="2 4" stroke="var(--is-rule)" vertical={false} />
            <XAxis dataKey="date" tick={{ fill: 'var(--is-muted)', fontSize: 9 }} minTickGap={24} />
            <YAxis tick={{ fill: 'var(--is-muted)', fontSize: 9 }} domain={['auto', 'auto']} />
            <Tooltip content={({ active, payload, label }) => active && payload?.length ? (
              <TipCard title={label === 'now' ? 'Now: latest simulated intraday quotes' : `Pricing date ${label} · 16:00 ET`} path={label === 'now' ? 'hot' : 'eod'} cadence={label === 'now' ? 'ice' : 'eod'}
                rows={payload.map((p: any) => [p.name === 'GOLDEN' ? (label === 'now' ? 'Indicative' : 'Golden copy') : VENDOR_NAMES[p.name] ?? p.name, fmtPx(p.value, d)] as [string, string])}
                note={label === 'now' ? 'Last point is the stream; earlier points are EOD vendor files and the golden copy. Shaded band = consensus ± tolerance.' : 'Vendor EOD prices from silver.vendor_prices, golden from gold.golden_prices. Shaded band = latest consensus ± tolerance.'} />
            ) : null} />
            {chart.length > 0 && cons != null && <ReferenceArea y1={cons - tol} y2={cons + tol} fill="var(--is-primary)" fillOpacity={0.03} />}
            {vendors.map((v) => <Line key={v} dataKey={v} stroke={VENDOR_COLORS[v]} dot={false} strokeWidth={1} strokeOpacity={0.85} isAnimationActive={false} />)}
            <Line dataKey="GOLDEN" stroke="var(--is-primary)" dot={false} strokeWidth={1.6} strokeDasharray="3 2" isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
        )}
      </div>

      <div className="flex items-center justify-between border-t border-white/5 px-3 pt-1 text-[9px]">
        <span className="font-semibold uppercase tracking-wider text-slate-500">Reference</span>
        <button onClick={() => navigateToSecurity(m.security_id)} className="text-accent-400 hover:underline">Full record in Security Master</button>
      </div>
      <div className="grid grid-cols-3 gap-1 px-3 py-1.5 text-[10px]">
        <Kv k="S&P (SIM)" v={m.sp_rating} warn={m.split_ig_hy} />
        <Kv k="Moody's (SIM)" v={m.moodys_rating} warn={m.split_ig_hy} />
        <Kv k="Fitch (SIM)" v={m.fitch_rating ?? 'NR'} warn={m.split_ig_hy} />
        <Kv k="N-PORT value" v={formatCurrency(m.nport_value_usd, true)} />
        <Kv k="% NAV" v={`${Number(m.nport_pct_nav).toFixed(2)}%`} />
        <Kv k="Index" v={m.index_membership?.replace('ICE BofA ', '') ?? 'n/a'} />
        <Kv k="LEI status" v={m.registration_status ?? 'n/a'} warn={m.registration_status && m.registration_status !== 'ISSUED'} />
        <Kv k="FIGI" v={m.figi ?? 'unmapped'} warn={!m.figi} />
        <Kv k="Maturity" v={m.maturity_date ?? 'n/a'} />
      </div>
      {data.challenges.length > 0 && (
        <div className="border-t border-white/5 px-3 py-1.5 text-[10px]">
          <div className="text-[8px] uppercase tracking-wider text-slate-600">Simulated challenges</div>
          {data.challenges.slice(0, 3).map((c) => (
            <div key={c.challenge_id} className="flex justify-between gap-2 font-mono">
              <span className="text-slate-300">{c.challenge_id} <span className="text-slate-500">{c.vendor}</span>{isSimVendor(c.vendor) && <SimChip />}</span>
              <span className={c.status === 'RESOLVED' ? 'text-emerald-400' : 'text-amber-300'}>{c.status === 'RESOLVED' ? String(c.outcome).replace(/_/g, ' ').toLowerCase() : c.status.toLowerCase()}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

/** Intraday record from Delta: evaluations and snapshots as lines, TRACE prints as dots, model fair value dashed. */
function IntradayChart({ rows, loading, isEq }: { rows: any[]; loading: boolean; isEq: boolean }) {
  const data = useMemo(() => rows.map((r) => ({
    t: r.asof * 1000,
    [r.vendor]: r.price,
    FAIR: r.vendor === 'TRACE' || r.vendor === 'MKT' ? undefined : r.consensus,
  })), [rows])
  const series = [...new Set(rows.map((r) => r.vendor))].filter((v) => v !== 'TRACE')
  if (loading) return <div className="flex h-full items-center justify-center text-[10px] text-slate-500">Loading intraday record...</div>
  if (!rows.length) return <div className="flex h-full items-center justify-center px-4 text-center text-[10px] text-slate-500">No intraday updates in Delta for this security in the last 4 hours. Start the simulated stream with Go live.</div>
  const fmtT = (v: number) => new Date(v).toLocaleTimeString('en-US', { timeZone: 'America/New_York', hour12: false, hour: '2-digit', minute: '2-digit' })
  return (
    <ResponsiveContainer width="100%" height="100%">
      <ComposedChart data={data} margin={{ top: 4, right: 6, left: -18, bottom: 0 }}>
        <CartesianGrid strokeDasharray="2 4" stroke="var(--is-rule)" vertical={false} />
        <XAxis dataKey="t" type="number" scale="time" domain={['dataMin', 'dataMax']} tickFormatter={fmtT} tick={{ fill: 'var(--is-muted)', fontSize: 9 }} minTickGap={30} />
        <YAxis tick={{ fill: 'var(--is-muted)', fontSize: 9 }} domain={['auto', 'auto']} tickFormatter={(v) => Number(v).toFixed(isEq ? 0 : 1)} />
        <Tooltip content={({ active, payload, label }) => active && payload?.length ? (
          <TipCard title={`As of ${fmtT(Number(label))} ET`} path="record" cadence="record"
            rows={payload.map((p: any) => [p.name === 'FAIR' ? 'Model fair value' : VENDOR_NAMES[p.name] ?? p.name, fmtPx(p.value)] as [string, string])}
            note="From Delta silver.intraday_ticks (the record path), refreshed every 20 s. Lines: ICE, BVAL, exchange marks; dots: TRACE prints; dashed: model fair value." />
        ) : null} />
        {series.map((v) => <Line key={v} dataKey={v} stroke={VENDOR_COLORS[v]} dot={false} strokeWidth={1.1} connectNulls isAnimationActive={false} />)}
        <Line dataKey="FAIR" stroke="var(--is-primary)" dot={false} strokeWidth={1} strokeDasharray="3 2" connectNulls isAnimationActive={false} />
        <Scatter dataKey="TRACE" fill={VENDOR_COLORS.TRACE} isAnimationActive={false} />
      </ComposedChart>
    </ResponsiveContainer>
  )
}

function LivePx({ value, digits, className, ...rest }: { value: number | null; digits: number; className: string } & React.HTMLAttributes<HTMLTableCellElement>) {
  const f = useFlash(value)
  return <td {...rest} className={cn(className, flashClass(f))}>{fmtPx(value, digits)}</td>
}

function FlashSpan({ value, digits, className }: { value: number | null; digits: number; className: string }) {
  const f = useFlash(value)
  return <span className={cn('rounded px-1', className, flashClass(f))}>{fmtPx(value, digits)}</span>
}

function Kv({ k, v, warn }: { k: string; v: string | null; warn?: boolean }) {
  return (
    <div className="min-w-0">
      <div className="text-[8px] uppercase tracking-wider text-slate-600">{k}</div>
      <div className={cn('truncate font-mono', warn ? 'text-amber-300' : 'text-slate-300')} title={v ?? ''}>{v ?? 'n/a'}</div>
    </div>
  )
}
