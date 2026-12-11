import { execFileSync } from 'node:child_process'
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'
import { configSql } from '../global-setup'
import { login, shot } from './helpers'

// Owner and front desk Android apps (change request of 10 Dec 2026). The apps show this portal in a WebView and
// give it their key through window.LakshmiApp; here a phone-sized browser gets the same bridge, so the pages are
// exactly what the phone shows. Runs on the data already in the database (cr-dec09.config.ts, no reset).

const backend = path.resolve(__dirname, '..', '..', 'backend')
const py = path.join(backend, '.venv', 'Scripts', 'python.exe')
const issue = (app: string) =>
  execFileSync(py, ['-m', 'app.services.app_keys', 'issue', app], { cwd: backend, encoding: 'utf-8' }).trim().split('\n').pop()!.trim()

async function asApp(page: Page, app: 'OWNER' | 'FRONT_DESK', key: string) {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.addInitScript(([k, a]) => {
    (window as unknown as { LakshmiApp: object }).LakshmiApp = { key: () => k, appType: () => a, version: () => '1.4.0' }
  }, [key, app])
  await page.goto('/')
}

test.describe.serial('Mobile apps (10 Dec 2026)', () => {
  test('E2E-MOB-01 the administrator makes and switches off app keys', async ({ page }) => {
    await login(page, 'admin1')
    await page.goto('/admin/access')
    const panel = page.getByTestId('mobile-apps')
    await expect(panel).toContainText('Lakshmi Owner')
    await expect(panel).toContainText('Lakshmi Front Desk')
    page.on('dialog', (d) => d.accept())
    await page.getByTestId('mobile-issue-FRONT_DESK').click()
    const key = (await page.getByTestId('mobile-apps-key-value').textContent())!.trim()
    expect(key).toMatch(/^lrk_/)
    await expect(page.getByTestId('mobile-app-FRONT_DESK')).toContainText(`ends …${key.slice(-4)}`)
    await panel.scrollIntoViewIfNeeded()
    await shot(page, 'MOB-01a-admin-mobile-apps')
    await page.getByTestId('mobile-revoke-FRONT_DESK').click()
    await expect(page.getByTestId('mobile-app-FRONT_DESK')).toContainText('switched off')
    // the switched-off key no longer opens the app
    const r = await page.request.get('http://localhost:8010/api/me', { headers: { 'X-App-Key': key } })
    expect(r.status()).toBe(401)
  })

  test('E2E-MOB-02 front desk app: no sign-in, only Front desk and Expenses; expenses and the cash list', async ({ page }) => {
    await asApp(page, 'FRONT_DESK', issue('FRONT_DESK'))
    await expect(page).toHaveURL(/\/front-desk$/)                         // no dashboard: opens on the front desk
    await expect(page.getByTestId('who')).toContainText('Front desk app')
    await expect(page.getByTestId('sign-out')).toHaveCount(0)
    await expect(page.getByTestId('sidebar')).toBeHidden()                 // phone layout: menu behind a button
    await shot(page, 'MOB-02a-front-desk-app-home', true)
    await page.getByTestId('menu-btn').click()
    const nav = page.getByTestId('sidebar')
    await expect(nav.getByRole('link')).toHaveText(['Front desk', 'Expenses'])
    await shot(page, 'MOB-02b-front-desk-app-menu')
    await nav.getByRole('link', { name: 'Expenses' }).click()
    await expect(nav).toBeHidden()

    await page.getByTestId('dx-head').selectOption('GROCERY')
    await page.getByTestId('dx-amount').fill('845')
    await page.getByTestId('dx-mode').selectOption('CASH')
    await page.getByTestId('dx-paid-to').fill('Village store (e2e)')
    await page.getByTestId('dx-save').click()
    await expect(page.getByTestId('dx-message')).toContainText('Saved: Grocery ₹845')
    await expect(page.getByTestId('dx-entries')).toContainText('Village store (e2e)')
    await expect(page.getByTestId('dx-received')).toHaveCount(0)
    await shot(page, 'MOB-02c-front-desk-expense-saved', true)
    page.on('dialog', (d) => d.accept('e2e test entry'))
    await page.locator('[data-testid^="dx-void-"]').first().click()
    await expect(page.getByTestId('dx-message')).toContainText('Voided')

    // pages and API of other menus are refused
    await page.goto('/accounts')
    await expect(page.getByTestId('access-denied')).toBeVisible()
    await page.goto('/bookings')
    await expect(page.getByTestId('access-denied')).toBeVisible()
  })

  test('E2E-MOB-03 owner app: every menu except Administration, accounts on the phone', async ({ page }) => {
    await asApp(page, 'OWNER', issue('OWNER'))
    await expect(page.getByTestId('who')).toContainText('Owner app')
    await page.getByTestId('menu-btn').click()
    const nav = page.getByTestId('sidebar')
    await expect(nav).toContainText('Accounts')
    await expect(nav).toContainText('Offline payments')
    await expect(nav).not.toContainText('Administration')
    await expect(nav).not.toContainText('Resort configuration')
    await shot(page, 'MOB-03a-owner-app-menu', true)
    await nav.getByRole('link', { name: 'Accounts' }).click()
    await expect(page.getByTestId('acc-cards')).toBeVisible()
    await shot(page, 'MOB-03b-owner-app-accounts', true)
    await page.goto('/admin/configuration')
    await expect(page.getByTestId('access-denied')).toBeVisible()
  })

  test('E2E-MOB-04 share the bill and the food bill on WhatsApp from the booking', async ({ page }) => {
    // any booking that is confirmed or staying; the owner app can open it from Bookings & holds
    const owner = issue('OWNER')
    await asApp(page, 'OWNER', owner)
    const list = await page.request.get('http://localhost:8010/api/staff/bookings?status=CONFIRMED', { headers: { 'X-App-Key': owner } })
    const rows = (await list.json()) as { reference: string }[]
    test.skip(rows.length === 0, 'no confirmed booking in the database')
    const ref = rows[0].reference
    await page.goto(`/bookings/${ref}`)
    await expect(page.getByTestId('share-bill-wa')).toBeVisible()
    await page.getByTestId('share-bill').scrollIntoViewIfNeeded()
    await shot(page, 'MOB-04a-share-bill-button')
    // in the app the wa.me link replaces the page (the app hands it to WhatsApp); catch it here
    await page.route('https://wa.me/**', (r) => r.fulfill({ status: 200, contentType: 'text/plain', body: 'whatsapp' }))
    const [req] = await Promise.all([page.waitForRequest(/wa\.me\//), page.getByTestId('share-bill-wa').click()])
    const url = new URL(req.url())
    expect(url.pathname).toMatch(/^\/91\d{10}$/)
    const text = url.searchParams.get('text')!
    expect(text).toContain(`Booking ${ref}`)
    expect(text).toContain('*Total: ₹')
    expect(text).toContain('Balance due')
  })

  test.afterAll(() => {
    // leave no test entries counted; the keys made here stay (build the real apps with new ones)
    configSql(`UPDATE resort_app.expenses SET voided_at = now(), void_reason = 'e2e test entry',
      voided_by_user_id = created_by_user_id WHERE paid_to = 'Village store (e2e)' AND voided_at IS NULL`)
  })
})
