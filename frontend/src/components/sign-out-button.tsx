import { Button } from '@/components/ui/button'
import { supabase } from '@/lib/supabase'

export function SignOutButton() {
  // `local` signs out this device only, and always works, even offline.
  return (
    <Button variant="outline" onClick={() => supabase.auth.signOut({ scope: 'local' })}>
      Sign out
    </Button>
  )
}
