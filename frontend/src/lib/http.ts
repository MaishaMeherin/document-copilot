import { env } from '@/lib/env'
import { getAccessToken } from '@/lib/supabase'

const TIMEOUT_MS = 15_000

export class ApiError extends Error {
  /** The HTTP status, or null when no response arrived. */
  readonly status: number | null

  constructor(message: string, status: number | null, options?: ErrorOptions) {
    super(message, options)
    this.name = 'ApiError'
    this.status = status
  }

  /** True when the backend is down, too slow, or blocked by CORS. */
  get isNetworkError(): boolean {
    return this.status === null
  }
}

/** Call the backend as the signed-in user and return its JSON. */
export async function request<T>(method: 'GET' | 'POST', path: string): Promise<T> {
  const response = await fetchAsUser(path, { method, signal: AbortSignal.timeout(TIMEOUT_MS) })
  return (await readJson(response).catch(throwNetworkError)) as T
}

/** Like fetch, but as the signed-in user, and every failure is an ApiError for the user to read. */
export async function fetchAsUser(path: string, init: RequestInit = {}): Promise<Response> {
  const token = await getAccessToken()
  if (!token) throw new ApiError('Please sign in again.', 401)

  const headers = new Headers(init.headers)
  headers.set('Authorization', `Bearer ${token}`)
  const response = await fetch(`${env.apiBaseUrl}${path}`, { ...init, headers }).catch(
    throwNetworkError,
  )
  if (response.ok) return response
  throw new ApiError(errorMessage(await readJson(response)), response.status)
}

function throwNetworkError(cause: unknown): never {
  throw new ApiError('Could not reach the server. Please try again.', null, { cause })
}

async function readJson(response: Response): Promise<unknown> {
  // A crash or a proxy can answer with plain text, and its status still matters.
  const text = await response.text()
  try {
    return JSON.parse(text)
  } catch (error) {
    if (response.ok) throw error
    return null
  }
}

function errorMessage(body: unknown): string {
  // FastAPI sends a string in `detail`, except for 422, where it is a list meant for developers.
  if (typeof body === 'object' && body !== null && 'detail' in body) {
    if (typeof body.detail === 'string') return body.detail
  }
  return 'Something went wrong. Please try again.'
}
