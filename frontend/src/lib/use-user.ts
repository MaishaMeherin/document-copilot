import type { User } from '@supabase/supabase-js'
import { useEffect, useState } from 'react'

import { supabase } from '@/lib/supabase'

/** The signed-in user, null when signed out, or undefined while the saved session loads. */
export function useUser(): User | null | undefined {
  const [user, setUser] = useState<User | null>()

  useEffect(() => {
    // Also fires once on subscribe with the saved session, so no separate first read is needed.
    const { data } = supabase.auth.onAuthStateChange((_event, session) => {
      setUser(session?.user ?? null)
    })
    return () => data.subscription.unsubscribe()
  }, [])

  return user
}
