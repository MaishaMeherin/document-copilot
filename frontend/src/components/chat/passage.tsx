import { getCellWidth } from '@/lib/citations'
import { cn } from '@/lib/utils'

/** A passage of a filing, word for word. Only its tables are drawn as tables. */
export function Passage({ text }: { text: string }) {
  return (
    <div data-passage className="grid grid-cols-[minmax(0,1fr)] gap-3">
      {splitTables(text).map((block, index) =>
        typeof block === 'string' ? (
          <p key={index} className="font-serif text-base/relaxed wrap-anywhere whitespace-pre-wrap">
            {block}
          </p>
        ) : (
          <Table key={index} rows={block} />
        ),
      )}
    </div>
  )
}

function Table({ rows: [head = [], ...rows] }: { rows: string[][] }) {
  return (
    <div tabIndex={0} role="group" aria-label="Table" className="scrollable">
      <table className="table">
        <thead>
          <tr>
            {head.map((cell, column) => (
              <th key={column} className={column > 0 ? 'text-right' : undefined}>
                {cell}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={index}>
              {row.map((cell, column) => {
                // The first column names the rows, even if it starts with a year.
                const isRight = column > 0 && isFigure(cell)
                return (
                  <td key={column} className={cn(getCellWidth(cell), isRight && 'text-right')}>
                    {cell}
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

const isFigure = (cell: string) => /^[-(]?\$?\(?[\d.]|^—$/.test(cell)

/** Text, and tables as rows of cells. In the database, each row of a table is a line like "| a | b |". */
function splitTables(text: string): (string | string[][])[] {
  return text
    .split(/((?:^\|.*\n?)+)/m)
    .map((block) => block.replace(/^\n+|\s+$/g, ''))
    .filter(Boolean)
    .map((block) => {
      if (!block.startsWith('|')) return block
      const [head, , ...rows] = block.split('\n')
      return [head!, ...rows].map((row) => row.split('|').slice(1, -1).map((cell) => cell.trim()))
    })
}
