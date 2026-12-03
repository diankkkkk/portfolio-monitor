import { Fragment, useEffect, useMemo, useState } from 'react'
import { ChevronDown, ChevronRight, Search } from 'lucide-react'
import { cn, formatCurrency } from '@/lib/utils'
import { DataTag } from '@/components/panels/vendor-feeds/InfoTip'
import {
  FIELD_STATUS, ORIGIN_LABEL, RECORD_TONE, type ChangeRow, type FieldRow, type FieldStatus, type SecurityListRow, type SourceValue,
  useMasterSecurities, useSecurityRecord,
} from './api'

const LIST_ROWS = 400
const NO_ROWS: SecurityListRow[] = []
type Show = 'all' | 'review' | 'resolved' | 'gaps' | 'simulated'
const SHOW: { id: Show; label: string; keep: (f: FieldRow) => boolean }[] = [
  { id: 'all', label: 'All fields', keep: () => true },
  { id: 'review', label: 'Needs review', keep: (f) => f.status === 'REVIEW' },
  { id: 'resolved', label: 'Resolved by rule', keep: (f) => f.status === 'RESOLVED' },
  { id: 'gaps', label: 'Gaps', keep: (f) => f.status === 'NOT_REPORTED' || f.status === 'MISSING' },
  { id: 'simulated', label: 'Simulated', keep: (f) => f.source_type === 'SIM' },
]

/** Securities tab: find a security on the left, read its full record on the right. */
export default function Browser({ fund, selected, onSelect, onOpenIssuer, status, onStatus }: {
  fund: string | null; selected: string | null; onSelect: (id: string) => void; onOpenIssuer: (id: string) => void
  status: string; onStatus: (s: string) => void
}) {
  const { data, isLoading, error } = useMasterSecurities()
  const [text, setText] = useState('')
  const [assetClass, setAssetClass] = useState('All')
  const rows = data ?? NO_ROWS
  const classes = useMemo(() => ['All', ...[...new Set(rows.map((r) => r.asset_class ?? 'Unclassified'))].sort()], [rows])
  const view = useMemo(() => {
    const t = text.trim().toLowerCase()
    return rows.filter((r) =>
      (!fund || r.funds.split(',').includes(fund)) && (assetClass === 'All' || (r.asset_class ?? 'Unclassified') === assetClass)
      && (status === 'All' || r.record_status === status)
      && (!t || [r.display_ticker, r.issuer_name, r.title, r.cusip, r.isin, r.figi, r.security_id].some((v) => v?.toLowerCase().includes(t))))
  }, [rows, fund, assetClass, status, text])

  // Open the largest position when nothing is selected yet. A selection stays open when a filter hides it from the list.
  useEffect(() => {
    if (!selected && view.length) onSelect(view[0].security_id)
  }, [view, selected, onSelect])

  if (error) return <p role="alert" className="p-4 text-xs text-red-300">The security list could not load: {String(error)}</p>
  return (
    <div className="grid h-full grid-cols-1 gap-3 lg:grid-cols-[minmax(320px,28%)_minmax(0,1fr)]">
      <div className="glass-card flex min-h-0 flex-col overflow-hidden">
        <div className="space-y-1.5 border-b border-white/5 p-2">
          <label className="relative block">
            <Search className="pointer-events-none absolute left-2 top-1.5 h-3.5 w-3.5 text-slate-500" />
            <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Ticker, issuer, CUSIP, ISIN, FIGI" aria-label="Find a security"
              className="h-7 w-full rounded border border-white/10 bg-surface-0 pl-7 pr-2 text-xs text-white placeholder:text-slate-600 focus:border-accent-400/50 focus:outline-none" />
          </label>
          <div className="flex items-center gap-1.5">
            <select value={assetClass} onChange={(e) => setAssetClass(e.target.value)} aria-label="Asset class" className="h-6 min-w-0 flex-1 rounded border border-white/10 bg-surface-0 px-1 text-[11px] text-white">
              {classes.map((c) => <option key={c} value={c}>{c === 'All' ? 'All asset classes' : c}</option>)}
            </select>
            <select value={status} onChange={(e) => onStatus(e.target.value)} aria-label="Record status" className="h-6 min-w-0 flex-1 rounded border border-white/10 bg-surface-0 px-1 text-[11px] text-white">
              {['All', 'Active', 'Needs review', 'Incomplete setup'].map((c) => <option key={c} value={c}>{c === 'All' ? 'All statuses' : c}</option>)}
            </select>
          </div>
          <div className="font-mono text-[10px] text-slate-500">
            {isLoading ? 'Loading' : `${view.length.toLocaleString()} of ${rows.length.toLocaleString()} securities`}{fund && ` · ${fund}`}{view.length > LIST_ROWS && ` · largest ${LIST_ROWS} shown`}
          </div>
        </div>
        <div className="min-h-0 flex-1 overflow-auto">
          <table className="w-full table-fixed text-[11px]">
            <thead className="sticky top-0 z-10 bg-surface-2 text-[9px] uppercase tracking-wider text-slate-400">
              <tr><th className="w-[44%] px-2 py-1 text-left font-semibold">Security</th><th className="w-[24%] px-2 py-1 text-left font-semibold">Class</th><th className="w-[32%] px-2 py-1 text-left font-semibold">Status</th></tr>
            </thead>
            <tbody>
              {view.slice(0, LIST_ROWS).map((r) => <ListRow key={r.security_id} r={r} selected={r.security_id === selected} onSelect={onSelect} />)}
            </tbody>
          </table>
          {!isLoading && !view.length && <p className="p-4 text-xs text-slate-500">No security matches.</p>}
        </div>
      </div>
      <Record id={selected} onOpenIssuer={onOpenIssuer} reviewFirst={status === 'Needs review'} />
    </div>
  )
}

function ListRow({ r, selected, onSelect }: { r: SecurityListRow; selected: boolean; onSelect: (id: string) => void }) {
  return (
    <tr onClick={() => onSelect(r.security_id)} aria-selected={selected}
      className={cn('cursor-pointer border-b border-white/[0.03] hover:bg-white/[0.05]', selected && 'bg-white/[0.08]')}>
      <td className="px-2 py-1">
        <div className="truncate font-mono font-semibold text-white" title={r.display_ticker}>{r.display_ticker}</div>
        <div className="truncate text-[10px] text-slate-500" title={r.issuer_name}>{r.issuer_name}</div>
      </td>
      <td className="px-2 py-1 text-slate-400">
        <div className="truncate" title={r.asset_class ?? ''}>{r.asset_class ?? 'n/a'}</div>
        <div className="truncate font-mono text-[10px] text-slate-500">{r.funds.replace(/,/g, ' ')}</div>
      </td>
      <td className="whitespace-nowrap px-2 py-1">
        <div className={cn('text-[10px]', RECORD_TONE[r.record_status])}>{r.record_status}{r.fields_to_review > 0 && ` (${r.fields_to_review})`}</div>
        <div className="font-mono text-[10px] text-slate-500" title="Last change to the reference data">{r.reference_last_changed}</div>
      </td>
    </tr>
  )
}

function Record({ id, onOpenIssuer, reviewFirst }: { id: string | null; onOpenIssuer: (id: string) => void; reviewFirst: boolean }) {
  const { data, isLoading, error } = useSecurityRecord(id)
  const [tab, setTab] = useState<'record' | 'audit'>('record')
  const [show, setShow] = useState<Show>('all')
  const [logic, setLogic] = useState(false)
  const [open, setOpen] = useState<string | null>(null)
  useEffect(() => { setOpen(null) }, [id])
  // Coming from the review queue, open the record on the fields that need a decision.
  useEffect(() => { setShow(reviewFirst ? 'review' : 'all') }, [id, reviewFirst])
  // A record can be under review with no single field to review (an issuer-level reason): then show every field.
  const hasReview = (data?.fields ?? []).some((f) => f.status === 'REVIEW')
  const effShow: Show = show === 'review' && data && !hasReview ? 'all' : show

  const sources = useMemo(() => {
    const by = new Map<string, SourceValue[]>()
    for (const s of data?.sources ?? []) by.set(s.field, [...(by.get(s.field) ?? []), s])
    return by
  }, [data])
  const groups = useMemo(() => {
    const keep = SHOW.find((s) => s.id === effShow)!.keep
    const out: [string, FieldRow[]][] = []
    for (const f of (data?.fields ?? []).filter(keep)) {
      const last = out[out.length - 1]
      if (last && last[0] === f.field_group) last[1].push(f)
      else out.push([f.field_group, [f]])
    }
    return out
  }, [data, effShow])

  if (!id) return <div className="glass-card flex items-center justify-center p-6 text-xs text-slate-500">Pick a security to read its record.</div>
  if (error) return <div className="glass-card p-4 text-xs text-red-300" role="alert">The record could not load: {String(error)}</div>
  if (isLoading || !data) return <div className="glass-card flex items-center justify-center p-6 text-xs text-slate-500">Loading the record...</div>

  const h = data.header
  const count = (s: Show) => data.fields.filter(SHOW.find((x) => x.id === s)!.keep).length
  return (
    <div className="glass-card flex min-h-0 flex-col overflow-hidden">
      <div className="border-b border-white/5 px-4 py-2.5">
        <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          <div className="min-w-0">
            <div className="flex items-baseline gap-2">
              <h3 className="font-mono text-base font-bold text-white">{h.display_ticker}</h3>
              <span className={cn('text-[11px] font-semibold', RECORD_TONE[h.record_status])}>{h.record_status}</span>
            </div>
            <div className="truncate text-xs text-slate-400" title={h.title ?? ''}>{h.title ?? h.issuer_name}
              {' · '}<button onClick={() => onOpenIssuer(h.issuer_id)} className="text-accent-400 hover:underline" title="Open the issuer record">issuer record</button>
            </div>
          </div>
          <dl className="grid grid-cols-[auto_auto_auto_auto] gap-x-5 text-[10px]">
            <Id k="Master id" v={h.security_id} /><Id k="CUSIP" v={h.cusip && h.cusip !== '000000000' ? h.cusip : null} /><Id k="ISIN" v={h.isin} /><Id k="FIGI" v={h.figi} />
          </dl>
        </div>
        <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-0.5 text-[10px] text-slate-500">
          <span>Held by <b className="font-mono font-normal text-slate-300">{h.funds.replace(/,/g, ', ')}</b></span>
          <span>Value as filed <b className="font-mono font-normal text-slate-300">{formatCurrency(h.nport_value_usd, true)}</b></span>
          <span>First reported <b className="font-mono font-normal text-slate-300">{h.first_reported}</b></span>
          <span title="Latest change to a field that comes from a real source. Simulated ratings and prices are left out.">Reference data last changed <b className="font-mono font-normal text-slate-300">{h.reference_last_changed}</b></span>
          <span>{data.fields.length} fields{h.fields_to_review > 0 && <span className="text-amber-300"> · {h.fields_to_review} to review</span>}</span>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2 border-b border-white/5 px-3 py-1.5 text-[10px]">
        <div className="flex rounded-md border border-white/10 p-0.5">
          {(['record', 'audit'] as const).map((t) => (
            <button key={t} onClick={() => setTab(t)} className={cn('rounded px-2.5 py-0.5 font-semibold uppercase tracking-wider', tab === t ? 'bg-accent-400/80 text-white' : 'text-slate-400 hover:text-white')}>
              {t === 'record' ? 'Record' : `Audit trail (${data.history.length})`}
            </button>
          ))}
        </div>
        {tab === 'record' && (
          <>
            {SHOW.map((s) => (
              <button key={s.id} onClick={() => setShow(s.id)} disabled={s.id !== 'all' && count(s.id) === 0}
                className={cn('rounded px-1.5 py-0.5', effShow === s.id ? 'bg-white/10 font-semibold text-white' : 'text-slate-400 hover:text-white disabled:text-slate-600 disabled:hover:text-slate-600')}>
                {s.label}{s.id !== 'all' && ` ${count(s.id)}`}
              </button>
            ))}
            <label className="ml-auto flex items-center gap-1 text-slate-400">
              <input type="checkbox" checked={logic} onChange={(e) => setLogic(e.target.checked)} className="h-3 w-3 accent-slate-600" /> show the logic of every field
            </label>
          </>
        )}
      </div>

      <div className="min-h-0 flex-1 overflow-auto">
        {tab === 'audit' ? <Audit rows={data.history} /> : (
          <table className="w-full text-[11px]">
            <thead className="sticky top-0 z-10 bg-surface-2 text-[9px] uppercase tracking-wider text-slate-400">
              <tr>
                <th className="whitespace-nowrap px-3 py-1 text-left font-semibold">Field</th>
                <th className="w-full px-2 py-1 text-left font-semibold">Value</th>
                <th className="whitespace-nowrap px-2 py-1 text-left font-semibold">Source</th>
                <th className="whitespace-nowrap px-2 py-1 text-left font-semibold">Status</th>
                <th className="whitespace-nowrap px-2 py-1 text-left font-semibold" title="The date the source reported the value: a filing period, the date of the LEI record, the mapping date or the pricing date">Source date</th>
                <th className="whitespace-nowrap px-2 py-1 text-left font-semibold" title="The date the value last changed in the master">Last changed</th>
              </tr>
            </thead>
            <tbody>
              {groups.map(([group, fields]) => (
                <Fragment key={group}>
                  <tr><td colSpan={6} className="bg-white/[0.03] px-3 py-1 text-[9px] font-semibold uppercase tracking-[0.15em] text-slate-500">{group}</td></tr>
                  {fields.map((f) => <Field key={f.field} f={f} sources={sources.get(f.field)} expanded={logic || open === f.field || (effShow === 'review' && open !== `-${f.field}`)} onToggle={() => setOpen((o) => (effShow === 'review' ? (o === `-${f.field}` ? null : `-${f.field}`) : o === f.field ? null : f.field))} />)}
                </Fragment>
              ))}
              {!groups.length && <tr><td colSpan={6} className="p-4 text-xs text-slate-500">No field of this record matches.</td></tr>}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}

function Id({ k, v }: { k: string; v: string | null }) {
  return <div><dt className="text-[8px] uppercase tracking-wider text-slate-600">{k}</dt><dd className={cn('font-mono', v ? 'text-slate-300' : 'text-slate-600')}>{v ?? 'none'}</dd></div>
}

const STATUS_DOT: Record<FieldStatus, string> = {
  AGREED: 'bg-emerald-400', RESOLVED: 'bg-sky-400', REVIEW: 'bg-amber-400', SINGLE_SOURCE: 'bg-slate-500', DERIVED: 'bg-slate-500', NOT_REPORTED: 'bg-slate-600', MISSING: 'bg-red-500',
}

function Field({ f, sources, expanded, onToggle }: { f: FieldRow; sources?: SourceValue[]; expanded: boolean; onToggle: () => void }) {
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
            {sources && sources.length > 0 && (
              <div className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5">
                <span className="text-[9px] font-semibold uppercase tracking-wider text-slate-500">Sources compared</span>
                {sources.map((s) => (
                  <span key={s.source}><span className="text-slate-500">{s.precedence}. {s.source}</span>{s.source_type === 'SIMULATED' && <DataTag kind="SIM" />}{' '}
                    <span className={cn('font-mono', s.value === f.value && s.source === f.source ? 'text-white' : 'text-slate-300')}>{s.value}</span></span>
                ))}
              </div>
            )}
            {f.note && <div className="mt-1 text-amber-300"><span className="mr-1.5 text-[9px] font-semibold uppercase tracking-wider text-slate-500">Why</span>{f.note}</div>}
            <div className="mt-1 text-[10px] text-slate-500">{st.what} {f.tracked ? 'A change to this field between two builds is written to the audit trail.' : 'This field is rebuilt on every run; changes are dated, not logged one by one.'}</div>
          </td>
        </tr>
      )}
    </>
  )
}

function Audit({ rows }: { rows: ChangeRow[] }) {
  if (!rows.length) return <p className="p-4 text-xs text-slate-500">No change is recorded for this security.</p>
  return (
    <table className="w-full text-[11px]">
      <thead className="sticky top-0 z-10 bg-surface-2 text-[9px] uppercase tracking-wider text-slate-400">
        <tr>{['Date', 'Field', 'From', 'To', 'Source', 'Kind', 'What happened'].map((c) => <th key={c} className="px-2 py-1 text-left font-semibold first:pl-3">{c}</th>)}</tr>
      </thead>
      <tbody>
        {rows.map((r, i) => (
          <tr key={`${r.changed_on}|${r.field}|${r.origin}|${r.new_value}|${i}`} className="border-b border-white/[0.03] align-top">
            <td className="whitespace-nowrap px-2 py-1 pl-3 font-mono text-slate-300">{r.changed_on}</td>
            <td className="px-2 py-1 text-slate-300">{r.label}</td>
            <td className="max-w-[160px] truncate px-2 py-1 font-mono text-slate-500" title={r.old_value ?? ''}>{r.old_value ?? 'none'}</td>
            <td className="max-w-[160px] truncate px-2 py-1 font-mono text-white" title={r.new_value ?? ''}>{r.new_value ?? 'none'}</td>
            <td className="whitespace-nowrap px-2 py-1 text-slate-400">{r.source}{r.simulated && <DataTag kind="SIM" />}</td>
            <td className="whitespace-nowrap px-2 py-1 text-slate-400">{ORIGIN_LABEL[r.origin]}</td>
            <td className="px-2 py-1 text-slate-500">{r.cause}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
