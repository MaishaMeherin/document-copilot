import { Chat } from '@ai-sdk/react'
import { DefaultChatTransport } from 'ai'
import { useOutletContext } from 'react-router-dom'

import { api } from '@/lib/api'
import { fetchAsUser } from '@/lib/http'
import type { ChatMessage } from '@/lib/message'

/** The backend rejects anything longer. */
export const MAX_QUESTION_LENGTH = 4000

export interface ChatContext {
  /** Conversations opened so far, by thread ID. They keep streaming while another is on screen. */
  chats: Map<string, Chat<ChatMessage>>
  reloadThreads: () => Promise<void>
}

export const useChatContext = () => useOutletContext<ChatContext>()

/** By thread ID. Kept here, so that the time is still right after a look at another conversation. */
const currentSteps = new Map<string, { id: string | undefined; since: number }>()

/** When the agent started what it is doing now, in milliseconds. */
export const getStepStart = (threadId: string) => currentSteps.get(threadId)?.since ?? Date.now()

/** Return the open chat for a thread, or start one from its saved messages. */
export function openChat(
  { chats, reloadThreads }: ChatContext,
  threadId: string,
  messages: ChatMessage[],
): Chat<ChatMessage> {
  const open = chats.get(threadId)
  if (open) return open

  const chat = new Chat<ChatMessage>({
    id: threadId,
    messages,
    // The backend saves a question with this ID, which has to be a UUID.
    generateId: () => crypto.randomUUID(),
    transport: new DefaultChatTransport({
      api: '/chat/stream',
      fetch: (path, init) => fetchAsUser(String(path), init),
      // The backend reads only the newest message; earlier ones come from the database.
      prepareSendMessagesRequest: ({ id, messages }) => ({
        body: { threadId: id, messages: messages.slice(-1) },
      }),
    }),
    onData: (part) => {
      if (part.type !== 'data-progress') return
      // A step that takes long is sent again, with the same ID.
      if (currentSteps.get(threadId)?.id === part.id) return
      currentSteps.set(threadId, { id: part.id, since: Date.now() })
    },
    // The first answer gives the thread its title, and every answer moves it to the top.
    onFinish: () => {
      currentSteps.delete(threadId)
      void reloadThreads()
    },
  })
  chats.set(threadId, chat)
  return chat
}

/** What to tell the user when a question got no answer. */
export function describeError(error: Error): string {
  // A stream that breaks off. The backend may still finish, and save the answer.
  if (error instanceof TypeError) {
    return 'The connection was lost. Try again to see whether the answer was saved.'
  }
  // The AI SDK's own errors are meant for developers. The others come from fetchAsUser, or from the
  // backend, which writes them for the user.
  if (error.name.startsWith('AI_')) return 'Something went wrong. Please try again.'
  return error.message
}

/** The newest question. After an error, it is the one without an answer. */
export const findQuestion = (messages: ChatMessage[]) =>
  messages.findLast((message) => message.role === 'user')

/** Ask the question without an answer again, or show its answer if there is one after all. */
export async function retryAnswer(chat: Chat<ChatMessage>): Promise<void> {
  // The same ID again, so that it cannot be saved twice.
  if (!(await showSaved(chat))) void chat.regenerate()
}

/** Remove the question without an answer, so that another can be asked. */
export async function giveUpQuestion(chat: Chat<ChatMessage>): Promise<void> {
  if (await showSaved(chat)) return
  const failed = findQuestion(chat.messages)
  chat.messages = chat.messages.slice(0, failed && chat.messages.indexOf(failed))
  chat.clearError()
}

/**
 * Show the saved messages if the newest question is among them. The backend saves an answer before
 * sending it, so a lost connection can hide a saved one.
 */
async function showSaved(chat: Chat<ChatMessage>): Promise<boolean> {
  const { messages: saved } = await api.getThread(chat.id)
  const question = findQuestion(chat.messages)
  if (!saved.some((message) => message.id === question?.id)) return false
  chat.messages = saved
  chat.clearError()
  return true
}
