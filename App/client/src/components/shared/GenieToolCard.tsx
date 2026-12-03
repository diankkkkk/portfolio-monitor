import { useState } from 'react'
import { CheckCircle2, ChevronDown, Code2, Database, History, Info, Loader2, MessagesSquare, Search, Sparkles, XCircle } from 'lucide-react'
import type { ToolEvent } from '@/types'

/** Labels for the Genie One steps surfaced by /api/agent/chat. */
const TOOL_META: Record<string, { label: string; icon: typeof Search; color: string }> = {
  search_assets: { label: 'Search data assets', icon: Search, color: 'text-purple-400' },
  search_knowledge_snippets: { label: 'Search business definitions', icon: Search, color: 'text-purple-400' },
  get_asset_info: { label: 'Read asset', icon: Info, color: 'text-sky-400' },
  execute_sql_query: { label: 'Run SQL', icon: Database, color: 'text-cyan-400' },
  ask_genie_space: { label: 'Ask Genie space', icon: MessagesSquare, color: 'text-accent-400' },
  episode_fetch: { label: 'Recall earlier answer', icon: History, color: 'text-slate-400' },
}

function describe(event: ToolEvent): string {
  const args = event.args ?? {}
  if (event.tool === 'get_asset_info' && typeof args.asset === 'string') {
    const [kind, ...rest] = args.asset.split('.')
    return kind === 'genie' ? 'Genie space' : rest.join('.')
  }
  if (event.tool === 'ask_genie_space' && typeof args.question === 'string') return args.question
  if (event.tool === 'episode_fetch') return 'from an earlier conversation'
  if (typeof args.query === 'string' && event.tool !== 'execute_sql_query') return args.query
  return ''
}

export default function GenieToolCard({ event, compact = false }: { event: ToolEvent; compact?: boolean }) {
  const [expanded, setExpanded] = useState(false)
  const meta = TOOL_META[event.tool] ?? { label: event.tool.replace(/_/g, ' '), icon: Sparkles, color: 'text-slate-400' }
  const Icon = meta.icon
  const isDone = event.status === 'done'
  const isFailed = event.status === 'failed'
  const sql = event.tool === 'execute_sql_query' && typeof event.args?.query === 'string' ? event.args.query : null
  const detail = describe(event)
  const text = compact ? 'text-[11px]' : 'text-xs'

  return (
    <div className={`rounded-lg border ${text} transition-colors duration-500 ${
      isDone ? 'border-white/5 bg-white/[0.02] text-slate-500' : 'border-white/10 bg-white/5 text-slate-300'
    }`}>
      <button
        type="button"
        disabled={!sql}
        onClick={() => setExpanded((v) => !v)}
        className={`flex w-full items-center gap-2 px-2.5 py-1.5 text-left ${sql ? 'cursor-pointer hover:bg-white/[0.03] rounded-lg' : 'cursor-default'}`}
      >
        {isFailed ? <XCircle className="h-3.5 w-3.5 flex-shrink-0 text-red-400" />
          : isDone ? <CheckCircle2 className="h-3.5 w-3.5 flex-shrink-0 text-green-400" />
          : <Loader2 className="h-3.5 w-3.5 flex-shrink-0 animate-spin text-accent-400" />}
        <Icon className={`h-3.5 w-3.5 flex-shrink-0 ${meta.color}`} />
        <span className="font-medium whitespace-nowrap">{meta.label}{isFailed ? ' · failed' : ''}</span>
        {detail && <span className="truncate text-slate-500" title={detail}>{detail}</span>}
        {sql && (
          <span className="ml-auto flex items-center gap-1 text-slate-500">
            <Code2 className="h-3 w-3" />
            <ChevronDown className={`h-3 w-3 transition-transform duration-200 ${expanded ? 'rotate-180' : ''}`} />
          </span>
        )}
      </button>
      {expanded && sql && (
        <div className="border-t border-white/5 px-2.5 py-2">
          <pre className="whitespace-pre-wrap text-[11px] leading-relaxed text-cyan-300/80 font-mono">{sql}</pre>
        </div>
      )}
    </div>
  )
}
