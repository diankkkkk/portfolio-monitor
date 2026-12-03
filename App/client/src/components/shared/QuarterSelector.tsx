import { Calendar } from 'lucide-react'
import { useDataFreshness } from '@/hooks/useDataQuery'

function quarterEnd(q: string) {
  const m = q.match(/^Q([1-4]) (\d{4})$/)
  if (!m) return null
  const d = new Date(Date.UTC(Number(m[2]), Number(m[1]) * 3, 0))
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' })
}

function reportingQuarters(latest: string) {
  const match = latest.match(/^Q([1-4]) (\d{4})$/)
  const end = match ? Number(match[2]) * 4 + Number(match[1]) - 1 : 2026 * 4
  return Array.from({ length: 16 }, (_, index) => {
    const period = end - index
    return `Q${period % 4 + 1} ${Math.floor(period / 4)}`
  })
}

export default function QuarterSelector({
  value,
  onChange,
}: {
  value: string
  onChange: (q: string) => void
}) {
  const { data: freshness } = useDataFreshness()
  const quarters = reportingQuarters(freshness?.latest_quarter ?? 'Q1 2026')
  const end = quarterEnd(value)
  return (
    <label className="glass-card inline-flex shrink-0 items-center gap-3 border border-accent-400/20 px-4 py-2">
      <Calendar className="h-4 w-4 text-accent-400" />
      <span className="flex flex-col">
        <span className="text-[10px] font-medium uppercase tracking-wider text-slate-400">As of</span>
        <span className="whitespace-nowrap text-sm font-semibold text-white">{value}{end && <span className="font-normal text-slate-400"> · quarter ended {end}</span>}</span>
      </span>
      <select
        aria-label="As of quarter"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="cursor-pointer rounded border border-white/10 bg-surface-1 px-2 py-1 text-xs text-white"
      >
        {quarters.map((q) => (
          <option key={q} value={q} className="bg-surface-2 text-slate-200">
            {q}
          </option>
        ))}
      </select>
    </label>
  )
}
