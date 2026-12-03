import { useInfiniteQuery } from '@tanstack/react-query'
import { AlertTriangle, Loader2, MessageSquare } from 'lucide-react'
import { CONVERSATIONS_KEY } from '@/hooks/useStreamingChat'
import { cn } from '@/lib/utils'

interface ConversationSummary {
  id: string
  title: string
  updated_at: string | null
}

interface ConversationPage {
  conversations: ConversationSummary[]
  next_page_token?: string | null
}

const UNAVAILABLE = 'Earlier conversations could not be loaded right now. Try again in a moment.'

async function fetchPage(pageToken: string | null): Promise<ConversationPage> {
  let res: Response
  try {
    res = await fetch(`/api/agent/conversations${pageToken ? `?page_token=${encodeURIComponent(pageToken)}` : ''}`)
  } catch {
    throw new Error(UNAVAILABLE) // offline or an expired session: never show the browser's own error text
  }
  const payload = await res.json().catch(() => null)
  // The server sends plain wording for the failures it knows; anything else gets the general line.
  if (!res.ok) throw new Error(typeof payload?.detail === 'string' ? payload.detail : UNAVAILABLE)
  if (!Array.isArray(payload?.conversations)) throw new Error(UNAVAILABLE)
  return payload as ConversationPage
}

/** "14:37" for today, "Nov 8" this year, "Nov 8, 2025" before that. */
function when(iso: string | null): string {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const now = new Date()
  if (date.toDateString() === now.toDateString()) {
    return date.toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit', hour12: false })
  }
  return date.toLocaleDateString('en-US', {
    month: 'short', day: 'numeric', ...(date.getFullYear() === now.getFullYear() ? {} : { year: 'numeric' }),
  })
}

interface GenieHistoryProps {
  /** Conversation open in the chat, highlighted in the list. */
  activeId: string | null
  onSelect: (conversationId: string, title: string) => void
  /** True while an answer is streaming: opening another conversation would cut it off. */
  disabled?: boolean
  /** Fetch only while the list is on screen. */
  enabled?: boolean
  className?: string
}

/**
 * The signed-in user's Genie One conversations, most recent first, read from Genie One on request.
 * The list covers every Genie One conversation of that user in this workspace, not only the ones
 * started in this app. The app stores none of it.
 */
export default function GenieHistory({ activeId, onSelect, disabled = false, enabled = true, className }: GenieHistoryProps) {
  const { data, error, isPending, isFetchingNextPage, hasNextPage, fetchNextPage } = useInfiniteQuery({
    queryKey: CONVERSATIONS_KEY,
    queryFn: ({ pageParam }) => fetchPage(pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_page_token || undefined,
    staleTime: 30_000,
    // An answer can finish while this list is off screen (the chat keeps running across pages).
    refetchOnMount: 'always',
    retry: 1,
    enabled,
  })
  const conversations = data?.pages.flatMap((page) => page.conversations) ?? []

  return (
    <div className={cn('flex min-h-0 flex-col', className)}>
      <p className="px-3 pb-2 text-[10px] leading-relaxed text-slate-500">
        Your Genie One conversations in this workspace, read from Genie One. Nothing is stored in this app.
      </p>
      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
        {isPending && enabled && (
          <div className="flex items-center gap-2 px-2 py-3 text-xs text-slate-400">
            <Loader2 className="h-3.5 w-3.5 animate-spin text-accent-400" />Loading conversations…
          </div>
        )}
        {error && (
          <div role="alert" className="mx-1 flex items-start gap-2 rounded-md border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-300">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />{error.message}
          </div>
        )}
        {!isPending && !error && conversations.length === 0 && (
          <p className="px-2 py-3 text-xs text-slate-400">No earlier conversations yet.</p>
        )}
        <ul className="space-y-0.5">
          {conversations.map((c) => (
            <li key={c.id}>
              <button
                type="button"
                onClick={() => onSelect(c.id, c.title)}
                disabled={disabled}
                aria-current={c.id === activeId ? 'true' : undefined}
                title={disabled ? 'Wait for the current answer to finish' : c.title}
                className={cn(
                  'flex w-full items-start gap-2 rounded-lg border px-2.5 py-2 text-left text-xs transition-colors disabled:cursor-not-allowed disabled:opacity-50',
                  c.id === activeId
                    ? 'border-accent-400/30 bg-accent-400/10 text-white'
                    : 'border-transparent text-slate-300 hover:bg-white/5 hover:text-white',
                )}
              >
                <MessageSquare className="mt-0.5 h-3.5 w-3.5 flex-shrink-0 text-slate-500" />
                <span className="min-w-0 flex-1">
                  <span className="line-clamp-2 break-words">{c.title}</span>
                  <span className="mt-0.5 block text-[10px] text-slate-500">{when(c.updated_at)}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
        {hasNextPage && (
          <button
            type="button"
            onClick={() => fetchNextPage()}
            disabled={isFetchingNextPage}
            className="mt-2 w-full rounded-lg border border-white/10 px-3 py-1.5 text-xs text-slate-300 hover:bg-white/5 hover:text-white disabled:opacity-50"
          >
            {isFetchingNextPage ? 'Loading…' : 'Show older conversations'}
          </button>
        )}
      </div>
    </div>
  )
}
