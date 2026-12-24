import { ask, expect, test } from './test.ts'

test('an example fills the input, and is only sent by the user', async ({ page }) => {
  let requests = 0
  page.on('request', (request) => {
    if (request.url().includes('/chat/') && request.method() === 'POST') requests++
  })
  await page.goto('/')
  await expect(page.getByText('Apple, Amazon, Alphabet, Microsoft and NVIDIA')).toBeVisible()
  const example = page.getByRole('list', { name: 'Examples' }).getByRole('button').first()
  const question = await example.innerText()
  await example.click()
  const input = page.getByLabel('Your question')
  await expect(input).toHaveValue(question)
  await expect(input).toBeFocused()
  expect(requests).toBe(0)

  await page.keyboard.press('Enter')
  await expect(page.getByRole('log').getByText(question)).toBeVisible()
})

test('a question that the filings do not answer is marked, with what to do next', async ({ page }) => {
  await page.goto('/')
  await ask(page, 'Find nothing')
  const answer = page.getByRole('log').getByRole('article')
  await expect(answer).toContainText('No answer from the filings')
  await expect(answer).toContainText('I did not find how many iPhones')
  await expect(answer).toContainText('ask for one figure or topic')
  await page.reload()
  await expect(answer).toContainText('No answer from the filings')
})

test('an answered question has no such mark', async ({ page }) => {
  await page.goto('/')
  await ask(page, 'A short question')
  await expect(page.getByRole('heading', { name: 'Sources' })).toBeVisible()
  await expect(page.getByText('No answer from the filings')).toHaveCount(0)
})

test('a conversation without messages offers the examples too', async ({ page }) => {
  await page.goto('/')
  await ask(page, 'A wrong answer')
  await expect(page.getByRole('alert')).toBeVisible()
  await page.reload()
  await page.getByRole('list', { name: 'Examples' }).getByRole('button').first().click()
  await expect(page.getByLabel('Your question')).not.toHaveValue('')
})

test('while a conversation loads, its place is shown', async ({ page }) => {
  await page.goto('/')
  await ask(page, 'A short question')
  await expect(page.getByRole('heading', { name: 'Sources' })).toBeVisible()
  let load = () => {}
  const loaded = new Promise<void>((resolve) => (load = resolve))
  await page.route('**/chat/threads/*', async (route) => {
    await loaded
    await route.fallback()
  })
  await page.reload()
  // Exact, because the sidebar has "Loading conversations".
  const place = page.getByRole('status', { name: 'Loading conversation', exact: true })
  await expect(place).toBeVisible()
  load()
  await expect(page.getByRole('heading', { name: 'Sources' })).toBeVisible()
})
