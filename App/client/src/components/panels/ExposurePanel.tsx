import { Fragment, useMemo, useRef, useState } from 'react'
import {
  AlertTriangle, ArrowRight, Bell, CheckCircle2, ChevronDown, ChevronUp, Clock, ExternalLink, FileClock, GitMerge,
  History, Layers, ShieldCheck, UserCheck, Users, X,
} from 'lucide-react'
import { Bar, BarChart, CartesianGrid, LabelList, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import {
  useAsKnown, useBorrowerDetail, useBorrowerExposure, useExposureReports, useExposureSummary,
  useMatchReview, useReconBreaks, useReproduceReport, useSponsorExposure,
} from '@/hooks/useDataQuery'
import { ResourceRow } from '@/components/shared/ResourceBadge'
import { cn } from '@/lib/utils'
import { databricksLinks as links, runtimeConfig } from '@/lib/databricksLinks'
import type { BorrowerExposure, ReproduceResult, SponsorExposure } from '@/types'

/*
  Total credit exposure.
  One governed view of public + private credit by borrower and sponsor, reconciled to the loan administrator,
  and reproducible as known at any past date. Every number comes from Unity Catalog objects built by
  exposure/exposure_pipeline.py and exposure/setup_exposure.sql; the app does no aggregation of its own beyond display.
*/

const usdM = (v: number | null | undefined, digits = 1) => {
  if (v == null || !Number.isFinite(Number(v))) return '-'
  const n = Number(v)
  return `${n < 0 ? '-' : ''}$${Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })}M`
}
const shortDate = (d?: string | null) =>
  d ? new Date(`${d.slice(0, 10)}T12:00:00Z`).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) : '-'
const quarterLabel = (d: string) => `Q${Math.floor((Number(d.slice(5, 7)) - 1) / 3) + 1} ${d.slice(0, 4)}`
const dateTime = (t?: string | null) => (t ? `${shortDate(t)} ${t.slice(11, 16)} UTC` : '-')

type Tab = 'exposure' | 'history'

const BOOK_COLORS = { public: 'var(--is-series-2)', private: 'var(--is-primary)' }

function BookLegend() {
  return (
    <>
      <span className="inline-flex items-center gap-1"><span className="h-2 w-2 rounded-sm" style={{ background: BOOK_COLORS.public }} />Public</span>
      <span className="inline-flex items-center gap-1"><span className="h-2 w-2 rounded-sm" style={{ background: BOOK_COLORS.private }} />Private</span>
    </>
  )
}

function Kpi({ label, value, sub, tone = 'neutral', onClick, active }: { label: string; value: string; sub?: string; tone?: 'neutral' | 'warn' | 'bad' | 'good'; onClick?: () => void; active?: boolean }) {
  const body = (
    <>
      <div className="text-[10px] font-medium uppercase tracking-wider text-slate-400">{label}</div>
      <div className="mt-1 text-xl font-bold text-white">{value}</div>
      {sub && (
        <div className={cn('mt-0.5 text-[11px]', tone === 'bad' ? 'text-red-400' : tone === 'warn' ? 'text-amber-400' : tone === 'good' ? 'text-emerald-400' : 'text-slate-400')}>{sub}</div>
      )}
    </>
  )
  if (!onClick) return <div className="glass-card p-4">{body}</div>
  return (
    <button type="button" onClick={onClick} aria-pressed={active} className={cn('glass-card-hover p-4 text-left', active && 'border-accent-400')}>{body}</button>
  )
}

function Utilisation({ value, limit, warn }: { value: number; limit: number; warn: number }) {
  const pct = limit ? value / limit : 0
  const color = pct >= 1 ? 'bg-red-500' : pct >= warn ? 'bg-amber-500' : 'bg-emerald-500'
  return (
    <div className="flex items-center gap-2">
      <div className="h-1.5 w-20 overflow-hidden rounded-full bg-white/10">
        <div className={cn('h-full rounded-full', color)} style={{ width: `${Math.min(100, pct * 100)}%` }} />
      </div>
      <span className={cn('font-mono text-[11px]', pct >= 1 ? 'text-red-400' : pct >= warn ? 'text-amber-400' : 'text-slate-400')}>{(pct * 100).toFixed(0)}%</span>
    </div>
  )
}

function Badge({ children, tone }: { children: React.ReactNode; tone: 'good' | 'warn' | 'bad' | 'info' | 'muted' }) {
  const cls = {
    good: 'border-emerald-400/20 bg-emerald-400/10 text-emerald-400',
    warn: 'border-amber-400/20 bg-amber-400/10 text-amber-400',
    bad: 'border-red-400/20 bg-red-400/10 text-red-400',
    info: 'border-sky-400/20 bg-sky-400/10 text-sky-300',
    muted: 'border-white/10 bg-white/[0.03] text-slate-400',
  }[tone]
  return <span className={cn('inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-medium', cls)}>{children}</span>
}

const reconTone = (s: string) => (s === 'Matched' ? 'good' : s === 'Timing difference' ? 'warn' : s === 'Not applicable' ? 'muted' : 'bad') as 'good' | 'warn' | 'bad' | 'muted'
/** Workflow status of a recon break (Resolved, In review, Unassigned) or an entity match (Confirmed, Rejected, Pending, Needs decision). */
const reviewTone = (s: string) => (s === 'Resolved' || s === 'Confirmed' ? 'good' : s === 'Unassigned' || s === 'Needs decision' || s === 'Rejected' ? 'bad' : 'warn') as 'good' | 'warn' | 'bad'
const days = (n: number) => `${n} day${n === 1 ? '' : 's'}`
const alertLink = 'inline-flex items-center gap-1 rounded border border-white/10 px-2 py-1 text-[10px] text-slate-400 hover:text-white'

function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null
  return (
    <div role="alert" className="flex items-start gap-2 rounded-md border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-300">
      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />{error instanceof Error ? error.message : String(error)}
    </div>
  )
}

/* ── Sponsor concentration ───────────────────────────────────────── */

function SponsorChart({ rows }: { rows: SponsorExposure[] }) {
  const data = rows.filter((r) => r.sponsor_name !== 'No sponsor').map((r) => ({ ...r, public_usd_m: r.public_usd_m ?? 0, private_usd_m: r.private_usd_m ?? 0 }))
  const limit = data[0]?.limit_usd_m ?? 0
  const warn = data[0]?.warning_pct ?? 0.85
  // Total at the end of each stacked bar; limit status is carried by the label now that bar colour shows the book.
  const endLabel = ({ x, y, width, height, index }: { x?: number | string; y?: number | string; width?: number | string; height?: number | string; index?: number }) => {
    const r = index == null ? undefined : data[index]
    if (!r) return null
    const over = r.funded_usd_m >= limit
    const near = !over && r.funded_usd_m >= limit * warn
    return (
      <text x={Number(x) + Number(width) + 6} y={Number(y) + Number(height) / 2} dominantBaseline="central" fontSize={10} fontWeight={over ? 600 : 400} fill={over ? 'var(--is-red)' : near ? 'var(--is-amber-solid)' : 'var(--is-muted)'}>
        {usdM(r.funded_usd_m)}{over ? `, ${usdM(r.funded_usd_m - limit)} over` : near ? ', near limit' : ''}
      </text>
    )
  }
  return (
    <div className="glass-card p-5">
      <div className="mb-1 flex items-center justify-between">
        <h3 className="text-sm font-semibold text-white">Sponsor concentration</h3>
        <div className="flex flex-wrap items-center gap-x-3 text-[11px] text-slate-400">
          <BookLegend />
          <span>Limit {usdM(limit, 0)} funded per sponsor</span>
        </div>
      </div>
      <p className="mb-3 text-[11px] text-slate-400">Funded public + private exposure to every borrower a sponsor controls on the as-of date.</p>
      <div className="h-56">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} layout="vertical" margin={{ top: 16, left: 8, right: 120 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="var(--is-rule)" horizontal={false} />
            <XAxis type="number" tick={{ fill: 'var(--is-muted)', fontSize: 10 }} tickFormatter={(v) => `$${Math.round(v)}M`} domain={[0, Math.ceil(Math.max(limit * 1.1, ...data.map((d) => d.funded_usd_m)) / 25) * 25]} />
            <YAxis type="category" dataKey="sponsor_name" width={170} tick={{ fill: 'var(--is-body)', fontSize: 11 }} />
            <Tooltip
              cursor={{ fill: 'var(--is-tint)' }}
              content={({ active, payload }) => {
                if (!active || !payload?.length) return null
                const r = payload[0].payload as SponsorExposure
                return (
                  <div className="rounded-lg border border-white/10 bg-surface-1 px-3 py-2 text-xs shadow-xl">
                    <div className="font-medium text-white">{r.sponsor_name}</div>
                    <div className="text-slate-300">Funded {usdM(r.funded_usd_m)} · public {usdM(r.public_usd_m ?? 0)} · private {usdM(r.private_usd_m ?? 0)}</div>
                    <div className="text-slate-400">Undrawn {usdM(r.undrawn_usd_m)} · {r.borrowers} borrowers</div>
                    <div className="mt-1 max-w-xs text-[10px] text-slate-500">{r.borrower_names}</div>
                  </div>
                )
              }}
            />
            <ReferenceLine x={limit} stroke="var(--is-red)" strokeDasharray="4 3" label={{ value: 'Limit', fill: 'var(--is-red)', fontSize: 10, position: 'top' }} />
            <ReferenceLine x={limit * warn} stroke="var(--is-amber-solid)" strokeDasharray="2 3" />
            <Bar dataKey="public_usd_m" stackId="book" fill={BOOK_COLORS.public} isAnimationActive={false} />
            <Bar dataKey="private_usd_m" stackId="book" fill={BOOK_COLORS.private} radius={[0, 4, 4, 0]} isAnimationActive={false}>
              <LabelList content={endLabel} />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  )
}

/* ── Borrower table + drawer ─────────────────────────────────────── */

const inBothBooks = (r: BorrowerExposure) => Boolean(r.public_usd_m && r.private_usd_m)

function BorrowerTable({ rows, total, onShowAll, onSelect }: { rows: BorrowerExposure[]; total: number; onShowAll: () => void; onSelect: (id: string) => void }) {
  return (
    <div className="glass-card overflow-hidden">
      <div className="flex items-center justify-between border-b border-white/5 px-5 py-3">
        <div>
          <h3 className="text-sm font-semibold text-white">Exposure by borrower</h3>
          <p className="text-[11px] text-slate-400">Public bonds and syndicated loans plus private facilities, resolved to one EDM legal entity. Select a row for the evidence.</p>
        </div>
        <div className="flex items-center gap-2">
          {rows.length < total && (
            <button type="button" onClick={onShowAll} className="inline-flex items-center gap-1 rounded border border-accent-400 px-2 py-1 text-[10px] text-slate-200 hover:text-white">
              Held in both books: {rows.length} of {total}. Show all <X className="h-3 w-3" />
            </button>
          )}
          <a href={links.table('gold', 'credit_exposure')} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 rounded border border-white/10 px-2 py-1 text-[10px] text-slate-400 hover:text-white">
            gold.credit_exposure <ExternalLink className="h-3 w-3" />
          </a>
        </div>
      </div>
      <div className="max-h-[440px] overflow-y-auto">
        <table className="w-full text-xs">
          <thead className="sticky top-0 bg-surface-1 text-[10px] uppercase tracking-wider text-slate-400">
            <tr>
              <th className="px-4 py-2 text-left">Borrower</th>
              <th className="px-3 py-2 text-left">Sponsor</th>
              <th className="px-3 py-2 text-right">Public</th>
              <th className="px-3 py-2 text-right">Private</th>
              <th className="px-3 py-2 text-right">Funded</th>
              <th className="px-3 py-2 text-right">Undrawn</th>
              <th className="px-3 py-2 text-left">Limit used</th>
              <th className="px-3 py-2 text-left">Recon</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.entity_id} onClick={() => onSelect(r.entity_id)} className="cursor-pointer border-t border-white/5 hover:bg-white/[0.03]">
                <td className="px-4 py-2">
                  <div className="flex items-center gap-2">
                    <span className="font-medium text-white">{r.borrower_name}</span>
                    {inBothBooks(r) && <Badge tone="info">Both books</Badge>}
                  </div>
                  <div className="text-[10px] text-slate-500">{r.entity_type === 'Borrower' ? r.sector : `${r.entity_type}: not a portfolio borrower`}</div>
                </td>
                <td className="px-3 py-2 text-slate-300">{r.sponsor_name ?? <span className="text-slate-500">None</span>}</td>
                <td className="px-3 py-2 text-right font-mono text-slate-300">{r.public_usd_m ? usdM(r.public_usd_m) : '-'}</td>
                <td className="px-3 py-2 text-right font-mono text-slate-300">{r.private_usd_m ? usdM(r.private_usd_m) : '-'}</td>
                <td className="px-3 py-2 text-right font-mono font-semibold text-white">{usdM(r.funded_usd_m)}</td>
                <td className="px-3 py-2 text-right font-mono text-slate-400">{r.undrawn_usd_m ? usdM(r.undrawn_usd_m) : '-'}</td>
                <td className="px-3 py-2"><Utilisation value={r.funded_usd_m} limit={r.limit_usd_m} warn={r.warning_pct} /></td>
                <td className="px-3 py-2">{r.recon_open ? <Badge tone="bad">{r.recon_open} open</Badge> : r.recon_issues ? <Badge tone="muted">{r.recon_issues} resolved</Badge> : <Badge tone="good">Clean</Badge>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

const asList = (v: string | null | undefined): string[] => (v ? v.split('; ').filter(Boolean) : [])

// `totals` is the borrower's row from the governed metric view, so subtotals are not re-added in the browser.
function BorrowerDrawer({ entityId, asOf, totals, onClose }: { entityId: string; asOf?: string; totals?: BorrowerExposure; onClose: () => void }) {
  const { data, isLoading, error } = useBorrowerDetail(entityId, asOf)
  const e = data?.entity
  const books = [...new Set((data?.positions ?? []).map((p) => p.book))]
  const resolution = data?.resolution ?? []
  const nearMisses = [...new Set(resolution.flatMap((r) => asList(r.similar_not_linked)))]
  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-black/40" onClick={onClose}>
      <div className="h-full w-full max-w-3xl overflow-y-auto border-l border-white/10 bg-surface-0 p-6 shadow-2xl" onClick={(ev) => ev.stopPropagation()}>
        <div className="flex items-start justify-between">
          <div>
            <div className="text-[10px] uppercase tracking-wider text-slate-400">{e?.entity_type ?? 'Entity'} · {e?.entity_id}</div>
            <h3 className="mt-1 text-lg font-semibold text-white">{e?.short_name ?? '…'}</h3>
            <div className="text-xs text-slate-400">{e?.legal_name} · LEI <span className="font-mono">{e?.lei}</span>{e?.cusip6 ? <> · CUSIP issuer <span className="font-mono">{e.cusip6}</span></> : null}</div>
          </div>
          <button onClick={onClose} className="rounded p-1 text-slate-400 hover:bg-white/5 hover:text-white" aria-label="Close"><X className="h-5 w-5" /></button>
        </div>
        <ErrorNote error={error} />
        {isLoading && <div className="py-10 text-center text-xs text-slate-400">Loading…</div>}
        {data && (
          <div className="mt-5 space-y-5">
            <section>
              <h4 className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-white"><Layers className="h-3.5 w-3.5 text-accent-400" />Positions and facilities, {shortDate(data.as_of_date)}</h4>
              <div className="overflow-hidden rounded-lg border border-white/5">
                <table className="w-full text-[11px]">
                  <thead className="bg-white/[0.03] text-[10px] uppercase tracking-wider text-slate-400">
                    <tr><th className="px-3 py-1.5 text-left">Book / account</th><th className="px-3 py-1.5 text-left">Instrument</th><th className="px-3 py-1.5 text-right">Funded</th><th className="px-3 py-1.5 text-right">Undrawn</th><th className="px-3 py-1.5 text-left">IBOR vs admin</th></tr>
                  </thead>
                  <tbody>
                    {books.map((book) => (
                    <Fragment key={book}>
                    {data.positions.filter((p) => p.book === book).map((p) => (
                      <tr key={`${p.book}-${p.account_name}-${p.ref}`} className="border-t border-white/5">
                        <td className="px-3 py-1.5"><div className="text-slate-200">{p.book}</div><div className="text-[10px] text-slate-500">{p.account_name}</div></td>
                        <td className="px-3 py-1.5"><div className="text-slate-200">{p.instrument_type} · {p.seniority}</div><div className="font-mono text-[10px] text-slate-500">{p.ref} · {p.coupon_desc}</div></td>
                        <td className="px-3 py-1.5 text-right font-mono text-white">{usdM(p.funded_exposure_usd_m, 2)}</td>
                        <td className="px-3 py-1.5 text-right font-mono text-slate-400">{p.undrawn_usd_m ? usdM(p.undrawn_usd_m, 2) : '-'}</td>
                        <td className="px-3 py-1.5">
                          <Badge tone={reconTone(p.recon_status)}>{p.recon_status}</Badge>
                          {p.recon_status !== 'Matched' && p.recon_status !== 'Not applicable' && (
                            <div className="mt-0.5 font-mono text-[10px] text-slate-400">IBOR {usdM(p.ibor_funded_usd_m, 2)} vs admin {usdM(p.admin_funded_usd_m, 2)}</div>
                          )}
                          {p.admin_restated && <div className="mt-0.5 text-[10px] text-amber-400">Restated by administrator</div>}
                        </td>
                      </tr>
                    ))}
                    {totals && books.length > 1 && (
                      <tr className="border-t border-white/5 bg-white/[0.03]">
                        <td colSpan={2} className="px-3 py-1.5 font-medium text-slate-200">{book} subtotal</td>
                        <td className="px-3 py-1.5 text-right font-mono font-semibold text-white">{usdM(book === 'Public' ? totals.public_usd_m : totals.private_usd_m, 2)}</td>
                        <td className="px-3 py-1.5 text-right font-mono text-slate-400">{book === 'Private' && totals.undrawn_usd_m ? usdM(totals.undrawn_usd_m, 2) : '-'}</td>
                        <td />
                      </tr>
                    )}
                    </Fragment>
                    ))}
                    {totals && (
                      <tr className="border-t border-white/10 bg-white/[0.03]">
                        <td colSpan={2} className="px-3 py-2 font-semibold text-white">Total{books.length > 1 ? ', public and private' : ''}</td>
                        <td className="px-3 py-2 text-right font-mono font-semibold text-white">{usdM(totals.funded_usd_m, 2)}</td>
                        <td className="px-3 py-2 text-right font-mono text-slate-400">{totals.undrawn_usd_m ? usdM(totals.undrawn_usd_m, 2) : '-'}</td>
                        <td className="px-3 py-2">
                          <Utilisation value={totals.funded_usd_m} limit={totals.limit_usd_m} warn={totals.warning_pct} />
                          <div className="mt-0.5 text-[10px] text-slate-400">of {usdM(totals.limit_usd_m, 0)} borrower limit</div>
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </section>

            <section>
              <h4 className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-white"><GitMerge className="h-3.5 w-3.5 text-accent-400" />How each source was matched to this entity</h4>
              <div className="space-y-1.5">
                {resolution.map((r, i) => (
                  <div key={i} className="flex flex-wrap items-center gap-2 rounded-md border border-white/5 bg-white/[0.02] px-3 py-1.5 text-[11px]">
                    <span className="w-36 shrink-0 text-slate-400">{r.source_system}</span>
                    <span className="font-mono text-slate-200">{r.source_name}</span>
                    <ArrowRight className="h-3 w-3 text-slate-500" />
                    <Badge tone={r.match_method === 'LEI' ? 'good' : r.match_method === 'Unresolved' ? 'bad' : 'info'}>{r.match_method} · {(r.match_confidence * 100).toFixed(0)}%</Badge>
                    <span className="font-mono text-[10px] text-slate-500">{r.match_evidence}</span>
                    {r.review_status && (
                      <Badge tone={reviewTone(r.review_status)}><UserCheck className="h-3 w-3" />{r.review_status}{r.reviewer ? `, ${r.reviewer}` : ''}</Badge>
                    )}
                  </div>
                ))}
              </div>
              {nearMisses.length > 0 && (
                <div className="mt-2 flex items-start gap-2 rounded-md border border-amber-400/30 bg-amber-400/[0.08] px-3 py-2 text-[11px] text-slate-200">
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  <span>Similar name kept separate because the LEI differs: {nearMisses.join('; ')}. Name matching alone would have merged them.</span>
                </div>
              )}
            </section>

            {data.sponsor_history.length > 0 && (
              <section>
                <h4 className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-white"><Users className="h-3.5 w-3.5 text-accent-400" />Sponsor control (effective dated)</h4>
                <div className="space-y-1">
                  {data.sponsor_history.map((s) => (
                    <div key={`${s.sponsor_name}-${s.valid_from}`} className="flex items-center justify-between rounded-md border border-white/5 bg-white/[0.02] px-3 py-1.5 text-[11px]">
                      <span className="text-slate-200">{s.sponsor_name}</span>
                      <span className="font-mono text-slate-400">{shortDate(s.valid_from)} to {s.valid_to ? shortDate(s.valid_to) : 'current'} · {(s.ownership_pct * 100).toFixed(0)}%</span>
                    </div>
                  ))}
                </div>
              </section>
            )}

            {data.amendments.length > 0 && (
              <section>
                <h4 className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-white"><FileClock className="h-3.5 w-3.5 text-accent-400" />Credit agreement amendments</h4>
                {data.amendments.map((a) => (
                  <div key={a.amendment_name} className="rounded-md border border-white/5 bg-white/[0.02] px-3 py-2 text-[11px]">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-medium text-white">{a.amendment_name}: {a.covenant_name} {a.old_threshold.toFixed(2)}x to {a.new_threshold.toFixed(2)}x</span>
                      <span className="text-slate-400">Executed {shortDate(a.executed_date)} · applies from {quarterLabel(a.effective_for_periods_from)} tests</span>
                    </div>
                    <p className="mt-1 text-slate-400">{a.summary}</p>
                  </div>
                ))}
              </section>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

function BreaksCard({ asOf }: { asOf?: string }) {
  const { data = [], error, isLoading } = useReconBreaks(asOf)
  return (
    <div className="glass-card p-5">
      <div className="mb-1 flex items-center justify-between">
        <h3 className="text-sm font-semibold text-white">IBOR vs loan administrator</h3>
        <div className="flex items-center gap-1.5">
          <a href={links.alert('exposure_recon_break')} target="_blank" rel="noopener noreferrer" className={alertLink}><Bell className="h-3 w-3" />SQL alert</a>
          <a href={links.table('gold', 'exposure_recon_breaks')} target="_blank" rel="noopener noreferrer" aria-label="Open gold.exposure_recon_breaks" className="text-[10px] text-slate-400 hover:text-white"><ExternalLink className="h-3 w-3" /></a>
        </div>
      </div>
      <p className="mb-3 text-[11px] text-slate-400">Charles River funded balance vs State Street, private facilities, with the Investment Operations owner and status.</p>
      <ErrorNote error={error} />
      {isLoading ? (
        <div className="text-xs text-slate-400">Loading…</div>
      ) : error ? null : data.length === 0 ? (
        <div className="flex items-center gap-2 text-xs text-emerald-400"><CheckCircle2 className="h-4 w-4" />Every facility matches.</div>
      ) : (
        <div className="space-y-2">
          {data.map((b) => (
            <div key={b.facility_id} className="rounded-md border border-white/5 bg-white/[0.02] p-3 text-[11px]">
              <div className="flex items-center justify-between">
                <span className="font-medium text-white">{b.borrower_name}</span>
                <Badge tone={reconTone(b.recon_status)}>{b.recon_status}</Badge>
              </div>
              <div className="mt-0.5 text-slate-400">{b.instrument_type} · {b.account_name}</div>
              <div className="mt-1 font-mono text-slate-300">IBOR {usdM(b.ibor_funded_usd_m, 2)} · admin {usdM(b.admin_funded_usd_m, 2)} · diff <span className={b.recon_status === 'Break' ? 'text-red-400' : 'text-amber-400'}>{usdM(b.recon_break_usd_m, 2)}</span></div>
              <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 border-t border-white/5 pt-2 text-[10px] text-slate-400">
                <Badge tone={reviewTone(b.review_status)}>{b.review_status}</Badge>
                <span className="text-slate-300">{b.assigned_to ?? 'No owner'}</span>
                <span>opened {shortDate(b.opened_at)}, {b.resolved_at ? `closed in ${days(b.age_days)}` : `still open today, ${days(b.age_days)} old`}</span>
                {b.break_id && <span className="font-mono text-slate-500">{b.break_id}</span>}
              </div>
              {b.resolution_note && <p className="mt-1 text-[10px] leading-relaxed text-slate-500">{b.resolution_note}</p>}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

/* ── Limit banner line ───────────────────────────────────────────── */

type LimitFlag = { name: string; scope: 'sponsor' | 'borrower'; funded: number; limit: number; pub: number | null; pri: number | null; borrowers?: number; entityId?: string; openBreak?: number }

function LimitFlagLine({ f, onSelect }: { f: LimitFlag; onSelect: (id: string) => void }) {
  const ifAdmin = f.openBreak ? f.funded + f.openBreak : null
  return (
    <li>
      {f.entityId
        ? <button onClick={() => onSelect(f.entityId!)} className="font-medium text-white underline decoration-white/20 underline-offset-2 hover:decoration-white">{f.name}</button>
        : <span className="font-medium text-white">{f.name}</span>}
      {' '}{usdM(f.funded)} of {usdM(f.limit, 0)} {f.scope} limit ({((f.funded / f.limit) * 100).toFixed(0)}%)
      {f.funded >= f.limit && <span className="font-semibold text-red-400">, {usdM(f.funded - f.limit)} over</span>}
      <span className="text-slate-400"> (public {usdM(f.pub ?? 0)}, private {usdM(f.pri ?? 0)}{f.borrowers ? `, ${f.borrowers} borrowers` : ''})</span>
      {ifAdmin != null && (
        <div className="ml-3 text-[11px] text-amber-300">
          Open recon break: at the administrator's balance this is {usdM(ifAdmin)}, {((ifAdmin / f.limit) * 100).toFixed(0)}% of the limit{ifAdmin >= f.limit && f.funded < f.limit ? ', over' : ''}.
        </div>
      )}
    </li>
  )
}

/* ── Entity match review queue ───────────────────────────────────── */

function MatchReviewCard({ onSelect }: { onSelect: (id: string) => void }) {
  const { data = [], error } = useMatchReview()
  const open = data.filter((r) => r.review_status === 'Pending' || r.review_status === 'Needs decision').length
  return (
    <div className="glass-card overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/5 px-5 py-3">
        <div>
          <h3 className="flex items-center gap-1.5 text-sm font-semibold text-white"><UserCheck className="h-4 w-4 text-accent-400" />Entity matches for review</h3>
          <p className="text-[11px] text-slate-400">A source reference matched without an LEI goes to the EDM steward. It counts in exposure while pending and stays flagged until decided.</p>
        </div>
        <div className="flex items-center gap-2">
          {data.length > 0 && <Badge tone={open ? 'warn' : 'good'}>{data.length - open} of {data.length} reviewed</Badge>}
          <a href={links.table('silver', 'entity_match_review')} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 rounded border border-white/10 px-2 py-1 text-[10px] text-slate-400 hover:text-white">
            silver.entity_match_review <ExternalLink className="h-3 w-3" />
          </a>
        </div>
      </div>
      <ErrorNote error={error} />
      <table className="w-full text-xs">
        <thead className="bg-surface-1 text-[10px] uppercase tracking-wider text-slate-400">
          <tr>
            <th className="px-4 py-2 text-left">Source reference</th>
            <th className="px-3 py-2 text-left">Matched to</th>
            <th className="px-3 py-2 text-left">Method</th>
            <th className="px-3 py-2 text-left">Decision</th>
            <th className="px-3 py-2 text-left">Steward note</th>
          </tr>
        </thead>
        <tbody>
          {data.map((r) => (
            <tr key={`${r.source_system}-${r.source_ref}`} onClick={() => onSelect(r.entity_id)} className="cursor-pointer border-t border-white/5 align-top hover:bg-white/[0.03]">
              <td className="px-4 py-2">
                <div className="font-mono text-slate-200">{r.source_name}</div>
                <div className="text-[10px] text-slate-500">{r.source_system} · <span className="font-mono">{r.source_ref}</span></div>
              </td>
              <td className="px-3 py-2">
                <div className="text-slate-200">{r.resolved_legal_name ?? 'Unresolved'}</div>
                <div className="font-mono text-[10px] text-slate-500">{r.entity_id}</div>
              </td>
              <td className="px-3 py-2">
                <Badge tone={r.match_method === 'Unresolved' ? 'bad' : 'info'}>{r.match_method} · {(r.match_confidence * 100).toFixed(0)}%</Badge>
                <div className="mt-0.5 font-mono text-[10px] text-slate-500">{r.match_evidence}</div>
              </td>
              <td className="px-3 py-2">
                <Badge tone={reviewTone(r.review_status)}>{r.review_status}</Badge>
                <div className="mt-0.5 text-[10px] text-slate-500">{r.reviewer ? `${r.reviewer}, ${shortDate(r.decided_at)}` : 'Not yet decided'}</div>
              </td>
              <td className="max-w-sm px-3 py-2 text-[11px] leading-relaxed text-slate-400">{r.decision_note ?? r.review_reason}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function ExposureTab({ asOf }: { asOf?: string }) {
  const { data: s, error } = useExposureSummary(asOf)
  const { data: borrowers = [], error: bErr } = useBorrowerExposure(asOf)
  const { data: sponsors = [], error: sErr } = useSponsorExposure(asOf)
  const { data: breaks = [] } = useReconBreaks(asOf)
  const [selected, setSelected] = useState<string | null>(null)
  const [bothOnly, setBothOnly] = useState(false)
  const tableRef = useRef<HTMLDivElement>(null)
  const shown = bothOnly ? borrowers.filter(inBothBooks) : borrowers
  const toggleBoth = () => {
    if (!bothOnly) tableRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    setBothOnly(!bothOnly)
  }
  // Open breaks where the administrator shows more than IBOR: what the limit would read at the administrator's balance.
  const openGap = (keep: (b: (typeof breaks)[number]) => boolean) =>
    breaks.filter((b) => !b.resolved_at && keep(b)).reduce((n, b) => n + Math.max(0, (b.admin_funded_usd_m ?? 0) - (b.ibor_funded_usd_m ?? 0)), 0) || undefined
  const borrowerLimit = s?.limits?.BORROWER
  const sponsorLimit = s?.limits?.SPONSOR
  // Over = at or above the limit (what the SQL alert fires on). Near = inside the warning band but under the limit.
  const flagged: LimitFlag[] = [
    ...sponsors.filter((x) => sponsorLimit && x.sponsor_name !== 'No sponsor' && x.funded_usd_m >= sponsorLimit.limit_usd_m * sponsorLimit.warning_pct)
      .map((x) => ({ name: x.sponsor_name, scope: 'sponsor' as const, funded: x.funded_usd_m, limit: x.limit_usd_m, pub: x.public_usd_m, pri: x.private_usd_m, borrowers: x.borrowers, openBreak: openGap((b) => b.sponsor_name === x.sponsor_name) })),
    ...borrowers.filter((b) => borrowerLimit && b.funded_usd_m >= borrowerLimit.limit_usd_m * borrowerLimit.warning_pct)
      .map((b) => ({ name: b.borrower_name, scope: 'borrower' as const, funded: b.funded_usd_m, limit: b.limit_usd_m, pub: b.public_usd_m, pri: b.private_usd_m, entityId: b.entity_id, openBreak: openGap((x) => x.borrower_name === b.borrower_name) })),
  ]
  const over = flagged.filter((f) => f.funded >= f.limit)
  const near = flagged.filter((f) => f.funded < f.limit)

  return (
    <div className="space-y-5">
      <ErrorNote error={error ?? bErr ?? sErr} />
      {flagged.length > 0 && (
        <div className="flex items-start gap-2 rounded-lg border border-amber-400/30 bg-amber-400/[0.08] px-4 py-3 text-xs text-slate-200">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
          <div className="min-w-0 flex-1 space-y-1.5">
            {over.length > 0 && (
              <div>
                <div className="font-semibold text-red-400">Over limit</div>
                <ul className="space-y-0.5">{over.map((f) => <LimitFlagLine key={`${f.scope}-${f.name}`} f={f} onSelect={setSelected} />)}</ul>
              </div>
            )}
            {near.length > 0 && (
              <div>
                <div className="font-semibold text-amber-400">Near limit</div>
                <ul className="space-y-0.5">{near.map((f) => <LimitFlagLine key={`${f.scope}-${f.name}`} f={f} onSelect={setSelected} />)}</ul>
              </div>
            )}
            <div className="text-slate-400">Public and private combined; neither book shows this on its own. Funded exposure uses the IBOR balance.</div>
          </div>
          <a href={links.alert('exposure_limit_breach')} target="_blank" rel="noopener noreferrer" className={cn(alertLink, 'shrink-0')}><Bell className="h-3 w-3" />SQL alert</a>
        </div>
      )}

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Kpi label="Total funded exposure" value={usdM(s?.funded)} sub={`${s?.borrowers ?? '-'} issuers${s?.match_reviews_open ? `, ${s.match_reviews_open} entity match${s.match_reviews_open === 1 ? '' : 'es'} in review` : ''}`} tone={s?.match_reviews_open ? 'warn' : 'neutral'} />
        <Kpi label="Public credit" value={usdM(s?.public)} sub="Bonds and syndicated loans, market value" />
        <Kpi label="Private credit" value={usdM(s?.private)} sub="Funded balances" />
        <Kpi label="Undrawn commitments" value={usdM(s?.undrawn)} sub="Reported separately" />
        <Kpi label="In both books" value={String(s?.borrowers_in_both_books ?? '-')} sub={bothOnly ? 'Filtered below. Select to show all' : 'Held public and private. Select to filter'} tone="warn" onClick={toggleBoth} active={bothOnly} />
        <Kpi label="Recon breaks" value={String(s?.recon_breaks ?? '-')} sub={`${usdM(s?.recon_break_usd_m, 2)} IBOR vs admin, ${s?.recon_breaks_open ?? '-'} open`} tone={s?.recon_breaks_open ? 'bad' : s?.recon_breaks ? 'warn' : 'good'} />
      </div>

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-3">
        <div className="xl:col-span-2"><SponsorChart rows={sponsors} /></div>
        <BreaksCard asOf={asOf} />
      </div>
      <div ref={tableRef} className="scroll-mt-4">
        <BorrowerTable rows={shown} total={borrowers.length} onShowAll={() => setBothOnly(false)} onSelect={setSelected} />
      </div>
      <MatchReviewCard onSelect={setSelected} />
      {selected && <BorrowerDrawer entityId={selected} asOf={asOf} totals={borrowers.find((b) => b.entity_id === selected)} onClose={() => setSelected(null)} />}
    </div>
  )
}

/* ── As known on: reproducible history ───────────────────────────── */

type Totals_ = { total_funded_usd_m: number; private_funded_usd_m: number; public_mv_usd_m: number; private_undrawn_usd_m: number; stale_facilities: number }

function Totals({ title, when, t, base, accent, note }: { title: string; when: string; t?: Totals_; base?: Totals_; accent: string; note?: string }) {
  const diff = base && t ? t.total_funded_usd_m - base.total_funded_usd_m : null
  return (
    <div className={cn('glass-card border p-4', accent)}>
      <div className="text-[10px] font-medium uppercase tracking-wider text-slate-400">{title}</div>
      <div className="text-[11px] font-semibold text-slate-200">{when}</div>
      <div className="mt-1 flex items-baseline gap-2">
        <span className="text-2xl font-bold text-white">{usdM(t?.total_funded_usd_m, 3)}</span>
        {diff != null && Math.abs(diff) >= 0.0005 && <span className={cn('font-mono text-xs', diff > 0 ? 'text-amber-400' : 'text-sky-300')}>{diff > 0 ? '+' : ''}{usdM(diff, 3)}</span>}
      </div>
      <div className="mt-2 space-y-0.5 font-mono text-[11px] text-slate-400">
        <div>Public {usdM(t?.public_mv_usd_m, 3)}</div>
        <div>Private {usdM(t?.private_funded_usd_m, 3)}</div>
        <div>Undrawn {usdM(t?.private_undrawn_usd_m, 3)}</div>
        <div className={t?.stale_facilities ? 'text-amber-400' : ''}>Stale facilities {t?.stale_facilities ?? '-'}</div>
      </div>
      {note && <div className="mt-2 text-[10px] text-slate-500">{note}</div>}
    </div>
  )
}

function Changes({ r }: { r: ReproduceResult }) {
  const [showSql, setShowSql] = useState(false)
  return (
    <div className="glass-card overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/5 px-5 py-3">
        <div>
          <h4 className="text-sm font-semibold text-white">What changed since {dateTime(r.known_at)}, and why</h4>
          <p className="text-[11px] text-slate-400">Private facilities whose funded balance for {shortDate(r.as_of_date)} differs between then and today. Largest change first. History is kept, never overwritten.</p>
        </div>
        <button onClick={() => setShowSql(!showSql)} className="inline-flex items-center gap-1 rounded border border-white/10 px-2 py-1 text-[10px] text-slate-400 hover:text-white">
          SQL {showSql ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
        </button>
      </div>
      {showSql && <pre className="overflow-x-auto border-b border-white/5 bg-white/[0.02] px-5 py-3 font-mono text-[11px] text-slate-300">{r.sql}</pre>}
      {r.changes.length === 0 ? (
        <div className="flex items-center gap-2 px-5 py-4 text-xs text-emerald-400"><CheckCircle2 className="h-4 w-4" />Nothing has changed for this date since then.</div>
      ) : (
        <table className="w-full text-[11px]">
          <thead className="bg-white/[0.03] text-[10px] uppercase tracking-wider text-slate-400">
            <tr><th className="px-4 py-1.5 text-left">Facility</th><th className="px-3 py-1.5 text-left">Reason</th><th className="px-3 py-1.5 text-right">Then</th><th className="px-3 py-1.5 text-right">Today</th><th className="px-3 py-1.5 text-right">Change</th></tr>
          </thead>
          <tbody>
            {r.changes.map((c) => (
              <tr key={c.facility_id} className="border-t border-white/5 align-top">
                <td className="px-4 py-2"><div className="text-slate-200">{c.borrower_name}</div><div className="text-[10px] text-slate-500">{c.instrument_type} · {c.account_name}</div></td>
                <td className="px-3 py-2">
                  <Badge tone={c.reason === 'Administrator restatement' ? 'bad' : 'warn'}>{c.reason}</Badge>
                  <div className="mt-1 text-[10px] text-slate-400">Delivered {dateTime(c.now_delivered_at)}{c.now_version > 1 ? ` · version ${c.now_version}` : ''}</div>
                  {c.restatement_reason && <div className="mt-0.5 text-[10px] text-slate-500">{c.restatement_reason}</div>}
                </td>
                <td className="px-3 py-2 text-right font-mono text-slate-300">{usdM(c.then_funded_usd_m, 2)}<div className="text-[10px] text-slate-500">{c.then_business_date ? `${quarterLabel(c.then_business_date)} balance` : 'not delivered'}</div></td>
                <td className="px-3 py-2 text-right font-mono text-white">{usdM(c.now_funded_usd_m, 2)}<div className="text-[10px] text-slate-500">{quarterLabel(c.now_business_date)} balance</div></td>
                <td className={cn('px-3 py-2 text-right font-mono font-semibold', c.change_usd_m > 0 ? 'text-amber-400' : 'text-sky-300')}>{c.change_usd_m > 0 ? '+' : ''}{usdM(c.change_usd_m, 2)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}

const BUSINESS_DATES = ['2026-03-31', '2025-12-31', '2025-09-30', '2025-06-30']
type Query = { kind: 'report'; id: string } | { kind: 'custom'; asOf: string; known: string }

function HistoryTab() {
  const { data: reports = [], error } = useExposureReports()
  const [query, setQuery] = useState<Query | null>(null)
  const q: Query | null = query ?? (reports[0] ? { kind: 'report', id: reports[0].report_id } : null)
  const [customAsOf, setCustomAsOf] = useState('2025-12-31')
  const [customKnown, setCustomKnown] = useState('2026-02-01')
  const rep = useReproduceReport(q?.kind === 'report' ? q.id : null)
  const custom = useAsKnown(q?.kind === 'custom' ? q.asOf : undefined, q?.kind === 'custom' ? `${q.known} 00:00:00` : null)
  const res = q?.kind === 'report' ? rep : custom
  const r = res.data
  const report = q?.kind === 'report' ? r?.report : undefined
  const net = r ? r.current.total_funded_usd_m - r.then.total_funded_usd_m : 0
  const restated = r?.changes.filter((c) => c.reason === 'Administrator restatement').length ?? 0
  const late = r ? r.changes.length - restated : 0

  return (
    <div className="space-y-5">
      <ErrorNote error={error ?? res.error} />

      {/* 1. Ask: the question, then the published reports as one-click presets. */}
      <div className="glass-card p-5">
        <h3 className="flex items-center gap-1.5 text-sm font-semibold text-white"><Clock className="h-4 w-4 text-accent-400" />What did we know, and when?</h3>
        <p className="mb-3 text-[11px] text-slate-400">Exposure for a business date as Ironshore knew it at a past moment, compared with what is known today. For audit, regulator and performance-attribution questions.</p>
        <div className="flex flex-wrap items-end gap-3 text-xs">
          <label className="flex flex-col gap-1 text-slate-400">Business date (as of)
            <select value={customAsOf} onChange={(e) => setCustomAsOf(e.target.value)} className="rounded border border-white/10 bg-surface-1 px-2 py-1 text-white">
              {BUSINESS_DATES.map((d) => <option key={d} value={d}>{quarterLabel(d)} ({d})</option>)}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-slate-400">Known on (start of day, UTC)
            <input type="date" value={customKnown} min="2025-07-01" onChange={(e) => setCustomKnown(e.target.value)} className="rounded border border-white/10 bg-surface-1 px-2 py-1 text-white" />
          </label>
          <button onClick={() => customKnown && setQuery({ kind: 'custom', asOf: customAsOf, known: customKnown })} disabled={!customKnown}
            className="rounded-md bg-accent-400/20 px-3 py-1.5 font-medium text-white hover:bg-accent-400/30 disabled:opacity-40">Run</button>
        </div>
        {reports.length > 0 && (
          <div className="mt-4 border-t border-white/5 pt-3">
            <div className="mb-2 text-[11px] text-slate-400">Or rebuild a published Investment Committee report exactly as issued</div>
            <div className="grid grid-cols-1 gap-2 md:grid-cols-3">
              {reports.map((p) => {
                const on = q?.kind === 'report' && q.id === p.report_id
                return (
                  <button key={p.report_id} onClick={() => setQuery({ kind: 'report', id: p.report_id })} aria-pressed={on}
                    className={cn('rounded-lg border p-3 text-left transition-colors', on ? 'border-accent-400/40 bg-accent-400/[0.06]' : 'border-white/5 bg-white/[0.02] hover:border-white/15')}>
                    <div className="text-xs font-semibold text-white">{p.report_name}</div>
                    <div className="mt-0.5 text-[10px] text-slate-400">As of {shortDate(p.as_of_date)} · published {dateTime(p.published_at)}</div>
                    <div className="mt-1.5 font-mono text-sm text-slate-200">{usdM(p.total_funded_usd_m, 3)}</div>
                  </button>
                )
              })}
            </div>
          </div>
        )}
      </div>

      {/* 2. Answer: one result block whose header states both dates. */}
      {res.isFetching && !r && <div className="glass-card p-5 text-xs text-slate-400">Rebuilding from source history…</div>}
      {r && (
        <section aria-live="polite" className={cn('space-y-3 transition-opacity', res.isFetching && 'opacity-60')}>
          <div className="glass-card border border-accent-400/20 p-5">
            <div className="text-[10px] font-medium uppercase tracking-wider text-slate-400">{report ? report.report_name : 'Point-in-time result'}</div>
            <h3 className="mt-1 text-lg font-semibold text-white">
              {quarterLabel(r.as_of_date)} exposure <span className="text-slate-400">as of</span> {shortDate(r.as_of_date)}
              <span className="text-slate-400">, as known on</span> {dateTime(r.known_at)}
            </h3>
            <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
              {report && (rep.data?.matches_published
                ? <Badge tone="good"><ShieldCheck className="h-3 w-3" />Matches the published report exactly</Badge>
                : <Badge tone="bad">Does not match the published figures</Badge>)}
              {r.changes.length === 0
                ? <Badge tone="good">No change since then</Badge>
                : <Badge tone="warn">{net >= 0 ? '+' : ''}{usdM(net, 3)} since then: {r.changes.length} facilit{r.changes.length === 1 ? 'y' : 'ies'} changed{restated ? `, ${restated} restated by the administrator` : ''}{late ? `, ${late} late or missing at the time` : ''}</Badge>}
              <span className="font-mono text-[10px] text-slate-500">gold.credit_exposure_as_known(DATE'{r.as_of_date}', TIMESTAMP'{r.known_at.slice(0, 19)}')</span>
            </div>
          </div>
          <div className={cn('grid grid-cols-1 gap-3', report ? 'md:grid-cols-3' : 'md:grid-cols-2')}>
            {report && <Totals title="As published" when={dateTime(report.published_at)} t={report} accent="border-white/10" note={`${report.audience}, ${report.published_by}`} />}
            <Totals title={report ? 'Rebuilt as known then' : 'As known then'} when={dateTime(r.known_at)} t={r.then} accent={report ? (rep.data?.matches_published ? 'border-emerald-400/30' : 'border-red-400/30') : 'border-white/10'} note="Latest administrator delivery received by then" />
            <Totals title="Same date, as known today" when={dateTime(r.now)} t={r.current} base={r.then} accent="border-amber-400/30" note="Includes later restatements and late deliveries" />
          </div>
          <Changes r={r} />
        </section>
      )}
    </div>
  )
}

/* ── Links to the objects behind the page ────────────────────────── */

/** One quiet row of links to the Databricks objects this page reads. Links only: nothing is read from them here. */
function ObjectLinks() {
  const items: { label: string; href: string; title?: string }[] = [
    { label: 'Metric view', href: links.table('gold', 'exposure_metrics'), title: 'gold.exposure_metrics' },
    { label: 'Point-in-time function', href: links.table('gold', 'credit_exposure_as_known'), title: 'gold.credit_exposure_as_known' },
    { label: 'Lakeflow pipeline', href: links.pipeline },
    { label: 'Lineage', href: links.lineage('gold', 'credit_exposure'), title: 'gold.credit_exposure' },
    { label: 'SQL alert: limit breach', href: links.alert('exposure_limit_breach') },
    { label: 'SQL alert: recon break', href: links.alert('exposure_recon_break') },
    { label: 'Genie One', href: links.genie },
    ...(runtimeConfig.dashboard_id ? [{ label: 'AI/BI dashboard', href: links.dashboard }] : []),
  ]
  return (
    <nav aria-label="Exposure objects in Databricks" className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px]">
      <span className="text-slate-500">Open in Databricks</span>
      {items.map(({ label, href, title }) => (
        <a key={label} href={href} title={title} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-slate-400 hover:text-white">
          {label}<ExternalLink className="h-2.5 w-2.5" />
        </a>
      ))}
    </nav>
  )
}

/* ── Main Panel ──────────────────────────────────────────────────── */

export default function ExposurePanel() {
  const [tab, setTab] = useState<Tab>('exposure')
  const [asOf, setAsOf] = useState<string | undefined>(undefined)
  const { data: summary } = useExposureSummary(asOf)
  const dates = useMemo(() => summary?.as_of_dates ?? [], [summary])
  const current = asOf ?? summary?.as_of_date

  const tabs: { id: Tab; label: string; icon: typeof Layers }[] = [
    { id: 'exposure', label: 'Exposure', icon: Layers },
    { id: 'history', label: 'As known on', icon: History },
  ]

  return (
    <div className="space-y-5 animate-fade-in">
      <ResourceRow types={['sql', 'pipeline']} />
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold text-white">Total credit exposure</h2>
          <p className="mt-1 max-w-3xl text-sm text-slate-400">
            Public and private credit in one view, by borrower and sponsor, reconciled to the loan administrator and reproducible as known on any date.
            Sources: Charles River IBOR, State Street loan administration and the EDM legal-entity master.
          </p>
        </div>
        {tab === 'exposure' && dates.length > 0 && current && (
          <label className="glass-card flex items-center gap-3 border border-accent-400/20 px-4 py-2">
            <span className="flex flex-col">
              <span className="text-[10px] font-medium uppercase tracking-wider text-slate-400">Business date (as of)</span>
              <span className="text-base font-semibold text-white">{shortDate(current)} <span className="text-slate-400">· {quarterLabel(current)}{current === summary?.as_of_dates?.[0] ? ', latest' : ''}</span></span>
            </span>
            <select aria-label="Business date" value={current} onChange={(e) => setAsOf(e.target.value)} className="rounded border border-white/10 bg-surface-1 px-2 py-1 text-xs text-white">
              {dates.map((d) => <option key={d} value={d}>{quarterLabel(d)} ({d})</option>)}
            </select>
          </label>
        )}
      </div>
      <ObjectLinks />
      <div className="flex gap-1 border-b border-white/5">
        {tabs.map(({ id, label, icon: Icon }) => (
          <button key={id} onClick={() => setTab(id)}
            className={cn('inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-semibold transition-colors', tab === id ? 'border-accent-400 text-white' : 'border-transparent text-slate-400 hover:text-slate-200')}>
            <Icon className="h-3.5 w-3.5" />{label}
          </button>
        ))}
      </div>
      {tab === 'exposure' && <ExposureTab asOf={asOf} />}
      {tab === 'history' && <HistoryTab />}
    </div>
  )
}
