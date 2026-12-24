import { createContext } from 'react'

import type { CitedPassage } from '@/lib/message'

/** Text, or the ID of a passage that is cited there. */
export type Piece = string | { id: string }

// [P3], [P1, P2] and 【P1】, with the space before them. The backend reads both kinds of brackets too.
const BRACKETS = /\s*[[【]\s*(P\d+[^\]】]*)[\]】]/g
const SEPARATOR = /^(?:[\s,;&]|and)*$/

export function splitCitations(text: string): Piece[] {
  const pieces: Piece[] = []
  let end = 0
  for (const match of text.matchAll(BRACKETS)) {
    // Every second part is an ID.
    const parts = match[1]!.split(/(P\d+)/)
    const ids = parts.filter((_, index) => index % 2 === 1).map((id) => ({ id }))
    const isOnlyIds = parts.every((part, index) => index % 2 === 1 || SEPARATOR.test(part))
    pieces.push(text.slice(end, match.index))
    // Any other words in the brackets stay, as in [P1, second table].
    const all = parts.map((part, index) => (index % 2 === 1 ? { id: part } : part))
    pieces.push(...(isOnlyIds ? ids : [' [', ...all, ']']))
    end = match.index + match[0].length
  }
  pieces.push(text.slice(end))
  return pieces.filter((piece) => piece !== '')
}

export interface Sources {
  /** The passages that the answer cites. The first one is number 1. */
  citations: CitedPassage[]
  /** The ID of the passage that is open in the panel. */
  openId: string | null
  open: (passage: CitedPassage, number: number, from: HTMLElement) => void
}

/** The sources of the answer around a component. */
export const SourcesContext = createContext<Sources>({ citations: [], openId: null, open: () => {} })

export const describeFiling = (passage: CitedPassage) =>
  `${passage.form} for fiscal ${passage.fiscalYear}`

export const describePage = (passage: CitedPassage) =>
  passage.page === null ? 'Page not numbered' : `Page ${passage.page}`

/** Short cells of a table stay on one line, and longer ones do not get too narrow to read. */
export const getCellWidth = (text: string) => (text.length <= 24 ? 'whitespace-nowrap' : 'min-w-44')

/** The parts of a section's name, from the largest to the smallest. */
export const readSection = (passage: CitedPassage) => passage.section?.split(' > ') ?? []
