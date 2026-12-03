import { useCallback, useEffect, useState } from 'react'
import { ExternalLink } from 'lucide-react'
import { useAppState } from '@/context/AppStateContext'
import { databricksLinks as links, runtimeConfig } from '@/lib/databricksLinks'
import { cn, formatCurrency } from '@/lib/utils'
import { TipProvider } from '@/components/panels/vendor-feeds/InfoTip'
import { LiveFeedProvider } from '@/components/panels/vendor-feeds/live'
import { ResourceRow } from '@/components/shared/ResourceBadge'
import Browser from './security-master/Browser'
import Issuers from './security-master/Issuers'
import { Benchmark, Changes, Dictionary, Rules } from './security-master/Tabs'
import { etTime, fundTitle } from './vendor-feeds/api'
import { useMasterSummary } from './security-master/api'

const TABS = ['Securities', 'Issuer master', 'Rules and conflicts', 'Data dictionary', 'Change log', 'Benchmark'] as const
type Tab = (typeof TABS)[number]

/** A table of the master in Unity Catalog: layer of the vf_<layer>_ table prefix and table name. */
type TableRef = readonly [layer: 'silver' | 'gold', name: string]
/** The main tables of each tab. Not every table its endpoints join (routers/security_master.py has the full list). */
const TAB_TABLES: Record<Tab, TableRef[]> = {
  Securities: [['silver', 'security_master'], ['gold', 'security_master_fields'], ['silver', 'security_master_sources'], ['gold', 'security_master_history']],
  'Issuer master': [['gold', 'issuer_master'], ['gold', 'issuer_master_fields'], ['gold', 'issuer_exposure'], ['gold', 'issuer_master_history']],
  'Rules and conflicts': [['gold', 'security_master_rules'], ['gold', 'security_master_attributes'], ['silver', 'security_master_sources']],
  'Data dictionary': [['gold', 'security_master_dictionary'], ['gold', 'issuer_master_dictionary']],
  'Change log': [['gold', 'security_master_history']],
  Benchmark: [['gold', 'index_constituents']],
}

/**
 * Security Master page: the governed record of every security the funds hold.
 * Every field shows its value, the source it came from, the logic that filled it, its status and when it last changed.
 */
export default function SecurityMasterPanel() {
  // The shared tooltip and SIM markers come from the Vendor Data Feed page; its tooltip layer reads the live feed context.
  return (
    <LiveFeedProvider>
      <TipProvider>
        <SecurityMaster />
      </TipProvider>
    </LiveFeedProvider>
  )
}

function SecurityMaster() {
  const { data: s, error } = useMasterSummary()
  const [tab, setTab] = useState<Tab>('Securities')
  const [fund, setFund] = useState<string | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [issuer, setIssuer] = useState<string | null>(null)
  const [status, setStatus] = useState('All')
  const [recent, setRecent] = useState(false)
  // A tile opens the list behind its number: the first record of that list is shown.
  const showStatus = useCallback((st: string) => { setStatus(st); setSelected(null); setTab('Securities') }, [])
  const open = useCallback((id: string) => { setSelected(id); setTab('Securities') }, [])
  const openIssuer = useCallback((id: string) => { setIssuer(id); setTab('Issuer master') }, [])
  // A security opened from another page (the quote board on Vendor Data Feed).
  const { consumeSecurityHint } = useAppState()
  useEffect(() => {
    const hint = consumeSecurityHint()
    if (hint) open(hint)
  }, [consumeSecurityHint, open])

  return (
    <div className="flex h-full min-h-[640px] flex-col gap-3">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h2 className="text-xl font-bold text-white">Security Master</h2>
          <p className="mt-0.5 max-w-4xl text-xs text-slate-400">
            One governed record per security held by the funds below, and one per issuer. Every field shows its value, the source it came from, the logic that filled it, its status and when it last changed.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <ResourceRow types={['sql']} />
          {s && (
            <div className="glass-card flex items-center gap-5 border border-accent-400/20 px-4 py-2">
              <span className="flex flex-col">
                <span className="text-[10px] font-medium uppercase tracking-wider text-slate-400">Master built</span>
                <span className="text-sm font-semibold text-white">{etTime(s.last_build_ts, true)} ET</span>
              </span>
              <span className="flex flex-col">
                <span className="text-[10px] font-medium uppercase tracking-wider text-slate-400">Holdings as filed</span>
                <span className="font-mono text-sm font-semibold text-white">{[...new Set(s.funds.map((f) => f.period_date))].sort().join(', ')}</span>
              </span>
            </div>
          )}
        </div>
      </div>

      {error && <p role="alert" className="rounded border border-red-400/20 bg-red-400/10 p-3 text-xs text-red-300">The summary could not load: {String(error)}</p>}
      {s && (
        <>
          <div className="grid grid-cols-2 gap-2 md:grid-cols-3 xl:grid-cols-6">
            <Kpi label="Securities" value={s.securities.toLocaleString()} sub={`${s.set_up_30d.toLocaleString()} set up in the last 30 days`} table={['silver', 'security_master']}
              onClick={() => showStatus('All')} active={tab === 'Securities' && status === 'All'} />
            <Kpi label="Fields per record" value={`up to ${s.fields_defined}`} sub={`${s.field_values.toLocaleString()} values in the master`} table={['gold', 'security_master_dictionary']} />
            <Kpi label="Filled" value={s.field_values ? `${((s.populated / s.field_values) * 100).toFixed(1)}%` : 'n/a'} sub={`${s.gaps.toLocaleString()} gaps the sources leave`} table={['gold', 'security_master_fields']}
              onClick={() => setTab('Data dictionary')} active={tab === 'Data dictionary'} />
            <Kpi label="Needs review" value={s.securities_to_review.toLocaleString()} sub={`securities · ${s.fields_to_review.toLocaleString()} fields to confirm`} tone={s.securities_to_review ? 'amber' : undefined}
              table={['gold', 'security_master_attributes']} onClick={() => showStatus('Needs review')} active={tab === 'Securities' && status === 'Needs review'} />
            <Kpi label="Incomplete setup" value={s.incomplete_setup.toLocaleString()} sub="securities without a FIGI" tone={s.incomplete_setup ? 'red' : undefined}
              table={['silver', 'security_master']} onClick={() => showStatus('Incomplete setup')} active={tab === 'Securities' && status === 'Incomplete setup'} />
            <Kpi label="Changes, 30 days" value={s.changes_30d.toLocaleString()} sub={`audit entries since ${s.changes_since}`} table={['gold', 'security_master_history']}
              onClick={() => { setRecent(true); setTab('Change log') }} active={tab === 'Change log' && recent} />
          </div>
          <div className="flex flex-wrap items-center gap-2 text-[11px]">
            <span className="text-[10px] uppercase tracking-wider text-slate-500">Funds</span>
            <button onClick={() => setFund(null)} className={cn('rounded-full border px-2.5 py-0.5', fund == null ? 'border-accent-400/60 bg-white/[0.08] text-white' : 'border-white/10 text-slate-400 hover:text-white')}>All</button>
            {s.funds.map((f) => (
              <button key={f.fund_ticker} onClick={() => setFund((x) => (x === f.fund_ticker ? null : f.fund_ticker))} aria-pressed={fund === f.fund_ticker}
                title={`SEC N-PORT filing ${f.accession}, filed ${f.filing_date}`}
                className={cn('rounded-full border px-2.5 py-0.5', fund === f.fund_ticker ? 'border-accent-400/60 bg-white/[0.08] text-white' : 'border-white/10 text-slate-400 hover:text-white')}>
                {fundTitle(f.fund_name).replace(/ Fund( Inc\.)?$/, '')}
                <span className="ml-1.5 font-mono text-[10px] text-slate-500">{f.fund_ticker} · {f.positions_priced} · {formatCurrency(f.net_assets_usd, true)} · {f.period_date}{f.benchmark && ` · vs ${f.benchmark}`}</span>
              </button>
            ))}
          </div>
        </>
      )}

      <div className="flex items-center gap-1 border-b border-white/5">
        {TABS.map((t) => (
          <button key={t} onClick={() => setTab(t)}
            className={cn('border-b-2 px-3 py-1.5 text-xs font-semibold transition-colors', tab === t ? 'border-accent-400 text-white' : 'border-transparent text-slate-400 hover:text-slate-200')}>
            {t}
          </button>
        ))}
      </div>

      <div className="-mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[10px] text-slate-500">
        <span className="uppercase tracking-wider">Main Unity Catalog tables behind this tab</span>
        {TAB_TABLES[tab].map((t) => <TableLink key={t.join('.')} table={t} />)}
      </div>

      <div className="min-h-0 flex-1" style={{ minHeight: 'min(620px, 70vh)' }}>
        {tab === 'Securities' && <Browser fund={fund} selected={selected} onSelect={setSelected} onOpenIssuer={openIssuer} status={status} onStatus={setStatus} />}
        {tab === 'Issuer master' && <Issuers fund={fund} selected={issuer} onSelect={setIssuer} onOpenSecurity={open} />}
        {tab === 'Rules and conflicts' && <Rules fund={fund} onOpen={open} />}
        {tab === 'Data dictionary' && <Dictionary />}
        {tab === 'Change log' && <Changes fund={fund} onOpen={open} since={recent ? s?.changes_since ?? null : null} onRecent={setRecent} />}
        {tab === 'Benchmark' && <Benchmark onOpen={open} />}
      </div>

      <p className="text-[10px] text-slate-500">
        <span className="mr-1 rounded bg-sky-400/15 px-1 font-bold text-sky-300">PUBLIC</span>
        is real public data: holdings and terms from SEC N-PORT filings, legal entities and their parents from GLEIF, identifiers from OpenFIGI, exchange closes. Demo use only.
        <span className="mx-1 rounded bg-slate-500/15 px-1 font-bold text-slate-400">SIM</span>
        is simulated: agency ratings, vendor prices and everything derived from them. No value comes from a rating agency or a pricing vendor.
        <span className="mx-1 rounded bg-accent-400/15 px-1 font-bold text-accent-300">DERIVED</span>
        is calculated in the master. Source precedence, tolerances and review rules are illustrative, not Ironshore's data policy. Nothing on this page can be edited: it is rebuilt by the job from its sources.
      </p>
    </div>
  )
}

/** Link to a table of the master in Catalog Explorer. `short` leaves the schema layer to the tooltip (a tile is narrow). */
function TableLink({ table: [layer, name], short, className }: { table: TableRef; short?: boolean; className?: string }) {
  return (
    <a href={links.feedTable(layer, name)} target="_blank" rel="noopener noreferrer"
      title={`Open ${runtimeConfig.catalog}.${runtimeConfig.schema ?? 'portfolio_monitor'}.vf_${layer}_${name} in Catalog Explorer`}
      className={cn('inline-flex min-w-0 items-center gap-1 font-mono text-[10px] text-teal-400/60 hover:underline', className)}>
      <span className="truncate">{short ? name : `${layer}.${name}`}</span>
      <ExternalLink className="h-2.5 w-2.5 shrink-0" />
    </a>
  )
}

/**
 * A tile: the number opens the list behind it on this page, the link below opens a table that holds the rows behind it.
 * Needs review links to security_master_attributes (its REVIEW rows carry the reason), not to the list it is counted from.
 */
function Kpi({ label, value, sub, tone, onClick, active, table }: {
  label: string; value: string; sub: string; tone?: 'amber' | 'red'; onClick?: () => void; active?: boolean; table: TableRef
}) {
  const body = (
    <>
      <div className="text-[9px] uppercase tracking-wider text-slate-500">{label}</div>
      <div className={cn('font-mono text-lg font-semibold', tone === 'amber' ? 'text-amber-300' : tone === 'red' ? 'text-red-400' : 'text-white')}>{value}</div>
      <div className="truncate text-[10px] text-slate-500" title={sub}>{sub}</div>
    </>
  )
  return (
    <div className={cn(onClick ? 'glass-card-hover' : 'glass-card', 'flex min-w-0 flex-col', active && 'border-accent-400')}>
      {onClick
        ? <button type="button" onClick={onClick} aria-pressed={active} className="min-w-0 flex-1 px-3 pt-2 text-left">{body}</button>
        : <div className="min-w-0 flex-1 px-3 pt-2">{body}</div>}
      <TableLink table={table} short className="mx-3 mb-1.5 mt-1 max-w-[calc(100%-1.5rem)] self-start font-sans text-[9px]" />
    </div>
  )
}
