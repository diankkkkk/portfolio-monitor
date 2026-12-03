import { useState } from 'react'
import {
  AlertTriangle, ChevronDown, ChevronUp, ExternalLink, Eye, EyeOff, Filter, KeyRound, Library, Lock,
  RefreshCw, ShieldCheck, ShieldOff, UserRound, Users,
} from 'lucide-react'
import {
  useEntitlements, useGovernedAccounts, usePersonaCounts, usePolicyState, useSetPolicies,
} from '@/hooks/useDataQuery'
import { ResourceRow } from '@/components/shared/ResourceBadge'
import DataCatalog from '@/components/panels/platform/DataCatalog'
import { cn, formatCurrency } from '@/lib/utils'
import { databricksLinks as links } from '@/lib/databricksLinks'
import type { GovernedClientAccount, PersonaEntitlement, PersonaId } from '@/types'

/*
  Platform & Data: Unity Catalog column masks and a row filter on gold_client_accounts.
  Two identities run the same SELECT: the app's service principal and the signed-in user (on
  behalf of the user). Mask and row filter functions attached to the table decide what each one
  sees, from an entitlement table keyed on current_user(). The app renders exactly what Unity
  Catalog returns. Setup: governance/client_accounts_governance.sql.
*/

const PERSONAS: { id: PersonaId; label: string; blurb: string }[] = [
  { id: 'app', label: 'App service principal', blurb: 'What the app itself is allowed to read.' },
  { id: 'me', label: 'You', blurb: 'Your own identity, on behalf of the user.' },
]

const ATTRIBUTE_LABELS = {
  id_access: { full: 'Full SSN / Tax ID', last4: 'Last 4 digits', none: 'IDs redacted' },
  name_access: { clear: 'Real names', pseudonym: 'Pseudonymised names' },
  financial_access: { exact: 'Exact AUM', banded: 'AUM banded to $10M' },
} as const

const isMaskedText = (v: string | null | undefined) =>
  v == null || v === '[REDACTED]' || v.includes('*') || /^Client-[0-9A-F]{6}$/.test(v)

/** A principal's own entitlement row, else the * default row. */
function entitlementFor(rows: PersonaEntitlement[] | undefined, principal: string | null | undefined) {
  if (!principal) return undefined
  return rows?.find((e) => e.principal.toLowerCase() === principal.toLowerCase()) ?? rows?.find((e) => e.principal === '*')
}

function scopeLabel(scope: PersonaEntitlement['advisor_scope']) {
  return scope == null ? 'All clients' : `Advisors ${scope.split(',').join(', ')}`
}

/* ── Policy bar ──────────────────────────────────────────────────── */

function PolicyBar() {
  const { data: state, isLoading } = usePolicyState()
  const setPolicies = useSetPolicies()
  const active = state?.active.length ?? 0
  const total = state?.expected.length ?? 4
  const on = state?.known ? active === total : true
  const off = state?.known && active === 0

  return (
    <div className={cn('glass-card p-5 border', off ? 'border-amber-400/40 bg-amber-400/[0.04]' : 'border-emerald-400/20')}>
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className={cn('flex h-10 w-10 items-center justify-center rounded-lg', off ? 'bg-amber-400/10' : 'bg-emerald-400/10')}>
            {off ? <ShieldOff className="h-5 w-5 text-amber-400" /> : <ShieldCheck className="h-5 w-5 text-emerald-400" />}
          </div>
          <div>
            <div className="text-sm font-semibold text-white">
              {isLoading ? 'Checking column masks and row filter…'
                : !state?.known ? 'Column masks and row filter managed in Unity Catalog'
                : off ? 'Column masks and row filter removed: every identity sees raw PII'
                : on ? `Column masks and row filter active (${active} of ${total})`
                : `Column masks and row filter partially active (${active} of ${total})`}
            </div>
            <div className="mt-0.5 text-xs text-slate-400">
              {state?.known
                ? 'Apply or remove runs as you. Unity Catalog enforces it for every tool: SQL, notebooks, Genie, this app.'
                : 'Changing the masks needs ownership of the table. Your view below is still enforced.'}
            </div>
          </div>
        </div>
        {state?.known && (
          <div className="flex items-center gap-2">
            <button
              onClick={() => setPolicies.mutate('remove')}
              disabled={setPolicies.isPending || off}
              className="inline-flex items-center gap-1.5 rounded-md border border-amber-400/30 bg-amber-400/10 px-3 py-1.5 text-xs font-medium text-amber-400 transition-colors hover:bg-amber-400/20 disabled:opacity-40"
            >
              <Eye className="h-3.5 w-3.5" /> Remove masks
            </button>
            <button
              onClick={() => setPolicies.mutate('apply')}
              disabled={setPolicies.isPending || on}
              className="inline-flex items-center gap-1.5 rounded-md border border-emerald-400/30 bg-emerald-400/10 px-3 py-1.5 text-xs font-medium text-emerald-400 transition-colors hover:bg-emerald-400/20 disabled:opacity-40"
            >
              <EyeOff className="h-3.5 w-3.5" /> Apply masks
            </button>
            {setPolicies.isPending && <RefreshCw className="h-4 w-4 animate-spin text-slate-400" />}
          </div>
        )}
      </div>
      {state?.known && (
        <div className="mt-4 flex flex-wrap gap-2">
          {state.expected.map((name) => (
            <span key={name} className={cn('inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 font-mono text-[10px]',
              state.active.includes(name) ? 'border-emerald-400/20 bg-emerald-400/5 text-emerald-400' : 'border-white/10 text-slate-500 line-through')}>
              {name.startsWith('filter') ? <Filter className="h-3 w-3" /> : <Lock className="h-3 w-3" />}{name}
            </span>
          ))}
        </div>
      )}
      {setPolicies.error && (
        <div role="alert" className="mt-3 rounded-md border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-300">
          {setPolicies.error.message}
        </div>
      )}
    </div>
  )
}

/* ── Persona cards ───────────────────────────────────────────────── */

function AttributeChips({ ent, loading, enforced }: { ent?: PersonaEntitlement; loading: boolean; enforced: boolean }) {
  if (loading) return <div className="text-[11px] text-slate-500">Loading attributes…</div>
  if (!ent) {
    return <div className="text-[11px] text-red-300">No entitlement row found for this identity</div>
  }
  const chips = [
    { text: ATTRIBUTE_LABELS.id_access[ent.id_access], strong: ent.id_access === 'full' },
    { text: ATTRIBUTE_LABELS.name_access[ent.name_access], strong: ent.name_access === 'clear' },
    { text: ATTRIBUTE_LABELS.financial_access[ent.financial_access], strong: ent.financial_access === 'exact' },
    { text: scopeLabel(ent.advisor_scope), strong: ent.advisor_scope == null },
  ]
  return (
    <div className={cn('flex flex-wrap gap-1', !enforced && 'opacity-40')} title={enforced ? undefined : 'Column masks and row filter removed: attributes not enforced'}>
      {chips.map((c) => (
        <span key={c.text} className={cn('rounded border px-1.5 py-0.5 text-[10px]',
          c.strong ? 'border-emerald-400/20 bg-emerald-400/5 text-emerald-400' : 'border-purple-400/20 bg-purple-400/5 text-purple-300')}>
          {c.text}
        </span>
      ))}
    </div>
  )
}

function PersonaCards({ selected, onSelect }: { selected: PersonaId; onSelect: (p: PersonaId) => void }) {
  const { data: compare, isFetching, refetch } = usePersonaCounts()
  const { data: entitlements } = useEntitlements()
  const { data: policy } = usePolicyState()
  const enforced = !policy?.known || policy.active.length > 0

  const entFor = (id: PersonaId) => {
    if (id === 'me') return entitlementFor(entitlements, compare?.identities.me?.principal)
    return entitlements?.find((e) => e.persona === 'app')
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Users className="h-4 w-4 text-accent-400" />
          <h3 className="text-sm font-semibold text-white">Same table, same query, two identities</h3>
        </div>
        <button onClick={() => void refetch()} className="inline-flex items-center gap-1.5 text-[11px] text-slate-400 hover:text-white">
          <RefreshCw className={cn('h-3 w-3', isFetching && 'animate-spin')} /> Refresh
        </button>
      </div>
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        {PERSONAS.map((p) => {
          const id = compare?.identities[p.id]
          const ent = entFor(p.id)
          const spot = id?.spotlight
          return (
            <button
              key={p.id}
              onClick={() => onSelect(p.id)}
              className={cn('glass-card flex flex-col gap-3 border p-4 text-left transition-colors',
                selected === p.id ? 'border-accent-400/60 ring-1 ring-accent-400/30' : 'border-white/5 hover:border-white/20')}
            >
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="flex items-center gap-1.5 text-sm font-semibold text-white">
                    {p.id === 'me' ? <UserRound className="h-3.5 w-3.5" /> : <KeyRound className="h-3.5 w-3.5" />}{p.label}
                  </div>
                  <div className="mt-0.5 text-[11px] text-slate-400" title={ent?.role_title}>{p.blurb}</div>
                </div>
                <div className="text-right">
                  <div className="font-mono text-lg font-semibold text-white">{id?.visible_rows ?? '…'}</div>
                  <div className="text-[9px] uppercase tracking-wider text-slate-500">rows</div>
                </div>
              </div>
              <AttributeChips ent={ent} loading={!entitlements || (p.id === 'me' && !compare)} enforced={enforced} />
              <div className="mt-auto rounded-md border border-white/5 bg-white/[0.02] p-2 font-mono text-[10px] leading-relaxed">
                <div className="mb-1 font-sans text-[9px] uppercase tracking-wider text-slate-500">Client {compare?.client_id ?? ''}</div>
                {id?.error ? <span className="text-red-300">{id.error}</span>
                  : !compare ? <span className="text-slate-500">Loading…</span>
                  : !spot ? <span className="text-slate-500">Row filtered out</span>
                  : <>
                    <div className={isMaskedText(spot.client_name) ? 'text-purple-300' : 'text-white'}>{spot.client_name}</div>
                    <div className={isMaskedText(spot.ssn) ? 'text-purple-300' : 'text-amber-400'}>SSN {spot.ssn}</div>
                    <div className={isMaskedText(spot.tax_id) ? 'text-purple-300' : 'text-amber-400'}>TIN {spot.tax_id}</div>
                    <div className="text-slate-300">AUM {formatCurrency(spot.aum, true)}</div>
                  </>}
              </div>
            </button>
          )
        })}
      </div>
    </div>
  )
}

/* ── Selected persona: full result ───────────────────────────────── */

function Cell({ value, masked, mono = true }: { value: string; masked: boolean; mono?: boolean }) {
  return (
    <span className={cn('inline-flex items-center gap-1', mono && 'font-mono', masked ? 'text-purple-300' : 'text-white')}>
      {masked && <Lock className="h-3 w-3 shrink-0 opacity-60" />}{value}
    </span>
  )
}

function ResultTable({ persona }: { persona: PersonaId }) {
  const { data, isLoading, isFetching, error } = useGovernedAccounts(persona)
  const { data: entitlements } = useEntitlements()
  const { data: policy } = usePolicyState()
  const [showSql, setShowSql] = useState(false)
  const ent = entitlementFor(entitlements, data?.principal)
  const financialMasked = !policy?.known || policy.active.includes('mask_financial')
  const banded = financialMasked && (!ent || ent.financial_access === 'banded')
  const label = PERSONAS.find((p) => p.id === persona)?.label
  const rows: GovernedClientAccount[] = data?.rows ?? []

  return (
    <div className="glass-card overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/5 px-5 py-3">
        <div>
          <h4 className="text-sm font-semibold text-white">
            client_accounts as {label}
            {isFetching && <RefreshCw className="ml-2 inline h-3 w-3 animate-spin text-slate-400" />}
          </h4>
          <div className="mt-0.5 font-mono text-[10px] text-slate-500">
            current_user() = {data?.principal ?? '…'} · {data?.visible_rows ?? 0} rows visible, first 25 shown
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button onClick={() => setShowSql(!showSql)} className="inline-flex items-center gap-1 rounded border border-white/10 px-2 py-1 text-[10px] text-slate-400 hover:text-white">
            SQL {showSql ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
          </button>
          <a href={links.goldClientAccounts} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 rounded border border-white/10 px-2 py-1 text-[10px] text-slate-400 hover:text-white">
            Catalog <ExternalLink className="h-3 w-3" />
          </a>
        </div>
      </div>
      {showSql && data?.sql && (
        <pre className="overflow-x-auto border-b border-white/5 bg-white/[0.02] px-5 py-3 font-mono text-[11px] text-slate-300">{data.sql}</pre>
      )}
      {(error || data?.error) && (
        <div role="alert" className="m-4 flex items-start gap-2 rounded-md border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-300">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />{data?.error ?? (error instanceof Error ? error.message : String(error))}
        </div>
      )}
      <div className="max-h-[420px] overflow-y-auto">
        {isLoading ? (
          <div className="px-4 py-10 text-center text-xs text-slate-400">Querying as {label}…</div>
        ) : !rows.length && !data?.error ? (
          <div className="px-4 py-10 text-center">
            <div className="text-sm font-medium text-white">No rows</div>
            <div className="mt-1 text-xs text-slate-400">The row filter returned nothing for this identity.</div>
          </div>
        ) : rows.length > 0 && (
          <table className="w-full text-left text-xs">
            <thead className="sticky top-0 bg-surface-1">
              <tr className="border-b border-white/5 text-[10px] uppercase tracking-wider text-slate-400">
                <th className="px-4 py-2 font-medium">Client</th>
                <th className="px-4 py-2 font-medium">Advisor</th>
                <th className="px-4 py-2 font-medium">SSN</th>
                <th className="px-4 py-2 font-medium">Tax ID</th>
                <th className="px-4 py-2 text-right font-medium">AUM</th>
                <th className="px-4 py-2 text-right font-medium">Commitment</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((c) => (
                <tr key={c.client_id} className="border-b border-white/[0.03] hover:bg-white/[0.02]">
                  <td className="px-4 py-2">
                    <Cell value={c.client_name} masked={isMaskedText(c.client_name)} mono={false} />
                    <div className="text-[10px] text-slate-500">{c.client_id} · {c.client_type} · {c.status}</div>
                  </td>
                  <td className="px-4 py-2 text-slate-300">{c.advisor_name}<div className="font-mono text-[10px] text-slate-500">{c.advisor_id}</div></td>
                  <td className="px-4 py-2"><Cell value={c.ssn ?? 'n/a'} masked={isMaskedText(c.ssn)} /></td>
                  <td className="px-4 py-2"><Cell value={c.tax_id ?? 'n/a'} masked={isMaskedText(c.tax_id)} /></td>
                  <td className="px-4 py-2 text-right"><Cell value={formatCurrency(c.aum, true)} masked={banded} /></td>
                  <td className="px-4 py-2 text-right"><Cell value={formatCurrency(c.commitment_amount, true)} masked={banded} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}

/* ── How it works ────────────────────────────────────────────────── */

function HowItWorks() {
  const code = (text: string) => <span className="font-mono text-slate-300">{text}</span>
  const steps = [
    {
      icon: Users, title: '1 · Entitlement table',
      body: <>{code('gov_persona_entitlements')} holds one attribute row per principal: identifier, name and financial access, and advisor scope. A {code('*')} row is the default for anyone not listed. It stands in for group membership.</>,
      href: links.table('gov', 'persona_entitlements'), cta: 'Entitlements',
    },
    {
      icon: Lock, title: '2 · Mask and filter functions',
      body: <>Four SQL functions read the caller’s attributes with {code('current_user()')} and return the full value, a partial value or a redaction. One function filters rows by advisor.</>,
      href: links.schema, cta: 'Functions',
    },
    {
      icon: ShieldCheck, title: '3 · Attached to the table',
      body: <>{code('SET MASK')} and {code('SET ROW FILTER')} attach the functions to {code('gold_client_accounts')}. Unity Catalog applies them to every query: SQL, notebooks, Genie, this app.</>,
      href: links.goldClientAccounts, cta: 'Columns',
    },
  ]
  return (
    <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
      {steps.map(({ icon: Icon, title, body, href, cta }) => (
        <div key={title} className="glass-card p-4">
          <div className="flex items-center gap-2 text-xs font-semibold text-white"><Icon className="h-4 w-4 text-accent-400" />{title}</div>
          <p className="mt-2 text-[11px] leading-relaxed text-slate-400">{body}</p>
          <a href={href} target="_blank" rel="noopener noreferrer" className="mt-3 inline-flex items-center gap-1 text-[11px] text-accent-400 hover:underline">
            {cta} <ExternalLink className="h-3 w-3" />
          </a>
        </div>
      ))}
    </div>
  )
}

/* ── Main Panel ──────────────────────────────────────────────────── */

type Tab = 'catalog' | 'access'

const TABS: { id: Tab; label: string; icon: typeof Library }[] = [
  { id: 'catalog', label: 'Data catalog', icon: Library },
  { id: 'access', label: 'Access control', icon: ShieldCheck },
]

export default function PlatformPanel() {
  const [tab, setTab] = useState<Tab>('catalog')
  const [persona, setPersona] = useState<PersonaId>('me')
  return (
    <div className="space-y-6 animate-fade-in">
      <ResourceRow types={['sql']} />
      <div>
        <h2 className="text-lg font-semibold text-white">Governed in Unity Catalog</h2>
        <p className="mt-1 max-w-3xl text-sm text-slate-400">
          {tab === 'catalog'
            ? 'Every asset behind this app, by business domain and data product, with who owns it and whether it is certified, uncertified or retired. All of it is tags in Unity Catalog.'
            : <>One governed table, <span className="font-mono text-slate-300">gold_client_accounts</span>. Each identity below runs the same
              SELECT. Unity Catalog applies the column masks and row filter from entitlement attributes. The app does no masking of its own.</>}
        </p>
      </div>
      <div className="flex gap-1 border-b border-white/5">
        {TABS.map(({ id, label, icon: Icon }) => (
          <button key={id} onClick={() => setTab(id)}
            className={cn('inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-semibold transition-colors', tab === id ? 'border-accent-400 text-white' : 'border-transparent text-slate-400 hover:text-slate-200')}>
            <Icon className="h-3.5 w-3.5" />{label}
          </button>
        ))}
      </div>
      {tab === 'catalog' && <DataCatalog />}
      {tab === 'access' && (
        <>
          <PolicyBar />
          <PersonaCards selected={persona} onSelect={setPersona} />
          <ResultTable persona={persona} />
          <HowItWorks />
        </>
      )}
    </div>
  )
}
