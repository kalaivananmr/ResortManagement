import { type Page, expect, test } from '@playwright/test'
import { login, shot } from './helpers'

// Change request of 13 Dec 2026: wherever dates are picked for a booking, the calendar shows each day's
// availability in the Availability page's colours (available green, booked, in progress, blocked), and a stay
// is picked by clicking the check-in day and then the check-out day. Runs on the data in the database.

const plus = (days: number) => new Date(Date.now() + days * 86400000).toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })

/** The first green day from `from` days ahead whose next night is green too. */
async function twoFreeNights(page: Page, from: number) {
  for (let i = from; i < from + 25; i++) {
    const a = page.getByTestId(`pick-day-${plus(i)}`), b = page.getByTestId(`pick-day-${plus(i + 1)}`)
    if (await a.count() && await b.count() && await a.getAttribute('data-status') === 'FREE' && await b.getAttribute('data-status') === 'FREE') return i
  }
  throw new Error('no two free nights in view')
}

async function pickStay(page: Page) {
  const cal = page.getByTestId('pick')
  await expect(cal).toBeVisible()
  await expect(cal.locator('[data-status="FREE"]').first()).toBeVisible()
  await expect(cal.locator('[data-status="FREE"]').first()).toHaveCSS('background-color', 'rgb(63, 98, 18)')   // green
  if (!(await cal.locator(`[data-testid="pick-day-${plus(3)}"]`).count())) await page.getByTestId('pick-next').click()
  const i = await twoFreeNights(page, 3).catch(async () => { await page.getByTestId('pick-next').click(); return twoFreeNights(page, 3) })
  await page.getByTestId(`pick-day-${plus(i)}`).click()
  await expect(page.getByTestId('pick-hint')).toContainText('check-out')
  await page.getByTestId(`pick-day-${plus(i + 2)}`).click()
  await expect(page.getByTestId('check-in')).toHaveValue(plus(i))
  await expect(page.getByTestId('check-out')).toHaveValue(plus(i + 2))
  await expect(page.getByTestId(`pick-day-${plus(i)}`)).toHaveClass(/sel/)
  return i
}

test('E2E-CR13-01 new phone booking: the calendar shows availability and picks the stay', async ({ page }) => {
  await login(page, 'reservations1')
  await page.goto('/new-booking')
  await pickStay(page)
  // a taken night cannot be a check-in
  const taken = page.getByTestId('pick').locator('[data-status="BOOKED"], [data-status="HELD"], [data-status="BLOCKED"]').first()
  if (await taken.count()) await expect(taken).toBeDisabled()
  await page.getByTestId('pick').scrollIntoViewIfNeeded()
  await shot(page, 'CR13-01-new-booking-calendar')
})

test('E2E-CR13-02 the guest booking page: the same calendar', async ({ page }) => {
  await page.goto('/book')
  await pickStay(page)
  await page.getByTestId('pick').scrollIntoViewIfNeeded()
  await shot(page, 'CR13-02-guest-booking-calendar')
})
