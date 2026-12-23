import { type Chat, useChat } from '@ai-sdk/react'
import type { UIMessage } from 'ai'
import { useEffect, useRef, useState } from 'react'

import { Message } from '@/components/chat/message'
import { MessageInput } from '@/components/chat/message-input'
import { Button } from '@/components/ui/button'
import { retryAnswer } from '@/lib/chat'

const NEAR_BOTTOM_PX = 200

export function Conversation({ chat }: { chat: Chat<UIMessage> }) {
  const { messages, status, error, sendMessage } = useChat({ chat })
  const [isRetrying, setIsRetrying] = useState(false)
  const hasScrolled = useRef(false)

  // Follow the answer as it grows, unless the reader has scrolled up.
  useEffect(() => {
    const page = document.documentElement
    const isNearBottom = page.scrollHeight - window.innerHeight - window.scrollY < NEAR_BOTTOM_PX
    if (!hasScrolled.current || status === 'submitted' || isNearBottom) {
      window.scrollTo(0, page.scrollHeight)
    }
    hasScrolled.current = true
  }, [messages, status])

  async function handleRetry() {
    setIsRetrying(true)
    // If this fails too, the error and the button simply stay on screen.
    await retryAnswer(chat).catch(() => undefined)
    setIsRetrying(false)
  }

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-1 flex-col px-4">
      <div role="log" aria-label="Messages" className="flex flex-1 flex-col gap-6 py-4">
        {messages.map((message) => (
          <Message key={message.id} message={message} />
        ))}
        {status === 'submitted' && <p className="text-muted-foreground">Thinking…</p>}
        {error && (
          <div role="alert" className="grid justify-items-start gap-2 text-sm">
            <p className="text-destructive">Could not get the full answer.</p>
            <Button variant="outline" size="sm" onClick={handleRetry} disabled={isRetrying}>
              Try again
            </Button>
          </div>
        )}
      </div>
      <div className="sticky bottom-0 bg-background pb-4">
        <MessageInput
          onSend={(text) => void sendMessage({ text })}
          // After an error, asking something new would leave the failed question out of the history.
          isBusy={status !== 'ready'}
        />
      </div>
    </div>
  )
}
