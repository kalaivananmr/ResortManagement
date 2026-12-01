import { expect, test, type Browser, type Page } from '@playwright/test'
import { login, shot } from './helpers'

// Version 1.1 change requests (1 Dec 2026):
// CR-1 room types (size, persons per room, number of rooms) and the whole property's type and capacity;
// CR-2 user access configuration: the administrator gives or takes away each menu for each user;
// CR-3 property details: name, address, GST and up to 9 UPI IDs;
// CR-4 discount codes generated from a mobile number, with an expiry date (an expired code gives no discount);
// CR-5 availability as a monthly calendar, Monday to Sunday; clicking a date opens the booking page.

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
const CI = day(1, 2)                        // week 1 is not used by the other suites (and is inside the 120-day window)
const stamp = String(Date.now()).slice(-5)
const CODE_GUEST = `98451${stamp}`          // the guest the code is generated for
const OTHER_GUEST = `98452${stamp}`
let code = ''

async function staffPage(browser: Browser, user: string) {
  const p = await browser.newPage()
  await login(p, user)
  return p
}
async function otpSignIn(page: Page, mobile: string) {
  await page.getByTestId('mobile').fill(mobile)
  await page.getByTestId('send-otp').click()
  const c = (await page.getByTestId('dev-code').locator('strong').textContent())!.trim()
  await page.getByTestId('otp-code').fill(c)
  await page.getByTestId('verify-otp').click()
  await expect(page.getByTestId('otp-verified')).toBeVisible()
}

test.describe.serial('Version 1.1 change requests', () => {
  let admin: Page
  test.beforeAll(async ({ browser }) => { admin = await staffPage(browser, 'admin1') })
  test.afterAll(async () => admin.close())

  // ------------------------------------------------------------------ CR-1
  test('E2E-V11-01 (CR-1) administrator adds a room type with its size, persons per room and number of rooms', async () => {
    await admin.getByRole('link', { name: 'Rooms & pricing' }).click()
    await expect(admin.getByTestId('rt-row-Standard-room')).toBeVisible()
    await expect(admin.getByTestId('rt-count-Standard-room')).toHaveText('3')
    await admin.getByTestId('rt-name').fill('Garden Villa Room')
    await admin.getByTestId('rt-size').fill('380')
    await admin.getByTestId('rt-persons').fill('3')
    await admin.getByTestId('rt-std').fill('2')
    await admin.getByTestId('rt-count').fill('2')
    await admin.getByTestId('rt-desc').fill('Pool side, king bed')
    await shot(admin, 'V11-CR1-a-new-room-type-form')
    await admin.getByTestId('rt-add').click()
    await expect(admin.getByTestId('pricing-message')).toContainText('Room type Garden Villa Room added with 2 room(s)')
    await expect(admin.getByTestId('rt-count-Garden-Villa-Room')).toHaveText('2')
    const rooms = admin.getByTestId('rooms-table')
    await expect(rooms).toContainText('GVR1')
    await expect(rooms).toContainText('GVR2')
    await expect(admin.getByTestId('room-size-GVR1')).toHaveValue('380')
    await expect(admin.getByTestId('room-max-GVR2')).toHaveValue('3')
    await admin.getByTestId('room-types').scrollIntoViewIfNeeded()
    await shot(admin, 'V11-CR1-b-room-type-and-rooms-added', true)
    // One more room of the type, then take the new rooms out of use (they have no rates yet).
    await admin.getByTestId('rt-add-count-Garden-Villa-Room').fill('1')
    await admin.getByTestId('rt-add-rooms-Garden-Villa-Room').click()
    await expect(admin.getByTestId('rt-count-Garden-Villa-Room')).toContainText('3')
    for (const c of ['GVR1', 'GVR2', 'GVR3']) {
      await admin.getByTestId(`room-active-${c}`).uncheck()
      await admin.getByTestId(`room-save-${c}`).click()
      await expect(admin.getByTestId('pricing-message')).toContainText('saved')
    }
    await expect(admin.getByTestId('rt-count-Garden-Villa-Room')).toContainText('(0 active)')
  })

  test('E2E-V11-02 (CR-1) whole property named "Villa" with its own capacity; guests see it', async ({ browser }) => {
    await admin.getByTestId('wp-type').fill('Villa')
    await admin.getByTestId('wp-capacity').fill('10')
    await admin.getByTestId('wp-save').click()
    await expect(admin.getByTestId('pricing-message')).toContainText('Whole villa saved.')
    await admin.getByTestId('whole-property').scrollIntoViewIfNeeded()
    await shot(admin, 'V11-CR1-c-whole-property-villa')
    const g = await browser.newPage()
    await g.goto('/book')
    await expect(g.getByTestId('whole-label')).toHaveText('Whole villa')
    await expect(g.getByTestId('pick-whole')).toContainText('up to 10 guests')
    await expect(g.getByText('Book a room, or the whole villa')).toBeVisible()
    await expect(g.getByTestId('room-type-label-R1')).toHaveText('Standard room · 250 sq ft')
    await g.getByTestId('check-in').fill(day(1, 5))
    await g.getByTestId('check-out').fill(plus(day(1, 5), 1))
    await g.getByTestId('adults').fill('10')
    await g.getByTestId('child-ages').fill('6')
    await g.getByTestId('pick-whole').click()
    await g.getByTestId('get-quote').click()
    await expect(g.getByTestId('booking-error')).toContainText('exceeds the 10 guests that the whole villa can hold')
    await shot(g, 'V11-CR1-d-guest-whole-villa-capacity', true)
    await g.getByTestId('child-ages').fill('')
    await g.getByTestId('get-quote').click()
    await expect(g.getByTestId('quote-lines')).toContainText('Whole villa –')
    await g.close()
    // Back to the seed values for the other suites.
    await admin.getByTestId('wp-type').fill('Resort')
    await admin.getByTestId('wp-capacity').fill('')
    await admin.getByTestId('wp-save').click()
    await expect(admin.getByTestId('pricing-message')).toContainText('Whole resort saved.')
  })

  // ------------------------------------------------------------------ CR-2
  test('E2E-V11-03 (CR-2) User access configuration: every menu for every user; give and take away menus', async ({ browser }) => {
    // Users are listed once they have signed in.
    for (const u of ['reservations1', 'frontdesk1']) await (await staffPage(browser, u)).close()
    await admin.reload()
    await admin.getByRole('link', { name: 'User access configuration' }).click()
    await expect(admin.getByRole('heading', { name: 'User access configuration' })).toBeVisible()
    const m = admin.getByTestId('ua-matrix')
    for (const label of ['Dashboard', 'Availability', 'Discounts', 'User access configuration', 'Message outbox']) {
      await expect(m).toContainText(label)
    }
    await expect(admin.getByRole('checkbox', { name: 'Availability for Ravi Reservations' })).toBeChecked()
    await expect(admin.getByRole('checkbox', { name: 'Discounts for Ravi Reservations' })).not.toBeChecked()
    await expect(admin.getByRole('checkbox', { name: 'User access configuration for Ravi Reservations' })).toBeDisabled()
    await expect(admin.getByRole('checkbox', { name: 'User access configuration for Asha Admin' })).toBeDisabled()
    await shot(admin, 'V11-CR2-a-user-access-matrix', true)
    await admin.getByRole('checkbox', { name: 'Discounts for Ravi Reservations' }).check()
    await expect(admin.getByTestId('ua-message')).toContainText('Ravi Reservations: Discounts given')
    await admin.getByRole('checkbox', { name: 'Availability for Farah FrontDesk' }).uncheck()
    await expect(admin.getByTestId('ua-message')).toContainText('Farah FrontDesk: Availability taken away')
    await expect(admin.getByRole('checkbox', { name: 'Availability for Farah FrontDesk' })).not.toBeChecked()
    await expect(admin.getByTestId('ua-row-availability').locator('td.ua-changed')).toHaveCount(1)
    await shot(admin, 'V11-CR2-b-menus-given-and-taken', true)
  })

  test('E2E-V11-04 (CR-2) a reservations user given "Discounts" sees and uses only that admin page', async ({ browser }) => {
    const r = await staffPage(browser, 'reservations1')
    const side = r.getByTestId('sidebar')
    await expect(side.getByRole('link', { name: 'Discounts' })).toBeVisible()
    await expect(side.getByRole('link', { name: 'Resort configuration' })).toHaveCount(0)
    await expect(side.getByRole('link', { name: 'User access configuration' })).toHaveCount(0)
    await side.getByRole('link', { name: 'Discounts' }).click()
    await expect(r.getByTestId('disc-table')).toContainText('WELCOME10')
    await shot(r, 'V11-CR2-c-reservations-user-with-discounts-menu')
    await r.goto('/admin/configuration')
    await expect(r.getByTestId('access-denied')).toContainText('Administrator role required')
    await r.close()
  })

  test('E2E-V11-05 (CR-2) a front-desk user whose "Availability" menu was taken away cannot open it', async ({ browser }) => {
    const f = await staffPage(browser, 'frontdesk1')
    const side = f.getByTestId('sidebar')
    await expect(side.getByRole('link', { name: 'Front desk' })).toBeVisible()
    await expect(side.getByRole('link', { name: 'Availability' })).toHaveCount(0)
    await shot(f, 'V11-CR2-d-frontdesk-menu-without-availability')
    await f.goto('/availability')
    await expect(f.getByTestId('access-denied')).toContainText('You do not have access to this page')
    await shot(f, 'V11-CR2-e-frontdesk-availability-refused')
    await f.close()
    // The administrator puts both users back to their role defaults.
    await admin.reload()
    for (const who of ['Ravi Reservations', 'Farah FrontDesk']) {
      const col = admin.locator('th', { hasText: who })
      await col.getByRole('button', { name: 'Reset to role' }).click()
      await expect(admin.getByTestId('ua-message')).toContainText(`${who}: back to the role defaults`)
    }
    await expect(admin.getByRole('checkbox', { name: 'Availability for Farah FrontDesk' })).toBeChecked()
    await expect(admin.getByRole('checkbox', { name: 'Discounts for Ravi Reservations' })).not.toBeChecked()
    await admin.getByRole('link', { name: 'Audit log' }).click()
    await expect(admin.getByTestId('audit-table')).toContainText('user_menu_access')
  })

  // ------------------------------------------------------------------ CR-3
  test('E2E-V11-06 (CR-3) property name, address, GST and up to 9 UPI IDs', async () => {
    await admin.getByRole('link', { name: 'Resort configuration' }).click()
    const pd = admin.getByTestId('property-details')
    await expect(admin.getByTestId('biz-name')).toHaveValue('Lakshmi Resort')
    await expect(admin.getByTestId('biz-gstin')).toHaveValue('33ABCDE1234F1Z5')
    await admin.getByTestId('biz-billing_address').fill('No. 5 Lake Road, Test Village, Tamil Nadu 600001')
    const ids = ['lakshmiresort@okaxis', 'lakshmi.desk@ybl', 'lakshmi.manager@okhdfcbank']
    for (let i = 0; i < ids.length; i++) {
      await admin.getByTestId('upi-add').click()
      await admin.getByTestId(`upi-id-${i}`).fill(ids[i])
    }
    await admin.getByTestId('upi-label-0').fill('Main account')
    await admin.getByTestId('biz-save').click()
    await expect(admin.getByTestId('biz-message')).toContainText('Property details saved.')
    await pd.scrollIntoViewIfNeeded()
    await shot(admin, 'V11-CR3-a-property-details-with-upi-ids')
    // Up to 9: the Add button stops at 9.
    for (let i = ids.length; i < 9; i++) {
      await admin.getByTestId('upi-add').click()
      await admin.getByTestId(`upi-id-${i}`).fill(`resort${i}@okicici`)
    }
    await expect(admin.getByTestId('upi-add')).toBeDisabled()
    await expect(admin.getByTestId('upi-max')).toHaveText('Up to 9 UPI IDs can be added.')
    await admin.getByTestId('upi-id-8').fill('not-a-upi-id')
    await admin.getByTestId('biz-save').click()
    await expect(admin.getByTestId('biz-message')).toContainText('422')
    await pd.scrollIntoViewIfNeeded()
    await shot(admin, 'V11-CR3-b-nine-upi-ids-limit-and-invalid-id')
    for (let i = 8; i >= ids.length; i--) await admin.getByTestId(`upi-remove-${i}`).click()
    await admin.getByTestId('biz-save').click()
    await expect(admin.getByTestId('biz-message')).toContainText('Property details saved.')
    await expect(admin.getByTestId('upi-table').locator('tbody tr')).toHaveCount(3)
  })

  // ------------------------------------------------------------------ CR-4
  test('E2E-V11-07 (CR-4) administrator generates a code from a mobile number, and adds a code with an expiry date', async () => {
    await admin.getByRole('link', { name: 'Discounts' }).click()
    await admin.getByTestId('gen-mobile').fill(CODE_GUEST)
    await admin.getByTestId('gen-value').fill('10')
    await admin.getByTestId('gen-max').fill('10')
    await admin.getByTestId('gen-sms').check()
    await shot(admin, 'V11-CR4-a-generate-code-form')
    await admin.getByTestId('gen-make').click()
    await expect(admin.getByTestId('gen-result')).toContainText(`for +91${CODE_GUEST}`)
    code = (await admin.getByTestId('gen-code').textContent())!.trim()
    expect(code).toMatch(new RegExp(`^M${CODE_GUEST.slice(-4)}-[A-HJ-NP-Z2-9]{4}$`))
    const row = admin.getByTestId(`disc-row-${code}`)
    await expect(row).toContainText('Generated code')
    await expect(row).toContainText(`+91${CODE_GUEST}`)
    await expect(row).toContainText('0 of 1')
    await shot(admin, 'V11-CR4-b-code-generated-for-mobile', true)
    // A code added by hand with an expiry date that has passed.
    await admin.getByTestId('disc-name').fill('Old festival code')
    await admin.getByTestId('disc-code').fill('OLDFEST')
    await admin.getByTestId('disc-value').fill('5')
    await admin.getByTestId('disc-max').fill('5')
    await admin.getByTestId('disc-expires').fill(plus(todayIST(), -1))
    await admin.getByTestId('disc-save').click()
    await expect(admin.getByTestId('disc-message')).toContainText('Discount "Old festival code" saved.')
    await expect(admin.getByTestId('disc-expires-OLDFEST')).toContainText('Expired')
    await admin.getByTestId('disc-table').scrollIntoViewIfNeeded()
    await shot(admin, 'V11-CR4-c-own-code-with-expiry-shown-expired')
    await admin.getByRole('link', { name: 'Message outbox' }).click()
    await expect(admin.locator('body')).toContainText(code)
  })

  test('E2E-V11-08 (CR-4) the code works only for its mobile number; an expired code gives no discount', async ({ browser }) => {
    const g = await browser.newPage()
    await g.goto('/book')
    await g.getByTestId('check-in').fill(CI)
    await g.getByTestId('check-out').fill(plus(CI, 2))
    await g.getByTestId('adults').fill('2')
    await g.getByTestId('pick-room-R1').click()
    await g.getByTestId('promo-code').fill('OLDFEST')
    await g.getByTestId('get-quote').click()
    await expect(g.getByTestId('booking-error')).toContainText('Promo code OLDFEST expired on')
    await shot(g, 'V11-CR4-d-expired-code-refused')
    await g.getByTestId('promo-code').fill(code)
    await g.getByTestId('get-quote').click()
    await expect(g.getByTestId('q-discount')).toContainText(`(${code}), 10% of the stay`)
    await expect(g.getByTestId('q-discount-mobile')).toContainText('checked against the guest\'s verified number')
    await g.getByTestId('quote-lines').scrollIntoViewIfNeeded()
    await shot(g, 'V11-CR4-e-code-in-quote-checked-at-hold')
    // Another guest's number: refused when the dates are held.
    await otpSignIn(g, OTHER_GUEST)
    await g.getByTestId('full-name').fill('Other Guest')
    await g.getByTestId('accept-terms').check()
    await g.getByTestId('hold-dates').click()
    await expect(g.getByTestId('booking-error')).toContainText('was issued for a different mobile number')
    await shot(g, 'V11-CR4-f-code-refused-for-other-mobile')
    await g.close()
    // The guest the code was made for: discounted, paid in advance; the UPI IDs show for the balance (CR-3).
    const h = await browser.newPage()
    await h.goto('/book')
    await h.getByTestId('check-in').fill(CI)
    await h.getByTestId('check-out').fill(plus(CI, 2))
    await h.getByTestId('adults').fill('2')
    await h.getByTestId('pick-room-R1').click()
    await h.getByTestId('promo-code').fill(code)
    await h.getByTestId('get-quote').click()
    await expect(h.getByTestId('q-discount')).toBeVisible()
    await otpSignIn(h, CODE_GUEST)
    await h.getByTestId('full-name').fill('Meena Raghavan')
    await h.getByTestId('accept-terms').check()
    await h.getByTestId('hold-dates').click()
    await expect(h.getByTestId('hold-reference')).toBeVisible()
    await h.getByTestId('pay-advance').click()
    await h.getByTestId('sim-pay').click()
    await expect(h.getByTestId('status-confirmed')).toBeVisible()
    await expect(h.getByTestId('guest-upi')).toContainText('lakshmiresort@okaxis (Main account)')
    await expect(h.getByTestId('guest-upi')).toContainText('lakshmi.desk@ybl')
    await shot(h, 'V11-CR3-c-guest-sees-upi-ids-for-balance', true)
    await h.close()
    await admin.getByRole('link', { name: 'Discounts' }).click()
    await expect(admin.getByTestId(`disc-row-${code}`)).toContainText('1 of 1')
  })

  // ------------------------------------------------------------------ CR-5
  test('E2E-V11-09 (CR-5) availability is a monthly calendar, Monday to Sunday; a click on a date opens the booking page', async ({ browser }) => {
    const r = await staffPage(browser, 'reservations1')
    await r.getByRole('link', { name: 'Availability' }).click()
    await expect(r.getByTestId('cal-weekday')).toHaveText(['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'])
    const month = new Date(todayIST() + 'T00:00:00').toLocaleDateString('en-IN', { month: 'long', year: 'numeric' })
    await expect(r.getByTestId('cal-title')).toHaveText(month)
    // Six weeks of days; the first one is a Monday.
    const days = r.locator('[data-testid^="day-"]')
    await expect(days).toHaveCount(42)
    const first = (await days.first().getAttribute('data-testid'))!.slice(4)
    expect(new Date(first + 'T00:00:00').getDay()).toBe(1)
    await expect(r.getByTestId(`day-${todayIST()}`)).toHaveClass(/today/)
    await shot(r, 'V11-CR5-a-monthly-calendar', true)
    // The month of the test booking (CR-4) shows it on Room 1.
    await r.getByTestId('avail-start').fill(CI)
    await expect(r.getByTestId(`cell-R1-${CI}`)).toHaveClass(/BOOKED/)
    await expect(r.getByTestId(`cell-R1-${plus(CI, 1)}`)).toHaveClass(/BOOKED/)
    await expect(r.getByTestId(`cell-R2-${CI}`)).toHaveClass(/FREE/)
    await r.getByTestId(`day-${CI}`).scrollIntoViewIfNeeded()
    await shot(r, 'V11-CR5-b-calendar-month-with-booking', true)
    await r.getByTestId('cal-next').click()
    await r.getByTestId('cal-prev').click()
    await expect(r.getByTestId(`cell-R1-${CI}`)).toHaveClass(/BOOKED/)
    // Click on the date: the booking page opens with that check-in date.
    await r.getByTestId(`day-${CI}`).locator('.cal-num').click()
    await expect(r).toHaveURL(new RegExp(`/new-booking\\?check_in=${CI}$`))
    await expect(r.getByTestId('check-in')).toHaveValue(CI)
    await expect(r.getByTestId('check-out')).toHaveValue(plus(CI, 1))
    await expect(r.getByTestId('from-calendar')).toContainText(`check-in ${CI}`)
    await shot(r, 'V11-CR5-c-booking-page-from-calendar-date')
    // Click on a free room on that date: that room is picked too.
    await r.goBack()
    await r.getByTestId(`cell-R2-${CI}`).click()
    await expect(r).toHaveURL(new RegExp(`/new-booking\\?check_in=${CI}&room=\\d+$`))
    await expect(r.getByTestId('pick-room-R2')).toHaveClass(/on/)
    await expect(r.getByTestId('pick-room-R1')).not.toHaveClass(/on/)
    await r.getByTestId('staff-quote').click()
    await expect(r.getByTestId('quote-available')).toBeVisible()
    await shot(r, 'V11-CR5-d-booking-page-from-free-room', true)
    // A past date cannot be booked.
    await r.goBack()
    await r.getByTestId('cal-today').click()
    const past = plus(todayIST(), -1)
    if (await r.getByTestId(`day-${past}`).count()) {
      await expect(r.getByTestId(`day-${past}`)).toHaveClass(/past/)
      await expect(r.getByTestId(`day-${past}`)).not.toHaveClass(/bookable/)
    }
    await r.close()
  })
})
