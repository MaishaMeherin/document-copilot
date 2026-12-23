import { Chat } from '@ai-sdk/react'
import { DefaultChatTransport, type UIMessage } from 'ai'
import { useOutletContext } from 'react-router-dom'

import { api } from '@/lib/api'
import { env } from '@/lib/env'
import { getAccessToken } from '@/lib/supabase'

/** The backend rejects anything longer. */
export const MAX_QUESTION_LENGTH = 4000

export interface ChatContext {
  /** Conversations opened so far, by thread ID. They keep streaming while another is on screen. */
  chats: Map<string, Chat<UIMessage>>
  reloadThreads: () => Promise<void>
}

export const useChatContext = () => useOutletContext<ChatContext>()

/** Return the open chat for a thread, or start one from its saved messages. */
export function openChat(
  { chats, reloadThreads }: ChatContext,
  threadId: string,
  messages: UIMessage[],
): Chat<UIMessage> {
  const open = chats.get(threadId)
  if (open) return open

  const chat = new Chat<UIMessage>({
    id: threadId,
    messages,
    transport: new DefaultChatTransport({
      api: `${env.apiBaseUrl}/chat/stream`,
      headers: async () => {
        const token = await getAccessToken()
        if (!token) throw new Error('Signed out')
        return { Authorization: `Bearer ${token}` }
      },
      // The backend reads only the newest message; earlier ones come from the database.
      prepareSendMessagesRequest: ({ id, messages }) => ({
        body: { threadId: id, messages: messages.slice(-1) },
      }),
    }),
    // The first answer gives the thread its title, and every answer moves it to the top.
    onFinish: () => void reloadThreads(),
  })
  chats.set(threadId, chat)
  return chat
}

/** Recover from a failed answer without saving the question twice. */
export async function retryAnswer(chat: Chat<UIMessage>): Promise<void> {
  // The backend saves an answer before sending it, so a dropped connection can hide a saved one.
  const { messages: saved } = await api.getThread(chat.id)
  const question = chat.messages.findLastIndex((message) => message.role === 'user')
  if (saved.length > question) {
    chat.messages = saved
    chat.clearError()
  } else {
    await chat.regenerate()
  }
}
