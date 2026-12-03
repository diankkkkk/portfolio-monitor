interface ChartTooltipProps {
  active?: boolean
  payload?: Array<{ name: string; value: string | number; color: string }>
  label?: string | number
  formatter?: (value: number) => string
}

export default function ChartTooltip({
  active,
  payload,
  label,
  formatter = (v) => v.toLocaleString(),
}: ChartTooltipProps) {
  if (!active || !payload?.length) return null
  return (
    <div className="rounded-lg border border-white/10 bg-surface-1 px-3 py-2 shadow-xl">
      <p className="mb-1 text-xs font-medium text-slate-300">{label}</p>
      {payload.map((entry, i) => (
        <p key={i} className="text-xs" style={{ color: entry.color }}>
          {entry.name}: {formatter(Number(entry.value))}
        </p>
      ))}
    </div>
  )
}
