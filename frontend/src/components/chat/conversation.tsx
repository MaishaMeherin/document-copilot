import { type Chat, useChat } from '@ai-sdk/react'
import { useEffect, useRef, useState } from 'react'
import { flushSync } from 'react-dom'

import { Examples } from '@/components/chat/examples'
import { Message } from '@/components/chat/message'
import { MessageInput } from '@/components/chat/message-input'
import { Progress } from '@/components/chat/progress'
import { SourcePanel } from '@/components/chat/source-panel'
import { Button } from '@/components/ui/button'
import {
  describeError,
  findQuestion,
  getStepStart,
  giveUpQuestion,
  retryAnswer,
} from '@/lib/chat'
import { type ChatMessage, type CitedPassage, readSteps, readText } from '@/lib/message'

/** How far the reader can scroll, and still be taken to a new answer. */
const NEAR_PX = 200

interface OpenSource {
  messageId: string
  passage: CitedPassage
  number: number
  /** The button that opened it, which gets the focus back. */
  from: HTMLElement
}

export function Conversation({ chat }: { chat: Chat<ChatMessage> }) {
  const { messages, status, error, sendMessage } = useChat({ chat })
  const [isRetrying, setIsRetrying] = useState(false)
  const [draft, setDraft] = useState('')
  const [shownError, setShownError] = useState<Error>()
  const [source, setSource] = useState<OpenSource | null>(null)
  const log = useRef<HTMLDivElement>(null)
  const scrolledTo = useRef<number | null>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const reply = messages.at(-1)?.role === 'assistant' ? messages.at(-1) : undefined
  const isWorking = status === 'submitted' || (status === 'streaming' && !(reply && readText(reply)))
  const steps = readSteps(reply)
  // It was not saved, so it leaves the conversation and goes back into the input.
  const failed = error && findQuestion(messages)
  const shown = failed ? messages.slice(0, messages.indexOf(failed)) : messages
  const failedText = failed ? readText(failed) : ''

  if (error !== shownError) {
    setShownError(error)
    // What was typed in the meantime stays, below the question.
    const isThere = draft.includes(failedText)
    if (!isThere) setDraft(draft.trim() ? `${failedText}\n\n${draft}` : failedText)
  }

  // Show the start of the newest message, unless the reader has scrolled away. An answer arrives in
  // one piece, so its end would be the wrong place to begin.
  useEffect(() => {
    const isNear = Math.abs(window.scrollY - (scrolledTo.current ?? window.scrollY)) < NEAR_PX
    if (status !== 'submitted' && !isNear) return
    log.current?.lastElementChild?.scrollIntoView()
    scrolledTo.current = window.scrollY
  }, [messages, status])

  /** Open or close the panel. The text gets narrower or wider, but `from` stays where it is. */
  function showSource(next: OpenSource | null, from: HTMLElement) {
    const before = from.getBoundingClientRect().top
    flushSync(() => setSource(next))
    window.scrollBy(0, from.getBoundingClientRect().top - before)
  }

  function closeSource(from: HTMLElement) {
    showSource(null, from)
    from.focus({ preventScroll: true })
  }

  async function handleRetry() {
    setIsRetrying(true)
    // If this fails too, the error and the button simply stay on screen.
    await retryAnswer(chat).then(
      () => setDraft((text) => (text.trim() === failedText ? '' : text)),
      () => undefined,
    )
    setIsRetrying(false)
  }

  async function handleSend(text: string) {
    if (text === failedText) return retryAnswer(chat)
    if (failed) await giveUpQuestion(chat)
    void sendMessage({ text })
  }

  return (
    <div className="flex flex-1">
      <div className="mx-auto flex w-full max-w-3xl min-w-80 flex-1 flex-col px-4">
        <div ref={log} role="log" aria-label="Messages" className="flex flex-1 flex-col gap-6 py-4">
          {messages.length === 0 && (
            <div className="my-auto grid gap-3">
              <h1 className="text-2xl font-semibold">What do you want to know?</h1>
              <Examples
                onChoose={(question) => {
                  setDraft(question)
                  input.current?.focus()
                }}
              />
            </div>
          )}
          {shown.map((message) => (
            <Message
              key={message.id}
              message={message}
              openId={source?.messageId === message.id ? source.passage.id : null}
              open={(passage, number, from) =>
                showSource({ messageId: message.id, passage, number, from }, from)
              }
            />
          ))}
          {isWorking && (
            <Progress
              steps={steps.length > 0 ? steps : ['Sending your question']}
              since={getStepStart(chat.id)}
            />
          )}
          {error && (
            <div role="alert" className="grid justify-items-start gap-2 text-sm">
              <p className="text-destructive">{describeError(error)}</p>
              <p className="text-muted-foreground">
                Your question is in the input again, so you can also change it.
              </p>
              <Button variant="outline" size="sm" onClick={handleRetry} disabled={isRetrying}>
                Try again
              </Button>
            </div>
          )}
        </div>
        <div className="sticky bottom-0 bg-background pb-4">
          <MessageInput
            text={draft}
            onTextChange={setDraft}
            onSend={handleSend}
            isBusy={isWorking || status === 'streaming' || isRetrying}
            inputRef={input}
          />
        </div>
      </div>
      {source && (
        <SourcePanel
          key={`${source.messageId} ${source.passage.id}`}
          passage={source.passage}
          number={source.number}
          onClose={() => closeSource(source.from)}
        />
      )}
    </div>
  )
}
