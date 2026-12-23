import { useCallback, useEffect, useState } from 'react'

import { api, type Thread } from '@/lib/api'

/** The user's conversations, most recently used first. `threads` is null until they load. */
export function useThreads() {
  const [threads, setThreads] = useState<Thread[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  const reload = useCallback(
    () =>
      api.listThreads().then(
        (threads) => {
          setThreads(threads)
          setError(null)
        },
        (error: unknown) => {
          setError(error instanceof Error ? error.message : 'Something went wrong.')
        },
      ),
    [],
  )

  useEffect(() => {
    void reload()
  }, [reload])

  return { threads, error, reload }
}
