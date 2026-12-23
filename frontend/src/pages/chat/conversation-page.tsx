import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'

import { Conversation } from '@/components/chat/conversation'
import { Button } from '@/components/ui/button'
import { api } from '@/lib/api'
import { openChat, useChatContext } from '@/lib/chat'
import { ApiError } from '@/lib/http'

export function ConversationPage() {
  const { threadId = '' } = useParams()
  // The key gives each conversation its own loading and error state.
  return <LoadedConversation key={threadId} threadId={threadId} />
}

function LoadedConversation({ threadId }: { threadId: string }) {
  const { chats, reloadThreads } = useChatContext()
  const [chat, setChat] = useState(() => chats.get(threadId))
  const [error, setError] = useState<unknown>(null)

  const load = useCallback(
    () =>
      api.getThread(threadId).then((thread) => {
        setChat(openChat({ chats, reloadThreads }, threadId, thread.messages))
        setError(null)
      }, setError),
    [chats, reloadThreads, threadId],
  )

  useEffect(() => {
    if (!chat) void load()
  }, [chat, load])

  if (chat) return <Conversation chat={chat} />
  if (error) return <LoadError error={error} onRetry={load} />
  return (
    <p role="status" className="p-6 text-center text-muted-foreground">
      Loading conversation…
    </p>
  )
}

function LoadError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  // 403: someone else's. 404: deleted. 422: the address is not a valid ID.
  const isUnavailable = error instanceof ApiError && [403, 404, 422].includes(error.status ?? 0)

  return (
    <div role="alert" className="flex flex-1 flex-col items-center justify-center gap-4 p-6">
      <p className="text-center">
        {isUnavailable
          ? 'This conversation does not exist, or you do not have access to it.'
          : 'Could not load this conversation.'}
      </p>
      {isUnavailable ? (
        <Button asChild variant="outline">
          <Link to="/">Start a new chat</Link>
        </Button>
      ) : (
        <Button variant="outline" onClick={onRetry}>
          Try again
        </Button>
      )}
    </div>
  )
}
