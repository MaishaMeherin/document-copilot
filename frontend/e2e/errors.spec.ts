import type { Page } from '@playwright/test'

import { ask, expect, test } from './test.ts'

const LOST = 'The connection was lost. Try again to see whether the answer was saved.'
const FAILED = 'Something went wrong. Please try again.'

test('the reason why there is no answer is shown as the backend writes it', async ({ page }) => {
  await page.goto('/')
  await ask(page, 'A wrong answer')
  await expect(page.getByRole('alert')).toContainText(
    "The model's answer did not pass the check against the filings, even after a correction, so " +
      'it is not shown. The filings may still have the answer. Ask again, because the model ' +
      'writes a new one each time.',
  )
})

test('an unexpected failure is shown without details', async ({ page }) => {
  await page.goto('/')
  await ask(page, 'Now crash')
  await expect(page.getByRole('alert')).toContainText(FAILED)
})

for (const [status, body, message] of [
  [401, { detail: 'Invalid or expired token' }, 'Invalid or expired token'],
  [403, { detail: 'This thread belongs to another user' }, 'This thread belongs to another user'],
  [404, { detail: 'Thread not found' }, 'Thread not found'],
  [422, { detail: [{ type: 'value_error', loc: ['body', 'messages'] }] }, FAILED],
  [502, { detail: 'An upstream service failed. Please try again.' }, 'An upstream service failed.'],
  [500, 'Internal Server Error', FAILED],
] as const) {
  test(`a question refused with ${status} is explained`, async ({ page }) => {
    await refuse(page, status, body)
    await page.goto('/')
    await ask(page, 'How much was R&D?')
    const alert = page.getByRole('alert')
    await expect(alert).toContainText(message)
    await expect(alert).not.toContainText(/[{}[\]]/)
  })
}

test('it says so when the server cannot be reached', async ({ page }) => {
  await page.route('**/chat/stream', (route) => route.abort())
  await page.goto('/')
  await ask(page, 'How much was R&D?')
  await expect(page.getByRole('alert')).toContainText(
    'Could not reach the server. Please try again.',
  )
})

test('it says so when the connection is lost while waiting', async ({ page }) => {
  await page.goto('/')
  await ask(page, 'Please drop this')
  await expect(page.getByRole('alert')).toContainText(LOST)
})

test('trying again shows an answer that was saved after all', async ({ page }) => {
  await page.goto('/')
  await ask(page, 'Please answer late')
  await expect(page.getByRole('alert')).toContainText(LOST)
  await page.getByRole('button', { name: 'Try again' }).click()

  const messages = page.getByRole('log')
  await expect(messages.getByText('Apple spent $34,550 million')).toHaveCount(1)
  await expect(page.getByRole('alert')).toHaveCount(0)
  await page.reload()
  await expect(messages.getByText('Apple spent $34,550 million')).toHaveCount(1)
  await expect(messages.getByText('Please answer late')).toHaveCount(1)
})

test('trying again asks again if nothing was saved', async ({ page }) => {
  let asked = 0
  // Only the first time, so that the second is answered.
  await page.route('**/chat/stream', (route) =>
    route.request().method() === 'POST' && asked++ === 0 ? route.abort() : route.fallback(),
  )
  await page.goto('/')
  await ask(page, 'How much was R&D?')
  await page.getByRole('button', { name: 'Try again' }).click()
  const messages = page.getByRole('log')
  await expect(messages.getByText('Apple spent $34,550 million')).toHaveCount(1)
  await expect(messages.getByText('How much was R&D?')).toHaveCount(1)
})

async function refuse(page: Page, status: number, body: unknown): Promise<void> {
  await page.route('**/chat/stream', (route) =>
    route.request().method() === 'POST'
      ? route.fulfill({
          status,
          headers: { 'Access-Control-Allow-Origin': '*' },
          body: typeof body === 'string' ? body : JSON.stringify(body),
        })
      : route.fallback(),
  )
}
