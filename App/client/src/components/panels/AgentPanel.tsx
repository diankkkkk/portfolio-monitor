import { runtimeConfig } from '@/lib/databricksLinks'
import { useState, useRef, useEffect } from 'react'
import { Send, Loader2, Bot, User, RotateCcw, History, AlertTriangle } from 'lucide-react'
import { ResourceRow } from '@/components/shared/ResourceBadge'
import { useStreamingChat } from '@/hooks/useStreamingChat'
import GenieToolCard from '@/components/shared/GenieToolCard'
import GenieMarkdown from '@/components/shared/GenieMarkdown'
import GenieHistory from '@/components/shared/GenieHistory'
import GenieQuestion from '@/components/shared/GenieQuestion'
import { cn } from '@/lib/utils'

const SUGGESTED_PROMPTS = [
  'How many covenant tests and how many companies are in breach in Q1 2026?',
  'Which companies have the highest credit risk score in Q1 2026, and why?',
  'Show Redfield Industrial Services revenue, EBITDA, leverage and covenant headroom for Q1 2026.',
  'Compare Aldermoor Turbine Services interest coverage between Q4 2025 and Q1 2026.',
  'Show Westbrook Power Components revenue, EBITDA and leverage by quarter.',
  'What are the key themes from Q1 2026 management commentary?',
]

export default function AgentPanel() {
  const [input, setInput] = useState('')
  const [showHistory, setShowHistory] = useState(true)
  const available = runtimeConfig.capabilities?.genie !== false
  const messagesEndRef = useRef<HTMLDivElement>(null)

  const {
    messages, conversationId, title, isLoading, isRestoring, notice, liveToolEvents, streamingContent, statusText,
    sendMessage, reset, loadConversation,
  } = useStreamingChat({ chatId: 'genie-one-page', pageContext: 'Genie One' })
  const questions = messages.filter((m) => m.role === 'user').length

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, liveToolEvents, streamingContent])

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    if (!input.trim()) return
    sendMessage(input)
    setInput('')
  }

  return (
    <div className="flex h-full flex-col space-y-4 animate-fade-in">
      <ResourceRow types={['genie']} />

      <div className="flex min-h-0 flex-1 gap-4">
      {/* Earlier conversations, read from Genie One for the signed-in user */}
      {showHistory && available && (
        <aside aria-label="Earlier conversations" className="glass-card flex w-64 flex-shrink-0 flex-col overflow-hidden">
          <h3 className="flex items-center gap-1.5 px-3 pb-1 pt-3 text-xs font-semibold text-white">
            <History className="h-3.5 w-3.5 text-accent-400" />Earlier conversations
          </h3>
          <GenieHistory className="flex-1" activeId={conversationId} disabled={isLoading} onSelect={loadConversation} />
        </aside>
      )}

      {/* Chat Area */}
      <div className="glass-card flex min-w-0 flex-1 flex-col overflow-hidden">
        {/* Chat Header */}
        <div className="flex items-center justify-between gap-3 border-b border-white/5 px-5 py-2.5">
          <span className="min-w-0 truncate text-xs font-medium text-slate-400" title={title ?? undefined}>
            {title && <span className="text-white">{title} · </span>}
            {questions === 0 ? 'New conversation' : `${questions} question${questions === 1 ? '' : 's'}`}
          </span>
          <div className="flex flex-shrink-0 items-center gap-1">
            <button
              onClick={() => setShowHistory((shown) => !shown)}
              disabled={!available}
              aria-pressed={showHistory}
              className={cn(
                'flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs transition-colors disabled:cursor-not-allowed disabled:opacity-50',
                showHistory ? 'bg-accent-400/15 text-accent-400' : 'text-slate-400 hover:bg-white/5 hover:text-white',
              )}
            >
              <History className="h-3 w-3" />
              Earlier conversations
            </button>
            {messages.length > 0 && (
              <button
                onClick={reset}
                className="flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs text-slate-400 hover:bg-white/5 hover:text-white transition-colors"
              >
                <RotateCcw className="h-3 w-3" />
                New conversation
              </button>
            )}
          </div>
        </div>

        {/* Messages */}
        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          {notice && (
            <div role="alert" className="flex items-start gap-2 rounded-md border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-300">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />{notice}
            </div>
          )}

          {isRestoring && (
            <div className="flex h-full items-center justify-center gap-2 text-sm text-slate-400">
              <Loader2 className="h-4 w-4 animate-spin text-accent-400" />Opening conversation…
            </div>
          )}

          {messages.length === 0 && !isLoading && !isRestoring && (
            <div className="flex flex-col items-center justify-center h-full space-y-6">
              <div className="flex h-16 w-16 items-center justify-center rounded-2xl bg-accent-400/10">
                <Bot className="h-8 w-8 text-accent-400" />
              </div>
              <div className="text-center">
                <h3 className="text-lg font-semibold text-white">Genie One</h3>
                <p className="mt-1 text-sm text-slate-400">
                  Genie One answers from the Genie spaces, metric views and tables you are granted.
                  <br />
                  {available ? 'Answers run with your own Unity Catalog permissions. Expand Run SQL to see the exact query.' : 'Genie One is not configured. Portfolio analytics and source documents remain available in the other tabs.'}
                </p>
              </div>
              <div className="flex flex-wrap justify-center gap-2 max-w-2xl">
                {SUGGESTED_PROMPTS.map((prompt, i) => (
                  <button
                    key={i}
                    onClick={() => sendMessage(prompt)}
                    disabled={!available}
                    className="rounded-lg border border-white/10 bg-white/5 px-3 py-2 text-xs text-slate-300 hover:bg-white/10 hover:text-white transition-colors text-left disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    {prompt}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((msg, i) => (
            <div key={i} className={`flex gap-3 ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}>
              {msg.role === 'assistant' && (
                <div className="flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-lg bg-accent-400/10">
                  <Bot className="h-4 w-4 text-accent-400" />
                </div>
              )}
              <div
                className={`min-w-0 max-w-[75%] rounded-xl px-4 py-3 text-sm ${
                  msg.role === 'user'
                    ? 'bg-accent-400/20 text-white'
                    : 'bg-surface-2 text-slate-200'
                }`}
              >
                {msg.role === 'assistant' && msg.toolEvents && msg.toolEvents.length > 0 && (
                  <div className="mb-3 flex flex-col gap-1.5">
                    {msg.toolEvents.map((te, j) => (
                      <GenieToolCard key={j} event={te} />
                    ))}
                  </div>
                )}
                {msg.role === 'user' ? (
                  <GenieQuestion message={msg} />
                ) : (
                  <GenieMarkdown content={msg.content} className="text-sm" />
                )}
              </div>
              {msg.role === 'user' && (
                <div className="flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-lg bg-accent-400">
                  <User className="h-4 w-4 text-white" />
                </div>
              )}
            </div>
          ))}

          {/* Live streaming area */}
          {isLoading && (
            <div className="flex gap-3 justify-start">
              <div className="flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-lg bg-accent-400/10">
                <Bot className="h-4 w-4 text-accent-400" />
              </div>
              <div className="min-w-0 max-w-[75%] rounded-xl bg-surface-2 px-4 py-3 text-sm text-slate-200">
                {liveToolEvents.length > 0 && (
                  <div className="mb-3 flex flex-col gap-1.5">
                    {liveToolEvents.map((te, j) => (
                      <GenieToolCard key={j} event={te} />
                    ))}
                  </div>
                )}
                {streamingContent ? (
                  <GenieMarkdown content={streamingContent} className="text-sm" />
                ) : (
                  <div className="flex items-center gap-2">
                    <Loader2 className="h-4 w-4 animate-spin text-accent-400" />
                    <span className="text-xs text-slate-400">
                      {statusText || (liveToolEvents.some((e) => e.status === 'calling') ? 'Genie One is working…' : 'Thinking…')}
                    </span>
                  </div>
                )}
              </div>
            </div>
          )}

          <div ref={messagesEndRef} />
        </div>

        {/* Input */}
        <form onSubmit={handleSubmit} className="border-t border-white/5 p-4">
          <div className="flex gap-3">
            <input
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={conversationId ? 'Ask a follow-up...' : 'Ask about portfolio companies, covenants, risk...'}
              aria-label="Question for Genie One"
              className="flex-1 rounded-xl border border-white/10 bg-white/5 px-4 py-3 text-sm text-white placeholder-slate-500 focus:border-accent-400 focus:outline-none focus:ring-1 focus:ring-accent-400"
              disabled={isLoading || isRestoring || !available}
            />
            <button
              type="submit"
              aria-label="Send question to Genie One"
              disabled={!input.trim() || isLoading || isRestoring || !available}
              className="flex items-center justify-center rounded-xl bg-accent-400 px-4 text-white hover:bg-accent-500 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              <Send className="h-4 w-4" />
            </button>
          </div>
        </form>
      </div>
      </div>
    </div>
  )
}
