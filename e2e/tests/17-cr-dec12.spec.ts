import { expect, test } from '@playwright/test'
import { login, shot } from './helpers'

// Change request of 12 Dec 2026: the WhatsApp booking form (calendar dates, adults, children and ages), and the
// bill (invoice PDF) on WhatsApp after check-out, marked "Bill sent". Runs on the data already in the database
// (cr-dec09.config.ts, no reset).

const plus = (days: number) => {
  const d = new Date(Date.now() + days * 86400000)
  return d.toISOString().slice(0, 10)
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
  await form.getByTestId('sim-form-check-in').fill(plus(60))
  await form.getByTestId('sim-form-check-out').fill(plus(62))
  await form.getByTestId('sim-form-adults').fill('4')
  await form.getByTestId('sim-form-children').fill('2')
  await form.getByTestId('sim-form-ages').fill('9, 5')
  await shot(page, 'CR12-01b-booking-form')
  await form.getByTestId('sim-form-submit').click()
  await expect(form).toHaveCount(0)
  await expect(page.getByTestId('sim-out').last()).toContainText('Booking form: Check-in')
  const reply = page.getByTestId('sim-in').last()
  await expect(reply).toContainText('2 nights')
  await expect(reply).toContainText('4 adults and 2 children (aged 9, 5)')
  await expect(reply).toContainText('Reply YES to reserve these dates now')
  await shot(page, 'CR12-01c-quote-after-form')

  // YES reserves the dates: the payment link and the UPI QR code come in one message.
  await page.getByTestId('sim-text').fill('yes')
  await page.getByTestId('sim-send').click()
  const reserved = page.getByTestId('sim-in').last()
  await expect(reserved).toContainText(/Reserved! Booking LR-\w+ is held for you until/)
  await expect(reserved).toContainText('Pay online with this secure link')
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
