import type { Page } from '@playwright/test'

import { ask, expect, test } from './test.ts'

const QUESTION = 'A wrong answer, please'
const ANSWER = 'Apple spent $34,550 million'

const messages = (page: Page) => page.getByRole('log')
const input = (page: Page) => page.getByLabel('Your question')

/** One answered question, and then one that gets no answer. */
async function fail(page: Page): Promise<void> {
  await page.goto('/')
  await ask(page, 'A short question')
  await expect(messages(page).getByText(ANSWER)).toBeVisible()
  await ask(page, QUESTION)
  await expect(page.getByRole('alert')).toContainText('did not match the filings')
}

test('a question without an answer goes back into the input', async ({ page }) => {
  await fail(page)
  await expect(input(page)).toHaveValue(QUESTION)
  await expect(messages(page).getByText(QUESTION)).toHaveCount(0)
  const before = await messages(page).getByRole('article').allInnerTexts()

  await page.reload()
  await expect(messages(page).getByText(ANSWER)).toBeVisible()
  await expect(messages(page).getByText(QUESTION)).toHaveCount(0)
  expect(await messages(page).getByRole('article').allInnerTexts()).toEqual(before)
})

test('after an error, a changed question is answered', async ({ page }) => {
  await fail(page)
  await ask(page, 'A narrower question')
  await expect(messages(page).getByText('A narrower question')).toBeVisible()
  await expect(messages(page).getByText(ANSWER)).toHaveCount(2)
  await expect(page.getByRole('alert')).toHaveCount(0)
  await expect(input(page)).toHaveValue('')

  await page.reload()
  await expect(messages(page).getByText(ANSWER)).toHaveCount(2)
  await expect(messages(page).getByText(QUESTION)).toHaveCount(0)
})

for (const button of ['Try again', 'Send']) {
  test(`after an error, "${button}" asks the same question again`, async ({ page }) => {
    const ids: string[] = []
    page.on('request', (request) => {
      if (!request.url().endsWith('/chat/stream') || request.method() !== 'POST') return
      ids.push(request.postDataJSON().messages[0].id)
    })
    await fail(page)
    await page.getByRole('button', { name: button }).click()
    await expect(messages(page).getByText(QUESTION)).toHaveCount(1)
    await expect(page.getByRole('list', { name: 'Progress' })).toBeVisible()
    await expect(input(page)).toHaveValue('')
    await expect(page.getByRole('alert')).toContainText('did not match the filings')
    await expect(input(page)).toHaveValue(QUESTION)
    // With the same ID, it cannot be saved twice.
    expect(ids).toHaveLength(3)
    expect(ids[2]).toBe(ids[1])
  })
}

test('what was typed while waiting is not lost', async ({ page }) => {
  await page.goto('/')
  await ask(page, QUESTION)
  await expect(page.getByRole('list', { name: 'Progress' })).toBeVisible()
  await input(page).fill('My next question')
  await expect(page.getByRole('alert')).toBeVisible()
  await expect(input(page)).toHaveValue(`${QUESTION}\n\nMy next question`)
})

test('a new question also shows an answer that was saved after all', async ({ page }) => {
  await page.goto('/')
  await ask(page, 'Please answer late')
  await expect(page.getByRole('alert')).toContainText('The connection was lost')
  await ask(page, 'A short question')
  await expect(messages(page).getByText(ANSWER)).toHaveCount(2)
  await expect(messages(page).getByText('Please answer late')).toHaveCount(1)
  await expect(messages(page).getByText('A short question')).toHaveCount(1)
})
