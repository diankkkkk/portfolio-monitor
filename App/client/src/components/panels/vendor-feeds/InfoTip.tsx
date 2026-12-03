import { cloneElement, createContext, useCallback, useContext, useEffect, useId, useMemo, useRef, useState, type ReactElement, type ReactNode } from 'react'
import { cn } from '@/lib/utils'
import { CADENCE, type CadenceKey, PATHS, type PathKey, SOURCE_INFO } from './api'
import { clock, dayIfOld, lag, useLive } from './live'

/**
 * Hover explanations for every data point on the Vendor Data Feed page.
 * One floating layer per page: a <Tip> only attaches mouse handlers to its child, so thousands of table cells cost
 * nothing until hovered. While a tip is open its content is re-read on every render of the owning cell, so a live
 * value keeps updating inside the tooltip.
 */

interface Store {
  active: React.MutableRefObject<string | null>
  content: React.MutableRefObject<ReactNode>
  show: (id: string, content: ReactNode, x: number, y: number) => void
  move: (x: number, y: number) => void
  hide: (id: string) => void
}

const Ctx = createContext<Store | null>(null)

export function TipProvider({ children }: { children: ReactNode }) {
  const active = useRef<string | null>(null)
  const content = useRef<ReactNode>(null)
  const [pos, setPos] = useState<{ x: number; y: number } | null>(null)
  const store = useMemo<Store>(() => ({
    active, content,
    show: (id, c, x, y) => { active.current = id; content.current = c; setPos({ x, y }) },
    move: (x, y) => setPos((p) => (p && Math.abs(p.x - x) + Math.abs(p.y - y) > 6 ? { x, y } : p)),
    hide: (id) => { if (active.current === id) { active.current = null; content.current = null; setPos(null) } },
  }), [])
  return (
    <Ctx.Provider value={store}>
      {children}
      {pos && <Layer x={pos.x} y={pos.y} content={content} />}
    </Ctx.Provider>
  )
}

function Layer({ x, y, content }: { x: number; y: number; content: React.MutableRefObject<ReactNode> }) {
  useLive() // re-render with the stream so live values inside the tip refresh
  const ref = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState({ w: 320, h: 160 })
  useEffect(() => {
    const el = ref.current
    if (el && (Math.abs(el.offsetWidth - size.w) > 2 || Math.abs(el.offsetHeight - size.h) > 2)) setSize({ w: el.offsetWidth, h: el.offsetHeight })
  })
  const left = x + 14 + size.w > window.innerWidth ? Math.max(4, x - 14 - size.w) : x + 14
  const top = y + 16 + size.h > window.innerHeight ? Math.max(4, y - 10 - size.h) : y + 16
  return (
    <div ref={ref} role="tooltip" className="pointer-events-none fixed z-[1000] max-w-[360px]" style={{ left, top }}>
      {content.current}
    </div>
  )
}

/** Attach a hover explanation to one element. `content` may change on every render; the open tip follows it. */
export function Tip({ content, children }: { content: ReactNode | (() => ReactNode); children: ReactElement }) {
  const store = useContext(Ctx)
  const id = useId()
  const resolve = useCallback(() => (typeof content === 'function' ? (content as () => ReactNode)() : content), [content])
  if (store && store.active.current === id) store.content.current = resolve()
  if (!store) return children
  const p = children.props as Record<string, any>
  return cloneElement(children, {
    onMouseEnter: (e: React.MouseEvent) => { p.onMouseEnter?.(e); store.show(id, resolve(), e.clientX, e.clientY) },
    onMouseMove: (e: React.MouseEvent) => { p.onMouseMove?.(e); store.move(e.clientX, e.clientY) },
    onMouseLeave: (e: React.MouseEvent) => { p.onMouseLeave?.(e); store.hide(id) },
  } as any)
}

// ── tooltip body ────────────────────────────────────────────────────────────────────────────────────────────

export type TipRow = [string, ReactNode] | null | false | undefined | '' | 0

export function TipCard({ title, value, source, path, cadence, rows = [], note }: {
  title: string
  value?: ReactNode
  /** key into SOURCE_INFO (ICE, TRACE, MKT, GOLDEN, ...) */
  source?: string
  path?: PathKey
  cadence?: CadenceKey
  rows?: TipRow[]
  note?: ReactNode
}) {
  const s = source ? SOURCE_INFO[source] : undefined
  const p = path ? PATHS[path] : undefined
  const c = cadence ? CADENCE[cadence] : undefined
  return (
    <div className="rounded-md border border-white/10 bg-surface-1 px-2.5 py-2 text-[10.5px] leading-snug text-slate-300 shadow-2xl">
      <div className="flex items-start justify-between gap-3">
        <div className="font-semibold text-white">{title}</div>
        {value != null && <div className="font-mono font-semibold text-white">{value}</div>}
      </div>
      <dl className="mt-1 grid grid-cols-[78px_1fr] gap-x-2 gap-y-0.5">
        {s && <><dt className="text-slate-500">Source</dt><dd>{s.name} <DataTag kind={s.tag} /></dd></>}
        {(rows.filter(Boolean) as [string, ReactNode][]).map(([k, v]) => (
          <span key={k} className="contents"><dt className="text-slate-500">{k}</dt><dd className="min-w-0 break-words">{v}</dd></span>
        ))}
        {p && <><dt className="text-slate-500">Path</dt><dd>{p}</dd></>}
        {c && <><dt className="text-slate-500">Updates</dt><dd><CadenceDot k={cadence!} inline /> {c.expect}</dd></>}
      </dl>
      {(note || s?.note) && <div className="mt-1 border-t border-white/5 pt-1 text-[10px] text-slate-400">{note ?? s?.note}</div>}
    </div>
  )
}

/** Inline marker shown beside a vendor name wherever the name and price on screen are simulated. */
export function SimChip({ className }: { className?: string }) {
  return (
    <span title="Simulated feed. Not data from this vendor." className={cn('ml-1 inline-block rounded bg-slate-500/15 px-1 align-middle font-sans text-[8px] font-bold tracking-wider text-slate-400', className)}>
      SIM
    </span>
  )
}

export function DataTag({ kind }: { kind: 'PUBLIC' | 'SIM' | 'DERIVED' }) {
  return (
    <span className={cn('ml-0.5 rounded px-1 text-[8px] font-bold tracking-wider',
      kind === 'PUBLIC' ? 'bg-sky-400/15 text-sky-300' : kind === 'SIM' ? 'bg-slate-500/15 text-slate-400' : 'bg-accent-400/15 text-accent-300')}>
      {kind}
    </span>
  )
}

/** Timestamp rows for one intraday row: as of, published, committed, with the lags between them. */
export function clockRows(r: { asof?: number | null; pub?: number | null; ts?: number | null }, committedLabel = 'In Lakebase'): TipRow[] {
  const now = Date.now() / 1000
  return [
    r.asof != null && ['As of', <>{dayIfOld(r.asof)}{clock(r.asof)} ET <span className="text-slate-500">({lag(now - r.asof)} ago)</span></>],
    r.pub != null && ['Published', <>{clock(r.pub)} ET{r.asof != null && <span className="text-slate-500"> · source lag {lag(r.pub - r.asof)}</span>}</>],
    r.ts != null && [committedLabel, <>{clock(r.ts)} ET{r.pub != null && <span className="text-slate-500"> · +{Math.max(0, Math.round((r.ts - r.pub) * 1000))} ms after publish</span>}</>],
  ]
}

// ── update-frequency indicator ──────────────────────────────────────────────────────────────────────────────

/**
 * Expected update frequency. Per-second values pulse green while the stream runs; slower ones are muted so the
 * audience can tell at a glance which numbers are expected to move during a short demo.
 */
export function CadenceDot({ k, inline, className }: { k: CadenceKey; inline?: boolean; className?: string }) {
  const live = useLive()
  const c = CADENCE[k]
  const on = c.fast && live.streaming
  const badge = (
    <span className={cn('inline-flex flex-shrink-0 items-center gap-0.5 rounded px-[3px] align-middle font-mono text-[8px] font-bold leading-[12px]',
      c.fast ? (on ? 'bg-emerald-500/15 text-emerald-300' : 'bg-white/5 text-slate-500') : 'bg-white/5 text-slate-500', className)}>
      <span className="relative flex h-1.5 w-1.5">
        {on && <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-70" />}
        <span className={cn('relative inline-flex h-1.5 w-1.5 rounded-full', on ? 'bg-emerald-400' : c.fast ? 'bg-slate-500' : 'border border-slate-500')} />
      </span>
      {c.short}
    </span>
  )
  if (inline) return badge
  return (
    <Tip content={<TipCard title={`Updates ${c.label}`} rows={[['Expected', c.expect], ['Why', c.why], !c.fast && ['In a demo', 'Will not visibly move in a few minutes'], c.fast && !live.streaming && ['Now', 'Stream is off: press Go live']]} />}>
      {badge}
    </Tip>
  )
}
