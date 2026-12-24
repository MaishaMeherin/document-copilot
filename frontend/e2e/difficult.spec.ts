import { type Evidence, expect, openAnswer, readRecorded, test } from './test.ts'

const SENTENCE =
  'How did operating income, net sales and the operating margin of each segment change, and why? '
const QUESTION = SENTENCE.repeat(50).slice(0, 4000)
// From Microsoft's and Alphabet's filings: the widest table, the longest section and the longest word.
const PASSAGE = [
  'The components of long-term debt were as follows (investor.apple.com/investor-relations/sec-filings/default.aspx):',
  '',
  '| (In millions, issuance by calendar year) | Maturities (calendar year) |  |  | Stated Interest Rate |  |  | Effective Interest Rate |  |  | June 30, 2025 | June 30, 2024 |',
  '| - | - | - | - | - | - | - | - | - | - | - | - |',
  '| 2013 issuance of $5.2 billion |  |  | 2043 | 3.75% | - | 4.88% | 3.83% | - | 4.92% | $314 | $314 |',
  '| 2013 issuance of €4.1 billion | 2028 | - | 2033 | 2.63% | - | 3.13% | 2.69% | - | 3.22% | 2,700 | 2,465 |',
].join('\n')
const SECTION =
  'PART I > ITEM 1A. RISK FACTORS > Risks Related to our Industry > Data privacy and security ' +
  'concerns relating to our technology and our practices could harm our reputation, cause us to ' +
  'incur significant liability, and deter current and potential users or customers from using our ' +
  'products and services. Computer viruses, software bugs or defects, security breaches, and ' +
  "attacks on our systems could result in the improper disclosure and use of user data and interference with our users' and customers' ability to use our products and services."

function makeDifficult(): Evidence {
  const evidence = readRecorded('long')
  const [first, ...others] = evidence.citations
  return { ...evidence, citations: [{ ...first!, section: SECTION, text: PASSAGE }, ...others] }
}

const TEXT = `${'| A '.repeat(6)}| Where the filing reports it |
${'| - '.repeat(7)}|
${'| 279,833 [P1] '.repeat(6)}| In the note on segments, next to the other segments [P1][P2][P3] |

A word that is too long: ${'investor.apple.com/investor-relations/sec-filings/'.repeat(3)} [P1].

1. First [P4][P5][P6][P7][P8][P9][P10]
2. Second`

for (const width of [853, 1024, 1280, 1440]) {
  test(`difficult data keeps its place at ${width} pixels`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 })
    const evidence = makeDifficult()
    const ids = evidence.citations.map(({ id }) => id)
    // The recorded IDs are in the order of first use, so number them from 1 again.
    evidence.citations.forEach((citation, index) => (citation.id = `P${index + 1}`))
    evidence.calculations = evidence.calculations.map((line) =>
      line.replace(/P\d+/, (id) => `P${ids.indexOf(id) + 1}`),
    )
    await page.route('**/chat/threads', (route) =>
      route.fulfill({
        headers: { 'Access-Control-Allow-Origin': '*' },
        json: Array.from({ length: 60 }, (_, index) => ({
          id: `00000000-0000-4000-8000-${String(index).padStart(12, '0')}`,
          title: index % 3 === 0 ? 'R&D?' : SENTENCE.slice(0, 80),
          createdAt: '2026-12-24T00:00:00Z',
          updatedAt: '2026-12-24T00:00:00Z',
        })),
      }),
    )
    await openAnswer(page, TEXT, evidence, QUESTION)
    const answer = page.getByRole('log').getByRole('article')
    await expect(answer.locator('.answer')).toBeInViewport()
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/w-${width}-a.png` })

    await answer.getByRole('button', { name: 'Source 1:' }).first().click()
    const panel = page.getByRole('complementary', { name: 'Source' })
    await expect(panel).toContainText('Data privacy and security')
    const rowName = panel.getByRole('cell', { name: '2013 issuance of $5.2 billion' })
    await expect(rowName).toHaveCSS('text-align', 'left')
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/w-${width}-b.png` })
    for (const region of [panel, page.getByRole('log').locator('..')]) {
      const [content, box] = await region.evaluate((it) => [it.scrollWidth, it.clientWidth])
      expect(content).toBeLessThanOrEqual(box!)
    }
    await expect(panel.getByRole('button', { name: 'Close the source' })).toBeInViewport()
    // However long the passage is.
    await panel.getByRole('link').scrollIntoViewIfNeeded()
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/w-${width}-c.png` })
    await expect(panel.getByRole('button', { name: 'Close the source' })).toBeInViewport()
    await expect(page.getByRole('button', { name: 'Sign out' })).toBeInViewport()
  })
}
