import { ExternalLink, X } from 'lucide-react'
import { type ReactNode, useEffect, useRef } from 'react'

import { SourceNumber } from '@/components/chat/citation'
import { Passage } from '@/components/chat/passage'
import { ResizeHandle } from '@/components/chat/resize-handle'
import { Button } from '@/components/ui/button'
import { describeFiling, describePage, readSection } from '@/lib/citations'
import type { CitedPassage } from '@/lib/message'
import { usePanelWidth } from '@/lib/use-panel-width'

const LIMITS = { min: 256, max: 720 }
/** The same as `min-w-80` of the conversation. */
const CONVERSATION_MIN_PX = 320

interface SourcePanelProps {
  passage: CitedPassage
  number: number
  onClose: () => void
}

/** Next to the conversation, so that an answer and its source can be compared. */
export function SourcePanel({ passage, number, onClose }: SourcePanelProps) {
  const heading = useRef<HTMLHeadingElement>(null)
  const frame = useRef<HTMLDivElement>(null)
  const panel = usePanelWidth('source', LIMITS, () =>
    Math.min(Math.max(window.innerWidth * 0.32, 320), 448),
  )

  useEffect(() => heading.current?.focus({ preventScroll: true }), [])

  return (
    <div
      ref={frame}
      onKeyDown={(event) => {
        if (event.key === 'Escape') onClose()
      }}
      style={{ width: panel.width }}
      // It shrinks before the conversation gets narrower than its own minimum.
      className="sticky top-11 h-[calc(100svh-2.75rem)] min-w-0 self-start"
    >
      <ResizeHandle
        label="Width of the source"
        edge="left"
        panel={panel}
        limits={LIMITS}
        getRoom={() => frame.current!.parentElement!.clientWidth - CONVERSATION_MIN_PX}
      />
      <aside
        aria-label="Source"
        className="flex h-full flex-col gap-5 overflow-y-auto border-l px-5 pt-1 pb-6 text-sm"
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
    </div>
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
