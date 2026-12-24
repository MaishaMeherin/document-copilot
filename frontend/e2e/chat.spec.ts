import { ask, expect, test } from './test.ts'

test('a question gets its answer, which is still there after a reload', async ({ page }) => {
  await page.goto('/')
  await ask(page, 'How much did Apple spend on R&D in fiscal 2025?')
  const messages = page.getByRole('log')
  const answer = messages.getByText('Apple spent $34,550 million on R&D in fiscal 2025')
  await expect(answer).toBeVisible()

  await page.reload()
  await expect(answer).toBeVisible()
  await expect(messages.getByText('How much did Apple spend')).toHaveCount(1)
  // The first question is the title of the conversation.
  await expect(page.getByRole('link', { name: 'How much did Apple spend' })).toBeVisible()
})
