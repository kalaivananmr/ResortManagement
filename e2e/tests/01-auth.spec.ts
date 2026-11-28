import { expect, test } from '@playwright/test'
import { PASSWORD, freshTotp, shot } from './helpers'

// Identity provider and staff MFA (A2.1, B3.3, B10). Uses the dedicated probe2 staff account
// (role RESERVATIONS) because Keycloak brute-force protection stays switched on.
test.describe.serial('Sign-in and multi-factor authentication', () => {
  test('E2E-01 unauthenticated visitor is sent to the identity provider', async ({ page }) => {
    await page.goto('/admin/configuration')
    await expect(page.getByTestId('sign-in')).toBeVisible()
    await shot(page, 'E2E-01-a-portal-sign-in')
    await page.getByTestId('sign-in').click()
    await expect(page).toHaveURL(/localhost:8180\/realms\/lakshmi-resort\/protocol\/openid-connect\/auth/)
    await expect(page.locator('#username')).toBeVisible()
    await shot(page, 'E2E-01-b-keycloak-login-page')
  })

  test('E2E-02 password alone is not enough: wrong authenticator code is rejected', async ({ page }) => {
    await page.goto('/')
    await page.getByTestId('sign-in').click()
    await page.locator('#username').fill('probe2')
    await page.locator('#password').fill(PASSWORD)
    await page.locator('#kc-login').click()
    await expect(page.locator('#otp')).toBeVisible()
    await shot(page, 'E2E-02-a-mfa-code-required')
    await page.locator('#otp').fill('000000')
    await page.locator('#kc-login').click()
    await expect(page.getByText(/Invalid authenticator code/i)).toBeVisible()
    await expect(page).toHaveURL(/localhost:8180/)
    await shot(page, 'E2E-02-b-wrong-code-rejected')
  })

  test('E2E-03 password plus correct authenticator code signs the staff member in', async ({ page }) => {
    await page.goto('/')
    await page.getByTestId('sign-in').click()
    await page.locator('#username').fill('probe2')
    await page.locator('#password').fill(PASSWORD)
    await page.locator('#kc-login').click()
    await page.locator('#otp').fill(await freshTotp('probe2'))
    await page.locator('#kc-login').click()
    await expect(page.getByTestId('who')).toContainText('Mfa Probe Two')
    await expect(page.getByTestId('who')).toContainText('RESERVATIONS')
    await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible()
    await shot(page, 'E2E-03-signed-in-dashboard')
  })

  test('E2E-04 sign-out ends the session', async ({ page }) => {
    await page.goto('/')
    await page.getByTestId('sign-in').click()
    await page.locator('#username').fill('probe2')
    await page.locator('#password').fill(PASSWORD)
    await page.locator('#kc-login').click()
    await page.locator('#otp').fill(await freshTotp('probe2'))
    await page.locator('#kc-login').click()
    await expect(page.getByTestId('who')).toBeVisible()
    await page.getByTestId('sign-out').click()
    // Keycloak may ask to confirm logout depending on id_token_hint; accept it if shown.
    const confirm = page.locator('#kc-logout')
    if (await confirm.isVisible({ timeout: 3000 }).catch(() => false)) await confirm.click()
    await expect(page.getByTestId('sign-in')).toBeVisible()
    await page.goto('/admin/configuration')
    await expect(page.getByTestId('sign-in')).toBeVisible()
    await shot(page, 'E2E-04-signed-out')
  })
})
