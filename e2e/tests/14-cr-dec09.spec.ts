import { expect, test, type Page } from '@playwright/test'
import { configSql } from '../global-setup'
import { login, shot } from './helpers'

// Change requests of 9 Dec 2026 (second set):
// 1. calendars: picking the From date moves the To date to the next day (whole villa stay) or the same day
//    (corporate day outing);
// 2. availability colours: available green, booked light blue, in progress (held) grey, text kept readable;
// 3-4. after holding the dates on "New phone booking", the payment link and the UPI QR code are shared on the guest's
//    WhatsApp and the WhatsApp simulator opens with the message;
// 5-6. a booking is allowed with no tax rule (no more "422: No tax rule applies to the corporate package").
//
// Runs against the data already in the database (cr-dec09.config.ts has no reset). Dates are in March 2027,
// inside the booking window; the test removes what it made.

const STAY = process.env.CR9_STAY ?? '2027-03-12'      // a free night
const OUTING = process.env.CR9_OUTING ?? '2027-03-20'  // a free day
const MOBILE = `98${String(Date.now()).slice(-8)}`

const bg = (page: Page, id: string) => page.getByTestId(id).evaluate((el) => getComputedStyle(el).backgroundColor)
const fg = (page: Page, id: string) => page.getByTestId(id).evaluate((el) => getComputedStyle(el).color)

/** WCAG contrast ratio of two rgb() colours. */
function contrast(a: string, b: string) {
  const lum = (c: string) => {
    const [r, g, bl] = (c.match(/\d+/g) ?? []).slice(0, 3).map((v) => {
      const s = Number(v) / 255
      return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
    })
    return 0.2126 * r + 0.7152 * g + 0.0722 * bl
  }
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p)
  return (x + 0.05) / (y + 0.05)
}

test.describe.serial('Change requests of 9 Dec 2026 (calendar, colours, WhatsApp, no tax)', () => {
  let held = ''
  let taxOff = false

  test.afterAll(() => {
    if (taxOff) configSql("UPDATE resort_app.tax_rules SET is_active = TRUE WHERE tax_name = 'CGST' AND id = 8")
    if (held) {
      configSql(`UPDATE resort_app.inventory_allocations SET status = 'RELEASED', updated_at = now() WHERE id =
        (SELECT inventory_allocation_id FROM resort_app.bookings WHERE booking_reference = '${held}')`)
      configSql(`UPDATE resort_app.bookings SET status = 'EXPIRED', updated_at = now() WHERE booking_reference = '${held}'`)
    }
  })

  test('E2E-CR9-01 From date moves the To date: next day for the villa, same day for a corporate outing', async ({ page }) => {
    await login(page, 'admin1')
    await page.goto('/new-booking')
    await page.getByTestId('check-in').fill(STAY)
    await expect(page.getByTestId('check-out')).toHaveValue('2027-03-13')
    await page.getByTestId('check-in').fill('2027-03-28')
    await expect(page.getByTestId('check-out')).toHaveValue('2027-03-29')     // moves forward again
    await shot(page, 'CR9-01a-to-date-next-day')

    await page.getByTestId('kind-corporate').click()
    await page.getByTestId('outing-date').fill(OUTING)
    await expect(page.getByTestId('outing-to')).toHaveValue(OUTING)
    await expect(page.getByTestId('outing-to')).toBeDisabled()
    await page.getByTestId('outing-date').fill('2027-03-21')
    await expect(page.getByTestId('outing-to')).toHaveValue('2027-03-21')
    await shot(page, 'CR9-01b-corporate-to-date-same-day')
  })

  test('E2E-CR9-02 corporate and villa bookings are priced with no tax rule at all', async ({ page }) => {
    configSql('UPDATE resort_app.tax_rules SET is_active = FALSE WHERE id = 8')   // the only active rule
    taxOff = true
    await login(page, 'admin1')
    await page.goto('/new-booking')
    await page.getByTestId('kind-corporate').click()
    await page.getByTestId('outing-date').fill(OUTING)
    await page.getByTestId('persons').fill('20')
    await page.getByTestId('staff-quote').click()
    await expect(page.getByTestId('quote')).toBeVisible()
    await expect(page.getByTestId('staff-booking-error')).toHaveCount(0)
    await expect(page.getByTestId('quote')).not.toContainText('CGST')
    await expect(page.getByTestId('q-subtotal')).toHaveText('₹36,000')
    await expect(page.getByTestId('q-total')).toHaveText('₹36,000')
    await shot(page, 'CR9-02a-corporate-without-tax', true)

    await page.getByTestId('kind-stay').click()
    await page.getByTestId('check-in').fill(STAY)
    await page.getByTestId('adults').fill('2')
    await page.getByTestId('staff-quote').click()
    await expect(page.getByTestId('quote')).toBeVisible()
    await expect(page.getByTestId('staff-booking-error')).toHaveCount(0)
    await expect(page.getByTestId('quote')).not.toContainText('GST @')
    configSql('UPDATE resort_app.tax_rules SET is_active = TRUE WHERE id = 8')
    taxOff = false
  })

  test('E2E-CR9-03 hold dates and share link on WhatsApp opens the simulator with the link and the QR code', async ({ page, context }) => {
    await login(page, 'admin1')
    await page.goto('/new-booking')
    await page.getByTestId('check-in').fill(STAY)
    await page.getByTestId('staff-quote').click()
    await expect(page.getByTestId('quote')).toBeVisible()
    await page.getByTestId('g-name').fill('Phone Test Guest')
    await page.getByTestId('g-mobile').fill(MOBILE)
    await expect(page.getByTestId('link-whatsapp')).toBeChecked()
    await page.getByTestId('terms-read').check()
    await expect(page.getByTestId('staff-hold')).toHaveText('Hold dates and share link on WhatsApp')
    const [sim] = await Promise.all([context.waitForEvent('page'), page.getByTestId('staff-hold').click()])
    await expect(page.getByTestId('staff-hold-ok')).toBeVisible()
    held = (await page.getByTestId('staff-hold-ref').innerText()).trim()
    // 12 Dec 2026 (second): with a UPI ID set, WhatsApp payments go to the villa's UPI ID by the QR code only.
    await expect(page.getByTestId('wa-shared')).toContainText('on WhatsApp: the UPI QR code')
    await shot(page, 'CR9-03a-held-and-shared')

    await sim.waitForURL(/\/wa-sim\?mobile=/)
    const msg = sim.getByTestId('sim-in').filter({ has: sim.getByTestId('sim-qr') })
    await expect(msg).toHaveCount(1)
    await expect(msg).toContainText(held)
    await expect(msg).not.toContainText('secure link')
    await expect(msg).toContainText('lakshmiresort@okhdfc')
    await expect(msg).toContainText('After paying, send the payment screenshot here')
    await expect.poll(() => msg.getByTestId('sim-qr').evaluate((i) => (i as HTMLImageElement).naturalWidth)).toBeGreaterThan(100)
    await msg.scrollIntoViewIfNeeded()
    await shot(sim, 'CR9-03b-whatsapp-simulator-link-and-qr')
  })

  test('E2E-CR9-04 availability: available green, booked light blue, in progress grey, text readable', async ({ page }) => {
    await login(page, 'admin1')
    await page.goto('/availability?month=2027-03')
    await expect(page.getByTestId('availability-grid')).toBeVisible()
    const free = await bg(page, 'day-2027-03-01')
    expect(free).toBe('rgb(63, 98, 18)')                                       // #3f6212                                    // green
    expect(contrast(free, await fg(page, 'day-2027-03-01'))).toBeGreaterThan(7)
    await expect(page.getByTestId('free-2027-03-01')).toHaveCount(0)            // no status words in the day
    await expect(page.getByTestId('cell-villa-2027-03-01')).toHaveCount(0)      // nothing written on a free day

    await expect(page.getByTestId(`day-${STAY}`)).toHaveClass(/st-HELD/)       // the hold made above: in progress
    const grey = await bg(page, `day-${STAY}`)
    expect(grey).toBe('rgb(214, 216, 219)')
    expect(contrast(grey, await fg(page, `day-${STAY}`))).toBeGreaterThan(7)
    await expect(page.getByTestId(`cell-villa-${STAY}`)).toHaveText(held)       // only the booking reference
    await expect(page.getByTestId(`day-${STAY}`)).not.toContainText('In progress')

    const booked = page.locator('.cal-day.st-BOOKED').first()
    if (await booked.count()) {
      const c = await booked.evaluate((el) => [getComputedStyle(el).backgroundColor, getComputedStyle(el).color])
      expect(c[0]).toBe('rgb(207, 230, 251)')                                 // light blue
      expect(contrast(c[0], c[1])).toBeGreaterThan(7)
    }
    await expect(page.getByTestId('key-booked')).toHaveCSS('background-color', 'rgb(207, 230, 251)')
    // Only March's own dates: March 2027 starts on a Monday and has 31 days, so 5 rows; no April dates.
    await expect(page.locator('.cal-grid > .cal-day')).toHaveCount(35)
    await expect(page.getByTestId('day-2027-04-01')).toHaveCount(0)
    await expect(page.getByTestId('day-2027-03-31')).toBeVisible()
    await shot(page, 'CR9-04-availability-colours', true)

    // This month: every day before today is white.
    await page.goto('/availability')
    await expect(page.getByTestId('availability-grid')).toBeVisible()
    const past = page.locator('.cal-day.past')
    for (let i = 0; i < await past.count(); i++) {
      await expect(past.nth(i)).toHaveCSS('background-color', 'rgb(255, 255, 255)')
      expect(contrast('rgb(255, 255, 255)', await past.nth(i).evaluate((el) => getComputedStyle(el).color))).toBeGreaterThan(7)
    }
    const todayCell = page.locator('.cal-day.today')
    if (await todayCell.count()) await expect(todayCell).not.toHaveCSS('background-color', 'rgb(255, 255, 255)')
    await shot(page, 'CR9-05-availability-this-month', true)
  })
})
