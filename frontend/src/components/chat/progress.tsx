import { Check } from 'lucide-react'
import { useEffect, useState } from 'react'

interface ProgressProps {
  /** What the agent did so far. The last one is what it is doing now. */
  steps: string[]
  /** When the last step started, in milliseconds. */
  since: number
}

export function Progress({ steps, since }: ProgressProps) {
  return (
    <ol aria-label="Progress" className="grid gap-2 text-sm">
      {steps.map((step, index) => {
        const isCurrent = index === steps.length - 1
        return (
          // Steps are only ever added at the end.
          <li key={index} className="grid grid-cols-[1rem_1fr] gap-2">
            <span aria-hidden className="grid h-5 place-items-center">
              {isCurrent ? (
                <span className="size-2 rounded-full bg-foreground" />
              ) : (
                <Check className="size-4 text-muted-foreground" />
              )}
            </span>
            <span className={isCurrent ? 'font-medium' : 'text-muted-foreground'}>
              {step}
              <span className="sr-only">{isCurrent ? ', in progress' : ', done'}</span>
              {isCurrent && <Elapsed key={since} since={since} />}
            </span>
          </li>
        )
      })}
    </ol>
  )
}

function Elapsed({ since }: { since: number }) {
  const [seconds, setSeconds] = useState(() => countSeconds(since))

  useEffect(() => {
    const timer = setInterval(() => setSeconds(countSeconds(since)), 1000)
    return () => clearInterval(timer)
  }, [since])

  // Hidden from screen readers, which would otherwise read out every second.
  return (
    <span aria-hidden className="ml-2 font-normal text-muted-foreground tabular-nums">
      {seconds > 0 && formatSeconds(seconds)}
    </span>
  )
}

const countSeconds = (since: number) => Math.floor((Date.now() - since) / 1000)

function formatSeconds(seconds: number): string {
  return seconds < 60 ? `${seconds} s` : `${Math.floor(seconds / 60)} min ${seconds % 60} s`
}
