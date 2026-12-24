import { useContext } from 'react'

import { SourceNumber } from '@/components/chat/citation'
import { describeFiling, describePage, readSection, SourcesContext } from '@/lib/citations'
import { cn } from '@/lib/utils'

/** The numbered sources of an answer. A click opens the same panel as the number in the text. */
export function SourceList() {
  const { citations, openId, open } = useContext(SourcesContext)

  return (
    <section>
      <h3 className="text-sm font-semibold">Sources</h3>
      <ol className="-mx-2 mt-1">
        {citations.map((passage, index) => {
          const isOpen = passage.id === openId
          const place = [describePage(passage), readSection(passage).at(-1)].filter(Boolean)
          return (
            <li key={passage.id}>
              <button
                type="button"
                aria-current={isOpen || undefined}
                onClick={(event) => open(passage, index + 1, event.currentTarget)}
                className={cn(
                  'grid w-full cursor-pointer grid-cols-[auto_minmax(0,1fr)] items-start gap-x-3 rounded-md px-2 py-1.5 text-left text-sm outline-ring transition-colors duration-150 focus-visible:outline-2',
                  isOpen ? 'bg-open text-open-foreground' : 'hover:bg-muted',
                )}
              >
                <SourceNumber number={index + 1} isOpen={isOpen} />
                <span>
                  {passage.company} ({passage.ticker}), {describeFiling(passage)}
                  <span className={cn('block truncate', !isOpen && 'text-muted-foreground')}>
                    {place.join(', ')}
                  </span>
                </span>
              </button>
            </li>
          )
        })}
      </ol>
    </section>
  )
}
