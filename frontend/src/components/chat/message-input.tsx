import { ArrowUp } from 'lucide-react'
import { type FormEvent, type KeyboardEvent, type Ref, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { MAX_QUESTION_LENGTH } from '@/lib/chat'

interface MessageInputProps {
  text: string
  onTextChange: (text: string) => void
  /** The text is kept if this rejects, so nothing typed is lost. */
  onSend: (text: string) => void | Promise<void>
  isBusy?: boolean
  inputRef?: Ref<HTMLTextAreaElement>
}

export function MessageInput({
  text,
  onTextChange,
  onSend,
  isBusy = false,
  inputRef,
}: MessageInputProps) {
  const [isSending, setIsSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const canSend = text.trim() !== '' && !isBusy && !isSending

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    if (!canSend) return
    setError(null)
    setIsSending(true)
    try {
      await onSend(text.trim())
      onTextChange('')
    } catch (error) {
      setError(error instanceof Error ? error.message : 'Something went wrong. Please try again.')
    }
    setIsSending(false)
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    // While composing (Bangla, Japanese and others), Enter picks a suggestion.
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return
    event.preventDefault()
    event.currentTarget.form?.requestSubmit()
  }

  return (
    <form onSubmit={handleSubmit} className="grid gap-2">
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <div className="relative">
        <Textarea
          ref={inputRef}
          aria-label="Your question"
          placeholder="Ask about the filings"
          value={text}
          onChange={(event) => onTextChange(event.target.value)}
          onKeyDown={handleKeyDown}
          maxLength={MAX_QUESTION_LENGTH}
          autoFocus
          className="max-h-48 resize-none bg-background py-3 pr-14 pl-4 focus-visible:ring-0"
        />
        <Button
          type="submit"
          size="icon"
          aria-label="Send"
          disabled={!canSend}
          className="absolute right-3 bottom-3"
        >
          <ArrowUp aria-hidden />
        </Button>
      </div>
      <p className="px-1 text-xs text-muted-foreground">
        Each question is answered on its own, so name the company and year.
      </p>
    </form>
  )
}
