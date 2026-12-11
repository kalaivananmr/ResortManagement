import { expect, test } from '@playwright/test'
import { login, shot } from './helpers'

// Accounts (change request of 10 Dec 2026): expenses under fixed heads, monthly profit or loss, and the
// financial-year summary with a CSV for the accountant. Runs on the data already in the database
// (cr-dec09.config.ts, no reset): it enters its expenses in April 2021, which has no other data, and voids them at
// the end (voided expenses stay in the list, struck through, and do not count).

test('E2E-ACC-01 enter expenses, see the month profit or loss, the 40A(3) cash warning, the year summary and CSV', async ({ page }) => {
  await login(page, 'accounts1')
  await page.getByRole('link', { name: 'Accounts' }).click()
  await expect(page).toHaveURL(/\/accounts$/)
  await expect(page.getByTestId('acc-cards')).toBeVisible()
  await shot(page, 'ACC-01a-this-month', true)

  await page.getByTestId('acc-month').fill('2021-04')
  await expect(page.getByTestId('acc-turnover')).toHaveText('₹0')
  const add = async (date: string, head: string, amount: string, mode: string, paidTo: string, note = '') => {
    await page.getByTestId('exp-date').fill(date)
    await page.getByTestId('exp-head').selectOption(head)
    await page.getByTestId('exp-amount').fill(amount)
    await page.getByTestId('exp-mode').selectOption(mode)
    await page.getByTestId('exp-paid-to').fill(paidTo)
    await page.getByTestId('exp-note').fill(note)
    await page.getByTestId('exp-save').click()
  }
  await add('2021-04-05', 'EB', '1500', 'BANK', 'TNEB (e2e test)')
  await expect(page.getByTestId('acc-message')).toContainText('Saved: Electricity (EB)')
  await expect(page.getByTestId('acc-head-EB')).toHaveText('₹1,500')
  await add('2021-04-06', 'GROCERY', '12000', 'CASH', 'Test Stores (e2e)')
  await expect(page.getByTestId('acc-message')).toContainText('40A(3)')
  await expect(page.getByTestId('acc-entries')).toContainText('over ₹10,000 cash')
  await page.getByTestId('exp-head').selectOption('OTHER')
  await expect(page.getByTestId('exp-save')).toBeDisabled()                      // Other needs a note
  await expect(page.getByTestId('acc-expenses')).toHaveText('₹13,500')
  await expect(page.getByTestId('acc-profit')).toHaveText('Loss ₹13,500')
  await shot(page, 'ACC-01b-month-with-expenses', true)

  await page.getByTestId('acc-tab-year').click()
  await page.getByTestId('acc-fy').selectOption('2021')
  await expect(page.getByTestId('acc-year-2021-04')).toContainText('Loss ₹13,500')
  await expect(page.getByTestId('acc-year-Total')).toContainText('Loss ₹13,500')
  const [download] = await Promise.all([page.waitForEvent('download'), page.getByTestId('acc-csv').click()])
  expect(download.suggestedFilename()).toBe('profit_and_loss_FY2021-22.csv')
  await shot(page, 'ACC-01c-financial-year', true)

  // Clean up: void both (a mistake is voided with a reason, never deleted).
  await page.getByTestId('acc-tab-month').click()
  await page.getByTestId('acc-month').fill('2021-04')
  await expect(page.getByTestId('acc-expenses')).toHaveText('₹13,500')
  page.on('dialog', (d) => d.accept('e2e test entry'))
  const voids = page.locator('[data-testid^="exp-void-"]')
  await expect(voids).toHaveCount(2)
  await voids.first().click()
  await expect(page.getByTestId('acc-expenses')).toHaveText('₹12,000')
  await voids.first().click()
  await expect(page.getByTestId('acc-expenses')).toHaveText('₹0')
  await expect(voids).toHaveCount(0)
  await expect(page.getByTestId('acc-message')).toContainText('Expense voided')
  await shot(page, 'ACC-01d-voided', true)
})
