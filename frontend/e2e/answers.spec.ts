import { readFileSync } from 'node:fs'

import { ask, expect, openAnswer, readRecorded, test } from './test.ts'

test("the agent's real answer about Amazon is shown as a table", async ({ page }) => {
  const file = `${import.meta.dirname}/../../backend/tests/grounding/amazon_answer.json`
  const { answer, calculations, passages } = JSON.parse(readFileSync(file, 'utf8'))
  const [template] = readRecorded('table').citations
  const citations = ['P1', 'P22', 'P4', 'P11', 'P5', 'P21'].map((id) => ({
    ...template!,
    id,
    text: passages[id].text,
  }))
  await openAnswer(page, answer, { answered: true, citations, calculations })

  const table = page.getByRole('log').getByRole('table')
  await expect(table.getByRole('row')).toHaveCount(16)
  await expect(table.getByRole('columnheader')).toHaveCount(5)
  await expect(table.getByRole('button', { name: /^Source/ })).toHaveCount(30)
  await expect(table.getByRole('row').nth(1)).toHaveText('2021AWS18,532162,202229.8%')
  await expect(page.getByRole('log')).not.toContainText(/\[P|\| /)
})

test('a table that is too wide scrolls inside the answer', async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 768 })
  await page.goto('/')
  await ask(page, 'A long answer')
  const table = page.getByRole('log').getByRole('group', { name: 'Table' })
  await expect(table.getByRole('columnheader')).toHaveCount(7)
  await table.focus()
  await page.keyboard.press('End')
  await page.keyboard.press('ArrowRight')
  await expect.poll(() => table.evaluate((element) => element.scrollLeft)).toBeGreaterThan(0)
})

test('HTML and links in an answer stay text', async ({ page }) => {
  const text = 'Before <img src="x" onerror="document.title = \'run\'"> <b>bold</b> [link](https://a.example)'
  await openAnswer(page, text, { answered: true, citations: [], calculations: [] })
  const answer = page.getByRole('log').getByRole('article')
  await expect(answer).toContainText('<b>bold</b> link')
  await expect(answer.locator('img, b, a')).toHaveCount(0)
  await expect(page).toHaveTitle('Document Copilot')
})

test('a long answer is shown from its start, also after a reload', async ({ page }) => {
  await page.goto('/')
  await ask(page, 'Show a table')
  const start = page.getByRole('heading', { name: 'Segment results' })
  await expect(start).toBeInViewport()
  await expect(page.getByText('Show a table').first()).toBeInViewport()
  await page.reload()
  await expect(start).toBeInViewport()
})

test('calculations have their result first, and their source to open', async ({ page }) => {
  await page.goto('/')
  await ask(page, 'Show a table')
  const calculations = page.getByRole('log').locator('section', { hasText: 'Calculations' })
  await expect(calculations.getByRole('listitem')).toHaveCount(15)
  // Each margin in the table has its line.
  const margins = await page.getByRole('row').locator('td:last-child').allTextContents()
  const results = await calculations.locator('li > span:first-child').allTextContents()
  expect(results).toEqual(margins)

  const line = calculations.getByRole('listitem').nth(8)
  await expect(line).toHaveText('27.1%= 24,631 / 90,7572')
  await line.getByRole('button', { name: 'Source 2' }).click()
  await expect(page.getByRole('complementary', { name: 'Source' })).toContainText('Amazon.com, Inc.')
})

test('says what was not checked, and that each question is answered on its own', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByText('Each question is answered on its own')).toBeVisible()
  await ask(page, 'A short question')
  const note = page.getByText('Statements in words were not')
  await expect(note).toBeVisible()
  await expect(page.getByText('Calculations', { exact: true })).toBeHidden()
  await page.reload()
  await expect(note).toBeVisible()

  await page.getByRole('link', { name: 'New chat' }).click()
  await expect(page.getByRole('heading', { name: 'What do you want to know?' })).toBeVisible()
  await ask(page, 'Find nothing')
  await expect(page.getByText('I did not find how many iPhones')).toBeVisible()
  await expect(note).toBeHidden()
})
