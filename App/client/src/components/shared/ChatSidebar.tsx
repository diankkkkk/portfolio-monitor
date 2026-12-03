import { runtimeConfig } from '@/lib/databricksLinks'
import { useCallback, useEffect, useRef, useState } from 'react'
import { MessageSquare, X, Send, Loader2, Bot, User, RotateCcw, History, AlertTriangle } from 'lucide-react'
import { useStreamingChat } from '@/hooks/useStreamingChat'
import GenieToolCard from '@/components/shared/GenieToolCard'
import GenieMarkdown from '@/components/shared/GenieMarkdown'
import GenieHistory from '@/components/shared/GenieHistory'
import GenieQuestion from '@/components/shared/GenieQuestion'
import { cn } from '@/lib/utils'

interface ChatSidebarProps {
  isOpen: boolean
  onClose: () => void
  /** "Page title: what the page shows". Genie One gets this with the first question, not the screen state. */
  pageContext: string
  /** Complete questions for this page that Genie One can answer from governed data alone. */
  prompts: string[]
}

const MIN_WIDTH = 320
const DEFAULT_WIDTH = 420
/** Part of the page that always stays visible beside the panel, so it can be closed or dragged back. */
const PAGE_STRIP = 96
const KEY_STEP = 32
/** A layout preference only. Conversations are never written to browser storage. */
const WIDTH_KEY = 'ironshore_portfolio_chat_width'

const maxWidth = () => Math.max(MIN_WIDTH, window.innerWidth - PAGE_STRIP)
const clamp = (width: number) => Math.min(maxWidth(), Math.max(MIN_WIDTH, Math.round(width)))

function savedWidth(): number {
  try {
    const saved = Number(localStorage.getItem(WIDTH_KEY))
    return Number.isFinite(saved) && saved > 0 ? clamp(saved) : DEFAULT_WIDTH
  } catch {
    return DEFAULT_WIDTH
  }
}

export default function ChatSidebar({ isOpen, onClose, pageContext, prompts }: ChatSidebarProps) {
  const [input, setInput] = useState('')
  const [width, setWidth] = useState(savedWidth)
  const [dragging, setDragging] = useState(false)
  /** Read by the pointer handlers, which can fire before the render that follows pointerdown. */
  const draggingRef = useRef(false)
  const [handleActive, setHandleActive] = useState(false)
  const [showHistory, setShowHistory] = useState(false)
  const panelRef = useRef<HTMLDivElement>(null)
  const messagesEndRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  const resize = useCallback((next: number, save = false) => {
    const clamped = clamp(next)
    setWidth(clamped)
    if (save) {
      try { localStorage.setItem(WIDTH_KEY, String(clamped)) } catch { /* storage unavailable */ }
    }
  }, [])

  // Keep the panel inside the window when the window gets narrower.
  useEffect(() => {
    const onWindowResize = () => setWidth((current) => clamp(current))
    window.addEventListener('resize', onWindowResize)
    return () => window.removeEventListener('resize', onWindowResize)
  }, [])

  // No text selection and one cursor for the whole window while the edge is being dragged.
  useEffect(() => {
    if (!dragging) return
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'
    return () => {
      document.body.style.cursor = ''
      document.body.style.userSelect = ''
    }
  }, [dragging])

  // Focus must not stay on a control inside the panel once it is hidden.
  const close = useCallback(() => {
    const focused = document.activeElement
    if (focused instanceof HTMLElement && panelRef.current?.contains(focused)) focused.blur()
    onClose()
  }, [onClose])

  useEffect(() => {
    if (!isOpen) return
    const onKeyDown = (e: KeyboardEvent) => { if (e.key === 'Escape') close() }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [isOpen, close])

  const available = runtimeConfig.capabilities?.genie !== false
  const {
    messages, conversationId, title, isLoading, isRestoring, notice, liveToolEvents, streamingContent, statusText,
    sendMessage, reset, loadConversation,
  } = useStreamingChat({ chatId: 'sidebar', pageContext })

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, liveToolEvents, streamingContent])

  useEffect(() => {
    if (isOpen && !showHistory) inputRef.current?.focus()
  }, [isOpen, showHistory])

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    if (!input.trim()) return
    sendMessage(input)
    setInput('')
  }

  /** Ends a drag. A cancelled drag has no reliable pointer position, so it keeps the width it reached. */
  const endDrag = (finalWidth: number) => {
    if (!draggingRef.current) return
    draggingRef.current = false
    setDragging(false)
    resize(finalWidth, true)
  }

  const onHandleKeyDown = (e: React.KeyboardEvent) => {
    const next = e.key === 'ArrowLeft' ? width + KEY_STEP
      : e.key === 'ArrowRight' ? width - KEY_STEP
      : e.key === 'Home' ? maxWidth()
      : e.key === 'End' ? MIN_WIDTH
      : null
    if (next == null) return
    e.preventDefault()
    resize(next, true)
  }

  return (
    <>
      {/* Backdrop */}
      {isOpen && (
        <div className="fixed inset-0 z-40 bg-black/10" onClick={close} />
      )}

      {/* Sidebar panel. Hidden from the keyboard and from screen readers while closed. */}
      <div
        ref={panelRef}
        style={{ width: `${width}px` }}
        aria-hidden={!isOpen}
        className={cn(
          'fixed right-0 top-0 z-50 flex h-full flex-col border-l border-white/10 bg-surface-1 shadow-2xl duration-300 ease-out',
          // Visible at once on open, so the question box can take focus; hidden only after the slide-out ends.
          isOpen ? 'visible translate-x-0 transition-transform' : 'invisible translate-x-full transition-[transform,visibility]',
        )}
      >
        {/* Resize handle: drag, or focus it and use the arrow keys. Double-click returns to the default width. */}
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize the Genie One panel"
          aria-valuemin={MIN_WIDTH}
          aria-valuemax={maxWidth()}
          aria-valuenow={width}
          tabIndex={0}
          title="Drag to resize. Double-click to reset."
          onPointerDown={(e) => {
            if (e.button !== 0) return
            e.preventDefault()
            e.currentTarget.setPointerCapture(e.pointerId)
            draggingRef.current = true
            setDragging(true)
          }}
          onPointerMove={(e) => { if (draggingRef.current) resize(window.innerWidth - e.clientX) }}
          onPointerUp={(e) => endDrag(window.innerWidth - e.clientX)}
          onPointerCancel={() => endDrag(width)}
          onLostPointerCapture={() => endDrag(width)}
          onDoubleClick={() => resize(DEFAULT_WIDTH, true)}
          onKeyDown={onHandleKeyDown}
          onPointerEnter={() => setHandleActive(true)}
          onPointerLeave={() => setHandleActive(false)}
          onFocus={() => setHandleActive(true)}
          onBlur={() => setHandleActive(false)}
          className="absolute left-0 top-0 z-10 flex h-full w-3 -translate-x-1/2 cursor-col-resize touch-none items-center justify-center focus:outline-none"
        >
          <span className={cn('h-14 w-1 rounded-full transition-colors', dragging || handleActive ? 'bg-accent-400' : 'bg-slate-400')} />
        </div>
        {/* Header */}
        <div className="flex items-center justify-between gap-2 border-b border-white/10 px-4 py-3">
          <div className="flex min-w-0 items-center gap-2.5">
            <div className="flex h-7 w-7 flex-shrink-0 items-center justify-center rounded-lg bg-accent-400/15">
              <MessageSquare className="h-3.5 w-3.5 text-accent-400" />
            </div>
            <div className="min-w-0">
              <h3 className="text-sm font-semibold text-white">Genie One</h3>
              <p className="truncate text-[10px] text-slate-500" title={title ?? pageContext}>
                {title ?? `Viewing ${pageContext}`}
              </p>
            </div>
          </div>
          <div className="flex flex-shrink-0 items-center gap-1">
            {messages.length > 0 && !showHistory && (
              <button
                onClick={reset}
                className="rounded-md p-1.5 text-slate-400 hover:bg-white/5 hover:text-white transition-colors"
                title="New conversation"
                aria-label="New conversation"
              >
                <RotateCcw className="h-3.5 w-3.5" />
              </button>
            )}
            <button
              onClick={() => setShowHistory((shown) => !shown)}
              disabled={!available}
              aria-pressed={showHistory}
              className={cn(
                'rounded-md p-1.5 transition-colors disabled:cursor-not-allowed disabled:opacity-50',
                showHistory ? 'bg-accent-400/15 text-accent-400' : 'text-slate-400 hover:bg-white/5 hover:text-white',
              )}
              title={showHistory ? 'Back to the conversation' : 'Earlier conversations'}
              aria-label="Earlier conversations"
            >
              <History className="h-3.5 w-3.5" />
            </button>
            <button
              onClick={close}
              className="rounded-md p-1.5 text-slate-400 hover:bg-white/5 hover:text-white transition-colors"
              title="Close"
              aria-label="Close Genie One"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {showHistory ? (
          <GenieHistory
            className="flex-1 pt-3"
            activeId={conversationId}
            disabled={isLoading}
            enabled={isOpen}
            onSelect={(id, conversationTitle) => {
              loadConversation(id, conversationTitle)
              setShowHistory(false)
            }}
          />
        ) : (
        <>
        {/* Messages */}
        <div className="flex-1 overflow-y-auto p-3 space-y-3">
          {notice && (
            <div role="alert" className="flex items-start gap-2 rounded-md border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-300">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />{notice}
            </div>
          )}

          {isRestoring && (
            <div className="flex h-full items-center justify-center gap-2 text-xs text-slate-400">
              <Loader2 className="h-3.5 w-3.5 animate-spin text-accent-400" />Opening conversation…
            </div>
          )}

          {messages.length === 0 && !isLoading && !isRestoring && (
            <div className="flex flex-col items-center justify-center h-full space-y-4 px-4">
              <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-accent-400/10">
                <Bot className="h-6 w-6 text-accent-400" />
              </div>
              <div className="text-center">
                <p className="text-sm font-medium text-white">Ask Genie One</p>
                <p className="mt-1 text-xs text-slate-400">
                  Genie One answers from the Genie spaces, metric views and tables you are granted.
                  It is told which page you are on, not what is on screen, so ask a complete question.
                </p>
              </div>
              <div className="flex flex-col gap-1.5 w-full">
                {prompts.map((q, i) => (
                  <button
                    key={i}
                    onClick={() => {
                      sendMessage(q)
                    }}
                    disabled={!available}
                    className="rounded-lg border border-white/10 bg-white/5 px-3 py-2 text-xs text-slate-300 hover:bg-white/10 hover:text-white transition-colors text-left disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    {q}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((msg, i) => (
            <div key={i} className={`flex gap-2 ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}>
              {msg.role === 'assistant' && (
                <div className="flex h-6 w-6 flex-shrink-0 items-center justify-center rounded-md bg-accent-400/10">
                  <Bot className="h-3 w-3 text-accent-400" />
                </div>
              )}
              <div
                className={`min-w-0 max-w-[85%] rounded-lg px-3 py-2 text-xs ${
                  msg.role === 'user' ? 'bg-accent-400/20 text-white' : 'bg-surface-2 text-slate-200'
                }`}
              >
                {msg.role === 'assistant' && msg.toolEvents && msg.toolEvents.length > 0 && (
                  <div className="mb-2 flex flex-col gap-1">
                    {msg.toolEvents.map((te, j) => (
                      <GenieToolCard key={j} event={te} compact />
                    ))}
                  </div>
                )}
                {msg.role === 'user' ? (
                  <GenieQuestion message={msg} />
                ) : (
                  <GenieMarkdown content={msg.content} className="text-xs" />
                )}
              </div>
              {msg.role === 'user' && (
                <div className="flex h-6 w-6 flex-shrink-0 items-center justify-center rounded-md bg-accent-400">
                  <User className="h-3 w-3 text-white" />
                </div>
              )}
            </div>
          ))}

          {/* Live streaming */}
          {isLoading && (
            <div className="flex gap-2 justify-start">
              <div className="flex h-6 w-6 flex-shrink-0 items-center justify-center rounded-md bg-accent-400/10">
                <Bot className="h-3 w-3 text-accent-400" />
              </div>
              <div className="min-w-0 max-w-[85%] rounded-lg bg-surface-2 px-3 py-2 text-xs text-slate-200">
                {liveToolEvents.length > 0 && (
                  <div className="mb-2 flex flex-col gap-1">
                    {liveToolEvents.map((te, j) => (
                      <GenieToolCard key={j} event={te} compact />
                    ))}
                  </div>
                )}
                {streamingContent ? (
                  <GenieMarkdown content={streamingContent} className="text-xs" />
                ) : (
                  <div className="flex items-center gap-1.5">
                    <Loader2 className="h-3 w-3 animate-spin text-accent-400" />
                    <span className="text-[11px] text-slate-400">
                      {statusText || (liveToolEvents.some((e) => e.status === 'calling') ? 'Genie One is working…' : 'Thinking…')}
                    </span>
                  </div>
                )}
              </div>
            </div>
          )}

          <div ref={messagesEndRef} />
        </div>

        {!available && <p className="px-4 py-2 text-xs text-amber-300">Genie One is not configured in this deployment.</p>}
        {/* Input */}
        <form onSubmit={handleSubmit} className="border-t border-white/10 p-3">
          <div className="flex gap-2">
            <input
              ref={inputRef}
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={conversationId ? 'Ask a follow-up...' : 'Ask a question...'}
              aria-label="Question for Genie One"
              className="flex-1 rounded-lg border border-white/10 bg-white/5 px-3 py-2 text-xs text-white placeholder-slate-500 focus:border-accent-400 focus:outline-none focus:ring-1 focus:ring-accent-400"
              disabled={isLoading || isRestoring || !available}
            />
            <button
              type="submit"
              aria-label="Send question to Genie One"
              disabled={!input.trim() || isLoading || isRestoring || !available}
              className="flex items-center justify-center rounded-lg bg-accent-400 px-3 text-white hover:bg-accent-500 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              <Send className="h-3.5 w-3.5" />
            </button>
          </div>
        </form>
        </>
        )}
      </div>
    </>
  )
}
