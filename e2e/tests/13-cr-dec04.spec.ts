import { expect, test, type Page } from '@playwright/test'
import { configSql } from '../global-setup'
import { login, setAges, shot } from './helpers'

// Change requests of 4 Dec 2026:
// CR-6 room split by configuration: with "Rooms can be booked separately" off, guests book the whole villa only;
// CR-7 the advance is a flat amount or a percentage of the total;
// CR-8 one age box per guest (add / remove) on the occupancy page and the booking form.

const iso = (d: Date) => d.toLocaleDateString('en-CA')
const todayIST = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date())
function day(weeks: number, dow: number): string {
  const today = new Date(todayIST() + 'T00:00:00')
  const base = new Date(Math.max(today.getTime(), new Date('2027-01-04T00:00:00').getTime()))
  base.setDate(base.getDate() + 7 * weeks)
  while (base.getDay() !== dow) base.setDate(base.getDate() + 1)
  return iso(base)
}
const plus = (d: string, n: number) => { const x = new Date(d + 'T00:00:00'); x.setDate(x.getDate() + n); return iso(x) }
const rupees = async (page: Page, id: string) => Number((await page.getByTestId(id).innerText()).replace(/[^\d.]/g, ''))
const CI = day(12, 2)          // week 12 is not used by the other suites (and is inside the 120-day window)

test.describe.serial('Change requests of 4 Dec 2026', () => {
  test.afterAll(() => {
    // Back to the values the other suites expect.
    configSql("UPDATE resort_app.resort_configuration SET rooms_bookable_separately = TRUE, advance_type = 'FLAT', advance_amount = 1000")
  })

  test('E2E-CR6-01 rooms not let separately: the guest books the whole villa; CR-7 advance of 50 %', async ({ page }) => {
    configSql("UPDATE resort_app.resort_configuration SET rooms_bookable_separately = FALSE, advance_type = 'PERCENT', advance_amount = 50")
    await page.goto('/book')
    await expect(page.getByText(/^Book the whole (villa|resort)$/)).toBeVisible()
    await expect(page.getByTestId('whole-only-note')).toBeVisible()
    await expect(page.getByTestId('pick-whole')).toHaveClass(/on/)
    await expect(page.getByTestId('pick-room-R1')).toHaveCount(0)
    await page.getByTestId('check-in').fill(CI)
    await page.getByTestId('check-out').fill(plus(CI, 1))
    await page.getByTestId('adults').fill('4')
    await setAges(page, 'child-age', [6, 9])
    await shot(page, 'CR6-a-whole-villa-only-and-child-age-boxes')
    await page.getByTestId('get-quote').click()
    await expect(page.getByTestId('quote')).toContainText(/Whole (villa|resort)/)
    await expect(page.getByTestId('quote')).toContainText('2 children')
    await expect(page.getByTestId('q-advance-label')).toHaveText('Pay now (advance 50%)')
    const total = await rupees(page, 'q-total')
    expect(await rupees(page, 'q-advance')).toBe(Math.round(total / 2 / 10) * 10)
    await page.getByTestId('quote').scrollIntoViewIfNeeded()
    await shot(page, 'CR7-a-percentage-advance-in-quote')
  })

  test('E2E-CR6-02 rooms let separately: the guest can pick a room again', async ({ page }) => {
    configSql('UPDATE resort_app.resort_configuration SET rooms_bookable_separately = TRUE')
    await page.goto('/book')
    await expect(page.getByText(/^Book a room, or the whole (villa|resort)$/)).toBeVisible()
    await expect(page.getByTestId('pick-room-R1')).toBeVisible()
    await expect(page.getByTestId('whole-only-note')).toHaveCount(0)
    await shot(page, 'CR6-b-rooms-let-separately')
  })

  test('E2E-CR7-02 / CR8-01 administrator: new settings, percentage limit, and one age box per guest', async ({ page }) => {
    await login(page, 'admin1')
    await page.getByRole('link', { name: 'Resort configuration' }).click()
    await expect(page.getByTestId('cfg-rooms_bookable_separately')).toBeVisible()
    await expect(page.getByTestId('cfg-advance_type')).toBeVisible()
    await page.getByTestId('cfg-advance_type').selectOption('PERCENT')
    await page.getByTestId('cfg-advance_amount').fill('150')
    await page.getByTestId('save-config').click()
    await expect(page.getByTestId('config-message')).toContainText('percentage advance must be more than 0 and at most 100')
    await page.getByTestId('cfg-advance_type').scrollIntoViewIfNeeded()
    await shot(page, 'CR7-b-advance-type-setting-and-limit')

    await page.getByRole('link', { name: 'Occupancy & ages' }).click()
    await expect(page.getByTestId('age-list').locator('input')).toHaveCount(5)     // 35, 33, 13, 12, 6
    await page.getByTestId('add-age').click()
    await page.getByTestId('age-5').fill('70')
    await page.getByTestId('remove-age-0').click()                                  // removes the 35-year-old
    await page.getByTestId('check-occupancy').click()
    await expect(page.getByTestId('guest-table').locator('tbody tr')).toHaveCount(5)
    await expect(page.getByTestId('adult-count')).toHaveText('3')                   // 33, 13, 70
    await expect(page.getByTestId('child-count')).toHaveText('2')                   // 12, 6
    await shot(page, 'CR8-a-occupancy-one-age-box-per-guest')
  })
})
