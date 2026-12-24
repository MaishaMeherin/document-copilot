import { memo } from 'react'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'

import { Citation } from '@/components/chat/citation'
import { getCellWidth, splitCitations } from '@/lib/citations'

/** The parts of a markdown node that are read here. */
interface MarkdownNode {
  type: string
  value?: string
  data?: { hName?: string; hProperties: object }
  align?: ('right' | null)[]
  children?: MarkdownNode[]
}

const components: Components = {
  // Headings in an answer are below the page's own, whatever the model chose.
  h1: 'h3',
  h2: 'h3',
  h3: 'h3',
  h4: 'h3',
  h5: 'h3',
  h6: 'h3',
  // A table that is too wide scrolls on its own, and can be scrolled with the keyboard.
  table: ({ children }) => (
    <div tabIndex={0} role="group" aria-label="Table" className="scrollable">
      <table className="table">{children}</table>
    </div>
  ),
  cite: ({ id }) => <Citation id={id!} />,
}

/**
 * Text from the model, with its tables, lists, headings, bold words and citations. HTML in it stays
 * text. It is not read again when a source is opened.
 */
export const Markdown = memo(function Markdown({ text }: { text: string }) {
  return (
    <div className="answer">
      <ReactMarkdown
        // A single ~ means "about" in these answers, and does not cross out words.
        remarkPlugins={[[remarkGfm, { singleTilde: false }], layOutTables, markCitations]}
        components={components}
        // The only links are the citations. The model could have made up any other address.
        disallowedElements={['a', 'img']}
        unwrapDisallowed
      >
        {text}
      </ReactMarkdown>
    </div>
  )
})

/** Align columns of figures to the right, except the first one, and keep short cells on one line. */
function layOutTables() {
  return (tree: MarkdownNode) => {
    for (const table of tree.children ?? []) {
      if (table.type !== 'table') continue
      const [head, ...rows] = table.children ?? []
      for (const cell of rows.flatMap((row) => row.children ?? [])) {
        cell.data = { hProperties: { className: getCellWidth(readText(cell)) } }
      }
      // A heading such as "Net sales ($ millions)" must not break after the dollar sign.
      for (const text of head?.children?.flatMap((cell) => cell.children ?? []) ?? []) {
        text.value = text.value?.replaceAll('$ ', '$\u00a0')
      }
      table.align = head?.children?.map((_, column) => {
        const cells = rows.map((row) => readText(row.children?.[column])).filter(Boolean)
        return column > 0 && cells.length > 0 && cells.every(isFigure) ? 'right' : null
      })
    }
  }
}

/** Turn the passage IDs in the text into <cite> elements, which are drawn as numbers. */
function markCitations() {
  const mark = (node: MarkdownNode): MarkdownNode[] => {
    if (node.type !== 'text') return [{ ...node, children: node.children?.flatMap(mark) }]
    return splitCitations(node.value ?? '').map((piece) =>
      typeof piece === 'string'
        ? { type: 'text', value: piece }
        : { type: 'citation', data: { hName: 'cite', hProperties: piece }, children: [] },
    )
  }
  return (tree: MarkdownNode) => mark(tree)[0]
}

const isFigure = (text: string) => /^[-−–$~(]*\d/.test(text.trim())

function readText(node: MarkdownNode | undefined): string {
  return node?.value ?? node?.children?.map(readText).join('') ?? ''
}
