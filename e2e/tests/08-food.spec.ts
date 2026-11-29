import { execFileSync } from 'node:child_process'
import path from 'node:path'
import { expect, test, type Browser, type Page } from '@playwright/test'
import { login, shot } from './helpers'

// Phase 6: food (A8, A16-11..14, A16-30, A21) with the decisions of 28 Nov 2026: per-person prices (item 6); deadline
// and late-change approval set by the admin (item 7); meals on arrival/departure days set by the admin (D-31); no
// choice = no food service (D-32); one option per meal (D-33).
// Seed: breakfast not on the arrival day, lunch and dinner not on the departure day; FOOD GST 2.5% + 2.5%.

const iso = (d: Date) => d.toLocaleDateString('en-CA')
function day(weeks: number, dow: number): string {
  const today = new Date(new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date()) + 'T00:00:00')
  const base = new Date(Math.max(today.getTime(), new Date('2027-01-04T00:00:00').getTime()))
  base.setDate(base.getDate() + 7 * weeks)
  while (base.getDay() !== dow) base.setDate(base.getDate() + 1)
  return iso(base)
}
const plus = (d: string, n: number) => { const x = new Date(d + 'T00:00:00'); x.setDate(x.getDate() + n); return iso(x) }
const backend = path.resolve(__dirname, '..', '..', 'backend')
const py = process.env.PYTHON ?? (process.platform === 'win32' ? path.join(backend, '.venv', 'Scripts', 'python.exe') : 'python')
const script = (name: string, arg: string) =>
  execFileSync(py, [path.resolve(__dirname, '..', 'scripts', name), arg], { cwd: backend, encoding: 'utf-8', env: { ...process.env, PYTHONPATH: backend } })

const CI = day(11, 1)       // a Monday: 2 nights (bookings open 120 days ahead, D-38)
const CI2 = plus(CI, 3)     // for the late-change test (another room)
let ref = ''
let lateRef = ''

async function verifyAndHold(page: Page, mobile: string, name: string) {
  await page.getByTestId('mobile').fill(mobile)
  await page.getByTestId('send-otp').click()
  const code = (await page.getByTestId('dev-code').locator('strong').textContent())!.trim()
  await page.getByTestId('otp-code').fill(code)
  await page.getByTestId('verify-otp').click()
  await page.getByTestId('full-name').fill(name)
  await page.getByTestId('accept-terms').check()
  await page.getByTestId('hold-dates').click()
  return (await page.getByTestId('hold-reference').textContent())!.trim()
}

async function staffPage(browser: Browser, user: string) {
  const p = await browser.newPage()
  await login(p, user)
  return p
}

test.describe.serial('Phase 6: food', () => {
  let page: Page
  test.beforeAll(async ({ browser }) => { page = await browser.newPage() })
  test.afterAll(async () => page.close())

  test('E2E-54 (A8.3, A16-13, D-31, item 6) guest chooses meals per date with the first booking; food GST added', async () => {
    await page.goto('/book')
    await page.getByTestId('check-in').fill(CI)
    await page.getByTestId('check-out').fill(plus(CI, 2))
    await page.getByTestId('adults').fill('2')
    await page.getByTestId('pick-room-R3').click()
    await page.getByTestId('meals-step').locator('summary').click()
    await expect(page.getByTestId('meal-grid')).toBeVisible()
    // D-31: no breakfast on the arrival day; only breakfast on the departure day
    await expect(page.getByTestId(`meal-${CI}-BREAKFAST`)).toHaveCount(0)
    await expect(page.getByTestId(`meal-${plus(CI, 2)}-LUNCH`)).toHaveCount(0)
    await expect(page.getByTestId(`meal-${plus(CI, 2)}-BREAKFAST`)).toBeVisible()
    await page.getByTestId(`meal-${CI}-DINNER`).selectOption({ label: '3. Special Dinner — ₹750 per person' })
    await page.getByTestId(`notes-${CI}-DINNER`).fill('No onion, no garlic')
    await page.getByTestId(`meal-${plus(CI, 1)}-BREAKFAST`).selectOption({ label: '3. Continental — ₹300 per person' })
    await page.getByTestId(`meal-${plus(CI, 2)}-BREAKFAST`).selectOption({ label: '1. South Indian — ₹250 per person' })
    await page.getByTestId(`persons-${plus(CI, 2)}-BREAKFAST`).fill('1')
    await shot(page, 'E2E-54-a-meal-picker-per-date')
    await page.getByTestId('get-quote').click()
    const lines = page.getByTestId('quote-lines')
    await expect(lines).toContainText('Dinner – Special Dinner (× 2 persons)')
    await expect(lines).toContainText('Breakfast – Continental (× 2 persons)')
    await expect(lines).toContainText('Breakfast – South Indian (× 1 person')
    await expect(lines).toContainText('CGST @ 2.5%')
    await page.getByTestId('quote-lines').scrollIntoViewIfNeeded()
    await shot(page, 'E2E-54-b-quote-with-food-and-food-gst')
    ref = await verifyAndHold(page, '98453 60001', 'Meera Raghavan')
    await expect(page.getByTestId('guest-meals')).toContainText('Special Dinner × 2 (No onion, no garlic)')
    await shot(page, 'E2E-54-c-held-with-meals')
    await page.getByTestId('pay-full').click()
    await page.getByTestId('sim-pay').click()
    await expect(page.getByTestId('status-confirmed')).toBeVisible()
  })

  test('E2E-55 (D-33, DB-031) a meal is not served that day / persons above the guest count are refused', async () => {
    await page.evaluate(() => sessionStorage.clear())
    await page.goto('/book')
    await page.getByTestId('check-in').fill(plus(CI, 2))
    await page.getByTestId('check-out').fill(plus(CI, 3))
    await page.getByTestId('adults').fill('2')
    await page.getByTestId('pick-room-R3').click()
    await page.getByTestId('meals-step').locator('summary').click()
    await page.getByTestId(`meal-${plus(CI, 2)}-LUNCH`).selectOption({ index: 1 })
    await page.getByTestId(`persons-${plus(CI, 2)}-LUNCH`).fill('3')
    await page.getByTestId('get-quote').click()
    await expect(page.getByTestId('booking-error')).toContainText('more than the 2 guests')
    await shot(page, 'E2E-55-persons-above-guests-refused', true)
  })

  test('E2E-56 (A21) kitchen meal sheet lists confirmed meals with dietary notes', async ({ browser }) => {
    const s = await staffPage(browser, 'frontdesk1')
    await s.getByRole('link', { name: 'Kitchen meal sheet' }).click()
    await s.getByTestId('ks-start').fill(CI)
    await s.getByTestId('ks-end').fill(plus(CI, 2))
    const t = s.getByTestId('ks-table')
    await expect(t.locator('tr', { hasText: 'Special Dinner' })).toContainText('No onion, no garlic')
    await expect(t.locator('tr', { hasText: 'Special Dinner' })).toContainText(ref)
    await expect(t.locator('tr', { hasText: 'Continental' })).toContainText('Meera Raghavan')
    await shot(s, 'E2E-56-kitchen-meal-sheet')
    await s.close()
  })

  test('E2E-57 (A8.4) staff change meals before the deadline: repriced, additional amount due', async ({ browser }) => {
    const s = await staffPage(browser, 'reservations1')
    await s.goto(`/bookings/${ref}`)
    const panel = s.getByTestId('meals-panel')
    await expect(panel).toContainText('open')
    await panel.getByTestId(`meal-${plus(CI, 1)}-LUNCH`).selectOption({ label: '1. South Indian Meals — ₹450 per person' })
    await panel.getByTestId('meals-save').click()
    await expect(s.getByTestId('meals-message')).toContainText('Meals saved. Difference ₹940; amount due ₹940')  // 2 × ₹450 + 5% = ₹945, total rounded to ₹10
    await expect(s.getByTestId('detail-lines')).toContainText('Lunch – South Indian Meals (× 2 persons)')
    await panel.scrollIntoViewIfNeeded()
    await shot(s, 'E2E-57-staff-meal-change-repriced')
    await s.close()
  })

  test('E2E-58 (A16-14, DB-030, item 7) after the deadline only an Administrator may change meals, with a reason', async ({ browser }) => {
    await page.evaluate(() => sessionStorage.clear())
    await page.goto('/book')
    await page.getByTestId('check-in').fill(CI2)
    await page.getByTestId('check-out').fill(plus(CI2, 2))
    await page.getByTestId('adults').fill('2')
    await page.getByTestId('pick-room-R2').click()
    await page.getByTestId('get-quote').click()
    lateRef = await verifyAndHold(page, '98453 60002', 'Farhan Ali')
    await page.getByTestId('pay-full').click()
    await page.getByTestId('sim-pay').click()
    await expect(page.getByTestId('status-confirmed')).toBeVisible()
    expect(script('arrive.py', lateRef)).toContain('stays moved: 1')
    const today = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date())
    const r = await staffPage(browser, 'reservations1')
    await r.goto(`/bookings/${lateRef}`)
    await expect(r.getByTestId('meals-late')).toBeVisible()
    await r.getByTestId(`meal-${today}-DINNER`).selectOption({ label: '1. South Indian — ₹450 per person' })
    await r.getByTestId('meals-save').click()
    await expect(r.getByTestId('meals-message')).toContainText('approved by an Administrator')
    await r.getByTestId('meals-panel').scrollIntoViewIfNeeded()
    await shot(r, 'E2E-58-a-late-change-refused-for-reservations')
    await r.close()
    const a = await staffPage(browser, 'admin1')
    await a.goto(`/bookings/${lateRef}`)
    await a.getByTestId(`meal-${today}-DINNER`).selectOption({ label: '1. South Indian — ₹450 per person' })
    await a.getByTestId('meals-save').click()
    await expect(a.getByTestId('meals-message')).toContainText('reason')
    await a.getByTestId('meals-reason').fill('Guest asked at the front desk')
    await a.getByTestId('meals-save').click()
    await expect(a.getByTestId('meals-message')).toContainText('Meals saved (late change approved)')
    await a.getByTestId('meals-panel').scrollIntoViewIfNeeded()
    await shot(a, 'E2E-58-b-late-change-approved-by-admin')
    await a.close()
  })

  test('E2E-59 (A16-11, A16-12, D-31, item 7) admin food menu: options up to nine, price types, day flags, settings', async ({ browser }) => {
    const a = await staffPage(browser, 'admin1')
    await a.getByRole('link', { name: 'Food menu' }).click()
    const lunch = a.getByTestId('food-meal-LUNCH')
    await expect(lunch).toContainText('South Indian Meals')
    await expect(a.getByTestId('departure-BREAKFAST')).toBeChecked()
    await expect(a.getByTestId('arrival-BREAKFAST')).not.toBeChecked()
    await shot(a, 'E2E-59-a-food-menu-admin')
    await a.getByTestId('new-name-LUNCH').fill('Kids Meal')
    await a.getByTestId('new-type-LUNCH').selectOption('COMPLIMENTARY')
    await a.getByTestId('add-option-LUNCH').click()
    await expect(a.getByTestId('food-message')).toContainText('Option added to Lunch')
    await expect(a.getByTestId('opt-LUNCH-4')).toContainText('Complimentary')
    await a.getByTestId('price-DINNER-3').fill('800')
    await a.getByTestId('set-price-DINNER-3').click()
    await expect(a.getByTestId('opt-DINNER-3')).toContainText('₹800 per person')
    await a.getByTestId('food-meal-LUNCH').scrollIntoViewIfNeeded()
    await shot(a, 'E2E-59-b-option-added-and-price-changed')
    // the earlier booking keeps the price it was made at
    await a.goto(`/bookings/${ref}`)
    await expect(a.getByTestId('detail-lines').locator('tr', { hasText: 'Special Dinner' })).toContainText('₹750')
    await a.getByRole('link', { name: 'Resort configuration' }).click()
    await expect(a.getByText('Allow late meal changes (Administrator approval)')).toBeVisible()
    await a.getByText('Allow late meal changes (Administrator approval)').scrollIntoViewIfNeeded()
    await shot(a, 'E2E-59-c-food-settings-in-configuration')
    await a.close()
  })
})
