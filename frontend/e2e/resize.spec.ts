import { type Locator, type Page } from '@playwright/test'

import { ask, expect, test } from './test.ts'

const readWidth = async (it: Locator) => Math.round((await it.boundingBox())!.width)

const sidebar = (page: Page) => page.locator('[data-slot=sidebar-container]')
const source = (page: Page) => page.getByRole('complementary', { name: 'Source' })
const conversation = (page: Page) => page.getByRole('log').locator('..')
const edge = (page: Page, name: string) => page.getByRole('separator', { name })

async function drag(page: Page, handle: Locator, by: number): Promise<void> {
  const box = (await handle.boundingBox())!
  const [x, y] = [box.x + box.width / 2, box.y + box.height / 2]
  await page.mouse.move(x, y)
  await page.mouse.down()
  await page.mouse.move(x + by, y, { steps: 8 })
  await page.mouse.up()
}

async function openSource(page: Page): Promise<void> {
  await page.goto('/')
  await ask(page, 'A short question')
  await page.locator('.answer').getByRole('button', { name: 'Source 1:' }).click()
  await expect(source(page)).toBeVisible()
}

test('both panels get wider and narrower with the mouse', async ({ page }) => {
  await openSource(page)
  const conversations = edge(page, 'Width of the conversations')
  await drag(page, conversations, 80)
  expect(await readWidth(sidebar(page))).toBe(336)
  await drag(page, conversations, -120)
  expect(await readWidth(sidebar(page))).toBe(216)
  // The line only shows while the edge is used.
  await page.mouse.move(600, 400)
  await expect
    .poll(() => conversations.evaluate((it) => getComputedStyle(it, '::after').backgroundColor))
    .toBe('rgba(0, 0, 0, 0)')

  const before = await readWidth(source(page))
  await drag(page, edge(page, 'Width of the source'), -100)
  expect(await readWidth(source(page))).toBe(before + 100)
  await drag(page, edge(page, 'Width of the source'), 150)
  expect(await readWidth(source(page))).toBe(before - 50)
})

test('the widths are remembered, and a double-click resets them', async ({ page }) => {
  await openSource(page)
  const before = await readWidth(source(page))
  await drag(page, edge(page, 'Width of the conversations'), 60)
  await drag(page, edge(page, 'Width of the source'), -60)

  await openSource(page)
  expect(await readWidth(sidebar(page))).toBe(316)
  expect(await readWidth(source(page))).toBe(before + 60)

  await edge(page, 'Width of the conversations').dblclick()
  await edge(page, 'Width of the source').dblclick()
  await expect.poll(() => readWidth(sidebar(page))).toBe(256)
  expect(await readWidth(source(page))).toBe(before)
})

test('the arrow keys move the edges, and Escape still closes the source', async ({ page }) => {
  await openSource(page)
  const before = await readWidth(source(page))
  await edge(page, 'Width of the source').focus()
  await page.keyboard.press('ArrowLeft')
  expect(await readWidth(source(page))).toBe(before + 16)
  await page.keyboard.press('Escape')
  await expect(source(page)).toBeHidden()

  await edge(page, 'Width of the conversations').focus()
  await page.keyboard.press('ArrowRight')
  await expect.poll(() => readWidth(sidebar(page))).toBe(272)
  await page.keyboard.press('Home')
  await expect.poll(() => readWidth(sidebar(page))).toBe(192)
})

for (const width of [1024, 1280, 1440]) {
  test(`the conversation stays readable between wide panels at ${width} pixels`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 })
    await openSource(page)
    const shoot = async (name: string) => {
      if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/r-${width}-${name}.png` })
    }
    await shoot('default')
    // The source first, so that the sidebar has to take its room from it.
    await drag(page, edge(page, 'Width of the source'), -900)
    await shoot('source')
    await drag(page, edge(page, 'Width of the conversations'), 900)
    expect(await readWidth(sidebar(page))).toBe(Math.round(Math.min(384, width * 0.3)))
    expect(await readWidth(conversation(page))).toBeGreaterThanOrEqual(320)
    await shoot('both')
    await drag(page, edge(page, 'Width of the source'), 900)
    await drag(page, edge(page, 'Width of the conversations'), -900)
    expect(await readWidth(source(page))).toBe(256)
    expect(await readWidth(sidebar(page))).toBe(192)
    await shoot('narrow')
  })
}

test('the sidebar can still be hidden, and comes back as wide as before', async ({ page }) => {
  await page.goto('/')
  await drag(page, edge(page, 'Width of the conversations'), 50)
  const toggle = page.getByRole('button', { name: 'Toggle Sidebar' })
  await toggle.click()
  await expect(sidebar(page)).not.toBeInViewport()
  await expect(edge(page, 'Width of the conversations')).toHaveCount(0)
  await toggle.click()
  await expect(sidebar(page)).toBeInViewport({ ratio: 1 })
  expect(await readWidth(sidebar(page))).toBe(306)
})

test('the line that is read stays in place while the source is resized', async ({ page }) => {
  await page.goto('/')
  await ask(page, 'Show a table')
  const line = page.locator('.answer').getByRole('button', { name: 'Source 2:' }).nth(5)
  await line.click()
  const before = (await line.boundingBox())!.y
  await drag(page, edge(page, 'Width of the source'), -150)
  expect(Math.abs((await line.boundingBox())!.y - before)).toBeLessThan(40)
})
