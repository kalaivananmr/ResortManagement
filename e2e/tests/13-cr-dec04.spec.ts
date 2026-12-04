import { expect, test, type Page } from '@playwright/test'
import { configSql } from '../global-setup'
import { login, setAges, shot } from './helpers'

// Change requests of 4 Dec 2026:
// CR-6 room split by configuration: with "Rooms can be booked separately" off, guests book the whole villa only;
// CR-7 the advance is a flat amount or a percentage of the total;
// CR-8 one age box per guest (add / remove) on the occupancy page and the booking form.
// Second round: rooms and their capacity, and the whole villa's capacity and total rent, on Resort configuration;
// form fields in a row line up even when a label wraps.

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

  test('E2E-CR9-01 configuration: add a room with its capacity, whole-villa capacity and total rent per night', async ({ page }) => {
    await login(page, 'admin1')
    await page.getByRole('link', { name: 'Resort configuration' }).click()
    const panel = page.getByTestId('rooms-villa')
    await expect(panel).toContainText('Rooms and whole')
    await expect(page.getByTestId('cfg-rooms-table')).toContainText('R1')
    // Total rent for the whole villa (seeded package rates) is shown and can be changed.
    await expect(page.getByTestId('cfg-rent-tonight')).toBeVisible()
    const weekday = page.getByTestId('cfg-rent-WEEKDAY')
    await expect(weekday).toContainText('Sunday to Thursday nights')
    const rate = weekday.locator('input')
    const before = await rate.inputValue()
    await rate.fill('12000')
    await weekday.getByRole('button', { name: 'Save' }).click()
    await expect(page.getByTestId('rooms-villa-message')).toContainText('changed to ₹12,000')
    await panel.scrollIntoViewIfNeeded()
    await shot(page, 'CR9-a-rooms-and-whole-villa-rent')
    // Add a room with its capacity, then take it out of use again (later runs start from the seed).
    const code = (await page.getByTestId('cfg-room-new').locator('td').first().innerText()).trim()
    await page.getByTestId('cfg-room-new-name').fill('Garden room')
    await page.getByTestId('cfg-room-new-max').fill('2')
    await page.getByTestId('cfg-room-add').click()
    await expect(page.getByTestId('rooms-villa-message')).toContainText('Room Garden room added')
    const row = page.getByTestId(`cfg-room-${code}`)
    await expect(page.getByTestId(`cfg-room-max-${code}`)).toHaveValue('2')
    await shot(page, 'CR9-b-room-added-with-capacity')
    await row.locator('input[type=checkbox]').uncheck()
    await row.getByRole('button', { name: 'Save' }).click()
    await expect(page.getByTestId('rooms-villa-message')).toContainText('Garden room saved')
    const w2 = page.getByTestId('cfg-rent-WEEKDAY')
    await w2.locator('input').fill(before)
    await w2.getByRole('button', { name: 'Save' }).click()
    await expect(page.getByTestId('rooms-villa-message')).toContainText('changed to')
  })

  test('E2E-CR10-01 form fields in one row line up even when a label wraps onto two lines', async ({ page }) => {
    await login(page, 'admin1')
    for (const link of ['Resort configuration', 'Rooms & pricing']) {
      await page.getByRole('link', { name: link }).click()
      await page.locator('.grid > .field').first().waitFor()
      const boxes = await page.locator('.grid > .field').evaluateAll((els) => els.map((el) => {
        const f = el.getBoundingClientRect()
        const input = el.querySelector('input:not([type=checkbox]), select')
        return input ? { grid: Array.from(document.querySelectorAll('.grid')).indexOf(el.parentElement as Element), top: Math.round(f.top),
          inputTop: Math.round(input.getBoundingClientRect().top) } : null
      }).filter(Boolean) as { grid: number; top: number; inputTop: number }[])
      const rows = new Map<string, number[]>()
      for (const b of boxes) rows.set(`${b.grid}:${b.top}`, [...(rows.get(`${b.grid}:${b.top}`) ?? []), b.inputTop])
      for (const [key, tops] of rows) expect(Math.max(...tops) - Math.min(...tops), `inputs of row ${key} on ${link}`).toBeLessThanOrEqual(1)
    }
    await page.getByRole('link', { name: 'Resort configuration' }).click()
    await page.getByTestId('cfg-advance_amount').scrollIntoViewIfNeeded()
    await shot(page, 'CR10-a-payments-row-aligned')
  })

  test('E2E-QR-01 staff make a UPI QR code from the main UPI ID and send it to the guest on WhatsApp', async ({ page }) => {
    const API = 'http://localhost:8010'
    configSql(`UPDATE resort_app.resorts SET upi_ids = '[{"upi_id": "lakshmiresort@okhdfc", "label": "Main"}, {"upi_id": "second@ybl", "label": null}]'::jsonb`)
    // A guest holds the dates (verified by OTP), as on the booking page.
    const mobile = `98463${String(Date.now()).slice(-5)}`
    const otp = await (await page.request.post(`${API}/api/auth/otp/request`, { data: { mobile } })).json()
    const token = (await (await page.request.post(`${API}/api/auth/otp/verify`, { data: { mobile, code: otp.dev_code } })).json()).guest_token
    const rooms = (await (await page.request.get(`${API}/api/rooms`)).json()) as { id: number; code: string }[]
    const ci = day(12, 4)
    const hold = await page.request.post(`${API}/api/holds`, { headers: { 'X-Guest-Token': token }, data: {
      check_in: ci, check_out: plus(ci, 1), room_ids: [rooms.find((r) => r.code === 'R3')!.id], whole_resort: false,
      adults: 2, child_ages: [], full_name: 'QR Guest', accept_terms: true } })
    expect(hold.status()).toBe(201)
    const ref = (await hold.json()).reference as string

    await login(page, 'reservations1')
    await page.goto(`/bookings/${ref}`)
    const panel = page.getByTestId('upi-qr')
    await expect(panel.getByTestId('upi-qr-image')).toBeVisible()
    await expect(panel.getByTestId('upi-qr-upi-id')).toContainText('lakshmiresort@okhdfc')
    await expect(panel.getByTestId('upi-qr-window-note')).toBeVisible()
    await panel.getByTestId('upi-qr-send').click()
    await expect(panel.getByTestId('upi-qr-message')).toContainText('24 hours')
    // The guest writes on WhatsApp; now the QR code can be sent.
    await page.request.post(`${API}/api/sim-whatsapp/send`, { data: { mobile, name: 'QR Guest', text: 'Hello' } })
    await page.reload()
    await panel.getByTestId('upi-qr-amount').fill('500')
    await panel.getByTestId('upi-qr-make').click()
    await expect(panel.getByTestId('upi-qr-shown-amount')).toHaveText('₹500')
    await panel.getByTestId('upi-qr-send').click()
    await expect(panel.getByTestId('upi-qr-message')).toContainText('QR code for ₹500 sent to')
    await panel.scrollIntoViewIfNeeded()
    await shot(page, 'QR-a-staff-upi-qr-sent-on-whatsapp')
  })
})
