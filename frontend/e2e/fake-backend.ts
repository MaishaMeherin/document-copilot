/**
 * Stands in for the backend and Supabase. It plays back the replies in replies/, which were recorded
 * from the real backend with a stand-in model (backend/evals/chat_without_groq.py). A word in the
 * question chooses the reply, as it does there. "drop" breaks off the connection, and
 * "late" does too, but the answer is saved all the same. Chats are kept in memory, apart for each token.
 */
import { randomUUID } from 'node:crypto'
import { readdirSync, readFileSync } from 'node:fs'
import { createServer, type IncomingMessage, type ServerResponse } from 'node:http'
import { setTimeout as sleep } from 'node:timers/promises'

const PORT = 8100
const PAUSE_MS = 100
const STEP_MS = 400
const WAIT_MS = 1500

interface Message {
  id: string
  role: 'user' | 'assistant'
  parts: { type: string; [field: string]: unknown }[]
}

interface Thread {
  id: string
  title: string | null
  createdAt: string
  updatedAt: string
  messages: Message[]
}

const folder = `${import.meta.dirname}/replies`
const replies = new Map(
  readdirSync(folder).map((file) => [
    file.replace('.txt', ''),
    readFileSync(`${folder}/${file}`, 'utf8').trimEnd().split('\n\n'),
  ]),
)

const threads = new Map<string, Thread & { token: string }>()

createServer((request, response) => {
  answer(request, response).catch((error: unknown) => {
    console.error(error)
    response.destroy()
  })
}).listen(PORT)

async function answer(request: IncomingMessage, response: ServerResponse): Promise<void> {
  response.setHeader('Access-Control-Allow-Origin', '*')
  response.setHeader('Access-Control-Allow-Headers', '*, Authorization')
  if (request.method === 'OPTIONS') return void response.writeHead(204).end()

  const token = request.headers.authorization ?? ''
  const own = [...threads.values()].filter((thread) => thread.token === token)
  const route = `${request.method} ${request.url}`

  if (route === 'POST /chat/stream') {
    const { threadId, messages } = await readBody(request)
    const thread = own.find((each) => each.id === threadId)
    if (!thread) return sendJson(response, 404, { detail: 'Thread not found' })
    return play(response, thread, messages.at(-1)!)
  }
  if (route === 'POST /chat/threads') {
    const now = new Date().toISOString()
    const thread = { id: randomUUID(), title: null, createdAt: now, updatedAt: now, messages: [] }
    threads.set(thread.id, { ...thread, token })
    return sendJson(response, 201, thread)
  }
  if (route === 'GET /chat/threads') {
    return sendJson(response, 200, own.toSorted((a, b) => b.updatedAt.localeCompare(a.updatedAt)))
  }
  if (route.startsWith('GET /chat/threads/')) {
    const thread = own.find((each) => request.url!.endsWith(each.id))
    return thread
      ? sendJson(response, 200, thread)
      : sendJson(response, 404, { detail: 'Thread not found' })
  }
  // The health check, and signing out.
  sendJson(response, 200, {})
}

async function play(response: ServerResponse, thread: Thread, question: Message): Promise<void> {
  const text = question.parts.map((part) => part.text ?? '').join('')
  const word = [...replies.keys()].find((each) => text.toLowerCase().includes(each)) ?? 'short'
  const events = replies.get(word)!
  const id = randomUUID()

  response.writeHead(200, {
    'Content-Type': 'text/event-stream',
    'x-vercel-ai-ui-message-stream': 'v1',
  })
  const reply: Message = { id, role: 'assistant', parts: readParts(events) }
  if (/drop|late/.test(text)) {
    response.write(`${events[0]}\n\n`)
    await sleep(PAUSE_MS)
    response.destroy()
    if (text.includes('late')) save(thread, question, reply)
    return
  }
  for (const event of events) {
    const data = event.replace('data: ', '')
    const type = data === '[DONE]' ? null : (JSON.parse(data) as { type: string }).type
    // Like the real backend, which saves an answer before it sends any of it.
    if (type === 'data-evidence') save(thread, question, reply)
    response.write(`${type === 'start' ? `data: ${JSON.stringify({ type, messageId: id })}` : event}\n\n`)
    const isWait = event.includes('Waiting for Groq')
    await sleep(isWait ? WAIT_MS : type === 'data-progress' ? STEP_MS : PAUSE_MS)
  }
  response.end()
}

function readParts(events: string[]): Message['parts'] {
  const chunks = events.slice(0, -1).map((event) => JSON.parse(event.replace('data: ', '')))
  return chunks
    .filter((chunk) => chunk.type === 'data-evidence' || chunk.type === 'text-delta')
    .map((chunk) => (chunk.delta ? { type: 'text', text: chunk.delta } : chunk))
}

function save(thread: Thread, question: Message, reply: Message): void {
  const isUuid = /^[\da-f]{8}(-[\da-f]{4}){3}-[\da-f]{12}$/.test(question.id)
  if (!isUuid || thread.messages.some((message) => message.id === question.id)) {
    throw new Error(`The database would refuse the question ${question.id}`)
  }
  thread.title ??= String(question.parts[0]!.text).slice(0, 80)
  thread.updatedAt = new Date().toISOString()
  thread.messages.push(question, reply)
}

async function readBody(
  request: IncomingMessage,
): Promise<{ threadId: string; messages: Message[] }> {
  let body = ''
  for await (const piece of request) body += piece
  return JSON.parse(body)
}

function sendJson(response: ServerResponse, status: number, body: unknown): void {
  response.writeHead(status, { 'Content-Type': 'application/json' }).end(JSON.stringify(body))
}
