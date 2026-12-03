import type { ChatMessage } from '@/types'

/**
 * A question bubble's text. In a reopened conversation Genie One may return the answers and their
 * steps but not the question text; that case is shown as such, never guessed.
 */
export default function GenieQuestion({ message }: { message: ChatMessage }) {
  if (message.unavailable) {
    return (
      <p
        className="italic text-slate-400"
        title="Genie One returned the answer and its steps for this earlier conversation, but not the question text."
      >
        Question not returned by Genie One
      </p>
    )
  }
  return <p className="whitespace-pre-wrap">{message.content}</p>
}
