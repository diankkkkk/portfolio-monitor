import { useMemo, useState } from 'react'
import { cn } from '@/lib/utils'
import DataGrid from '@/components/panels/vendor-feeds/DataGrid'
import { DataTag, SimChip } from '@/components/panels/vendor-feeds/InfoTip'
import { FIELD_STATUS, ORIGIN_LABEL, type Rule, useBenchmark, useChanges, useDictionary, useIssuerDictionary, useRules } from './api'

const Loading = ({ what }: { what: string }) => <p className="p-4 text-xs text-slate-500">Loading {what}...</p>
const Failed = ({ what, error }: { what: string; error: unknown }) => <p role="alert" className="p-4 text-xs text-red-300">{what} could not load: {String(error)}</p>

const OUTCOMES = [
  { key: 'agreed', label: 'Sources agree', bar: 'var(--is-green-solid)' }, { key: 'resolved', label: 'Resolved by rule', bar: 'var(--is-link)' },
  { key: 'review', label: 'Needs review', bar: 'var(--is-amber-solid)' }, { key: 'single_source', label: 'One source', bar: 'var(--is-muted-2)' },
] as const

/** Rules tab: source precedence per attribute, how often the sources agreed, and the conflicts the rules settled. */
export function Rules({ fund, onOpen }: { fund: string | null; onOpen: (id: string) => void }) {
  const { data, isLoading, error } = useRules(true)
  const [attribute, setAttribute] = useState<string | null>(null)
  const [reviewOnly, setReviewOnly] = useState(false)
  const rows = useMemo(() => (data?.conflicts ?? [])
    .filter((c) => (!attribute || c.attribute === attribute) && (!reviewOnly || c.status === 'REVIEW') && (!fund || c.funds.split(',').includes(fund)))
    .map((c) => ({
      security_id: c.security_id, simulated: c.simulated, security: c.display_ticker, attribute: c.label, status: FIELD_STATUS[c.status].label,
      value_taken: c.golden_value, taken_from: c.golden_source, sources: c.source_values, why: c.note, funds: c.funds, value: c.nport_value_usd,
    })), [data, attribute, reviewOnly, fund])
  if (error) return <Failed what="The rules" error={error} />
  if (isLoading || !data) return <Loading what="the rules" />
  return (
    <div className="grid h-full grid-cols-1 gap-3 lg:grid-cols-[minmax(420px,38%)_minmax(0,1fr)]">
      <div className="glass-card flex min-h-0 flex-col overflow-hidden">
        <div className="border-b border-white/5 px-3 py-2 text-[10px] uppercase tracking-wider text-slate-500">Source precedence by attribute <DataTag kind="DERIVED" /></div>
        <div className="min-h-0 flex-1 overflow-auto">
          {data.rules.map((r) => <RuleCard key={r.attribute} r={r} selected={attribute === r.attribute} onSelect={() => setAttribute((a) => (a === r.attribute ? null : r.attribute))} />)}
          <p className="px-3 py-2 text-[10px] leading-snug text-slate-500">
            Each attribute is taken from the first source in its precedence that reports it. The composite rating has no order: it is the middle of three agency ratings, or the lower of two.
            SEC N-PORT, GLEIF and OpenFIGI are real public data, so these conflicts are real. The agency ratings are simulated.
            The rules are illustrative, not Ironshore's data policy; they are rows in vf_gold_security_master_rules.
          </p>
        </div>
      </div>
      <div className="glass-card flex min-h-0 flex-col overflow-hidden">
        <div className="flex flex-wrap items-center gap-3 border-b border-white/5 px-3 py-2 text-[10px] uppercase tracking-wider text-slate-500">
          <span>Where the sources differ{attribute && `: ${data.rules.find((r) => r.attribute === attribute)?.label}`}{fund && ` · ${fund}`}</span>
          <label className="flex items-center gap-1 normal-case tracking-normal text-slate-400">
            <input type="checkbox" checked={reviewOnly} onChange={(e) => setReviewOnly(e.target.checked)} className="h-3 w-3 accent-amber-600" /> needs review only
          </label>
          {attribute && <button onClick={() => setAttribute(null)} className="normal-case tracking-normal text-accent-400 hover:underline">all attributes</button>}
        </div>
        <div className="min-h-0 flex-1">
          <DataGrid rows={rows} hide={['security_id', 'simulated']} onRowClick={(r) => onOpen(r.security_id)} sim={(c, r) => c === 'attribute' && r.simulated} />
        </div>
      </div>
    </div>
  )
}

function RuleCard({ r, selected, onSelect }: { r: Rule; selected: boolean; onSelect: () => void }) {
  const total = OUTCOMES.reduce((n, o) => n + r[o.key], 0)
  return (
    <button onClick={onSelect} aria-pressed={selected} className={cn('block w-full border-b border-white/[0.04] px-3 py-2 text-left hover:bg-white/[0.04]', selected && 'bg-white/[0.07]')}>
      <div className="flex items-baseline justify-between gap-3">
        <span className="text-xs font-semibold text-white">{r.label}{r.simulated && <SimChip />}</span>
        <span className="font-mono text-[10px] text-slate-400">{r.precedence}</span>
      </div>
      <p className="mt-0.5 text-[10.5px] leading-snug text-slate-400">{r.rationale}. Compared as: {r.comparison.charAt(0).toLowerCase() + r.comparison.slice(1)}.</p>
      <div className="mt-1.5 flex h-1.5 w-full overflow-hidden rounded-sm bg-white/5">
        {OUTCOMES.map((o) => r[o.key] > 0 && <div key={o.key} style={{ width: `${(r[o.key] / total) * 100}%`, background: o.bar }} />)}
      </div>
      <div className="mt-1 flex flex-wrap gap-x-3 font-mono text-[9px] text-slate-500">
        {OUTCOMES.map((o) => r[o.key] > 0 && (
          <span key={o.key} className={o.key === 'review' ? 'text-amber-300' : undefined}>
            <span className="mr-1 inline-block h-1.5 w-1.5 rounded-sm align-middle" style={{ background: o.bar }} />{o.label.toLowerCase()} {r[o.key].toLocaleString()}
          </span>
        ))}
      </div>
    </button>
  )
}

/** Data dictionary tab: every field of the master, the logic that fills it and how well it is filled. */
export function Dictionary() {
  const [of, setOf] = useState<'security' | 'issuer'>('security')
  const securities = useDictionary(of === 'security')
  const issuers = useIssuerDictionary(of === 'issuer')
  const { data, isLoading, error } = of === 'security' ? securities : issuers
  if (error) return <Failed what="The data dictionary" error={error} />
  if (isLoading || !data) return <Loading what="the data dictionary" />
  const groups = [...new Set(data.map((d) => d.field_group))]
  return (
    <div className="glass-card h-full overflow-auto">
      <div className="flex items-center gap-2 border-b border-white/5 px-3 py-1.5 text-[10px]">
        <span className="uppercase tracking-wider text-slate-500">Fields of</span>
        <div className="flex rounded-md border border-white/10 p-0.5">
          {(['security', 'issuer'] as const).map((k) => (
            <button key={k} onClick={() => setOf(k)} aria-pressed={of === k}
              className={cn('rounded px-2.5 py-0.5 font-semibold uppercase tracking-wider', of === k ? 'bg-accent-400/80 text-white' : 'text-slate-400 hover:text-white')}>
              {k === 'security' ? 'Security record' : 'Issuer record'}
            </button>
          ))}
        </div>
      </div>
      <table className="w-full text-[11px]">
        <thead className="sticky top-0 z-10 bg-surface-2 text-[9px] uppercase tracking-wider text-slate-400">
          <tr>
            <th className="w-[15%] px-3 py-1 text-left font-semibold">Field</th>
            <th className="px-2 py-1 text-left font-semibold">Logic</th>
            <th className="w-[15%] px-2 py-1 text-left font-semibold">Sources</th>
            <th className="w-[11%] px-2 py-1 text-left font-semibold" title={`${of === 'security' ? 'Securities' : 'Issuers'} with a value, of those the field applies to`}>Filled</th>
            <th className="w-[7%] px-2 py-1 text-right font-semibold">To review</th>
            <th className="w-[8%] px-2 py-1 text-left font-semibold">Last changed</th>
          </tr>
        </thead>
        <tbody>
          {groups.map((g) => (
            <FragmentGroup key={g} title={g}>
              {data.filter((d) => d.field_group === g).map((d) => {
                const share = d.securities ? d.populated / d.securities : 0
                return (
                  <tr key={d.field} className="border-b border-white/[0.03] align-top">
                    <td className="px-3 py-1 text-slate-200">{d.label}{d.simulated && <SimChip />}<div className="font-mono text-[9px] text-slate-600">{d.field}</div></td>
                    <td className="px-2 py-1 leading-snug text-slate-400">{d.logic}</td>
                    <td className="px-2 py-1 text-slate-400">{d.sources || 'n/a'}</td>
                    <td className="px-2 py-1">
                      <div className="h-1.5 w-full overflow-hidden rounded-sm bg-white/5"><div className="h-full" style={{ width: `${share * 100}%`, background: share < 0.999 ? 'var(--is-amber-solid)' : 'var(--is-green-solid)' }} /></div>
                      <div className="mt-0.5 font-mono text-[9px] text-slate-500">{d.populated.toLocaleString()} of {d.securities.toLocaleString()}</div>
                    </td>
                    <td className={cn('px-2 py-1 text-right font-mono', d.to_review ? 'text-amber-300' : 'text-slate-600')}>{d.to_review}</td>
                    <td className="whitespace-nowrap px-2 py-1 font-mono text-slate-500">{d.last_changed ?? 'n/a'}</td>
                  </tr>
                )
              })}
            </FragmentGroup>
          ))}
        </tbody>
      </table>
      <p className="px-3 py-2 text-[10px] text-slate-500">
        The dictionary is a table (gold.{of === 'security' ? 'security' : 'issuer'}_master_dictionary) written by the job that builds the master, so the logic shown here is the logic that ran.
        {of === 'security'
          ? ' A field applies to the securities that can carry it: coupon and maturity to debt, ratings to rated debt, LEI status to issuers with an LEI.'
          : ' A field applies to the issuers that can carry it: registration, entity and parent fields to issuers with an LEI, the rating to issuers with rated issues.'}
      </p>
    </div>
  )
}

function FragmentGroup({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <>
      <tr><td colSpan={6} className="bg-white/[0.03] px-3 py-1 text-[9px] font-semibold uppercase tracking-[0.15em] text-slate-500">{title}</td></tr>
      {children}
    </>
  )
}

/** Change log tab: the audit trail across the master. */
export function Changes({ fund, onOpen, since, onRecent }: {
  fund: string | null; onOpen: (id: string) => void
  /** First day of the 30-day window when the list is limited to it (the Changes tile), else null. */
  since: string | null; onRecent: (on: boolean) => void
}) {
  const { data, isLoading, error } = useChanges(true)
  const [kind, setKind] = useState('All')
  const inScope = useMemo(() => (data ?? []).filter((c) => (!since || c.changed_on >= since) && (!fund || (c.funds ?? '').split(',').includes(fund))), [data, since, fund])
  const rows = useMemo(() => inScope
    .filter((c) => kind === 'All' || c.origin === kind)
    .map((c) => ({
      security_id: c.security_id, simulated: c.simulated, date: c.changed_on, security: c.display_ticker, field: c.label, from: c.old_value, to: c.new_value,
      source: c.source, kind: ORIGIN_LABEL[c.origin], what_happened: c.cause, funds: c.funds,
    })), [inScope, kind])
  if (error) return <Failed what="The change log" error={error} />
  if (isLoading || !data) return <Loading what="the change log" />
  return (
    <div className="glass-card flex h-full flex-col overflow-hidden">
      <div className="flex flex-wrap items-center gap-2 border-b border-white/5 px-3 py-1.5 text-[10px]">
        {['All', ...Object.keys(ORIGIN_LABEL)].map((k) => (
          <button key={k} onClick={() => setKind(k)} className={cn('rounded px-1.5 py-0.5', kind === k ? 'bg-white/10 font-semibold text-white' : 'text-slate-400 hover:text-white')}>
            {k === 'All' ? 'All changes' : ORIGIN_LABEL[k as keyof typeof ORIGIN_LABEL]} {(k === 'All' ? inScope : inScope.filter((c) => c.origin === k)).length}
          </button>
        ))}
        <label className="flex items-center gap-1 text-slate-400">
          <input type="checkbox" checked={!!since} onChange={(e) => onRecent(e.target.checked)} className="h-3 w-3 accent-slate-600" /> last 30 days only
        </label>
        <span className="ml-auto text-slate-500">
          New securities and filing changes are real (two SEC filings compared). Rating actions are simulated. A master build entry is a tracked value that differs from the previous build.
        </span>
      </div>
      <div className="min-h-0 flex-1">
        <DataGrid rows={rows} hide={['security_id', 'simulated']} onRowClick={(r) => r.security_id && onOpen(r.security_id)} sim={(c, r) => c === 'source' && r.simulated} />
      </div>
    </div>
  )
}

/** Benchmark tab: index constituents (proxy) against the fund measured against the index. */
export function Benchmark({ onOpen }: { onOpen: (id: string) => void }) {
  const { data, isLoading, error } = useBenchmark(true)
  const [heldOnly, setHeldOnly] = useState(false)
  const rows = useMemo(() => (data ?? []).filter((b) => !heldOnly || b.fund_weight_pct != null).map((b) => ({
    security_id: b.in_book ? b.security_id : null, constituent: b.issuer_name, ticker: b.display_ticker, cusip: b.cusip, index_weight: b.index_weight_pct,
    fund_weight: b.fund_weight_pct, active_weight: b.active_weight_pct, matched_on: b.matched_on,
  })), [data, heldOnly])
  if (error) return <Failed what="The benchmark" error={error} />
  if (isLoading || !data) return <Loading what="the benchmark" />
  if (!data.length) return <p className="p-4 text-xs text-slate-500">No benchmark constituents are loaded.</p>
  const b = data[0]
  const held = data.filter((r) => r.fund_weight_pct != null)
  const sum = (xs: number[]) => xs.reduce((a, x) => a + x, 0)
  return (
    <div className="glass-card flex h-full flex-col overflow-hidden">
      <div className="border-b border-white/5 px-3 py-2">
        <div className="flex flex-wrap items-baseline gap-x-6 gap-y-1 text-[11px]">
          <span className="text-xs font-semibold text-white">{b.index_name} against {b.fund_ticker}</span>
          <Fact k="Constituent lines" v={data.length.toLocaleString()} />
          <Fact k={`Held by ${b.fund_ticker}`} v={`${held.length} names`} />
          <Fact k="Index weight of those names" v={`${sum(held.map((r) => r.index_weight_pct)).toFixed(1)}%`} />
          <Fact k="Fund weight in index names" v={`${sum(held.map((r) => r.fund_weight_pct ?? 0)).toFixed(1)}%`} />
          <label className="ml-auto flex items-center gap-1 text-[10px] text-slate-400">
            <input type="checkbox" checked={heldOnly} onChange={(e) => setHeldOnly(e.target.checked)} className="h-3 w-3 accent-slate-600" /> held by the fund only
          </label>
        </div>
        <p className="mt-1 text-[10px] leading-snug text-slate-500">
          <DataTag kind="PUBLIC" /> Constituents and weights are a proxy: the holdings {b.proxy_source} filed with the SEC for {b.proxy_period}, as a share of its net assets.
          The S&P constituent file is licensed and is not used. Fund weights come from the fund's own filing, which is for a different month, so active weights are indicative.
          Weights are in percent. A constituent is matched to the master by CUSIP, then ISIN, so a share whose identifier changed between the two filings is not matched.
        </p>
      </div>
      <div className="min-h-0 flex-1">
        <DataGrid rows={rows} hide={['security_id']} onRowClick={(r) => r.security_id && onOpen(r.security_id)} />
      </div>
    </div>
  )
}

function Fact({ k, v }: { k: string; v: string }) {
  return <span className="text-slate-500">{k} <b className="font-mono font-semibold text-slate-200">{v}</b></span>
}
