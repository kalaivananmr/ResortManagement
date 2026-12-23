import { execFileSync } from 'node:child_process'
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'
import { agesOf, login, setAges, shot } from './helpers'

// Phase 2: booking engine (A5.1-A5.5, A5.7, A5.10, A5.11, A9, A9.2, A9.3, A10, A16) with the
// decisions of 28 Nov 2026: rooms let separately or together, tax added on top, nearest Rs 10, OTP only.
// Seed TEST DATA: room weekday 4,000 / weekend 5,000 / festival 6,500; whole resort 11,000;
// extra adult 750, extra child 350; children <= 5 free; GST 5% up to 7,500 per room-night, 18% above.

const iso = (d: Date) => d.toLocaleDateString('en-CA')
/** A Tuesday `weeks` weeks after the seeded festival period (24 Dec - 1 Jan). */
function tuesday(weeks: number): string {
  const today = new Date(new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date()) + 'T00:00:00')
  const base = new Date(Math.max(today.getTime(), new Date('2027-01-04T00:00:00').getTime()))
  base.setDate(base.getDate() + 7 * weeks)
  while (base.getDay() !== 2) base.setDate(base.getDate() + 1)
  return iso(base)
}
const plus = (d: string, n: number) => { const x = new Date(d + 'T00:00:00'); x.setDate(x.getDate() + n); return iso(x) }

const backend = path.resolve(__dirname, '..', '..', 'backend')
const py = process.env.PYTHON ?? (process.platform === 'win32' ? path.join(backend, '.venv', 'Scripts', 'python.exe') : 'python')

const D1 = tuesday(2)          // the guest's booking
const D2 = tuesday(3)          // whole resort quote
const MOBILE = '98450 12345'
let reference = ''

async function stayForm(page: Page, ci: string, co: string, rooms: string[], adults: number, kids = '') {
  await page.getByTestId('check-in').fill(ci)
  await page.getByTestId('check-out').fill(co)
  await page.getByTestId('adults').fill(String(adults))
  await setAges(page, 'child-age', agesOf(kids))
  for (const r of rooms) await page.getByTestId(r === 'WHOLE' ? 'pick-whole' : `pick-room-${r}`).click()
}

test.describe.serial('Phase 2: booking engine', () => {
  let page: Page
  test.beforeAll(async ({ browser }) => {
    page = await browser.newPage()
  })
  test.afterAll(async () => page.close())

  test('E2E-19 (A9.2, A16-2) guest sees an itemised price: room + extra child, GST on top, rounded to ₹10', async () => {
    await page.goto('/')
    await page.getByTestId('book-link').click()
    await expect(page.getByText('Book a room, or the whole resort')).toBeVisible()
    await shot(page, 'E2E-19-a-public-booking-page')
    await stayForm(page, D1, plus(D1, 1), ['R1'], 2, '8, 4')
    await page.getByTestId('get-quote').click()
    const q = page.getByTestId('quote')
    await expect(q).toContainText('Room 1')
    await expect(page.getByTestId('quote-available')).toBeVisible()
    await expect(page.getByTestId('quote-lines')).toContainText('Room 1 – weekday rate')
    await expect(page.getByTestId('quote-lines')).toContainText('Extra bed – child × 1 above standard occupancy of 2')
    await expect(page.getByTestId('q-subtotal')).toHaveText('₹4,350')
    await expect(page.getByTestId('quote-lines')).toContainText('CGST @ 2.5% (added to price)')
    await expect(page.getByTestId('q-rounding')).toHaveText('₹2.50')
    await expect(page.getByTestId('q-total')).toHaveText('₹4,570')
    await expect(page.getByTestId('q-advance')).toHaveText('₹1,000')
    await expect(q).toContainText('1 child free by age')
    await shot(page, 'E2E-19-b-itemised-quote', true)
  })

  test('E2E-20 (A5.5, A16-21, D-16) guest verifies the mobile number by OTP, accepts the house rules and holds the room', async () => {
    await page.getByTestId('mobile').fill(MOBILE)
    await page.getByTestId('send-otp').click()
    const dev = page.getByTestId('dev-code')
    await expect(dev).toContainText('Your code is')
    await expect(dev).toContainText('dummy SMS sender (dummy)')
    const code = (await dev.locator('strong').textContent())!.trim()
    await shot(page, 'E2E-20-a-otp-sent-test-code-shown')
    await page.getByTestId('otp-code').fill('000000')
    await page.getByTestId('verify-otp').click()
    await expect(page.getByTestId('booking-error')).toContainText('The code is not correct. 4 attempt(s) left.')
    await shot(page, 'E2E-20-b-wrong-code-rejected')
    await page.getByTestId('otp-code').fill(code)
    await page.getByTestId('verify-otp').click()
    await expect(page.getByTestId('otp-verified')).toBeVisible()
    await page.getByTestId('full-name').fill('Priya Raman')
    await expect(page.getByTestId('house-rules-text')).toContainText(/Pool Hours: \d{1,2}:\d\d [AP]M – \d{1,2}:\d\d [AP]M/) // filled from configuration
    await expect(page.getByTestId('house-rules-text')).not.toContainText('{{')
    await expect(page.getByTestId('hold-dates')).toBeDisabled()
    await page.getByTestId('accept-terms').check()
    await shot(page, 'E2E-20-c-details-and-house-rules', true)
    await page.getByTestId('hold-dates').click()
    await expect(page.getByTestId('hold-confirmation')).toBeVisible()
    await expect(page.getByTestId('hold-status')).toHaveText('PENDING PAYMENT')
    await expect(page.getByTestId('hold-total')).toHaveText('₹4,570')
    await expect(page.getByTestId('countdown')).toHaveText(/^(30:00|29:[0-5]\d)$/) // item 12: 30-minute hold
    reference = (await page.getByTestId('hold-reference').textContent())!.trim()
    expect(reference).toMatch(/^LR-[A-Z2-7]{8}$/)
    test.info().annotations.push({ type: 'booking-reference', description: reference })
    await shot(page, 'E2E-20-d-dates-held-10-minutes')
  })

  test('E2E-21 (A16-22, DB-016) the same guest cannot hold a second set of dates while the first hold is active', async () => {
    await page.goto('/book')
    await stayForm(page, plus(D1, 7), plus(D1, 8), ['R2'], 2)
    await page.getByTestId('get-quote').click()
    await expect(page.getByTestId('otp-verified')).toBeVisible()  // session still valid
    await page.getByTestId('full-name').fill('Priya Raman')
    await page.getByTestId('accept-terms').check()
    await page.getByTestId('hold-dates').click()
    await expect(page.getByTestId('booking-error')).toContainText('You already have 1 active hold(s)')
    await shot(page, 'E2E-21-second-hold-rejected-429')
  })

  test('E2E-22 (A5.2, decision 28 Nov) held room is unavailable to others; other rooms can still be let', async () => {
    await page.evaluate(() => sessionStorage.clear())
    await page.goto('/book')
    await stayForm(page, D1, plus(D1, 1), ['R1'], 2)
    await page.getByTestId('get-quote').click()
    await expect(page.getByTestId('quote-unavailable')).toBeVisible()
    await shot(page, 'E2E-22-a-room1-not-available')
    await page.getByTestId('pick-room-R1').click()
    await page.getByTestId('pick-room-R2').click()
    await page.getByTestId('get-quote').click()
    await expect(page.getByTestId('quote-available')).toBeVisible()
    await expect(page.getByTestId('q-total')).toHaveText('₹4,200')
    await page.getByTestId('pick-whole').click()
    await page.getByTestId('adults').fill('6')
    await page.getByTestId('get-quote').click()
    await expect(page.getByTestId('quote-unavailable')).toBeVisible()  // whole resort needs every room
    await shot(page, 'E2E-22-b-whole-resort-not-available-same-night')
  })

  test('E2E-23 whole-resort package rate and the 18% GST band on festival nights', async () => {
    await page.goto('/book')
    await stayForm(page, D2, plus(D2, 1), ['WHOLE'], 6)
    await page.getByTestId('get-quote').click()
    await expect(page.getByTestId('quote-lines')).toContainText('Whole resort – weekday rate')
    await expect(page.getByTestId('q-total')).toHaveText('₹11,550')
    await shot(page, 'E2E-23-a-whole-resort-package')
    await page.getByTestId('pick-room-R3').click()
    await page.getByTestId('adults').fill('4')
    await page.getByTestId('check-in').fill('2026-12-28')
    await page.getByTestId('check-out').fill('2026-12-29')
    await page.getByTestId('get-quote').click()
    await expect(page.getByTestId('booking-error')).toContainText('minimum stay of 2 nights')
    await page.getByTestId('check-out').fill('2026-12-30')
    await page.getByTestId('get-quote').click()
    await expect(page.getByTestId('quote-lines')).toContainText('Christmas & New Year rate')
    await expect(page.getByTestId('quote-lines')).toContainText('CGST @ 9% (added to price)')
    await expect(page.getByTestId('q-total')).toHaveText('₹18,880')
    await shot(page, 'E2E-23-b-festival-18pct-band', true)
  })

  test('E2E-24 (A16-18) staff see the hold, and a phone booking uses the same price as the website', async () => {
    await login(page, 'reservations1')
    await page.getByRole('link', { name: 'Availability' }).click()
    await page.getByTestId('avail-start').fill(plus(D1, -2))
    await expect(page.getByTestId(`cell-R1-${D1}`)).toHaveClass(/HELD/)
    await expect(page.getByTestId(`cell-R1-${D1}`)).toHaveText(reference.slice(3))
    await shot(page, 'E2E-24-a-staff-availability-grid')
    await page.getByRole('link', { name: 'New phone booking' }).click()
    await stayForm(page, D1, plus(D1, 1), ['R2'], 2, '8, 4')
    await page.getByTestId('staff-quote').click()
    await expect(page.getByTestId('q-total')).toHaveText('₹4,570')     // same as the guest's web quote
    await page.getByTestId('g-name').fill('Arun Kumar')
    await page.getByTestId('g-mobile').fill('98450 67890')
    await page.getByTestId('terms-read').check()
    await shot(page, 'E2E-24-b-phone-booking-form', true)
    await page.getByTestId('staff-hold').click()
    await expect(page.getByTestId('staff-hold-ok')).toContainText('PENDING_PAYMENT')
    await page.getByTestId('staff-hold-ref').click()
    await expect(page.getByTestId('detail-total')).toHaveText('₹4,570')
    await expect(page.getByText('STAFF_VERBAL via VOICE').first()).toBeVisible()
    await expect(page.getByTestId('detail-history')).toContainText('Hold created, Ravi Reservations')
    await shot(page, 'E2E-24-c-booking-detail-price-snapshot', true)
  })

  test('E2E-25 (A5.7, A16-23, DB-018) date block: cannot cover a hold; blocks a room; can be released', async () => {
    await page.getByRole('link', { name: 'Date blocks' }).click()
    await page.getByTestId('block-start').fill(D1)
    await page.getByTestId('block-end').fill(D1)
    await page.getByTestId('block-reason').fill('Pool pump maintenance')
    await page.getByTestId('create-block').click()
    await expect(page.getByTestId('block-message')).toContainText('409')
    await expect(page.getByTestId('block-message')).toContainText(reference)
    await shot(page, 'E2E-25-a-block-over-hold-rejected')
    await page.getByTestId('block-room-R3').check()
    await page.getByTestId('create-block').click()
    await expect(page.getByTestId('block-message')).toContainText('Dates blocked.')
    await expect(page.getByTestId('block-table')).toContainText('Pool pump maintenance')
    await shot(page, 'E2E-25-b-room3-blocked')
    await page.getByRole('link', { name: 'Availability' }).click()
    await page.getByTestId('avail-start').fill(plus(D1, -2))
    await expect(page.getByTestId(`cell-R3-${D1}`)).toHaveClass(/BLOCKED/)
    await shot(page, 'E2E-25-c-grid-held-booked-blocked')
    await page.getByRole('link', { name: 'Date blocks' }).click()
    await page.locator('[data-testid^="release-"]').first().click()
    await expect(page.getByTestId('block-message')).toContainText('released')
  })

  test('E2E-26 (A16-4, DB-005) an unpaid hold expires and the room becomes free again', async () => {
    const out = execFileSync(py, [path.resolve(__dirname, '..', 'scripts', 'expire_hold.py'), reference],
      { cwd: backend, encoding: 'utf-8', env: { ...process.env, PYTHONPATH: backend } })
    expect(out).toContain('holds moved to expiry: 1')
    await page.getByRole('link', { name: 'Bookings & holds' }).click()
    // The API's background job runs every 30 seconds.
    await expect(async () => {
      await page.reload()
      await expect(page.getByTestId('booking-table').locator('tr', { hasText: reference })).toContainText('EXPIRED')
    }).toPass({ timeout: 60_000, intervals: [3_000] })
    await shot(page, 'E2E-26-a-hold-expired')
    await page.getByRole('link', { name: 'Availability' }).click()
    await page.getByTestId('avail-start').fill(plus(D1, -2))
    await expect(page.getByTestId(`cell-R1-${D1}`)).toHaveClass(/FREE/)
    await shot(page, 'E2E-26-b-room-free-again')
  })

  test('E2E-27 (A9.3, DB-058, A16-19) administrator changes a rate; history and existing bookings are kept', async () => {
    await page.context().clearCookies()
    await page.evaluate(() => localStorage.clear())
    await login(page, 'admin1')
    await page.getByRole('link', { name: 'Villa & pricing' }).click()
    await expect(page.getByTestId('rooms-table')).toContainText('R1')
    await page.getByTestId('pl-start').fill(D1)
    await expect(page.getByTestId('price-grid')).toContainText('₹4,000')
    const row = page.getByTestId('rules-table').locator('tr', { hasText: 'Room 2 weekday' })
    await row.locator('input').fill('4400')
    await row.getByRole('button', { name: 'Save' }).click()
    await expect(page.getByTestId('pricing-message')).toContainText('kept in history')
    await expect(page.getByTestId('rules-table').locator('tr', { hasText: 'Room 2 weekday' })).toContainText('₹4,400')
    await expect(page.getByTestId('rules-table').locator('tr', { hasText: 'Room 2 weekday' })).toContainText('replaces #')
    await page.getByTestId('rules-table').locator('tr', { hasText: 'Room 2 weekday' }).scrollIntoViewIfNeeded()
    await shot(page, 'E2E-27-a-rate-changed-new-row')
    const y = new Date(Date.now() - 24 * 3600 * 1000)
    const local = `${iso(y)}T${String(y.getHours()).padStart(2, '0')}:${String(y.getMinutes()).padStart(2, '0')}`
    await page.getByTestId('pl-asof').fill(local)
    await expect(page.getByTestId('pl-history-badge')).toBeVisible()
    const row2 = page.getByTestId('price-grid').locator('tr', { hasText: 'Room 2' })
    await expect(row2).toContainText('₹4,000')
    await expect(row2).not.toContainText('₹4,400')
    await page.getByTestId('price-grid').scrollIntoViewIfNeeded()
    await shot(page, 'E2E-27-b-price-list-as-of-yesterday')
    // The phone booking made before the change keeps its price snapshot.
    await page.getByRole('link', { name: 'Bookings & holds' }).click()
    await page.getByTestId('booking-table').locator('tr', { hasText: 'Arun Kumar' }).getByRole('link').click()
    await expect(page.getByTestId('detail-lines')).toContainText('₹4,000')
    await expect(page.getByTestId('detail-total')).toHaveText('₹4,570')
    await shot(page, 'E2E-27-c-existing-booking-unchanged')
    // Restore the test rate (as a new row again).
    await page.getByRole('link', { name: 'Villa & pricing' }).click()
    const r3 = page.getByTestId('rules-table').locator('tr', { hasText: 'Room 2 weekday' })
    await r3.locator('input').fill('4000')
    await r3.getByRole('button', { name: 'Save' }).click()
    await expect(page.getByTestId('pricing-message')).toContainText('kept in history')
  })

  test('E2E-28 (DB-023) a second rule with the same priority on the same nights is rejected', async () => {
    await page.getByTestId('nr-name').fill('Clashing weekend rate')
    await page.getByTestId('nr-type').selectOption('WEEKEND')
    await page.getByTestId('nr-room').selectOption({ label: 'Room 1' })
    await page.getByTestId('nr-priority').fill('20')
    await page.getByTestId('nr-rate').fill('5200')
    await page.getByTestId('nr-save').click()
    await expect(page.getByTestId('pricing-message')).toContainText('409')
    await expect(page.getByTestId('pricing-message')).toContainText('has the same priority 20')
    await shot(page, 'E2E-28-a-equal-priority-rejected')
    await page.getByTestId('tax-table').scrollIntoViewIfNeeded()
    await expect(page.getByTestId('tax-table')).toContainText('₹7,500.01')
    await shot(page, 'E2E-28-b-tax-bands')
  })

  test('E2E-29 SMS OTP: until a provider is configured the dummy sender records the message (not delivered, no code stored)', async () => {
    await page.getByRole('link', { name: 'Message outbox' }).click()
    await expect(page.getByTestId('sms-provider')).toContainText('no SMS provider is configured yet')
    const rows = page.getByTestId('sms-table').locator('tbody tr')
    await expect(rows.first()).toContainText('OTP_CODE')
    await expect(rows.first()).toContainText('No (dummy)')
    await expect(page.getByTestId('sms-table')).toContainText('+91')
    await expect(page.getByTestId('sms-table')).toContainText('dummy-')
    await shot(page, 'E2E-29-sms-outbox-dummy-sender')
  })
})
