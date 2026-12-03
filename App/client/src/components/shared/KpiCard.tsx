import type { ReactNode } from 'react'
import { cn } from '@/lib/utils'

interface KpiCardProps {
  title: string
  value: string
  subtitle?: string
  icon: ReactNode
  trend?: 'up' | 'down' | 'neutral'
  className?: string
}

export default function KpiCard({ title, value, subtitle, icon, trend, className }: KpiCardProps) {
  return (
    <div className={cn('glass-card-hover p-5', className)}>
      <div className="flex items-start justify-between">
        <div className="flex-1">
          <p className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
            {title}
          </p>
          <p className="mt-1.5 text-2xl font-bold text-white">{value}</p>
          {subtitle && (
            <p
              className={cn(
                'mt-1 text-xs font-medium',
                trend === 'up' && 'text-emerald-400',
                trend === 'down' && 'text-red-400',
                (!trend || trend === 'neutral') && 'text-slate-400',
              )}
            >
              {subtitle}
            </p>
          )}
        </div>
        <div className="flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-lg bg-accent-400/10 text-accent-400">
          {icon}
        </div>
      </div>
    </div>
  )
}
