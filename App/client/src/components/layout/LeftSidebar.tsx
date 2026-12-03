import { useState, useRef, useCallback, useEffect } from 'react'
import {
  LayoutDashboard,
  ShieldAlert,
  Brain,
  MessageSquare,
  Network,
  Layers,
  FileText,
  Database,
  Scale,
  BookMarked,
} from 'lucide-react'
import { useAppState } from '@/context/AppStateContext'
import { getViewPath } from '@/lib/routes'
import { cn } from '@/lib/utils'
import type { ViewId } from '@/types'

const MIN_WIDTH = 200
const MAX_WIDTH = 400
const DEFAULT_WIDTH = 256 // w-64

const analyticsItems: { id: ViewId; label: string; icon: typeof LayoutDashboard }[] = [
  { id: 'dashboard', label: 'Portfolio Overview', icon: LayoutDashboard },
  { id: 'exposure', label: 'Total Exposure', icon: Scale },
  { id: 'covenants', label: 'Covenants', icon: ShieldAlert },
  { id: 'credit-risk', label: 'Credit Risk', icon: Brain },
  { id: 'vendor-feeds', label: 'Vendor Data Feed', icon: Database },
  { id: 'security-master', label: 'Security Master', icon: BookMarked },
  // Document AI is not live in this deployment (fields are prepared fixtures), so this is not an AI page.
  { id: 'documents', label: 'Documents', icon: FileText },
]

const aiItems: { id: ViewId; label: string; icon: typeof LayoutDashboard }[] = [
  { id: 'agent', label: 'Genie One', icon: MessageSquare },
]

const platformItems: { id: ViewId; label: string; icon: typeof LayoutDashboard }[] = [
  { id: 'platform', label: 'Platform & Data', icon: Layers },
  { id: 'agent-architecture', label: 'Architecture', icon: Network },
]

export default function LeftSidebar() {
  const { activeView, setActiveView } = useAppState()
  const [width, setWidth] = useState(() => {
    const saved = localStorage.getItem('ironshore_portfolio_sidebar_width')
    return saved && Number.isFinite(Number(saved)) ? Math.max(MIN_WIDTH, Math.min(MAX_WIDTH, Number(saved))) : DEFAULT_WIDTH
  })
  const isDragging = useRef(false)
  const startX = useRef(0)
  const startWidth = useRef(DEFAULT_WIDTH)

  const onMouseDown = useCallback((e: React.MouseEvent) => {
    isDragging.current = true
    startX.current = e.clientX
    startWidth.current = width
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'
  }, [width])

  useEffect(() => {
    const onMouseMove = (e: MouseEvent) => {
      if (!isDragging.current) return
      const newWidth = Math.max(MIN_WIDTH, Math.min(MAX_WIDTH, startWidth.current + (e.clientX - startX.current)))
      setWidth(newWidth)
    }
    const onMouseUp = () => {
      if (!isDragging.current) return
      isDragging.current = false
      document.body.style.cursor = ''
      document.body.style.userSelect = ''
      localStorage.setItem('ironshore_portfolio_sidebar_width', String(width))
    }
    window.addEventListener('mousemove', onMouseMove)
    window.addEventListener('mouseup', onMouseUp)
    return () => {
      window.removeEventListener('mousemove', onMouseMove)
      window.removeEventListener('mouseup', onMouseUp)
    }
  }, [width])

  return (
    <aside className="relative flex flex-col border-r border-white/5 bg-surface-1" style={{ width }}>
      <div className="flex items-center gap-3 border-b border-white/5 px-5 py-5">
        <img src="/ironshore-mark.svg" alt="" className="h-9 w-9 flex-shrink-0" />
        <div className="min-w-0">
          <h1 className="truncate font-serif text-[15px] font-bold uppercase tracking-[0.14em] text-white">Ironshore</h1>
          <p className="truncate text-[10px] font-medium uppercase tracking-[0.22em] text-polo-300">Capital Partners</p>
        </div>
      </div>

      <nav className="flex-1 space-y-1 px-3 py-4 overflow-y-auto">
        <p className="mb-2 px-3 text-[10px] font-semibold uppercase tracking-widest text-polo-400">
          Analytics
        </p>
        {analyticsItems.map(({ id, label, icon: Icon }) => (
          <a
            key={id}
            href={getViewPath(id)}
            onClick={(e) => {
              e.preventDefault()
              setActiveView(id)
            }}
            className={cn(
              'nav-item w-full',
              activeView === id
                ? 'bg-signal-500/10 text-signal-500 border border-signal-500/20'
                : 'text-polo-300 hover:bg-white/5 hover:text-white border border-transparent',
            )}
          >
            <Icon className="h-4 w-4 flex-shrink-0" />
            <span className="truncate">{label}</span>
          </a>
        ))}

        <p className="mb-2 mt-4 px-3 text-[10px] font-semibold uppercase tracking-widest text-polo-400">
          AI & Agents
        </p>
        {aiItems.map(({ id, label, icon: Icon }) => (
          <a
            key={id}
            href={getViewPath(id)}
            onClick={(e) => {
              e.preventDefault()
              setActiveView(id)
            }}
            className={cn(
              'nav-item w-full',
              activeView === id
                ? 'bg-signal-500/10 text-signal-500 border border-signal-500/20'
                : 'text-polo-300 hover:bg-white/5 hover:text-white border border-transparent',
            )}
          >
            <Icon className="h-4 w-4 flex-shrink-0" />
            <span className="truncate">{label}</span>
          </a>
        ))}

        <p className="mb-2 mt-4 px-3 text-[10px] font-semibold uppercase tracking-widest text-polo-400">
          Platform
        </p>
        {platformItems.map(({ id, label, icon: Icon }) => (
          <a
            key={id}
            href={getViewPath(id)}
            onClick={(e) => {
              e.preventDefault()
              setActiveView(id)
            }}
            className={cn(
              'nav-item w-full',
              activeView === id
                ? 'bg-signal-500/10 text-signal-500 border border-signal-500/20'
                : 'text-polo-300 hover:bg-white/5 hover:text-white border border-transparent',
            )}
          >
            <Icon className="h-4 w-4 flex-shrink-0" />
            <span className="truncate">{label}</span>
          </a>
        ))}
      </nav>

      <div className="border-t border-white/5 px-5 py-4">
        <p className="text-xs text-polo-300">Demo data · Illustrative analysis</p>
        <p className="mt-1 text-[10px] text-polo-400">Powered by Databricks</p>
      </div>

      {/* Resize handle */}
      <div
        onMouseDown={onMouseDown}
        className="absolute right-0 top-0 h-full w-1 cursor-col-resize hover:bg-accent-400/30 active:bg-accent-400/50 transition-colors z-10"
      />
    </aside>
  )
}
