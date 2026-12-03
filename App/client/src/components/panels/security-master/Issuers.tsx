import { Fragment, useEffect, useMemo, useState } from 'react'
import { ChevronDown, ChevronRight, Search } from 'lucide-react'
import { cn, formatCurrency } from '@/lib/utils'
import { DataTag, SimChip } from '@/components/panels/vendor-feeds/InfoTip'
import {
  FIELD_STATUS, ISSUER_TONE, RECORD_TONE, type FieldRow, type FieldStatus, type IssuerListRow, type IssuerSummary,
  useIssuerRecord, useIssuers,
} from './api'

const LIST_ROWS = 400
const NO_ROWS: IssuerListRow[] = []
const STATUS_DOT: Record<FieldStatus, string> = {
  AGREED: 'bg-emerald-400', RESOLVED: 'bg-sky-400', REVIEW: 'bg-amber-400', SINGLE_SOURCE: 'bg-slate-500', DERIVED: 'bg-slate-500', NOT_REPORTED: 'bg-slate-600', MISSING: 'bg-red-500',
}
type Show = 'all' | 'review' | 'hierarchy'

/**
 * Issuer Master tab: one record per issuer of the securities in the book, keyed by LEI.
 * Entity, registration and parent data come from GLEIF; names, category and holdings from the funds' filings.
 */
export default function Issuers({ fund, selected, onSelect, onOpenSecurity }: {
  fund: string | null; selected: string | null; onSelect: (id: string) => void; onOpenSecurity: (id: string) => void
}) {
  const { data, isLoading, error } = useIssuers(true)
  const [text, setText] = useState('')
  const [category, setCategory] = useState('All')
  const [status, setStatus] = useState('All')
  const [grouped, setGrouped] = useState(false)
  const rows = data?.issuers ?? NO_ROWS
  const categories = useMemo(() => ['All', ...[...new Set(rows.map((r) => r.issuer_category))].sort()], [rows])
  const view = useMemo(() => {
    const t = text.trim().toLowerCase()
    return rows.filter((r) =>
      (!fund || r.funds.split(',').includes(fund)) && (category === 'All' || r.issuer_category === category)
      && (status === 'All' || r.record_status === status) && (!grouped || r.group_issuers > 1)
      && (!t || [r.legal_name, r.name_filed, r.lei, r.group_name, r.issuer_id].some((v) => v?.toLowerCase().includes(t))))
  }, [rows, fund, category, status, grouped, text])

  useEffect(() => {
    if (!selected && view.length) onSelect(view[0].issuer_id)
  }, [view, selected, onSelect])

  if (error) return <p role="alert" className="p-4 text-xs text-red-300">The issuer list could not load: {String(error)}</p>
  return (
    <div className="flex h-full min-h-0 flex-col gap-2">
      {data && <Summary s={data.summary} />}
      <div className="grid min-h-0 flex-1 grid-cols-1 gap-3 lg:grid-cols-[minmax(320px,28%)_minmax(0,1fr)]">
        <div className="glass-card flex min-h-0 flex-col overflow-hidden">
          <div className="space-y-1.5 border-b border-white/5 p-2">
            <label className="relative block">
              <Search className="pointer-events-none absolute left-2 top-1.5 h-3.5 w-3.5 text-slate-500" />
              <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Issuer, LEI, group" aria-label="Find an issuer"
                className="h-7 w-full rounded border border-white/10 bg-surface-0 pl-7 pr-2 text-xs text-white placeholder:text-slate-600 focus:border-accent-400/50 focus:outline-none" />
            </label>
            <div className="flex items-center gap-1.5">
              <select value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Issuer category" className="h-6 min-w-0 flex-1 rounded border border-white/10 bg-surface-0 px-1 text-[11px] text-white">
                {categories.map((c) => <option key={c} value={c}>{c === 'All' ? 'All categories' : c}</option>)}
              </select>
              <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Record status" className="h-6 min-w-0 flex-1 rounded border border-white/10 bg-surface-0 px-1 text-[11px] text-white">
                {['All', 'Active', 'Needs review', 'No LEI'].map((c) => <option key={c} value={c}>{c === 'All' ? 'All statuses' : c}</option>)}
              </select>
            </div>
            <div className="flex items-center justify-between font-mono text-[10px] text-slate-500">
              <span>{isLoading ? 'Loading' : `${view.length.toLocaleString()} of ${rows.length.toLocaleString()} issuers`}{fund && ` · ${fund}`}{view.length > LIST_ROWS && ` · largest ${LIST_ROWS} shown`}</span>
              <label className="flex shrink-0 items-center gap-1 whitespace-nowrap font-sans text-slate-400">
                <input type="checkbox" checked={grouped} onChange={(e) => setGrouped(e.target.checked)} className="h-3 w-3 accent-slate-600" /> in a group
              </label>
            </div>
          </div>
          <div className="min-h-0 flex-1 overflow-auto">
            <table className="w-full table-fixed text-[11px]">
              <thead className="sticky top-0 z-10 bg-surface-2 text-[9px] uppercase tracking-wider text-slate-400">
                <tr><th className="w-[52%] px-2 py-1 text-left font-semibold">Issuer</th><th className="w-[22%] px-2 py-1 text-right font-semibold">Value</th><th className="w-[26%] px-2 py-1 text-left font-semibold">Status</th></tr>
              </thead>
              <tbody>
                {view.slice(0, LIST_ROWS).map((r) => (
                  <tr key={r.issuer_id} onClick={() => onSelect(r.issuer_id)} aria-selected={r.issuer_id === selected}
                    className={cn('cursor-pointer border-b border-white/[0.03] hover:bg-white/[0.05]', r.issuer_id === selected && 'bg-white/[0.08]')}>
                    <td className="px-2 py-1">
                      <div className="truncate font-semibold text-white" title={r.legal_name}>{r.legal_name}</div>
                      <div className="truncate font-mono text-[10px] text-slate-500" title={r.group_issuers > 1 ? `Group: ${r.group_name}` : r.issuer_category}>
                        {r.group_issuers > 1 ? `group ${r.group_name}` : r.issuer_category} · {r.securities} sec
                      </div>
                    </td>
                    <td className="px-2 py-1 text-right font-mono text-slate-300">
                      {formatCurrency(r.market_value_usd, true)}
                      <div className="text-[10px] text-slate-500">{r.funds.replace(/,/g, ' ')}</div>
                    </td>
                    <td className="whitespace-nowrap px-2 py-1">
                      <div className={cn('text-[10px]', ISSUER_TONE[r.record_status])}>{r.record_status}</div>
                      <div className="font-mono text-[10px] text-slate-500">{r.registration_status ?? 'no LEI'}</div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!isLoading && !view.length && <p className="p-4 text-xs text-slate-500">No issuer matches.</p>}
          </div>
        </div>
        <Record id={selected} onSelect={onSelect} onOpenSecurity={onOpenSecurity} />
      </div>
    </div>
  )
}

function Summary({ s }: { s: IssuerSummary }) {
  const facts: [string, string, string][] = [
    ['Issuers', s.issuers.toLocaleString(), `${s.with_lei.toLocaleString()} with an LEI, ${(s.issuers - s.with_lei).toLocaleString()} identified by name`],
    ['LEI not current', s.lei_not_issued.toLocaleString(), 'GLEIF registration lapsed, retired or duplicate'],
    ['Needs review', s.to_review.toLocaleString(), `${s.rating_split} with issue ratings split IG / HY (simulated)`],
    ['Parent on GLEIF', s.with_parent.toLocaleString(), `${s.in_shared_group} issuers share a group with another`],
    ['Fields per record', `up to ${s.fields_defined}`, `${s.field_values.toLocaleString()} values`],
  ]
  return (
    <div className="flex flex-wrap gap-x-5 gap-y-1 rounded border border-white/5 bg-white/[0.02] px-3 py-1.5 text-[11px]">
      {facts.map(([k, v, sub]) => (
        <span key={k} title={sub} className="text-slate-500">{k} <b className="font-mono font-semibold text-slate-200">{v}</b> <span className="text-[10px]">{sub}</span></span>
      ))}
    </div>
  )
}

function Record({ id, onSelect, onOpenSecurity }: { id: string | null; onSelect: (id: string) => void; onOpenSecurity: (id: string) => void }) {
  const { data, isLoading, error } = useIssuerRecord(id)
  const [tab, setTab] = useState<'record' | 'securities' | 'audit'>('record')
  const [show, setShow] = useState<Show>('all')
  const [logic, setLogic] = useState(false)
  const [open, setOpen] = useState<string | null>(null)
  useEffect(() => { setOpen(null) }, [id])

  const groups = useMemo(() => {
    const keep = (f: FieldRow) => show === 'all' || (show === 'review' ? f.status === 'REVIEW' : f.field_group === 'Hierarchy')
    const out: [string, FieldRow[]][] = []
    for (const f of (data?.fields ?? []).filter(keep)) {
      const last = out[out.length - 1]
      if (last && last[0] === f.field_group) last[1].push(f)
      else out.push([f.field_group, [f]])
    }
    return out
  }, [data, show])

  if (!id) return <div className="glass-card flex items-center justify-center p-6 text-xs text-slate-500">Pick an issuer to read its record.</div>
  if (error) return <div className="glass-card p-4 text-xs text-red-300" role="alert">The record could not load: {String(error)}</div>
  if (isLoading || !data) return <div className="glass-card flex items-center justify-center p-6 text-xs text-slate-500">Loading the record...</div>

  const h = data.header
  const reviews = data.fields.filter((f) => f.status === 'REVIEW').length
  return (
    <div className="glass-card flex min-h-0 flex-col overflow-hidden">
      <div className="border-b border-white/5 px-4 py-2.5">
        <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          <div className="min-w-0">
            <div className="flex items-baseline gap-2">
              <h3 className="truncate text-base font-bold text-white" title={h.legal_name}>{h.legal_name}</h3>
              <span className={cn('whitespace-nowrap text-[11px] font-semibold', ISSUER_TONE[h.record_status])}>{h.record_status}</span>
            </div>
            <div className="truncate text-xs text-slate-400">{h.issuer_category}{h.country && ` · ${h.country}`}{h.review_items && <span className="text-amber-300"> · {h.review_items}</span>}</div>
          </div>
          <dl className="grid grid-cols-[auto_auto_auto] gap-x-5 text-[10px]">
            <Id k="Master issuer id" v={h.issuer_id} /><Id k="LEI" v={h.lei} /><Id k="Registration" v={h.registration_status} />
          </dl>
        </div>
        <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-0.5 text-[10px] text-slate-500">
          <span>Held by <b className="font-mono font-normal text-slate-300">{h.funds.replace(/,/g, ', ')}</b></span>
          <span>Value as filed <b className="font-mono font-normal text-slate-300">{formatCurrency(h.market_value_usd, true)}</b> ({h.pct_of_book.toFixed(2)}% of the book)</span>
          <span>{h.securities} {h.securities === 1 ? 'security' : 'securities'}{h.in_default > 0 && <span className="text-red-400"> · {h.in_default} in default</span>}</span>
          {h.issuer_rating && <span>Issuer rating <b className="font-mono font-normal text-slate-300">{h.issuer_rating}</b><SimChip /></span>}
          <span>Group <b className="font-normal text-slate-300">{h.group_name}</b>{h.group_issuers > 1 && ` (${h.group_issuers} issuers)`}</span>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2 border-b border-white/5 px-3 py-1.5 text-[10px]">
        <div className="flex rounded-md border border-white/10 p-0.5">
          {([['record', 'Record'], ['securities', `Securities and exposure (${data.securities.length})`], ['audit', `Audit trail (${data.history.length})`]] as const).map(([t, label]) => (
            <button key={t} onClick={() => setTab(t)} className={cn('rounded px-2.5 py-0.5 font-semibold uppercase tracking-wider', tab === t ? 'bg-accent-400/80 text-white' : 'text-slate-400 hover:text-white')}>
              {label}
            </button>
          ))}
        </div>
        {tab === 'record' && (
          <>
            {([['all', 'All fields'], ['review', `Needs review ${reviews}`], ['hierarchy', 'Hierarchy']] as const).map(([k, label]) => (
              <button key={k} onClick={() => setShow(k)} disabled={k === 'review' && !reviews}
                className={cn('rounded px-1.5 py-0.5', show === k ? 'bg-white/10 font-semibold text-white' : 'text-slate-400 hover:text-white disabled:text-slate-600')}>{label}</button>
            ))}
            <label className="ml-auto flex items-center gap-1 text-slate-400">
              <input type="checkbox" checked={logic} onChange={(e) => setLogic(e.target.checked)} className="h-3 w-3 accent-slate-600" /> show the logic of every field
            </label>
          </>
        )}
      </div>

      <div className="min-h-0 flex-1 overflow-auto">
        {tab === 'record' && (
          <table className="w-full text-[11px]">
            <thead className="sticky top-0 z-10 bg-surface-2 text-[9px] uppercase tracking-wider text-slate-400">
              <tr>
                <th className="whitespace-nowrap px-3 py-1 text-left font-semibold">Field</th>
                <th className="w-full px-2 py-1 text-left font-semibold">Value</th>
                <th className="whitespace-nowrap px-2 py-1 text-left font-semibold">Source</th>
                <th className="whitespace-nowrap px-2 py-1 text-left font-semibold">Status</th>
                <th className="whitespace-nowrap px-2 py-1 text-left font-semibold" title="The date the source reported the value: the LEI record's last update, a filing period or the pricing date">Source date</th>
                <th className="whitespace-nowrap px-2 py-1 text-left font-semibold" title="The date the value last changed in the master">Last changed</th>
              </tr>
            </thead>
            <tbody>
              {groups.map(([group, fields]) => (
                <Fragment key={group}>
                  <tr><td colSpan={6} className="bg-white/[0.03] px-3 py-1 text-[9px] font-semibold uppercase tracking-[0.15em] text-slate-500">{group}</td></tr>
                  {fields.map((f) => <Field key={f.field} f={f} expanded={logic || open === f.field} onToggle={() => setOpen((o) => (o === f.field ? null : f.field))} />)}
                </Fragment>
              ))}
              {!groups.length && <tr><td colSpan={6} className="p-4 text-xs text-slate-500">No field of this record matches.</td></tr>}
            </tbody>
          </table>
        )}
        {tab === 'securities' && <Holdings data={data} onSelect={onSelect} onOpenSecurity={onOpenSecurity} />}
        {tab === 'audit' && (data.history.length ? (
          <table className="w-full text-[11px]">
            <thead className="sticky top-0 z-10 bg-surface-2 text-[9px] uppercase tracking-wider text-slate-400">
              <tr>{['Date', 'Field', 'From', 'To', 'Source', 'What happened'].map((c) => <th key={c} className="px-2 py-1 text-left font-semibold first:pl-3">{c}</th>)}</tr>
            </thead>
            <tbody>
              {data.history.map((r, i) => (
                <tr key={`${r.changed_on}|${r.field}|${i}`} className="border-b border-white/[0.03] align-top">
                  <td className="whitespace-nowrap px-2 py-1 pl-3 font-mono text-slate-300">{r.changed_on}</td>
                  <td className="px-2 py-1 text-slate-300">{r.label}</td>
                  <td className="max-w-[180px] truncate px-2 py-1 font-mono text-slate-500" title={r.old_value ?? ''}>{r.old_value ?? 'none'}</td>
                  <td className="max-w-[180px] truncate px-2 py-1 font-mono text-white" title={r.new_value ?? ''}>{r.new_value ?? 'none'}</td>
                  <td className="whitespace-nowrap px-2 py-1 text-slate-400">{r.source}{r.simulated && <DataTag kind="SIM" />}</td>
                  <td className="px-2 py-1 text-slate-500">{r.cause}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <p className="p-4 text-xs text-slate-500">No change is recorded for this issuer yet. A tracked field that changes between two builds of the master (a GLEIF renewal, a new parent, a new filing) is written here.</p>)}
      </div>
    </div>
  )
}

function Holdings({ data, onSelect, onOpenSecurity }: { data: NonNullable<ReturnType<typeof useIssuerRecord>['data']>; onSelect: (id: string) => void; onOpenSecurity: (id: string) => void }) {
  return (
    <div className="space-y-3 p-3">
      <div>
        <div className="mb-1 text-[9px] font-semibold uppercase tracking-[0.15em] text-slate-500">Exposure by fund <DataTag kind="PUBLIC" /></div>
        <table className="w-full text-[11px]">
          <thead className="text-[9px] uppercase tracking-wider text-slate-400">
            <tr><th className="py-1 text-left font-semibold">Fund</th><th className="py-1 text-right font-semibold">Securities</th><th className="py-1 text-right font-semibold">Value as filed</th><th className="py-1 text-right font-semibold">Share of net assets</th></tr>
          </thead>
          <tbody>
            {data.exposure.map((e) => (
              <tr key={e.fund_ticker} className="border-t border-white/[0.04]">
                <td className="py-1 text-slate-300"><span className="font-mono text-white">{e.fund_ticker}</span> <span className="text-slate-500">{e.fund_name}</span></td>
                <td className="py-1 text-right font-mono text-slate-300">{e.securities}</td>
                <td className="py-1 text-right font-mono text-slate-300">{formatCurrency(e.market_value_usd, true)}</td>
                <td className="py-1 text-right font-mono text-white">{e.pct_nav.toFixed(2)}%</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div>
        <div className="mb-1 text-[9px] font-semibold uppercase tracking-[0.15em] text-slate-500">Securities of the issuer (open the security record)</div>
        <table className="w-full text-[11px]">
          <thead className="text-[9px] uppercase tracking-wider text-slate-400">
            <tr>{['Security', 'Class', 'Coupon', 'Maturity', 'S&P', 'Held by', 'Value', 'Record'].map((c) => <th key={c} className={cn('py-1 font-semibold', c === 'Value' ? 'text-right' : 'text-left')}>{c}</th>)}</tr>
          </thead>
          <tbody>
            {data.securities.map((s) => (
              <tr key={s.security_id} onClick={() => onOpenSecurity(s.security_id)} className="cursor-pointer border-t border-white/[0.04] hover:bg-white/[0.04]">
                <td className="py-1 pr-2"><div className="font-mono font-semibold text-white">{s.display_ticker}</div><div className="max-w-[260px] truncate text-[10px] text-slate-500" title={s.title ?? ''}>{s.title}</div></td>
                <td className="py-1 pr-2 text-slate-400">{s.asset_class ?? 'n/a'}</td>
                <td className="py-1 pr-2 font-mono text-slate-300">{s.coupon != null && s.maturity_date ? s.coupon.toFixed(3).replace(/\.?0+$/, '') : 'n/a'}</td>
                <td className="py-1 pr-2 font-mono text-slate-300">{s.maturity_date ?? 'n/a'}</td>
                <td className="py-1 pr-2 font-mono text-slate-300">{s.sp_rating ?? 'n/a'}{s.sp_rating && <SimChip />}</td>
                <td className="py-1 pr-2 font-mono text-slate-400">{s.funds.replace(/,/g, ' ')}</td>
                <td className="py-1 pr-2 text-right font-mono text-slate-300">{formatCurrency(s.nport_value_usd, true)}</td>
                <td className={cn('py-1 text-[10px]', RECORD_TONE[s.record_status])}>{s.record_status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {data.group.length > 0 && (
        <div>
          <div className="mb-1 text-[9px] font-semibold uppercase tracking-[0.15em] text-slate-500">Other issuers in the group {data.header.group_name} <DataTag kind="PUBLIC" /></div>
          <table className="w-full text-[11px]">
            <tbody>
              {data.group.map((g) => (
                <tr key={g.issuer_id} onClick={() => onSelect(g.issuer_id)} className="cursor-pointer border-t border-white/[0.04] hover:bg-white/[0.04]">
                  <td className="py-1 text-white">{g.legal_name}</td>
                  <td className="py-1 font-mono text-slate-500">{g.lei ?? g.issuer_id}</td>
                  <td className="py-1 text-right font-mono text-slate-300">{g.securities} sec</td>
                  <td className="py-1 text-right font-mono text-slate-300">{formatCurrency(g.market_value_usd, true)}</td>
                  <td className={cn('py-1 pl-3 text-[10px]', ISSUER_TONE[g.record_status])}>{g.record_status}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-1 text-[10px] text-slate-500">Issuers that report the same ultimate accounting consolidation parent on GLEIF Level 2.</p>
        </div>
      )}
    </div>
  )
}

function Id({ k, v }: { k: string; v: string | null }) {
  return <div><dt className="text-[8px] uppercase tracking-wider text-slate-600">{k}</dt><dd className={cn('font-mono', v ? 'text-slate-300' : 'text-slate-600')}>{v ?? 'none'}</dd></div>
}

function Field({ f, expanded, onToggle }: { f: FieldRow; expanded: boolean; onToggle: () => void }) {
  const st = FIELD_STATUS[f.status]
  return (
    <>
      <tr onClick={onToggle} className={cn('cursor-pointer border-b border-white/[0.03] hover:bg-white/[0.04]', f.status === 'REVIEW' && 'bg-amber-400/[0.05]')}>
        <td className="whitespace-nowrap px-3 py-[3px] text-slate-300">
          <span className="inline-flex items-center gap-1">
            {expanded ? <ChevronDown className="h-3 w-3 text-slate-500" /> : <ChevronRight className="h-3 w-3 text-slate-600" />}{f.label}
          </span>
        </td>
        <td className={cn('w-full max-w-0 truncate px-2 py-[3px] font-mono', f.value == null ? 'text-slate-600' : 'text-white')} title={f.value ?? ''}>{f.value ?? 'none'}</td>
        <td className="whitespace-nowrap px-2 py-[3px] text-slate-400">{f.source}<DataTag kind={f.source_type} /></td>
        <td className={cn('whitespace-nowrap px-2 py-[3px]', st.tone)} title={st.what}>
          <span className={cn('mr-1.5 inline-block h-1.5 w-1.5 rounded-full align-middle', STATUS_DOT[f.status])} />{st.label}
        </td>
        <td className="whitespace-nowrap px-2 py-[3px] font-mono text-slate-500">{f.as_of ?? 'n/a'}</td>
        <td className="whitespace-nowrap px-2 py-[3px] font-mono text-slate-400">{f.last_changed}</td>
      </tr>
      {expanded && (
        <tr className="border-b border-white/[0.03] bg-white/[0.015]">
          <td />
          <td colSpan={5} className="px-2 pb-2 pt-1 text-[10.5px] leading-snug text-slate-400">
            <div><span className="mr-1.5 text-[9px] font-semibold uppercase tracking-wider text-slate-500">Logic</span>{f.logic}</div>
            {f.note && <div className="mt-1 text-amber-300"><span className="mr-1.5 text-[9px] font-semibold uppercase tracking-wider text-slate-500">Why</span>{f.note}</div>}
            <div className="mt-1 text-[10px] text-slate-500">{st.what} {f.tracked ? 'A change to this field between two builds is written to the audit trail.' : 'This field is rebuilt on every run; changes are dated, not logged one by one.'}</div>
          </td>
        </tr>
      )}
    </>
  )
}

