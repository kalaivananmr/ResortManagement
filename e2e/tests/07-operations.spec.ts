import { execFileSync } from 'node:child_process'
import path from 'node:path'
import { expect, test, type Browser, type Page } from '@playwright/test'
import { login, shot } from './helpers'

// Phase 5: operations (A5.6, A5.9, A11, A21) with the decisions of 28-29 Nov 2026: photo ID for every adult and an
// encrypted ID copy kept for an admin-set period (D-20); no-show marked by staff from the late-arrival list, no refund
// (D-21); early check-in / late check-out by availability with admin-set charges (D-22); security deposit (D-23);
// balance due before check-in or pending bill (item 3); tax invoice at check-out (D-27).
// Seed: deposit ₹2,000; early/late charge ₹1,000; ID copies kept 30 days.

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
// A 1x1 PNG standing in for a scanned ID (test data, not a real document).
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4//8/AAX+Av6nNYGEAAAAAElFTkSuQmCC', 'base64')

let fullRef = ''
let advRef = ''
let noShowRef = ''

/** Books a 2-night stay (so a stay moved to start yesterday is still in progress today) and pays for it. */
async function bookAndPay(page: Page, ci: string, room: string, mobile: string, name: string, option: 'pay-full' | 'pay-advance') {
  await page.evaluate(() => sessionStorage.clear()).catch(() => {})
  await page.goto('/book')
  await page.getByTestId('check-in').fill(ci)
  await page.getByTestId('check-out').fill(plus(ci, 2))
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

test.describe.serial('Phase 5: operations', () => {
  let page: Page
  test.beforeAll(async ({ browser }) => { page = await browser.newPage() })
  test.afterAll(async () => page.close())

  test('E2E-46 (A11) phone enquiry: availability and price from the central engines; converted into a booking', async ({ browser }) => {
    const s = await staffPage(browser, 'reservations1')
    await s.getByRole('link', { name: 'Enquiries' }).click()
    await s.getByTestId('enq-name').fill('Lakshmi Prasad')
    await s.getByTestId('enq-mobile').fill('98453 50001')
    await s.getByTestId('check-in').fill(day(10, 2))
    await s.getByTestId('check-out').fill(plus(day(10, 2), 1))
    await s.getByTestId('pick-room-R2').click()
    await s.getByTestId('enq-food').fill('Vegetarian, no onion')
    await s.getByTestId('enq-remarks').fill('Call back after 6 pm')
    await s.getByTestId('enq-save').click()
    await expect(s.getByTestId('ops-message')).toContainText('Available: Room 2, 1 night(s), quoted ₹4,200')
    const row = s.getByTestId('enq-table').locator('tr', { hasText: 'Lakshmi Prasad' })
    await expect(row).toContainText('QUOTED')
    await shot(s, 'E2E-46-a-enquiry-with-quote', true)
    await row.getByRole('button', { name: 'Make booking' }).click()
    await expect(s.getByTestId('check-in')).toHaveValue(day(10, 2))   // dates carried over from the enquiry
    await s.getByTestId('staff-quote').click()
    await expect(s.getByTestId('g-name')).toHaveValue('Lakshmi Prasad')
    await s.getByTestId('terms-read').check()
    await s.getByTestId('staff-hold').click()
    await expect(s.getByTestId('staff-hold-ok')).toContainText('PENDING_PAYMENT')
    await s.getByRole('link', { name: 'Enquiries' }).click()
    await expect(s.getByTestId('enq-table').locator('tr', { hasText: 'Lakshmi Prasad' })).toContainText('LR-')
    await shot(s, 'E2E-46-b-enquiry-converted')
    await s.close()
  })

  test('E2E-47 (A5.9, D-20, D-23, DB-066) check-in needs photo ID for every adult; ID copy stored; deposit collected', async ({ browser }) => {
    fullRef = await bookAndPay(page, day(10, 3), 'R1', '98453 50002', 'Anita Joseph', 'pay-full')
    expect(script('arrive.py', fullRef)).toContain('stays moved: 1')
    const s = await staffPage(browser, 'frontdesk1')
    await s.getByRole('link', { name: 'Front desk' }).click()
    await expect(s.getByTestId('fd-arrivals')).toContainText(fullRef)
    await shot(s, 'E2E-47-a-front-desk-arrivals')
    await s.getByTestId(`checkin-${fullRef}`).click()
    await s.getByTestId('ci-idnum-0').fill('2345 6789 0123')
    await s.getByTestId('ci-submit').click()
    await expect(s.getByTestId('ops-message')).toContainText('photo ID type and number are required for every adult')
    await shot(s, 'E2E-47-b-id-missing-rejected', true)
    await s.getByTestId('ci-name-1').fill('Joseph Mathew')
    await s.getByTestId('ci-idtype-1').selectOption('PASSPORT')
    await s.getByTestId('ci-idnum-1').fill('P1234567')
    await s.getByTestId('ci-file-0').setInputFiles({ name: 'aadhaar.png', mimeType: 'image/png', buffer: PNG })
    await s.getByTestId('ci-dep-method').selectOption('CASH')
    await s.getByTestId('ci-submit').click()
    await expect(s.getByTestId('detail-status')).toContainText('CHECKED IN')
    await expect(s.getByTestId('ops-deposit')).toContainText('₹2,000 (CASH): HELD')
    await expect(s.getByTestId('ops-ids')).toContainText('PASSPORT P1234567')
    await expect(s.getByTestId('ops-ids')).toContainText('deleted after')
    await s.getByTestId('ops-panel').scrollIntoViewIfNeeded()
    await shot(s, 'E2E-47-c-checked-in-id-and-deposit')
    await s.close()
  })

  test('E2E-48 (item 3) an unpaid balance due before check-in blocks check-in; only a manager can make an exception', async ({ browser }) => {
    advRef = await bookAndPay(page, day(10, 4), 'R2', '98453 50003', 'Vikram Rao', 'pay-advance')
    script('arrive.py', advRef)
    const fd = await staffPage(browser, 'frontdesk1')
    await fd.goto(`/bookings/${advRef}/check-in`)
    await fd.getByTestId('ci-idnum-0').fill('3456 7890 1234')
    await fd.getByTestId('ci-name-1').fill('Kavya Rao')
    await fd.getByTestId('ci-idnum-1').fill('4567 8901 2345')
    await fd.getByTestId('ci-submit').click()
    await expect(fd.getByTestId('ops-message')).toContainText('was due before check-in and is unpaid')
    await fd.getByTestId('ci-exception').fill('Guest pays by UPI at check-out')
    await fd.getByTestId('ci-submit').click()
    await expect(fd.getByTestId('ops-message')).toContainText('403')
    await shot(fd, 'E2E-48-a-balance-blocks-check-in', true)
    await fd.close()
    const admin = await staffPage(browser, 'admin1')
    await admin.goto(`/bookings/${advRef}/check-in`)
    await admin.getByTestId('ci-idnum-0').fill('3456 7890 1234')
    await admin.getByTestId('ci-name-1').fill('Kavya Rao')
    await admin.getByTestId('ci-idnum-1').fill('4567 8901 2345')
    await admin.getByTestId('ci-submit').click()
    await admin.getByTestId('ci-exception').fill('Guest pays by UPI at check-out')
    await admin.getByTestId('ci-submit').click()
    await expect(admin.getByTestId('detail-status')).toContainText('CHECKED IN')
    await shot(admin, 'E2E-48-b-manager-exception-checked-in')
    await admin.close()
  })

  test('E2E-49 (D-22) late check-out granted when the next night is free; the charge is added to the bill', async ({ browser }) => {
    const s = await staffPage(browser, 'frontdesk1')
    await s.goto(`/bookings/${advRef}`)
    await s.getByTestId('late-checkout').click()
    await expect(s.getByTestId('ops-message')).toContainText('Late check-out granted; charge ₹1,000 added')
    await expect(s.getByTestId('detail-lines')).toContainText('Late check-out')
    await s.getByTestId('ops-panel').scrollIntoViewIfNeeded()
    await shot(s, 'E2E-49-late-checkout-charge')
    await s.close()
  })

  test('E2E-50 (D-23, D-27, item 3) check-out: deposit returned less a deduction, tax invoice issued, unpaid balance is a pending bill', async ({ browser }) => {
    const s = await staffPage(browser, 'frontdesk1')
    await s.goto(`/bookings/${advRef}`)
    await s.getByTestId('co-deduction').fill('500')
    await s.getByTestId('co-reason').fill('Broken water jug')
    await s.getByTestId('check-out').click()
    await expect(s.getByTestId('ops-message')).toContainText('Deposit returned ₹1,500')
    await expect(s.getByTestId('ops-message')).toContainText('Tax invoice LR/')
    await expect(s.getByTestId('ops-message')).toContainText('PENDING BILL')
    await expect(s.getByTestId('detail-status')).toContainText('CHECKED OUT')
    await s.getByTestId('ops-panel').scrollIntoViewIfNeeded()
    await shot(s, 'E2E-50-a-checked-out-pending-bill')
    await s.getByTestId('pd-documents').getByRole('link', { name: 'Print', exact: true }).click()
    await expect(s.getByTestId('doc-print')).toContainText('Late check-out')
    await shot(s, 'E2E-50-b-invoice-with-late-checkout', true)
    await s.close()
  })

  test('E2E-51 (D-21) late arrival reminder; staff mark a no-show; the villa released, no refund', async ({ browser }) => {
    noShowRef = await bookAndPay(page, day(10, 5), 'R3', '98453 50004', 'Never Came', 'pay-full')
    script('arrive.py', noShowRef)
    const s = await staffPage(browser, 'frontdesk1')
    await s.getByRole('link', { name: 'Front desk' }).click()
    await expect(s.getByTestId('fd-late')).toContainText(noShowRef)
    await s.getByTestId('fd-late').scrollIntoViewIfNeeded()
    await shot(s, 'E2E-51-a-late-arrivals')
    s.once('dialog', (d) => d.accept('Guest did not arrive; phone switched off'))
    await s.getByTestId(`noshow-${noShowRef}`).click()
    await expect(s.getByTestId('ops-message')).toContainText('marked as a no-show; the villa released; no refund')
    await s.goto(`/bookings/${noShowRef}`)
    await expect(s.getByTestId('detail-status')).toContainText('NO SHOW')
    await expect(s.getByTestId('pd-due')).toHaveText('₹0')
    await shot(s, 'E2E-51-b-no-show')
    await s.close()
  })

  test('E2E-52 (A21) reports with CSV export; money reports for Accounts only', async ({ browser }) => {
    const fd = await staffPage(browser, 'frontdesk1')
    await fd.getByRole('link', { name: 'Reports' }).click()
    await expect(fd.getByTestId('rep-code').locator('option')).not.toContainText(['Tax (GST) summary for filing'])
    const today = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date())
    await fd.getByTestId('rep-start').fill(plus(today, -1))
    await fd.getByTestId('rep-end').fill(plus(today, 1))
    await fd.getByTestId('rep-run').click()
    await expect(fd.getByTestId('rep-table')).toContainText(fullRef)
    await shot(fd, 'E2E-52-a-arrivals-departures')
    const dl = fd.waitForEvent('download')
    await fd.getByTestId('rep-csv').click()
    expect((await dl).suggestedFilename()).toMatch(/^arrivals-departures_.*\.csv$/)
    await fd.close()
    const acc = await staffPage(browser, 'accounts1')
    await acc.getByRole('link', { name: 'Reports' }).click()
    await acc.getByTestId('rep-code').selectOption('gst-summary')
    await acc.getByTestId('rep-start').fill(plus(today, -1))
    await acc.getByTestId('rep-end').fill(plus(today, 1))
    await acc.getByTestId('rep-run').click()
    await expect(acc.getByTestId('rep-table')).toContainText('Tax invoice')
    await expect(acc.getByTestId('rep-totals')).toContainText('CGST')
    await shot(acc, 'E2E-52-b-gst-summary')
    await acc.getByTestId('rep-code').selectOption('balances')
    await acc.getByTestId('rep-run').click()
    await expect(acc.getByTestId('rep-table')).toContainText('PENDING_BILL')
    await shot(acc, 'E2E-52-c-balances-pending-bills')
    await acc.close()
  })

  test('E2E-53 (D-20, D-22, D-23) administrator settings for the front desk', async ({ browser }) => {
    const admin = await staffPage(browser, 'admin1')
    await admin.getByRole('link', { name: 'Resort configuration' }).click()
    await expect(admin.getByTestId('cfg-security_deposit_amount')).toHaveValue('2000')
    await expect(admin.getByTestId('cfg-early_checkin_charge')).toHaveValue('1000')
    await expect(admin.getByTestId('cfg-id_copy_retention_days')).toHaveValue('30')
    await admin.getByTestId('cfg-security_deposit_amount').scrollIntoViewIfNeeded()
    await shot(admin, 'E2E-53-front-desk-settings')
    await admin.close()
  })
})
