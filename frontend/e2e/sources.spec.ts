import { ask, expect, openAnswer, readRecorded, readWords, test } from './test.ts'

test('passage IDs become the numbers of the sources, however they are written', async ({ page }) => {
  const evidence = readRecorded('short')
  const text =
    'One [P2]. Both [P2][P1]. A list [P2, P1]. Other brackets 【P1】. With words [P1, first table].\n\n' +
    '| Year | Sales |\n| - | - |\n| 2025 | 34,550 [P2] |'
  await openAnswer(page, text, evidence)
  const answer = page.locator('.answer')
  await expect(answer.locator('p')).toHaveText(
    'One1. Both12. A list12. Other brackets2. With words [2, first table].',
  )
  await expect(answer.getByRole('cell').last()).toHaveText('34,5501')
  await expect(answer.getByRole('button', { name: /^Source \d: Apple Inc\./ })).toHaveCount(8)
})

for (const [word, name] of [
  ['short', 'with text only'],
  ['table', 'with a table'],
  ['cover', 'without a page number'],
] as const) {
  test(`a click opens the filing's own words: a passage ${name}`, async ({ page }) => {
    const { citations } = readRecorded(word)
    const number = word === 'short' ? 2 : 1
    const passage = citations[number - 1]!
    await page.goto('/')
    await ask(page, `Please: ${word}`)
    await page.locator('.answer').getByRole('button', { name: `Source ${number}:` }).first().click()

    const panel = page.getByRole('complementary', { name: 'Source' })
    const place = passage.page === null ? 'PageNot numbered' : `Page${passage.page}`
    await expect(panel).toContainText(place)
    await expect(panel).toContainText('10-K for fiscal 20')
    await expect(panel.getByText(/^(January|February|October) \d+, 20\d\d$/)).toBeVisible()
    await expect(panel.getByRole('link', { name: 'sec.gov' })).toHaveAttribute('href', passage.sourceUrl)
    const words = await panel.locator('[data-passage]').innerText()
    expect(readWords(words)).toEqual(readWords(passage.text))
  })
}

test('the open source is marked in the text and in the list, and the line stays in place', async ({
  page,
}) => {
  await page.goto('/')
  await ask(page, 'Show a table')
  const inText = page.locator('.answer').getByRole('button', { name: 'Source 2:' })
  const inList = page.getByRole('listitem').getByRole('button', { name: '2 Amazon.com' })
  const clicked = inText.nth(5)
  await clicked.scrollIntoViewIfNeeded()
  const before = (await clicked.boundingBox())!
  await clicked.click()

  await expect(inText.first()).toHaveAttribute('aria-current', 'true')
  await expect(inList).toHaveAttribute('aria-current', 'true')
  expect(Math.abs((await clicked.boundingBox())!.y - before.y)).toBeLessThan(2)

  await page.getByRole('listitem').getByRole('button', { name: '1 Amazon.com' }).click()
  await expect(inList).not.toHaveAttribute('aria-current')
  const panel = page.getByRole('complementary', { name: 'Source' })
  await expect(panel).toHaveCount(1)
  await panel.getByRole('button', { name: 'Close the source' }).click()
  await expect(panel).toBeHidden()
  await expect(page.locator('[aria-current="true"]')).toHaveCount(0)
})

test('hovering shows a preview below the cited line', async ({ page }) => {
  await page.goto('/')
  await ask(page, 'A short question')
  const citation = page.locator('.answer').getByRole('button', { name: 'Source 2:' })
  await citation.hover()
  const preview = page.locator('[data-slot=hover-card-content]')
  await expect(preview).toContainText('Apple Inc.10-K for fiscal 2025, page 24The growth in R&D')
  const [line, card] = [await citation.boundingBox(), await preview.boundingBox()]
  expect(card!.y).toBeGreaterThanOrEqual(line!.y + line!.height)

  await citation.click()
  await expect(preview).toBeHidden()
  await expect(page.getByRole('complementary', { name: 'Source' })).toBeVisible()
})

test('previews and sources work with the keyboard alone', async ({ page }) => {
  await page.goto('/')
  await ask(page, 'A short question')
  const citation = page.locator('.answer').getByRole('button', { name: 'Source 1:' })
  await expect(citation).toBeVisible()
  // From the input back to the first citation: the send button is off, and there are two in the list.
  await page.getByLabel('Your question').focus()
  for (let step = 0; step < 4; step++) await page.keyboard.press('Shift+Tab')
  await expect(citation).toBeFocused()
  const preview = page.locator('[data-slot=hover-card-content]')
  await expect(preview).toContainText('Apple Inc.')
  await page.keyboard.press('Escape')
  await expect(preview).toBeHidden()

  await page.keyboard.press('Enter')
  const panel = page.getByRole('complementary', { name: 'Source' })
  await expect(panel.getByRole('heading')).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(panel).toBeHidden()
  await expect(citation).toBeFocused()
})
