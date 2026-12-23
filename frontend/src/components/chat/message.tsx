import type { UIMessage } from 'ai'

export function Message({ message }: { message: UIMessage }) {
  const text = message.parts.map((part) => (part.type === 'text' ? part.text : '')).join('')
  if (!text) return null

  const isUser = message.role === 'user'
  return (
    <div
      className={
        isUser
          ? 'max-w-[85%] self-end rounded-2xl bg-muted px-4 py-2 wrap-anywhere whitespace-pre-wrap'
          : 'leading-7 wrap-anywhere whitespace-pre-wrap'
      }
    >
      <span className="sr-only">{isUser ? 'You: ' : 'Document Copilot: '}</span>
      {text}
    </div>
  )
}
