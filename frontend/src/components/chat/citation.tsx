import { useContext, useState } from 'react'

import { HoverCard, HoverCardContent, HoverCardTrigger } from '@/components/ui/hover-card'
import {
  describeFiling,
  describePage,
  type Piece,
  SourcesContext,
  splitCitations,
} from '@/lib/citations'
import type { CitedPassage } from '@/lib/message'
import { cn } from '@/lib/utils'

/** Text with its citations as numbers. */
export function CitedText({ text }: { text: string }) {
  return splitCitations(text).map((piece: Piece, index) =>
    typeof piece === 'string' ? piece : <Citation key={index} id={piece.id} />,
  )
}

/** The number of a source. It opens the passage, and shows where it is from on hover and focus. */
export function Citation({ id }: { id: string }) {
  const { citations, openId, open } = useContext(SourcesContext)
  const [isPreviewed, setIsPreviewed] = useState(false)
  const passage = citations.find((each) => each.id === id)
  if (!passage) return ` [${id}]`
  const number = citations.indexOf(passage) + 1

  return (
    <HoverCard open={isPreviewed} onOpenChange={setIsPreviewed} openDelay={300} closeDelay={150}>
      <HoverCardTrigger asChild>
        <button
          type="button"
          aria-label={`Source ${number}: ${passage.company}, ${describeFiling(passage)}, ${describePage(passage)}`}
          aria-current={openId === id || undefined}
          onClick={(event) => {
            setIsPreviewed(false)
            open(passage, number, event.currentTarget)
          }}
          // Not when the panel gives the focus back after a click on its close button.
          onFocus={(event) => {
            if (!event.currentTarget.matches(':focus-visible')) event.preventDefault()
          }}
          className="relative ml-1 cursor-pointer align-[0.15em] leading-none outline-offset-2 outline-ring after:absolute after:-inset-1 focus-visible:outline-2"
        >
          <SourceNumber number={number} isOpen={openId === id} />
        </button>
      </HoverCardTrigger>
      <HoverCardContent
        align="start"
        sideOffset={8}
        collisionPadding={12}
        className="w-80 p-3 motion-reduce:animate-none"
      >
        <Preview passage={passage} />
      </HoverCardContent>
    </HoverCard>
  )
}

export function SourceNumber({ number, isOpen }: { number: number; isOpen: boolean }) {
  return (
    <span
      className={cn(
        'inline-block min-w-5 rounded-sm px-1 text-center font-sans text-xs/4.5 font-semibold tabular-nums transition-colors duration-150',
        isOpen
          ? 'bg-open text-open-foreground ring-1 ring-open-border'
          : 'bg-accent text-accent-foreground in-[button:hover]:bg-input',
      )}
    >
      {number}
    </span>
  )
}

function Preview({ passage }: { passage: CitedPassage }) {
  return (
    <>
      <p className="font-semibold">{passage.company}</p>
      <p className="text-muted-foreground">
        {describeFiling(passage)}, {describePage(passage).toLowerCase()}
      </p>
      <p className="mt-2 line-clamp-5 font-serif wrap-anywhere whitespace-pre-line">{readStart(passage.text)}</p>
    </>
  )
}

/** The start of a passage. The rows of a table are lines, with wide spaces between the cells. */
function readStart(text: string): string {
  const lines = text.slice(0, 600).split('\n').map((line) => line.replace(/^\| | \|$/g, ''))
  return lines
    .filter((line) => /[^|\s-]/.test(line))
    .map((line) => line.replace(/ \| /g, '\u2003'))
    .join('\n')
}
