import { useParams } from 'react-router-dom'

export function ChatPage() {
  const { threadId } = useParams()

  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-2 p-6 text-center">
      <h1 className="text-2xl font-semibold">{threadId ? 'Conversation' : 'New chat'}</h1>
      <p className="text-muted-foreground">Chat is coming soon.</p>
    </div>
  )
}
