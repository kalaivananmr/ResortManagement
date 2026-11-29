import { expect, test, type Browser, type Page } from '@playwright/test'
import { login, shot } from './helpers'

// Phase 7: WhatsApp and notifications (A12, A16-17, A16-18, B8.7, DB-036) with the decisions of 28 Nov 2026: Meta
// WhatsApp Cloud API with the resort's own number (item 11; the WhatsApp simulator plays the guest's phone until the
// account is connected); the chatbot may not cancel (D-30); English only, staff 10 AM - 6 PM (D-35); WhatsApp and
// email (D-36); guests book on the web only, WhatsApp is for enquiries and staff complete bookings (D-41).

const iso = (d: Date) => d.toLocaleDateString('en-CA')
function day(weeks: number, dow: number): string {
  const today = new Date(new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date()) + 'T00:00:00')
  const base = new Date(Math.max(today.getTime(), new Date('2027-01-04T00:00:00').getTime()))
  base.setDate(base.getDate() + 7 * weeks)
  while (base.getDay() !== dow) base.setDate(base.getDate() + 1)
  return iso(base)
}
const plus = (d: string, n: number) => { const x = new Date(d + 'T00:00:00'); x.setDate(x.getDate() + n); return iso(x) }
const CI = day(9, 2)
const stamp = String(Date.now()).slice(-5)
const MOB = { book: `98454${stamp}`, faq: `98455${stamp}`, staff: `98456${stamp}`, cancel: `98457${stamp}` }

async function phone(page: Page, mobile: string, name: string) {
  await page.goto(`/wa-sim?mobile=${mobile}&name=${encodeURIComponent(name)}`)
  await expect(page.getByTestId('sim-phone')).toBeVisible()
}
async function say(page: Page, text: string) {
  const n = await page.getByTestId('sim-in').count()
  await page.getByTestId('sim-text').fill(text)
  await page.getByTestId('sim-send').click()
  await expect(page.getByTestId('sim-in')).toHaveCount(n + 1, { timeout: 15000 }).catch(() => undefined)
  return page.getByTestId('sim-in').last()
}
async function staffPage(browser: Browser, user: string) {
  const p = await browser.newPage()
  await login(p, user)
  return p
}

test.describe.serial('Phase 7: WhatsApp and notifications', () => {
  let page: Page
  test.beforeAll(async ({ browser }) => { page = await browser.newPage() })
  test.afterAll(async () => page.close())

  test('E2E-60 (A12.1, A16-17, A16-18, D-41) chatbot quotes from the central engines and links to the web booking', async () => {
    await phone(page, MOB.book, 'Kavya Iyer')
    await say(page, 'Hi')
    await expect(page.getByTestId('sim-in').last()).toContainText('Welcome to Lakshmi Resort')
    await say(page, `Is room 1 free from ${CI} to ${plus(CI, 2)}?`)
    await expect(page.getByTestId('sim-in').last()).toContainText('the number of adults')
    const quote = await say(page, '2 adults and 1 child aged 8')
    await expect(quote).toContainText('Room 1 is available')
    await expect(quote).toContainText('(2 nights) for 2 adults and 1 child (aged 8)')
    await expect(quote).toContainText('including GST')
    await shot(page, 'E2E-60-a-chatbot-quote-on-whatsapp')
    const text = (await quote.textContent())!
    const price = text.match(/Price: (₹[\d,]+)/)![1]
    const link = text.match(/(http\S+\/book\?\S+)/)![1]
    expect(link).toContain(`check_in=${CI}`)
    // the guest follows the link: the web shows the same stay and the same price (one engine, A16-18)
    await page.goto(link.replace(/^https?:\/\/[^/]+/, ''))
    await expect(page.getByTestId('check-in')).toHaveValue(CI)
    await expect(page.getByTestId('pick-room-R1')).toHaveClass(/on/)
    await page.getByTestId('get-quote').click()
    await expect(page.getByTestId('q-total')).toHaveText(price)
    await page.getByTestId('mobile').fill(MOB.book)
    await page.getByTestId('send-otp').click()
    const code = (await page.getByTestId('dev-code').locator('strong').textContent())!.trim()
    await page.getByTestId('otp-code').fill(code)
    await page.getByTestId('verify-otp').click()
    await page.getByTestId('full-name').fill('Kavya Iyer')
    await page.getByTestId('accept-terms').check()
    await page.getByTestId('wa-opt-in').check()
    await page.getByTestId('wa-opt-in').scrollIntoViewIfNeeded()
    await shot(page, 'E2E-60-b-web-booking-from-link-with-opt-in')
    await page.getByTestId('hold-dates').click()
    await page.getByTestId('pay-full').click()
    await page.getByTestId('sim-pay').click()
    await expect(page.getByTestId('status-confirmed')).toBeVisible()
    // the confirmation arrives on WhatsApp (opted in, inside the 24-hour window)
    await phone(page, MOB.book, 'Kavya Iyer')
    const confirmed = page.getByTestId('sim-in').filter({ hasText: 'is confirmed' })
    await expect(confirmed).toContainText('Hello Kavya', { timeout: 45000 })
    await expect(page.getByTestId('sim-in').filter({ hasText: 'we received' })).toBeVisible({ timeout: 45000 })   // receipt
    await shot(page, 'E2E-60-c-confirmation-on-whatsapp')
  })

  test('E2E-61 (A12.3, B6.12.10) approved answers and message wording are changed without a release; no prices', async ({ browser }) => {
    await phone(page, MOB.faq, 'Rahul Nair')
    await expect(await say(page, 'Can I bring my dog?')).toContainText('Pets are not permitted')
    const a = await staffPage(browser, 'admin1')
    await a.getByRole('link', { name: 'Chatbot & messages' }).click()
    await expect(a.getByTestId('cb-articles')).toContainText('Check-in and check-out times')
    await shot(a, 'E2E-61-a-approved-answers-and-templates')
    await a.getByTestId('cb-edit-Pets').click()
    await a.getByTestId('cb-answer').fill('Pets are welcome for ₹500 a night.')
    await a.getByTestId('cb-save').click()
    await expect(a.getByTestId('cb-message')).toContainText('may not contain prices')
    await shot(a, 'E2E-61-b-price-in-answer-refused', true)
    await a.getByTestId('cb-answer').fill('Small, well-behaved pets are welcome in Room 3 only. Please tell us when you book.')
    await a.getByTestId('cb-save').click()
    await expect(a.getByTestId('cb-message')).toContainText('Answer "Pets" saved')
    await expect(await say(page, 'Is my dog allowed?')).toContainText('Small, well-behaved pets are welcome in Room 3 only')
    await shot(page, 'E2E-61-c-new-answer-used-at-once')
    await a.getByTestId('cb-edit-Pets').click()
    await a.getByTestId('cb-answer').fill('Pets are not permitted at the resort.')
    await a.getByTestId('cb-save').click()
    await expect(a.getByTestId('cb-message')).toContainText('saved')
    await a.close()
  })

  test('E2E-62 (A12.2, D-35) handover: staff take the conversation and reply on WhatsApp', async ({ browser }) => {
    await phone(page, MOB.staff, 'Joseph Thomas')
    await say(page, `Rooms for ${plus(CI, 3)} for 1 night, 5 adults?`)
    const ho = await say(page, 'Can I talk to a person please?')
    await expect(ho).toContainText('I have passed your message to our team')
    await expect(ho).toContainText('reply here')
    const s = await staffPage(browser, 'reservations1')
    await expect(s.getByTestId('wa-waiting')).toBeVisible({ timeout: 20000 })
    await s.getByRole('link', { name: /WhatsApp inbox/ }).click()
    await s.getByTestId(`wa-conv-+91${MOB.staff}`).click()
    await expect(s.getByTestId('wa-reason')).toHaveText('Guest asked for a person')
    await expect(s.getByTestId('wa-thread')).toContainText('5 adults')
    await shot(s, 'E2E-62-a-inbox-handover-waiting')
    await s.getByTestId('wa-take').click()
    await expect(s.getByTestId('wa-assigned')).toContainText('Reservations')
    await s.getByTestId('wa-reply-text').fill('Hello Joseph, this is the reservations desk. For 5 adults we can offer Room 1 and Room 2; shall I book them for you?')
    await s.getByTestId('wa-send').click()
    await expect(s.getByTestId('wa-message')).toContainText('Reply sent')
    await expect(s.getByTestId('msg-STAFF').last()).toContainText('reservations desk')
    await shot(s, 'E2E-62-b-staff-reply-in-inbox')
    await phone(page, MOB.staff, 'Joseph Thomas')
    await expect(page.getByTestId('sim-in').last()).toContainText('this is the reservations desk')
    await shot(page, 'E2E-62-c-staff-reply-on-guest-phone')
    await s.getByTestId('wa-make-booking').click()
    await expect(s.getByTestId('check-in')).toHaveValue(plus(CI, 3))     // D-41: staff complete the booking
    await s.close()
  })

  test('E2E-63 (D-30) the chatbot cannot cancel a booking; the request goes to staff', async ({ browser }) => {
    await phone(page, MOB.cancel, 'Meena Das')
    const r = await say(page, 'Please cancel my booking LR-ABC123')
    await expect(page.getByTestId('sim-in').nth(-2)).toContainText('I cannot cancel or change bookings on WhatsApp')
    await expect(r).toContainText('passed your message to our team')
    await shot(page, 'E2E-63-a-chatbot-cannot-cancel')
    const s = await staffPage(browser, 'frontdesk1')
    await s.goto('/whatsapp')
    await s.getByTestId(`wa-conv-+91${MOB.cancel}`).click()
    await expect(s.getByTestId('wa-reason')).toHaveText('Cancellation request (D-30)')
    await shot(s, 'E2E-63-b-cancellation-request-in-inbox')
    await s.close()
  })

  test('E2E-64 (DB-036, D-36) no WhatsApp opt-in: not sent, email instead', async ({ browser }) => {
    const s = await staffPage(browser, 'reservations1')
    await s.getByRole('link', { name: 'New phone booking' }).click()
    await s.getByTestId('check-in').fill(plus(CI, 3))
    await s.getByTestId('check-out').fill(plus(CI, 4))
    await s.getByTestId('pick-room-R3').click()
    await s.getByTestId('staff-quote').click()
    await s.getByTestId('g-name').fill('Nisha Pillai')
    await s.getByTestId('g-mobile').fill(`98458${stamp}`)
    await s.getByTestId('g-email').fill('nisha.pillai@example.com')
    await expect(s.getByTestId('wa-opt-in')).not.toBeChecked()
    await s.getByTestId('terms-read').check()
    await s.getByTestId('staff-hold').click()
    await expect(s.getByTestId('staff-hold-ok')).toContainText('PENDING_PAYMENT')
    await s.close()
    const a = await staffPage(browser, 'admin1')
    await a.getByRole('link', { name: 'Message outbox' }).click()
    await a.getByTestId('outbox-channel').selectOption('ALL')
    const wa = a.getByTestId('sms-table').locator('tr', { hasText: `+9198458${stamp}` }).filter({ hasText: 'SKIPPED_NO_CONSENT' })
    await expect(wa).toContainText('No WhatsApp opt-in recorded')
    await expect(a.getByTestId('sms-table').locator('tr', { hasText: 'nisha.pillai@example.com' })).toContainText('PAYMENT_LINK')
    await shot(a, 'E2E-64-whatsapp-skipped-email-fallback')
    await a.getByRole('link', { name: 'Resort configuration' }).click()
    await expect(a.getByText('Staff available from')).toBeVisible()
    await a.getByText('WhatsApp chatbot (D-35)').scrollIntoViewIfNeeded()
    await shot(a, 'E2E-65-chatbot-settings')
    await a.close()
  })
})
