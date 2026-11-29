import { expect, test } from '@playwright/test'
import { login, shot } from './helpers'

// Role-based access (A2.1, A16-29a, DB-061): employees cannot configure; guests cannot use staff functions.
test.describe.serial('Role-based access for employees and guests', () => {
  test('E2E-16 reservations employee: staff functions yes, administration no (HTTP 403)', async ({ page }) => {
    await login(page, 'reservations1')
    await expect(page.getByTestId('who')).toContainText('RESERVATIONS')
    await expect(page.getByRole('link', { name: 'Occupancy & ages' })).toBeVisible()
    await expect(page.getByRole('link', { name: 'Resort configuration' })).toHaveCount(0)
    await shot(page, 'E2E-16-a-employee-menu-no-admin')
    await page.goto('/admin/configuration')
    await expect(page.getByTestId('access-denied')).toContainText('403')
    await expect(page.getByTestId('access-denied')).toContainText('Administrator role required')
    await shot(page, 'E2E-16-b-employee-admin-url-403')
  })

  test('E2E-17 front-desk employee sees the current configuration on the dashboard', async ({ page }) => {
    await login(page, 'frontdesk1')
    await expect(page.getByTestId('card-max-guests')).toHaveText('14')
    // Business date is the resort's local date (Asia/Kolkata), not the server's UTC date (A19).
    const istToday = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date())
    await expect(page.getByText(`Lakshmi Resort · Asia/Kolkata · ${istToday}`)).toBeVisible()
    await expect(page.getByTestId('pending-decisions')).toContainText('Date changes disabled') // items 1, 3 and D-28 decided
    await expect(page.getByTestId('pending-decisions')).not.toContainText('open item 1') // decided 28 Nov 2026
    await expect(page.getByTestId('rooms-tonight')).toContainText('Room 1')
    await shot(page, 'E2E-17-frontdesk-dashboard')
  })

  test('E2E-18 (A16-29a, DB-061) guest account: staff and admin functions return HTTP 403', async ({ page }) => {
    await login(page, 'guest1')
    await expect(page.getByTestId('guest-welcome')).toBeVisible()
    await expect(page.getByRole('link', { name: 'Resort configuration' })).toHaveCount(0)
    await shot(page, 'E2E-18-a-guest-home')

    const token = await page.evaluate(() => {
      const k = Object.keys(localStorage).find((x) => x.startsWith('oidc.user:'))!
      return JSON.parse(localStorage.getItem(k)!).access_token as string
    })
    const api = 'http://localhost:8010'
    const statuses: Record<string, number> = {}
    for (const p of ['/api/staff/overview', '/api/admin/configuration', '/api/admin/audit-logs', '/api/me']) {
      statuses[p] = (await page.request.get(api + p, { headers: { Authorization: `Bearer ${token}` } })).status()
    }
    expect(statuses['/api/staff/overview']).toBe(403)
    expect(statuses['/api/admin/configuration']).toBe(403)
    expect(statuses['/api/admin/audit-logs']).toBe(403)
    expect(statuses['/api/me']).toBe(200)
    test.info().annotations.push({ type: 'api-status', description: JSON.stringify(statuses) })

    await page.goto('/admin/configuration')
    await expect(page.getByTestId('access-denied')).toContainText('403')
    await shot(page, 'E2E-18-b-guest-admin-url-403')

    await page.goto('/house-rules')
    await expect(page.getByTestId('house-rules')).toContainText('Welcome to Lakshmi Resort!')
    await shot(page, 'E2E-18-c-guest-sees-house-rules')
  })
})
