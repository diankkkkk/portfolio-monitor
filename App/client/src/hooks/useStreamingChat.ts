import { useCallback, useEffect, useRef, useSyncExternalStore } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import type { ChatMessage, ToolEvent } from '@/types'

interface UseStreamingChatOptions {
  /** Names the chat ("sidebar", "genie-one-page"). Its state outlives the component that shows it. */
  chatId: string
  /** Page the user is on; sent with the first question of a conversation only. */
  pageContext?: string
}

interface ChatState {
  messages: ChatMessage[]
  /** Genie One conversation the next question continues; null starts a new one. */
  conversationId: string | null
  /** Title of a reopened conversation, as Genie One lists it. */
  title: string | null
  isLoading: boolean
  /** An earlier conversation is being read back from Genie One. */
  isRestoring: boolean
  /** Plain wording when an earlier conversation could not be opened. */
  notice: string
  liveToolEvents: ToolEvent[]
  streamingContent: string
  statusText: string
}

const EMPTY: ChatState = {
  messages: [], conversationId: null, title: null, isLoading: false, isRestoring: false, notice: '',
  liveToolEvents: [], streamingContent: '', statusText: '',
}

/**
 * Chats live in this module for the life of the browser tab, so an answer keeps streaming while
 * the user is on another page. Answers can contain governed data (the signed-in user's own grants
 * apply), so no question or answer text is written to localStorage or sessionStorage. Earlier
 * conversations are read back from Genie One on request (/api/agent/conversations), never from the browser.
 *
 * Genie One keeps answering when the browser disconnects. While an answer runs, only its conversation
 * and response ids are kept in sessionStorage, so a page reload or a dropped stream reopens the
 * conversation and waits for that answer instead of losing it.
 */
const chats = new Map<string, ChatState>()
const listeners = new Map<string, Set<() => void>>()
/** The request that currently owns a chat. A request that is no longer the owner stops writing. */
const owners = new Map<string, AbortController>()

/**
 * Questions asked in this tab, by conversation. Genie One can return a reopened conversation's
 * answers without its questions; the ones asked here are filled back in. In memory only.
 */
const askedHere = new Map<string, (string | null)[]>()

function rememberQuestions(conversationId: string | null, messages: ChatMessage[]) {
  if (!conversationId) return
  const known = askedHere.get(conversationId) ?? []
  const questions = messages.filter((m) => m.role === 'user')
  askedHere.set(conversationId, questions.map((q, i) => (q.unavailable ? known[i] ?? null : q.content)))
}

function withRememberedQuestions(conversationId: string, messages: ChatMessage[]): ChatMessage[] {
  const known = askedHere.get(conversationId)
  if (!known) return messages
  let question = -1
  return messages.map((m) => {
    if (m.role !== 'user') return m
    question += 1
    const text = known[question]
    return m.unavailable && text ? { role: 'user', content: text } : m
  })
}

/** Query key of the conversation list; refreshed when an answer finishes. */
export const CONVERSATIONS_KEY = ['genie-conversations'] as const

// Earlier builds saved chat history under these keys; remove what they left behind.
try {
  for (const key of ['ironshore_portfolio_agent_chat_history', 'ironshore_portfolio_sidebar_chat']) localStorage.removeItem(key)
} catch { /* storage unavailable */ }

const read = (chatId: string): ChatState => chats.get(chatId) ?? EMPTY
const isAbort = (err: unknown) => err instanceof DOMException && err.name === 'AbortError'

/** Answers still running, by chat: ids only. Cleared when the answer is shown or the chat moves on. */
interface Pending { conversationId: string; responseId: string }
const PENDING_KEY = 'ironshore_genie_pending'
const ID = /^[\w-]{1,128}$/

function pendingAll(): Record<string, Pending> {
  try {
    const parsed = JSON.parse(sessionStorage.getItem(PENDING_KEY) ?? '{}')
    return parsed && typeof parsed === 'object' ? parsed : {}
  } catch { return {} }
}

function setPending(chatId: string, value: Pending | null) {
  try {
    const all = pendingAll()
    if (value) all[chatId] = value
    else delete all[chatId]
    if (Object.keys(all).length > 0) sessionStorage.setItem(PENDING_KEY, JSON.stringify(all))
    else sessionStorage.removeItem(PENDING_KEY)
  } catch { /* storage unavailable: a reload then loses the running answer, as before */ }
}

const POLL_MS = 3000
const POLL_LIMIT_MS = 10 * 60 * 1000
const POLL_ERRORS = 5
const MSG_STILL_RUNNING = 'Genie One is still answering…'
const MSG_LOST = 'Genie One did not return this answer. Open the conversation again in a moment, or ask again.'

const sleep = (ms: number, signal: AbortSignal) => new Promise<void>((resolve, reject) => {
  const timer = setTimeout(resolve, ms)
  signal.addEventListener('abort', () => { clearTimeout(timer); reject(new DOMException('Aborted', 'AbortError')) }, { once: true })
})

/**
 * Waits for an answer whose stream was cut, by reading it from Genie One until it is no longer running.
 * Never asks again: a new POST would start a second answer. Throws AbortError when the chat moves on.
 */
async function awaitAnswer({ conversationId, responseId }: Pending, signal: AbortSignal): Promise<string> {
  const url = `/api/agent/conversations/${encodeURIComponent(conversationId)}/responses/${encodeURIComponent(responseId)}`
  const deadline = Date.now() + POLL_LIMIT_MS
  let errors = 0
  while (Date.now() < deadline) {
    try {
      const resp = await fetch(url, { signal, cache: 'no-store' })
      const payload = await resp.json().catch(() => null)
      if (resp.ok && payload?.status && payload.status !== 'in_progress') {
        return typeof payload.answer === 'string' && payload.answer
          ? payload.answer
          : `_${typeof payload.message === 'string' ? payload.message : MSG_LOST}_`
      }
      if (resp.ok) errors = 0
      else if (resp.status === 401 || resp.status === 403 || resp.status === 404) {
        return `_${String(payload?.detail ?? MSG_LOST)}_`
      } else errors += 1
    } catch (err: unknown) {
      if (isAbort(err)) throw err
      errors += 1
    }
    if (errors >= POLL_ERRORS) return `_${MSG_LOST}_`
    await sleep(POLL_MS, signal)
  }
  return `_${MSG_LOST}_`
}

function write(chatId: string, patch: Partial<ChatState>) {
  chats.set(chatId, { ...read(chatId), ...patch })
  listeners.get(chatId)?.forEach((notify) => notify())
}

function subscribe(chatId: string, notify: () => void) {
  const set = listeners.get(chatId) ?? new Set()
  listeners.set(chatId, set)
  set.add(notify)
  return () => { set.delete(notify) }
}

/** Takes over a chat: whatever request was running for it is cancelled and stops writing. */
function own(chatId: string): { controller: AbortController; live: () => boolean } {
  owners.get(chatId)?.abort()
  const controller = new AbortController()
  owners.set(chatId, controller)
  return { controller, live: () => owners.get(chatId) === controller }
}

/** Plain wording for a request the server rejected. The detail stays in the server log. */
function rejected(status: number): string {
  if (status === 401 || status === 403) return 'Genie One needs your sign-in. Reload the app, accept the consent prompt and ask again.'
  if (status === 422) return 'That question could not be sent. Edit it and ask again.'
  if (status === 503) return 'Genie One is not configured in this deployment.'
  return 'Genie One is not available right now. Ask again in a moment.'
}

async function send(chatId: string, text: string, pageContext?: string) {
  const question = text.trim()
  const before = read(chatId)
  if (!question || before.isLoading || before.isRestoring) return

  const { controller, live } = own(chatId)
  const asked = [...before.messages, { role: 'user', content: question } as ChatMessage]
  write(chatId, { messages: asked, isLoading: true, notice: '', liveToolEvents: [], streamingContent: '', statusText: '' })

  const toolEvents: ToolEvent[] = []
  let pending: Pending | null = null
  let answer = ''
  let errorText = ''
  let keepConversation = false
  const finish = (content: string) => {
    if (!live()) return
    write(chatId, {
      messages: [...asked, { role: 'assistant', content, toolEvents: toolEvents.length > 0 ? toolEvents : undefined }],
    })
  }

  const isFollowUp = Boolean(before.conversationId)
  const body = {
    question: !isFollowUp && pageContext
      ? `${question}\n\n(Asked from this page of the Ironshore Portfolio Monitor app: ${pageContext}.)`
      : question,
    conversation_id: before.conversationId ?? undefined,
  }

  try {
    const resp = await fetch('/api/agent/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: controller.signal,
    })
    if (!resp.ok || !resp.body) {
      if (isFollowUp && live()) write(chatId, { conversationId: null }) // stale or rejected conversation id
      console.warn('Genie One request was rejected with status', resp.status)
      finish(rejected(resp.status))
      return
    }

    const reader = resp.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    const markDone = (id?: string, preview?: string) => {
      const i = toolEvents.findIndex((t) => t.id === id && t.status === 'calling')
      if (i >= 0) toolEvents[i] = { ...toolEvents[i], status: 'done', result_preview: preview }
    }

    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      if (!live()) return
      buffer += decoder.decode(value, { stream: true })
      let idx: number
      while ((idx = buffer.indexOf('\n\n')) >= 0) {
        const block = buffer.slice(0, idx)
        buffer = buffer.slice(idx + 2)
        for (const line of block.split('\n')) {
          if (!line.startsWith('data: ')) continue
          const data = line.slice(6).trim()
          if (data === '[DONE]') continue
          let event: any
          try { event = JSON.parse(data) } catch { continue }
          switch (event.__event__) {
            case 'conversation':
              write(chatId, { conversationId: event.conversation_id })
              if (typeof event.response_id === 'string' && ID.test(event.response_id) && ID.test(event.conversation_id)) {
                pending = { conversationId: event.conversation_id, responseId: event.response_id }
                setPending(chatId, pending)
              }
              break
            case 'status':
              write(chatId, { statusText: event.content })
              break
            case 'tool_call':
              toolEvents.push({ id: event.id, tool: event.tool, status: 'calling', args: event.args })
              write(chatId, { liveToolEvents: [...toolEvents] })
              break
            case 'tool_result':
              markDone(event.id, event.result_preview)
              write(chatId, { liveToolEvents: [...toolEvents] })
              break
            case 'answer':
              answer = event.content // full answer; replace, do not append
              write(chatId, { streamingContent: answer })
              break
            case 'error':
              // The server sends plain wording only; the upstream detail is in its log.
              errorText = typeof event.message === 'string' ? event.message : 'Genie One could not answer right now. Ask again in a moment.'
              keepConversation = event.keep_conversation === true
              for (const t of toolEvents) if (t.status === 'calling') t.status = 'failed'
              write(chatId, { liveToolEvents: [...toolEvents] })
              break
          }
        }
      }
    }
    if (!live()) return
    // The stream closed without an answer or an error (a proxy cut it cleanly): treat it as a drop.
    if (!answer && !errorText && pending) throw new TypeError('Genie One stream closed before the answer')
    for (const t of toolEvents) if (t.status === 'calling') t.status = 'done'
    if (errorText && !answer && isFollowUp && !keepConversation) write(chatId, { conversationId: null })
    finish([answer, errorText && `_${errorText}_`].filter(Boolean).join('\n\n') || 'Genie One returned no answer.')
  } catch (err: unknown) {
    if (isAbort(err)) return
    console.warn('Genie One stream ended early', err)
    if (pending && live()) {
      // The answer is still being written upstream: wait for it rather than report a failure.
      write(chatId, { statusText: MSG_STILL_RUNNING })
      try {
        const recovered = await awaitAnswer(pending, controller.signal)
        for (const t of toolEvents) if (t.status === 'calling') t.status = 'done'
        finish(recovered)
      } catch (waitErr: unknown) {
        if (isAbort(waitErr)) return
        finish(`_${MSG_LOST}_`)
      }
      return
    }
    for (const t of toolEvents) if (t.status === 'calling') t.status = 'failed'
    finish(answer
      ? `${answer}\n\n_The connection dropped before Genie One finished. The answer above may be incomplete._`
      : 'The connection dropped before Genie One answered. Ask again to retry.')
  } finally {
    if (live()) {
      owners.delete(chatId)
      setPending(chatId, null)
      write(chatId, { isLoading: false, liveToolEvents: [], streamingContent: '', statusText: '' })
      rememberQuestions(read(chatId).conversationId, read(chatId).messages)
    }
  }
}

function reset(chatId: string) {
  owners.get(chatId)?.abort()
  owners.delete(chatId)
  setPending(chatId, null)
  write(chatId, EMPTY)
}

/** Opens an earlier Genie One conversation in this chat; the next question continues it. */
async function restore(chatId: string, conversationId: string, title: string | null) {
  setPending(chatId, null) // the user chose another conversation; a running answer stays in Genie One history
  return load(chatId, conversationId, title)
}

async function load(chatId: string, conversationId: string, title: string | null): Promise<boolean> {
  const { controller, live } = own(chatId)
  write(chatId, { ...EMPTY, isRestoring: true })
  let notice = ''
  let loaded: Partial<ChatState> = {}
  try {
    const resp = await fetch(`/api/agent/conversations/${encodeURIComponent(conversationId)}`, { signal: controller.signal })
    const payload = await resp.json().catch(() => null)
    if (resp.ok && Array.isArray(payload?.messages)) {
      loaded = { messages: withRememberedQuestions(conversationId, payload.messages), conversationId, title }
    } else {
      // The server sends plain wording for the cases it knows; anything else gets a general line.
      notice = resp.status === 404 || resp.status === 403
        ? String(payload?.detail ?? 'This conversation could not be opened.')
        : 'This conversation could not be opened right now. Try again in a moment.'
    }
  } catch (err: unknown) {
    if (isAbort(err)) return false
    console.warn('Genie One conversation could not be loaded', err)
    notice = 'This conversation could not be opened right now. Try again in a moment.'
  }
  if (!live()) return false
  owners.delete(chatId)
  write(chatId, { ...loaded, isRestoring: false, notice })
  return !notice
}

/**
 * After a page reload: reopens the conversation whose answer was still running and waits for that
 * answer. The conversation read back ends with the question, or with a stand-in for the unfinished answer.
 */
async function resume(chatId: string, pending: Pending) {
  if (!(await load(chatId, pending.conversationId, null))) {
    setPending(chatId, null)
    return
  }
  const { controller, live } = own(chatId)
  const messages = read(chatId).messages
  const last = messages[messages.length - 1]
  const asked = last?.role === 'assistant' && last.unfinished ? messages.slice(0, -1) : messages
  write(chatId, { messages: asked, isLoading: true, statusText: MSG_STILL_RUNNING })
  try {
    const content = await awaitAnswer(pending, controller.signal)
    if (!live()) return
    const done = asked[asked.length - 1]
    // Already answered by the time the conversation was read back: show it once.
    if (!(done?.role === 'assistant' && !done.unfinished)) {
      write(chatId, { messages: [...asked, { role: 'assistant', content, toolEvents: last?.unfinished ? last.toolEvents : undefined }] })
    }
  } catch (err: unknown) {
    if (isAbort(err)) return
  } finally {
    if (live()) {
      owners.delete(chatId)
      setPending(chatId, null)
      write(chatId, { isLoading: false, statusText: '' })
      rememberQuestions(read(chatId).conversationId, read(chatId).messages)
    }
  }
}

// A page reload ends the stream but not the answer: pick each running answer back up.
for (const [chatId, pending] of Object.entries(pendingAll())) {
  if (pending && ID.test(pending.conversationId ?? '') && ID.test(pending.responseId ?? '')) void resume(chatId, pending)
  else setPending(chatId, null)
}

/**
 * One Genie One chat: streams answers from /api/agent/chat, keeps the conversation id for
 * follow-ups, and can reopen an earlier conversation from Genie One.
 */
export function useStreamingChat({ chatId, pageContext }: UseStreamingChatOptions) {
  const state = useSyncExternalStore(
    useCallback((notify: () => void) => subscribe(chatId, notify), [chatId]),
    () => read(chatId),
  )

  // A finished answer creates or updates a conversation, so the list is read again.
  const queryClient = useQueryClient()
  const wasLoading = useRef(state.isLoading)
  useEffect(() => {
    if (wasLoading.current && !state.isLoading) queryClient.invalidateQueries({ queryKey: CONVERSATIONS_KEY })
    wasLoading.current = state.isLoading
  }, [state.isLoading, queryClient])

  const sendMessage = useCallback((text: string) => send(chatId, text, pageContext), [chatId, pageContext])
  const resetChat = useCallback(() => reset(chatId), [chatId])
  const loadConversation = useCallback(
    (conversationId: string, title?: string) => restore(chatId, conversationId, title ?? null),
    [chatId],
  )

  return { ...state, sendMessage, reset: resetChat, loadConversation }
}
