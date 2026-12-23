import { createClient } from '@supabase/supabase-js'

import { env } from '@/lib/env'

/** Used for signing in and out. Chat data goes through the backend, not this client. */
export const supabase = createClient(env.supabaseUrl, env.supabaseAnonKey)

/** The signed-in user's token, refreshed first if it has expired. Null when signed out. */
export async function getAccessToken(): Promise<string | null> {
  const { data, error } = await supabase.auth.getSession()
  if (error) throw error
  return data.session?.access_token ?? null
}
