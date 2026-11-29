import { expect, test, type Browser, type Page } from '@playwright/test'
import { login, shot } from './helpers'

// Phase 4: cancellation and date change (A5.6, A5.7, A7, A16-9/10/24/29/36) with the decisions of 28-29 Nov 2026:
// tiers 100/75/50/25 (item 4); refund = tier % of stay charges + food in full, advance never refunded (item 5);
// resort cancellation refunds a fully paid booking by the configured % (D-18); refunds need Administrator approval
// (D-29); date change by the Administrator only, from the original price list, with a fee and the current policy.

const iso = (d: Date) => d.toLocaleDateString('en-CA')
function day(weeks: number, dow: number): string {
  const today = new Date(new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date()) + 'T00:00:00')
  const base = new Date(Math.max(today.getTime(), new Date('2027-01-04T00:00:00').getTime()))
  base.setDate(base.getDate() + 7 * weeks)
  while (base.getDay() !== dow) base.setDate(base.getDate() + 1)
  return iso(base)
}
const plus = (d: string, n: number) => { const x = new Date(d + 'T00:00:00'); x.setDate(x.getDate() + n); return iso(x) }

const D_CANCEL = day(7, 2)       // Tuesday
const D_RESORT = day(7, 3)       // Wednesday
const D_CHANGE = day(8, 2)       // Tuesday, weekday rate
const D_TARGET = day(8, 5)       // Friday, weekend rate
let cancelRef = ''
let resortRef = ''
let changeRef = ''

async function bookAndPay(page: Page, ci: string, room: string, mobile: string, name: string, option: 'pay-full' | 'pay-advance') {
  await page.evaluate(() => sessionStorage.clear()).catch(() => {})
  await page.goto('/book')
  await page.getByTestId('check-in').fill(ci)
  await page.getByTestId('check-out').fill(plus(ci, 1))
  await page.getByTestId('adults').fill('2')
  await page.getByTestId(`pick-room-${room}`).click()
  await page.getByTestId('get-quote').click()
  await expect(page.getByTestId('quote-available')).toBeVisible()
  await page.getByTestId('mobile').fill(mobile)
  await page.getByTestId('send-otp').click()
  const code = (await page.getByTestId('dev-code').locator('strong').textContent())!.trim()
  await page.getByTestId('otp-code').fill(code)
  await page.getByTestId('verify-otp').click()
  await page.getByTestId('full-name').fill(name)
  await page.getByTestId('accept-terms').check()
  await page.getByTestId('hold-dates').click()
  const ref = (await page.getByTestId('hold-reference').textContent())!.trim()
  await page.getByTestId(option).click()
  await page.getByTestId('sim-pay').click()
  await expect(page.getByTestId('status-confirmed')).toBeVisible()
  return ref
}

async function staffPage(browser: Browser, user: string) {
  const p = await browser.newPage()
  await login(p, user)
  return p
}

test.describe.serial('Phase 4: cancellation and date change', () => {
  let page: Page
  test.beforeAll(async ({ browser }) => { page = await browser.newPage() })
  test.afterAll(async () => page.close())

  test('E2E-40 (A7.6) a guest asks to cancel; the request reaches the resort team', async ({ browser }) => {
    cancelRef = await bookAndPay(page, D_CANCEL, 'R1', '98452 40001', 'Divya Nair', 'pay-full')
    await page.getByTestId('gr-type').selectOption('CANCEL')
    await page.getByTestId('gr-message').fill('Our travel plans changed. Please cancel.')
    await shot(page, 'E2E-40-a-guest-request-form')
    await page.getByTestId('gr-send').click()
    await expect(page.getByTestId('guest-request-sent')).toContainText('made by the resort')
    const s = await staffPage(browser, 'reservations1')
    await s.getByRole('link', { name: 'Guest requests' }).click()
    await expect(s.getByTestId('requests-table')).toContainText(cancelRef)
    await shot(s, 'E2E-40-b-staff-guest-requests')
    await s.close()
  })

  test('E2E-41 (A7, A16-10, item 4/5, D-29) staff see the refund before cancelling; the advance is kept; Administrator approves', async ({ browser }) => {
    const s = await staffPage(browser, 'reservations1')
    await s.goto(`/bookings/${cancelRef}`)
    await s.getByTestId('cancel-preview').click()
    await expect(s.getByTestId('cx-tier')).toHaveText('Tier 1 · 100%')
    await expect(s.getByTestId('cx-refund')).toHaveText('₹3,200')
    await expect(s.getByTestId('cx-nonref')).toHaveText('₹1,000')
    await s.getByTestId('cancel-panel').scrollIntoViewIfNeeded()
    await shot(s, 'E2E-41-a-cancellation-preview')
    await s.getByTestId('cancel-reason').fill('Guest request: travel plans changed')
    await s.getByTestId('cancel-confirm').click()
    await expect(s.getByTestId('cancel-message')).toContainText('Booking cancelled')
    await expect(s.getByTestId('cancelled-banner')).toContainText("at the guest's request")
    await expect(s.getByTestId('payment-panel').getByTestId('payment-state')).toHaveText('REFUND DUE')
    await shot(s, 'E2E-41-b-cancelled-refund-due')
    await s.close()
    const admin = await staffPage(browser, 'admin1')
    await admin.getByRole('link', { name: 'Refund approvals' }).click()
    const row = admin.getByTestId('refund-table').locator('tr', { hasText: cancelRef })
    await expect(row).toContainText('CANCELLATION')
    await shot(admin, 'E2E-41-c-refund-awaiting-approval')
    await row.getByRole('button', { name: 'Approve' }).click()
    await expect(admin.getByTestId('refund-message')).toContainText('SUCCESS')
    await admin.goto(`/bookings/${cancelRef}`)
    await expect(admin.getByTestId('payment-panel').getByTestId('payment-state')).toHaveText('PARTIALLY REFUNDED')
    await expect(admin.getByTestId('pd-refunds')).toContainText('₹3,200')
    await shot(admin, 'E2E-41-d-refunded-advance-kept')
    await admin.close()
  })

  test('E2E-42 (A5.7, D-18) resort-initiated cancellation of a fully paid booking refunds 100% of the payment', async ({ browser }) => {
    resortRef = await bookAndPay(page, D_RESORT, 'R2', '98452 40002', 'Sanjay Menon', 'pay-full')
    const s = await staffPage(browser, 'frontdesk1')
    await s.goto(`/bookings/${resortRef}`)
    await s.getByTestId('cancel-preview-resort').click()
    await expect(s.getByTestId('cx-tier')).toHaveText('100%')
    await expect(s.getByTestId('cx-refund')).toHaveText('₹4,200')
    await s.getByTestId('cancel-reason').fill('Power failure at the property')
    await s.getByTestId('cancel-panel').scrollIntoViewIfNeeded()
    await shot(s, 'E2E-42-a-resort-cancellation-preview')
    await s.getByTestId('cancel-confirm').click()
    await expect(s.getByTestId('cancelled-banner')).toContainText('by the resort')
    await shot(s, 'E2E-42-b-cancelled-by-resort')
    await s.close()
  })

  test('E2E-43 (A5.6, A16-24, A16-36, DB-044) Administrator moves a paid booking to dearer dates: fee, difference and current policy shown first', async ({ browser }) => {
    changeRef = await bookAndPay(page, D_CHANGE, 'R3', '98452 40003', 'Ramesh Kumar', 'pay-full')
    const admin = await staffPage(browser, 'admin1')
    await admin.goto(`/bookings/${changeRef}`)
    await admin.getByTestId('dc-in').fill(D_TARGET)
    await admin.getByTestId('dc-out').fill(plus(D_TARGET, 1))
    await admin.getByTestId('dc-quote').click()
    await expect(admin.getByTestId('dc-lines')).toContainText('weekend rate')
    await expect(admin.getByTestId('dc-lines')).toContainText('Date change fee (fixed)')
    await expect(admin.getByTestId('dc-new-total')).toHaveText('₹5,750')
    await expect(admin.getByTestId('dc-difference')).toHaveText('₹1,550')
    await expect(admin.getByTestId('dc-apply')).toBeDisabled()          // policy not yet accepted
    await admin.getByTestId('date-change-panel').scrollIntoViewIfNeeded()
    await shot(admin, 'E2E-43-a-date-change-quote')
    await admin.getByTestId('dc-accepted').check()
    await admin.getByTestId('dc-apply').click()
    await expect(admin.getByTestId('dc-message')).toContainText('Dates changed')
    await expect(admin.getByTestId('payment-panel').getByTestId('payment-state')).toHaveText('ADDITIONAL DUE')
    await expect(admin.getByTestId('amendments')).toContainText('VOICE')
    await admin.getByTestId('amendments').scrollIntoViewIfNeeded()
    await shot(admin, 'E2E-43-b-changed-additional-due', true)
    await admin.close()
    // Only the Administrator can change dates (DB-048).
    const s = await staffPage(browser, 'reservations1')
    await s.goto(`/bookings/${changeRef}`)
    await expect(s.getByTestId('payment-panel')).toBeVisible()
    await expect(s.getByTestId('date-change-panel')).toHaveCount(0)
    await s.close()
  })

  test('E2E-44 (DB-020) a change to dates that are taken is refused; the booking keeps its dates', async ({ browser }) => {
    const other = await bookAndPay(page, plus(D_TARGET, 4), 'R3', '98452 40004', 'Taken Dates', 'pay-advance')
    expect(other).toMatch(/^LR-/)
    const admin = await staffPage(browser, 'admin1')
    await admin.goto(`/bookings/${changeRef}`)
    await admin.getByTestId('dc-in').fill(plus(D_TARGET, 4))
    await admin.getByTestId('dc-out').fill(plus(D_TARGET, 5))
    await admin.getByTestId('dc-quote').click()
    await expect(admin.getByTestId('dc-unavailable')).toContainText('not available')
    await expect(admin.getByTestId('dc-apply')).toBeDisabled()
    await admin.getByTestId('date-change-panel').scrollIntoViewIfNeeded()
    await shot(admin, 'E2E-44-taken-dates-refused')
    await admin.close()
  })

  test('E2E-45 (A7.1, A16-9) cancellation policy: tiers must cover all times without gaps', async ({ browser }) => {
    const admin = await staffPage(browser, 'admin1')
    await admin.getByRole('link', { name: 'Cancellation policy' }).click()
    await expect(admin.getByTestId('policy-table')).toContainText('168+ h: 100%')
    await admin.getByTestId('pol-name').fill('Gap test')
    await admin.getByTestId('pol-from').fill('2027-12-01')
    await admin.getByTestId('pol-min-1').fill('80')
    await admin.getByTestId('pol-save').click()
    await expect(admin.getByTestId('policy-message')).toContainText('without gaps')
    await shot(admin, 'E2E-45-policy-gap-rejected', true)
    await admin.close()
  })
})
