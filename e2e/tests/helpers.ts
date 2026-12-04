import { createHmac } from 'node:crypto'
import path from 'node:path'
import { expect, type Page } from '@playwright/test'

export const PASSWORD = 'Test@12345'
// Seeded authenticator secrets (infra/keycloak/realm-lakshmi-resort.json) - test environment only.
const SECRETS: Record<string, string> = {
  admin1: 'LakshmiAdminTotp0001',
  reservations1: 'LakshmiResvTotp00002',
  frontdesk1: 'LakshmiDeskTotp00003',
  accounts1: 'LakshmiAcctTotp00004',
  guest1: 'LakshmiGuestTotp0005',
  probe1: 'LakshmiProbeTotp0006',
  probe2: 'LakshmiProbeTotp0007', // Playwright negative-login account (pytest uses probe1)
}
const lastStep: Record<string, number> = {}

/** RFC 6238 TOTP (SHA-1, 6 digits, 30 s), same as an authenticator app. */
export function totp(user: string, step = Math.floor(Date.now() / 30000)): string {
  const msg = Buffer.alloc(8)
  msg.writeBigUInt64BE(BigInt(step))
  const h = createHmac('sha1', Buffer.from(SECRETS[user], 'utf8')).update(msg).digest()
  const o = h[h.length - 1] & 0xf
  const n = ((h[o] & 0x7f) << 24) | (h[o + 1] << 16) | (h[o + 2] << 8) | h[o + 3]
  return String(n % 1_000_000).padStart(6, '0')
}

/** Keycloak refuses a code that was already used, so wait for a fresh 30 s window if needed. */
export async function freshTotp(user: string): Promise<string> {
  let step = Math.floor(Date.now() / 30000)
  if (lastStep[user] !== undefined && step <= lastStep[user]) {
    await new Promise((r) => setTimeout(r, 30000 - (Date.now() % 30000) + 500))
    step = Math.floor(Date.now() / 30000)
  }
  lastStep[user] = step
  return totp(user, step)
}

export const SHOTS = path.resolve(__dirname, '..', '..', 'reports', 'screenshots')

export async function shot(page: Page, name: string, fullPage = false) {
  await page.waitForLoadState('networkidle').catch(() => {})
  await page.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage })
}

/** Sign in through the portal and Keycloak: username + password, then the authenticator code. */
export async function login(page: Page, user: string, opts: { shots?: string } = {}) {
  await page.goto('/')
  await page.getByTestId('sign-in').click()
  await page.locator('#username').waitFor()
  await page.locator('#username').fill(user)
  await page.locator('#password').fill(PASSWORD)
  if (opts.shots) await shot(page, `${opts.shots}-a-keycloak-login`)
  await page.locator('#kc-login').click()
  await page.locator('#otp').waitFor()
  if (opts.shots) await shot(page, `${opts.shots}-b-mfa-prompt`)
  for (let attempt = 0; ; attempt++) {
    await page.locator('#otp').fill(await freshTotp(user))
    await page.locator('#kc-login').click()
    const outcome = await Promise.race([
      page.getByTestId('who').waitFor({ timeout: 20_000 }).then(() => 'in'),
      page.getByText('Invalid authenticator code').waitFor({ timeout: 20_000 }).then(() => 'reused'),
    ])
    if (outcome === 'in') return
    // Keycloak refuses a code already used (e.g. by a test run seconds earlier): wait for the next code.
    if (attempt >= 2) throw new Error(`Login for ${user} kept failing with "Invalid authenticator code"`)
    lastStep[user] = Math.floor(Date.now() / 30000)
  }
}

/** CR-8: fill an age list (one box per guest) with exactly these ages. `prefix` is the list's test id prefix. */
export async function setAges(page: Page, prefix: string, ages: number[]) {
  await page.getByTestId(`add-${prefix}`).waitFor()          // the page has drawn the list
  const boxes = page.getByTestId(`${prefix}-list`).locator('input')
  for (let n = await boxes.count(); n > 0; n--) {
    await page.getByTestId(`remove-${prefix}-0`).click()
    await expect(boxes).toHaveCount(n - 1)
  }
  for (const [i, a] of ages.entries()) {
    await page.getByTestId(`add-${prefix}`).click()
    await expect(boxes).toHaveCount(i + 1)
    await page.getByTestId(`${prefix}-${i}`).fill(String(a))
    await expect(page.getByTestId(`${prefix}-${i}`)).toHaveValue(String(a))
  }
}
export const agesOf = (text: string) => text.split(/[\s,]+/).filter(Boolean).map(Number)
