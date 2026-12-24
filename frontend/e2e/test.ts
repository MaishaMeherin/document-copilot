import { randomUUID } from 'node:crypto'
import { readFileSync } from 'node:fs'

import { expect, test as base, type Page } from '@playwright/test'

export { expect }

/**
 * Every test is signed in as a user of its own, and fails on a console error, a request to another
 * computer, or sideways scrolling.
 */
export const test = base.extend({
  page: async ({ page }, provide) => {
    await page.addInitScript(
      ([token]) => {
        const session = {
          access_token: token,
          refresh_token: 'made-up',
          token_type: 'bearer',
          expires_in: 3600,
          expires_at: Math.floor(Date.now() / 1000) + 3600,
          user: { id: token, email: 'analyst@example.com' },
        }
        // The key that supabase-js derives from the address in playwright.config.ts.
        localStorage.setItem('sb-localhost-auth-token', JSON.stringify(session))
      },
      [randomUUID()],
    )
    const errors: string[] = []
    page.on('request', (request) => {
      const url = new URL(request.url())
      if (url.hostname !== 'localhost') errors.push(`Request to ${url.origin}`)
    })
    page.on('pageerror', (error) => errors.push(error.message))
    page.on('console', (message) => {
      // Chrome reports every refused request too, and some tests refuse them on purpose.
      const isRefused = message.text().startsWith('Failed to load resource')
      if (message.type() === 'error' && !isRefused) errors.push(message.text())
    })

    await provide(page)

    expect(errors).toEqual([])
    const sideways = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    )
    expect(sideways).toBe(0)
  },
})

export async function ask(page: Page, question: string): Promise<void> {
  await page.getByLabel('Your question').fill(question)
  await page.getByRole('button', { name: 'Send' }).click()
}

export interface Evidence {
  answered: boolean
  citations: {
    id: string
    page: number | null
    section: string | null
    text: string
    sourceUrl: string
  }[]
  calculations: string[]
}

/** Open a conversation with one saved answer, for texts that no recorded reply has. */
export async function openAnswer(
  page: Page,
  text: string,
  evidence: Evidence,
  question = 'My question',
): Promise<void> {
  const [threadId, now] = [randomUUID(), new Date().toISOString()]
  const messages = [
    { id: randomUUID(), role: 'user', parts: [{ type: 'text', text: question }] },
    {
      id: randomUUID(),
      role: 'assistant',
      parts: [
        { type: 'data-evidence', data: evidence },
        { type: 'text', text },
      ],
    },
  ]
  await page.route(`**/chat/threads/${threadId}`, (route) =>
    route.fulfill({
      json: { id: threadId, title: 'My question', createdAt: now, updatedAt: now, messages },
      headers: { 'Access-Control-Allow-Origin': '*' },
    }),
  )
  await page.goto(`/chat/${threadId}`)
}

/** What a recorded reply sent with its answer. */
export function readRecorded(word: string): Evidence {
  const reply = readFileSync(`${import.meta.dirname}/replies/${word}.txt`, 'utf8')
  const event = reply.split('\n\n').find((each) => each.includes('data-evidence'))!
  return (JSON.parse(event.replace('data: ', '')) as { data: Evidence }).data
}

/** The words of a passage, without the lines that its tables have in the database. */
export const readWords = (text: string) =>
  text
    .replace(/^[|\s-]+$/gm, '')
    .split(/[|\s]+/)
    .filter(Boolean)
