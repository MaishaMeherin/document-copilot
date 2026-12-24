import { CitedText } from '@/components/chat/citation'

/** How the answer's own figures were worked out, with the result first. */
export function Calculations({ calculations }: { calculations: string[] }) {
  return (
    <section>
      <h3 className="text-sm font-semibold">Calculations</h3>
      <ul className="mt-2 grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-sm tabular-nums">
        {calculations.map((calculation, index) => {
          const { result, formula } = splitResult(calculation)
          return (
            <li key={index} className="col-span-2 grid grid-cols-subgrid">
              <span className="text-right font-semibold">{result}</span>
              <span className="wrap-anywhere">
                = <CitedText text={formula} />
              </span>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

/** Turn "24,631 / 90,757 = 27.1% [P5]" into "27.1%" and "24,631 / 90,757 [P5]". */
function splitResult(calculation: string): { result: string; formula: string } {
  // The grounding check refuses a calculation without an equals sign.
  const [, before = '', after = ''] = /^(.*)[=≈](.*)$/s.exec(calculation) ?? []
  const citations = after.match(/[[【]\s*P\d+[^\]】]*[\]】]/g) ?? []
  const result = citations.reduce((text, citation) => text.replace(citation, ''), after)
  return { result: result.trim(), formula: `${before.trim()} ${citations.join('')}` }
}
