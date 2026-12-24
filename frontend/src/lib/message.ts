import type { UIMessage } from 'ai'

/** A passage that an answer cites. The answer's text has its `id`, such as [P3]. */
export interface CitedPassage {
  id: string
  company: string
  ticker: string
  /** The kind of filing, such as "10-K". */
  form: string
  fiscalYear: number
  filingDate: string
  /** Null where the filing has no page number, such as on its cover. */
  page: number | null
  section: string | null
  text: string
  sourceUrl: string
}

export interface Evidence {
  /** False if the filings do not answer the question, or if the agent declined it. */
  answered: boolean
  /** In the order in which the answer first cites them. */
  citations: CitedPassage[]
  /** Such as "24,631 / 90,757 = 27.1% [P5]". */
  calculations: string[]
}

/** What the backend sends besides text, as `data-…` parts. See docs/plans/chat.md. */
type ChatData = {
  /** What the agent is doing. Only sent while it works, and not saved. */
  progress: { text: string }
  evidence: Evidence
}

export type ChatMessage = UIMessage<unknown, ChatData>

export function readText(message: ChatMessage): string {
  return message.parts.map((part) => (part.type === 'text' ? part.text : '')).join('')
}

/** Answers from before Phase 8 have none. */
export function readEvidence(message: ChatMessage): Evidence | undefined {
  return message.parts.find((part) => part.type === 'data-evidence')?.data
}

/** The steps so far, one for each ID. A repeated one replaces itself. */
export function readSteps(message: ChatMessage | undefined): string[] {
  return (message?.parts ?? []).flatMap((part) =>
    part.type === 'data-progress' ? [part.data.text] : [],
  )
}
