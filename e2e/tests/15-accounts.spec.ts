import { expect, test, type Page } from '@playwright/test'
import { login, shot } from './helpers'

/** The month view has a Year and a Month picker (11 Dec 2026). */
const pick = async (page: Page, year: string, month: string) => {
  await page.getByTestId('acc-year-sel').selectOption(year)
  await page.getByTestId('acc-mon-sel').selectOption(month)
}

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

  await pick(page, '2021', '4')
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
  await pick(page, '2021', '4')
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

test('E2E-ACC-02 the administrator adds and deletes heads; other income counts in the profit', async ({ page }) => {
  await login(page, 'admin1')
  await page.goto('/admin/configuration')
  const panel = page.getByTestId('account-categories')
  await expect(panel.getByTestId('cat-expense-EB')).toBeVisible()
  await panel.getByTestId('cat-new-expense').fill('Diesel E2E')
  await panel.getByTestId('cat-add-expense').click()
  await expect(panel.getByTestId('cat-message')).toContainText('Diesel E2E added')
  await expect(panel.getByTestId('cat-expense-DIESEL_E2E')).toBeVisible()
  await panel.getByTestId('cat-new-income').fill('Hall rent E2E')
  await panel.getByTestId('cat-add-income').click()
  await expect(panel.getByTestId('cat-income-HALL_RENT_E2E')).toBeVisible()
  await panel.scrollIntoViewIfNeeded()
  await shot(page, 'ACC-02a-account-categories', true)

  // The new heads are offered in Accounts; other income is added to the total income and the profit.
  await page.getByRole('link', { name: 'Accounts' }).click()
  await pick(page, '2021', '4')
  await expect(page.getByTestId('acc-year-sel')).toHaveValue('2021')
  await expect(page.getByTestId('acc-mon-sel')).toHaveValue('4')
  await expect(page.locator('[data-testid="exp-head"] option[value="DIESEL_E2E"]')).toHaveCount(1)
  await page.getByTestId('inc-date').fill('2021-04-10')
  await page.getByTestId('inc-head').selectOption('HALL_RENT_E2E')
  await page.getByTestId('inc-amount').fill('5000')
  await page.getByTestId('inc-from').fill('Function hall (e2e)')
  await page.getByTestId('inc-save').click()
  await expect(page.getByTestId('acc-message')).toContainText('Saved: Hall rent E2E')
  await expect(page.getByTestId('acc-inc-HALL_RENT_E2E')).toHaveText('₹5,000')
  await expect(page.getByTestId('acc-total-income')).toHaveText('₹5,000')
  await expect(page.getByTestId('acc-profit')).toHaveText('Profit ₹5,000')
  await shot(page, 'ACC-02b-other-income', true)
  await page.getByTestId('acc-prev').click()
  await expect(page.getByTestId('acc-mon-sel')).toHaveValue('3')
  await page.getByTestId('acc-next').click()
  await expect(page.getByTestId('acc-mon-sel')).toHaveValue('4')
  page.on('dialog', (d) => d.accept('e2e test entry'))
  await page.locator('[data-testid^="inc-void-"]').first().click()
  await expect(page.getByTestId('acc-total-income')).toHaveText('₹0')

  // Delete: the unused expense head goes; the income head has an (voided) entry, so it is kept for it.
  await page.goto('/admin/configuration')
  await panel.getByTestId('cat-del-expense-DIESEL_E2E').click()
  await expect(panel.getByTestId('cat-message')).toContainText('Diesel E2E deleted')
  await expect(panel.getByTestId('cat-expense-DIESEL_E2E')).toHaveCount(0)
  await panel.getByTestId('cat-del-income-HALL_RENT_E2E').click()
  await expect(panel.getByTestId('cat-message')).toContainText('keep it')
  await expect(panel.getByTestId('cat-income-HALL_RENT_E2E')).toHaveCount(0)
  await expect(panel.getByTestId('cat-income')).toContainText('Removed, kept for old entries: Hall rent E2E')
})
