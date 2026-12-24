import { ask, expect, test } from './test.ts'

const WAITING = "Waiting for Groq's limit per minute, about 20 seconds"

test('each step is added to the list, until the answer is there', async ({ page }) => {
  await page.goto('/')
  await ask(page, 'Please wait')
  const steps = page.getByRole('list', { name: 'Progress' }).getByRole('listitem')
  await expect(steps.first()).toContainText('Reading your question')
  await expect(steps).toContainText([
    'Reading your question, done',
    'Searching the 10-Ks of AAPL for fiscal 2025, done',
    'Reading the passages found, done',
    `${WAITING}, in progress`,
  ])
  // The wait is sent twice, but adds one line, and shows how long it has taken.
  await expect(steps.last()).toContainText(/[1-9]\d* s$/)
  await expect(steps).toHaveCount(4)
  await expect(steps).toHaveCount(5)

  await expect(page.getByText('Apple spent $34,550 million')).toBeVisible()
  await expect(steps).toHaveCount(0)
})

test('the time goes on while another conversation is open', async ({ page }) => {
  await page.goto('/')
  await ask(page, 'Please wait')
  const current = page.getByText(WAITING)
  await expect(current).toBeVisible()
  await page.getByRole('link', { name: 'New chat' }).click()
  await expect(current).toHaveCount(0)
  await page.waitForTimeout(1000)
  await page.goBack()
  await expect(page.getByText(WAITING).locator('..')).toContainText(/[1-9]\d* s$/, { timeout: 500 })
})

test('no part of an answer is shown before it is checked', async ({ page }) => {
  await page.goto('/')
  await ask(page, 'Please wait')
  await expect(page.getByText(WAITING)).toBeVisible()
  await expect(page.getByRole('log')).not.toContainText('Apple spent')
})
