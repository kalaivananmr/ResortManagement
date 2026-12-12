import { type Page, expect, test } from '@playwright/test'
import { login, shot } from './helpers'

// Change request of 12 Dec 2026: the WhatsApp booking form (calendar dates, adults, children and ages), and the
// bill (invoice PDF) on WhatsApp after check-out, marked "Bill sent". Runs on the data already in the database
// (cr-dec09.config.ts, no reset).

const plus = (days: number) => {
  const d = new Date(Date.now() + days * 86400000)
  return d.toISOString().slice(0, 10)
}

const API = process.env.API_URL ?? 'http://localhost:8010'

/** Two nights the whole villa is free (the dev data keeps the bookings of earlier runs): days from today. */
async function freeNights(page: Page, from: number) {
  for (let start = from; start < 118; start += 2) {
    const q = await page.request.post(`${API}/api/quotes`,
      { data: { check_in: plus(start), check_out: plus(start + 2), whole_resort: true, adults: 4, child_ages: [9, 5] } })
    if (q.ok() && (await q.json()).available) return start
  }
  throw new Error('no free nights for the test')
}

test('E2E-CR12-01 the chatbot sends the booking form; the guest picks the dates and the guests and gets a quote', async ({ page }) => {
  const mobile = `98450${String(Date.now()).slice(-5)}`
  await page.goto(`/wa-sim?mobile=${mobile}&name=Form%20Guest`)
  const name = (await (await page.request.get(`${process.env.API_URL ?? 'http://localhost:8010'}/api/branding`)).json()).property_name as string
  await expect(page.getByTestId('sim-phone').locator('.phone-head strong')).toHaveText(name)   // Property details name
  await expect(page).toHaveTitle(name)
  await page.getByTestId('sim-text').fill('Hi, I want to book the villa')
  await page.getByTestId('sim-send').click()
  const formMsg = page.getByTestId('sim-in').filter({ has: page.getByTestId('sim-form-open') }).last()
  await expect(formMsg).toContainText('pick your check-in and check-out dates on the calendar')
  await shot(page, 'CR12-01a-form-message')
  await formMsg.getByTestId('sim-form-open').click()
  const form = page.getByTestId('sim-form')
  await expect(form.getByTestId('sim-form-check-in')).toHaveAttribute('type', 'date')
  await expect(form.getByTestId('sim-form-submit')).toBeDisabled()
  const start = await freeNights(page, 30)
  await form.getByTestId('sim-form-check-in').fill(plus(start))
  await form.getByTestId('sim-form-check-out').fill(plus(start + 2))
  await form.getByTestId('sim-form-adults').fill('4')
  await form.getByTestId('sim-form-children').fill('2')
  await form.getByTestId('sim-form-ages').fill('9, 5')
  await shot(page, 'CR12-01b-booking-form')
  await form.getByTestId('sim-form-submit').click()
  await expect(form).toHaveCount(0)
  await expect(page.getByTestId('sim-out').last()).toContainText('Booking form: Check-in')
  const reply = page.getByTestId('sim-in').filter({ hasText: 'Reply YES to reserve' }).last()
  await expect(reply).toContainText('2 nights')
  await expect(page.getByTestId('sim-in').last().getByTestId('sim-doc-house_rules')).toBeVisible()   // PDF, not a link
  await expect(reply).toContainText('4 adults and 2 children (aged 9, 5)')
  await expect(reply).toContainText('Reply YES to reserve these dates now')
  await shot(page, 'CR12-01c-quote-after-form')

  // YES reserves the dates. With the villa's UPI ID set, payment is by the UPI QR code only (no payment link).
  await page.getByTestId('sim-text').fill('yes')
  await page.getByTestId('sim-send').click()
  const reserved = page.getByTestId('sim-in').last()
  await expect(reserved).toContainText(/Reserved! Booking LR-\w+ is held for you until/)
  await expect(reserved).toContainText('Scan this QR code')
  await expect(reserved).toContainText('After paying, send the payment screenshot here')
  await expect(reserved).not.toContainText('secure link')
  await expect(reserved.getByTestId('sim-qr')).toBeVisible()
  await shot(page, 'CR12-01d-reserved-by-yes')

  // A mistake in the form is explained and the form comes back.
  await page.getByTestId('sim-form-open').last().click()
  await page.getByTestId('sim-form-check-in').fill(plus(60))
  await page.getByTestId('sim-form-check-out').fill(plus(61))
  await page.getByTestId('sim-form-adults').fill('2')
  await page.getByTestId('sim-form-children').fill('2')
  await page.getByTestId('sim-form-ages').fill('7')
  await page.getByTestId('sim-form-submit').click()
  await expect(page.getByTestId('sim-in').last()).toContainText('Please correct the booking form: enter the age of each child')
  await expect(page.getByTestId('sim-in').last().getByTestId('sim-form-open')).toBeVisible()
})

test('E2E-CR12-02 the bill PDF goes to the guest on WhatsApp and the booking shows "Bill sent"', async ({ page, context }) => {
  const ref = 'LR-A2XW7DGM'              // checked out, invoice issued
  // The guest agrees to WhatsApp messages by replying YES (A12.3); without it the bill is not sent on WhatsApp.
  const sim = await context.newPage()
  await sim.goto('/wa-sim?mobile=9845350003&name=Vikram%20Rao')
  await sim.getByTestId('sim-text').fill('YES')
  await sim.getByTestId('sim-send').click()
  await expect(sim.getByTestId('sim-in').last()).toContainText('You will now receive booking updates')
  await login(page, 'admin1')
  await page.goto(`/bookings/${ref}`)
  await page.getByTestId('send-bill-pdf').click()
  await expect(page.getByTestId('send-bill-message')).toContainText("sent to the guest's WhatsApp")
  await expect(page.getByTestId('bill-sent')).toContainText('Bill sent')
  await shot(page, 'CR12-02a-bill-sent', true)
  await page.goto('/bookings')
  await expect(page.getByTestId(`bill-sent-${ref}`)).toBeVisible()

  await sim.bringToFront()
  const doc = sim.getByTestId('sim-doc-invoice').last()
  await expect(doc).toContainText('Bill (invoice).pdf')
  const pdf = await sim.request.get(await doc.getAttribute('href') as string)
  expect(pdf.headers()['content-type']).toBe('application/pdf')
  expect((await pdf.body()).subarray(0, 4).toString()).toBe('%PDF')
  await doc.scrollIntoViewIfNeeded()
  await shot(sim, 'CR12-02b-bill-pdf-on-whatsapp')
})

test('E2E-CR12-03 the guest pays the UPI QR code and sends the screenshot; the resort answers Yes on WhatsApp and the booking is confirmed with its terms PDF', async ({ page, context, browser }) => {
  test.setTimeout(180_000)
  const owner = `97${String(Date.now()).slice(-8)}`

  // Administrator: the resort's payment check WhatsApp number (Property details).
  await login(page, 'admin1')
  await page.getByRole('link', { name: 'Resort configuration' }).click()
  const before = await page.getByTestId('biz-payment_check_mobile').inputValue()
  await page.getByTestId('biz-payment_check_mobile').fill(owner)
  await page.getByTestId('biz-save').click()
  await expect(page.getByTestId('biz-message')).toContainText('Property details saved.')
  await page.getByTestId('biz-payment_check_mobile').scrollIntoViewIfNeeded()
  await shot(page, 'CR12-03a-payment-check-number')

  try {
    // Guest: dates, YES, the QR code.
    const guest = await context.newPage()
    const start = await freeNights(guest, 40)
    const mobile = `98451${String(Date.now()).slice(-5)}`
    await guest.goto(`/wa-sim?mobile=${mobile}&name=QR%20Guest`)
    await guest.getByTestId('sim-text').fill(`${plus(start)} to ${plus(start + 2)} for 2 adults`)
    await guest.getByTestId('sim-send').click()
    await expect(guest.getByTestId('sim-doc-house_rules').last()).toBeVisible()
    await expect(guest.getByTestId('sim-in').filter({ hasText: 'Reply YES to reserve these dates now' })).toHaveCount(1)
    await guest.getByTestId('sim-text').fill('yes')
    await guest.getByTestId('sim-send').click()
    const reserved = guest.getByTestId('sim-in').last()
    await expect(reserved.getByTestId('sim-qr')).toBeVisible()
    const booking = ((await reserved.textContent()) ?? '').match(/Booking (LR-\w+)/)![1]

    // The screenshot from the UPI app (drawn here), sent as a picture.
    const utr = '7' + String(Date.now()).slice(-11)
    const png = await guest.evaluate((ref) => {
      const c = document.createElement('canvas'); c.width = 720; c.height = 760
      const g = c.getContext('2d')!; g.fillStyle = '#fff'; g.fillRect(0, 0, 720, 760); g.fillStyle = '#000'; g.font = '34px sans-serif'
      ;['Payment successful', 'Paid to Muttram', 'UPI transaction ID', ref].forEach((t, i) => g.fillText(t, 40, 90 + i * 90))
      return c.toDataURL('image/png').split(',')[1]
    }, utr)
    await guest.getByTestId('sim-picture').setInputFiles({ name: 'gpay.png', mimeType: 'image/png', buffer: Buffer.from(png, 'base64') })
    await expect(guest.getByTestId('sim-out').last().getByTestId('sim-proof')).toBeVisible()
    const ack = guest.getByTestId('sim-in').last()
    await expect(ack).toContainText(`We received UPI reference ${utr}`)       // read from the screenshot
    await expect(ack).toContainText('We will check our bank account and share your confirmation here')
    await expect(ack).toContainText('business hours')
    await shot(guest, 'CR12-03b-screenshot-sent')

    // Staff can see it too: Offline payments, with the screenshot.
    const staff = await (await browser.newContext()).newPage()     // a separate sign-in
    await login(staff, 'accounts1')
    await staff.goto('/offline-payments')
    const row = staff.getByTestId('offline-table').locator('tr', { hasText: utr })
    await expect(row).toContainText(booking)
    await expect(row.locator('img')).toBeVisible()
    await shot(staff, 'CR12-03c-offline-payments-with-screenshot')

    // The resort's WhatsApp: the details, the screenshot, Yes / No.
    const resort = await context.newPage()
    await resort.goto(`/wa-sim?mobile=${owner}&name=Owner`)
    const check = resort.getByTestId('sim-in').filter({ hasText: `Booking ${booking}` }).last()
    await expect(check).toContainText('Has this amount reached the bank account?', { timeout: 30_000 })
    await expect(check.getByTestId('sim-proof')).toBeVisible()
    await shot(resort, 'CR12-03d-payment-check-on-resort-whatsapp')
    await check.getByTestId('sim-button').filter({ hasText: 'Yes, received' }).click()
    await expect(resort.getByTestId('sim-in').last()).toContainText(`Booking ${booking} is confirmed`)
    await shot(resort, 'CR12-03e-resort-said-yes')

    // The guest: the confirmation and the terms and conditions PDF.
    await expect(guest.getByTestId('sim-doc-rules').last()).toBeVisible({ timeout: 30_000 })
    await expect(guest.getByTestId('sim-in').filter({ hasText: `${booking} is confirmed` }).last()).toBeVisible()
    await shot(guest, 'CR12-03f-guest-confirmed-with-terms-pdf')
  } finally {
    await page.getByTestId('biz-payment_check_mobile').fill(before)
    await page.getByTestId('biz-save').click()
    await expect(page.getByTestId('biz-message')).toContainText('Property details saved.')
  }
})
