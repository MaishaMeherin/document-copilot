import { SearchX } from 'lucide-react'

import { Calculations } from '@/components/chat/calculations'
import { Markdown } from '@/components/chat/markdown'
import { SourceList } from '@/components/chat/source-list'
import { type Sources, SourcesContext } from '@/lib/citations'
import { type ChatMessage, readEvidence, readText } from '@/lib/message'

interface MessageProps extends Pick<Sources, 'openId' | 'open'> {
  message: ChatMessage
}

export function Message({ message, openId, open }: MessageProps) {
  const text = readText(message)
  if (!text) return null

  if (message.role === 'user') {
    return (
      <div className="max-w-[85%] self-end rounded-2xl bg-muted px-4 py-2 wrap-anywhere whitespace-pre-wrap">
        <span className="sr-only">You: </span>
        {text}
      </div>
    )
  }

  const { answered = true, citations = [], calculations = [] } = readEvidence(message) ?? {}
  return (
    <SourcesContext value={{ citations, openId, open }}>
      <article className="grid scroll-mt-32 grid-cols-[minmax(0,1fr)] gap-5">
        <h2 className="sr-only">Document Copilot</h2>
        {!answered && (
          <p className="flex items-center gap-2 text-sm font-semibold">
            <SearchX aria-hidden className="size-4" />
            No answer from the filings
          </p>
        )}
        <Markdown text={text} />
        {!answered && (
          <p className="max-w-[60ch] text-sm text-muted-foreground">
            You can try other words: name the company and the fiscal year, and ask for one figure or
            topic at a time.
          </p>
        )}
        {citations.length > 0 && <SourceList />}
        {calculations.length > 0 && <Calculations calculations={calculations} />}
        {citations.length > 0 && (
          <p className="max-w-[60ch] text-sm text-muted-foreground">
            Figures, quotes and calculations were checked against the filings. Statements in words
            were not, so open the sources before you rely on them.
          </p>
        )}
      </article>
    </SourcesContext>
  )
}
