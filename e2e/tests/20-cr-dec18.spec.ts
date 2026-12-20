import { expect, test } from '@playwright/test'
import { login, shot } from './helpers'

// Change request of 18 Dec 2026 (release 1.11.0): discount as % or amount, editable advance, mode of booking,
// security deposit at booking, every guest named at check-in with an ID photo by camera. Runs on the data in the
// database; the booking it holds is left to expire.

test('E2E-CR18-01 discount, advance, mode of booking and deposit on New booking; check-in page', async ({ page }) => {
  await login(page, 'admin1')
  await page.goto('/admin/configuration')
  const sources = page.getByTestId('booking-sources')
  await expect(sources.locator('tbody tr[data-testid^="bs-row-"]').nth(5)).toBeVisible()
  const names = await sources.locator('tbody input:not([type])').evaluateAll((els) => els.map((e) => (e as HTMLInputElement).value))
  for (const n of ['Phone call', 'WhatsApp', 'Walk-in', 'ECR Villa', 'Booking.com', 'Airbnb']) expect(names).toContain(n)
  await sources.scrollIntoViewIfNeeded()
  await shot(page, 'cr18-01-booking-sources')

  // a different weekday on each run (6 to 14 weeks ahead: bookings open 120 days ahead), so an earlier run's hold
  // does not get in the way
  const day = new Date(Date.now() + (42 + (Math.floor(Date.now() / 1000) % 56)) * 86400000).toISOString().slice(0, 10)
  await page.goto(`/new-booking?check_in=${day}`)
  await page.getByTestId('adults').fill('6')
  await page.getByTestId('manual-pct').fill('5%')
  await expect(page.getByTestId('manual-kind')).toHaveText('5% of the stay charges')
  await page.getByTestId('manual-pct').fill('300')
  await expect(page.getByTestId('manual-kind')).toHaveText('Flat ₹300 off')
  await page.getByTestId('manual-reason').fill('Repeat guest (test)')
  await page.getByTestId('staff-quote').click()
  await expect(page.getByTestId('q-advance')).toBeVisible()
  const advance = page.getByTestId('advance-amount')
  await expect(advance).not.toHaveValue('')
  await advance.fill('1500')
  await page.getByTestId('g-name').fill('Test Eighteen')
  await page.getByTestId('g-mobile').fill(`98765${String(Date.now()).slice(-5)}`)   // one hold per guest: a new number
  await page.getByTestId('g-source').selectOption({ label: 'Booking.com' })
  await expect(page.getByTestId('walkin-note')).toContainText('Booking.com: no payment link')
  // 1.11.2: "payment already received" is ticked for a source without a link; this test only holds the dates
  await expect(page.getByTestId('paid-now')).toBeChecked()
  await page.getByTestId('paid-now').uncheck()
  await page.getByTestId('dep-take').check()
  await page.getByTestId('dep-amount').fill('2500')
  await page.getByTestId('terms-read').check()
  await shot(page, 'cr18-02-new-booking')
  await page.getByTestId('staff-hold').click()
  const ref = (await page.getByTestId('staff-hold-ref').textContent())!.trim()

  await page.goto(`/bookings/${ref}`)
  await expect(page.getByTestId('ops-deposit')).toContainText('₹2,500 (CASH, taken at booking): HELD')
  await page.goto(`/bookings/${ref}/check-in`)
  await expect(page.getByTestId('checkin-guests')).toContainText('Take photo')
  await expect(page.getByTestId('ci-dep-taken')).toContainText('₹2,500')
  await shot(page, 'cr18-03-check-in')
})
