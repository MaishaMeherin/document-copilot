import { request } from '@/lib/http'
import type { ChatMessage } from '@/lib/message'

export interface Thread {
  id: string
  /** Null until the first question is saved. */
  title: string | null
  createdAt: string
  updatedAt: string
}

export interface ThreadWithMessages extends Thread {
  messages: ChatMessage[]
}

export const api = {
  createThread: () => request<Thread>('POST', '/chat/threads'),
  listThreads: () => request<Thread[]>('GET', '/chat/threads'),
  getThread: (id: string) => request<ThreadWithMessages>('GET', `/chat/threads/${id}`),
}
