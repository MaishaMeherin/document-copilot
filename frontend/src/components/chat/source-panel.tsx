import { ExternalLink, X } from 'lucide-react'
import { type ReactNode, useEffect, useRef } from 'react'

import { SourceNumber } from '@/components/chat/citation'
import { Passage } from '@/components/chat/passage'
import { Button } from '@/components/ui/button'
import { describeFiling, describePage, readSection } from '@/lib/citations'
import type { CitedPassage } from '@/lib/message'

interface SourcePanelProps {
  passage: CitedPassage
  number: number
  onClose: () => void
}

/** Next to the conversation, so that an answer and its source can be compared. */
export function SourcePanel({ passage, number, onClose }: SourcePanelProps) {
  const heading = useRef<HTMLHeadingElement>(null)

  useEffect(() => heading.current?.focus({ preventScroll: true }), [])

  return (
    <aside
      aria-label="Source"
      onKeyDown={(event) => {
        if (event.key === 'Escape') onClose()
      }}
      className="sticky top-11 flex h-[calc(100svh-2.75rem)] w-[clamp(20rem,32vw,28rem)] shrink-0 flex-col gap-5 self-start overflow-y-auto border-l px-5 pt-1 pb-6 text-sm"
    >
      <div className="grid gap-1">
        <div className="sticky top-0 flex items-center justify-between bg-background py-2">
          <SourceNumber number={number} isOpen />
          <Button variant="ghost" size="icon" aria-label="Close the source" onClick={onClose}>
            <X aria-hidden />
          </Button>
        </div>
        <h2 ref={heading} tabIndex={-1} className="text-lg font-semibold outline-none">
          {passage.company} ({passage.ticker})
        </h2>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
          <Detail name="Filing">{describeFiling(passage)}</Detail>
          <Detail name="Filed">{formatDate(passage.filingDate)}</Detail>
          <Detail name="Page">{passage.page ?? 'Not numbered'}</Detail>
          {passage.section && <Detail name="Section">{readSection(passage).join(' › ')}</Detail>}
        </dl>
      </div>
      <Passage text={passage.text} />
      <div className="grid justify-items-start gap-2">
        <Button asChild variant="outline">
          <a href={passage.sourceUrl} target="_blank" rel="noreferrer">
            Open the filing on sec.gov
            <ExternalLink aria-hidden />
            <span className="sr-only"> (in a new tab)</span>
          </a>
        </Button>
        <p className="text-muted-foreground">
          It opens at the start.{' '}
          {passage.page === null
            ? 'Search there for words from this passage.'
            : `${describePage(passage)} has this passage.`}
        </p>
      </div>
    </aside>
  )
}

function Detail({ name, children }: { name: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-muted-foreground">{name}</dt>
      <dd className="wrap-anywhere">{children}</dd>
    </>
  )
}

// The date has no time, so it must not move to the day before in American time zones.
const formatDate = (date: string) =>
  new Date(date).toLocaleDateString('en-US', { dateStyle: 'long', timeZone: 'UTC' })
