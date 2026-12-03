import { useMemo, useState } from 'react'
import { cn } from '@/lib/utils'
import type { Row } from './api'
import { SimChip } from './InfoTip'

function fmt(v: unknown): string {
  if (v == null) return 'n/a'
  if (typeof v === 'boolean') return v ? 'Y' : 'N'
  if (typeof v === 'number') {
    if (Math.abs(v) >= 1e6) return v.toLocaleString('en-US', { maximumFractionDigits: 0 })
    return Number.isInteger(v) ? v.toLocaleString('en-US') : v.toLocaleString('en-US', { maximumFractionDigits: 4 })
  }
  return String(v)
}

const MAX_ROWS = 500

/** Dense, sortable grid for raw feed rows. Shows the first MAX_ROWS rows of the filtered, sorted view. */
export default function DataGrid({ rows, onRowClick, hide = [], maxHeight, sim }: {
  rows: Row[]; onRowClick?: (r: Row) => void; hide?: string[]; maxHeight?: string
  /** Return true to show a SIM chip after the value of column `col` in row `r`. */
  sim?: (col: string, r: Row) => boolean
}) {
  const [sort, setSort] = useState<{ k: string; asc: boolean } | null>(null)
  const [filter, setFilter] = useState('')
  const cols = useMemo(() => (rows[0] ? Object.keys(rows[0]).filter((c) => !hide.includes(c)) : []), [rows, hide])
  const view = useMemo(() => {
    let out = rows
    if (filter) {
      const f = filter.toLowerCase()
      out = out.filter((r) => cols.some((c) => String(r[c] ?? '').toLowerCase().includes(f)))
    }
    if (sort) {
      out = [...out].sort((a, b) => {
        const x = a[sort.k], y = b[sort.k]
        if (x == null) return 1
        if (y == null) return -1
        return (x < y ? -1 : x > y ? 1 : 0) * (sort.asc ? 1 : -1)
      })
    }
    return out
  }, [rows, cols, filter, sort])
  if (!rows.length) return <div className="p-4 text-xs text-slate-500">No rows.</div>
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center justify-between px-3 py-1.5">
        <input
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="Filter rows..."
          className="h-6 w-48 rounded border border-white/10 bg-surface-0 px-2 text-[11px] text-white placeholder:text-slate-600 focus:border-accent-400/50 focus:outline-none"
        />
        <span className="font-mono text-[10px] text-slate-500">{view.length > MAX_ROWS && `first ${MAX_ROWS} of `}{view.length.toLocaleString()} rows</span>
      </div>
      <div className="min-h-0 flex-1 overflow-auto" style={maxHeight ? { maxHeight } : undefined}>
        <table className="w-full whitespace-nowrap font-mono text-[10.5px]">
          <thead className="sticky top-0 z-10 bg-surface-2">
            <tr>
              {cols.map((c) => (
                <th
                  key={c}
                  onClick={() => setSort((s) => ({ k: c, asc: s?.k === c ? !s.asc : true }))}
                  className="cursor-pointer select-none px-2 py-1 text-left font-sans text-[9px] font-semibold uppercase tracking-wider text-slate-400 hover:text-white"
                >
                  {c.replace(/_/g, ' ')}{sort?.k === c ? (sort.asc ? ' ▲' : ' ▼') : ''}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {view.slice(0, MAX_ROWS).map((r, i) => (
              <tr
                key={i}
                onClick={() => onRowClick?.(r)}
                className={cn('border-b border-white/[0.03] odd:bg-white/[0.01] hover:bg-white/[0.05]', onRowClick && r.security_id && 'cursor-pointer')}
              >
                {cols.map((c) => {
                  const v = r[c]
                  const neg = typeof v === 'number' && v < 0
                  return (
                    <td key={c} title={`${c.replace(/_/g, ' ')}: ${fmt(v)}`} className={cn('px-2 py-[3px] text-slate-300', typeof v === 'number' && 'text-right', neg && 'text-red-400', v === true && 'text-amber-300')}>
                      {fmt(v)}{sim?.(c, r) && <SimChip />}
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
