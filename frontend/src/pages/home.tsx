import { SignOutButton } from '@/components/sign-out-button'

export function HomePage({ email }: { email: string | undefined }) {
  return (
    <main className="flex min-h-svh flex-col items-center justify-center gap-4 p-6 text-center">
      <h1 className="text-2xl font-semibold">Document Copilot</h1>
      <p className="text-muted-foreground">Signed in as {email}. Chat is coming soon.</p>
      <SignOutButton />
    </main>
  )
}
