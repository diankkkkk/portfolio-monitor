import { runtimeConfig } from '@/lib/databricksLinks'
import { useState, useEffect } from 'react'
import { RefreshCw, Database, Sparkles, Moon, Sun } from 'lucide-react'
import { useQueryClient, useIsFetching } from '@tanstack/react-query'
import { useAppState } from '@/context/AppStateContext'
import { useDataFreshness } from '@/hooks/useDataQuery'
import { setTheme, useTheme } from '@/lib/theme'
import type { ViewId } from '@/types'

/** Page titles shown in the header. The chat page context in App.tsx reuses them. */
export const viewTitles: Record<ViewId, string> = {
  dashboard: 'Portfolio Overview',
  exposure: 'Total Exposure',
  covenants: 'Covenants',
  'credit-risk': 'Credit Risk',
  'vendor-feeds': 'Vendor Data Feed',
  'security-master': 'Security Master',
  documents: 'Documents',
  agent: 'Genie One',
  'agent-architecture': 'Architecture',
  platform: 'Platform & Data',
}

interface HeaderProps {
  chatOpen: boolean
  onToggleChat: () => void
  isAgentView: boolean
}

export default function Header({ chatOpen, onToggleChat, isAgentView }: HeaderProps) {
  const { activeView } = useAppState()
  const queryClient = useQueryClient()
  const isFetching = useIsFetching()
  const { data: freshness } = useDataFreshness()

  const [lastRefreshed, setLastRefreshed] = useState<Date>(new Date())
  const [relativeTime, setRelativeTime] = useState('just now')

  useEffect(() => {
    const interval = setInterval(() => {
      const seconds = Math.floor((Date.now() - lastRefreshed.getTime()) / 1000)
      if (seconds < 30) setRelativeTime('just now')
      else if (seconds < 90) setRelativeTime('1m ago')
      else setRelativeTime(`${Math.floor(seconds / 60)}m ago`)
    }, 30_000)
    return () => clearInterval(interval)
  }, [lastRefreshed])

  const handleRefresh = () => {
    setLastRefreshed(new Date())
    setRelativeTime('just now')
    queryClient.invalidateQueries()
  }

  return (
    <header className="flex items-center justify-between border-b border-white/5 bg-surface-1/50 px-6 py-3 backdrop-blur-sm">
      <div className="flex items-center gap-4">
        <h2 className="text-lg font-semibold text-white">
          {viewTitles[activeView] ?? activeView}
        </h2>
        <div className="flex items-center gap-1.5">
          <button
            onClick={handleRefresh}
            className="rounded-lg p-1.5 hover:bg-white/5"
            title="Refresh data"
          >
            <RefreshCw className={`h-3.5 w-3.5 text-slate-400 ${isFetching ? 'animate-spin' : ''}`} />
          </button>
          <span className="text-xs text-slate-400">Refreshed {relativeTime}</span>
        </div>

        {/* The quarter of the private credit gold tables: the Security Master page shows its own build and filing dates. */}
        {freshness?.latest_quarter && activeView !== 'security-master' && (
          <div className="flex items-center gap-1.5 rounded-md border border-white/5 bg-white/[0.02] px-2.5 py-1">
            <Database className="h-3 w-3 text-emerald-400" />
            <span className="text-[10px] text-slate-400">
              Gold tables: <span className="font-medium text-slate-300">{String(freshness.latest_quarter)}</span>
              {' · '}{String(freshness.company_count)} companies
            </span>
          </div>
        )}
      </div>

      <div className="flex items-center gap-3">
        <ThemeToggle />
        <button
          onClick={onToggleChat}
          disabled={isAgentView || !runtimeConfig.capabilities?.genie}
          className={`flex h-8 w-8 items-center justify-center rounded-lg transition-all duration-200 ${
            isAgentView
              ? 'bg-white/5 text-slate-600 cursor-not-allowed'
              : chatOpen
                ? 'bg-accent-400 text-white shadow-md shadow-accent-400/25'
                : 'bg-accent-400/15 text-accent-400 hover:bg-accent-400/25'
          }`}
          title={!runtimeConfig.capabilities?.genie ? 'Genie One is not configured' : isAgentView ? 'Use the Genie One tab' : 'Ask Genie One'}
        >
          <Sparkles className="h-4 w-4" />
        </button>
      </div>
    </header>
  )
}

/** Light / dark switch. The palette is the theme tokens in public/brand/ironshore-theme.css. */
function ThemeToggle() {
  const theme = useTheme()
  const next = theme === 'dark' ? 'light' : 'dark'
  const Icon = theme === 'dark' ? Sun : Moon
  return (
    <button
      onClick={() => setTheme(next)}
      className="flex h-8 w-8 items-center justify-center rounded-lg text-slate-400 transition-colors hover:bg-white/5 hover:text-white"
      title={`Switch to ${next} mode`}
      aria-label={`Switch to ${next} mode`}
    >
      <Icon className="h-4 w-4" />
    </button>
  )
}
