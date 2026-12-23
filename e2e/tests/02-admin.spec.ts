import { expect, test, type Page } from '@playwright/test'
import { agesOf, login, setAges, shot } from './helpers'

// Administrator journeys for Phase 1 (A2.1, A4, A5.8, A5.11, A5.12, A6.5, A13, A16).
test.describe.serial('Administrator: configuration, terms and audit', () => {
  let page: Page

  test.beforeAll(async ({ browser }) => {
    page = await browser.newPage()
  })
  test.afterAll(async () => page.close())

  async function openConfig() {
    await page.getByRole('link', { name: 'Resort configuration' }).click()
    await expect(page.getByRole('heading', { name: 'Resort configuration' })).toBeVisible()
    await expect(page.getByTestId('cfg-max_total_guests')).not.toHaveValue('')
  }
  async function setField(key: string, value: string) {
    await page.getByTestId(`cfg-${key}`).fill(value)
  }
  async function save() {
    await page.getByTestId('save-config').click()
    await expect(page.getByTestId('config-message')).toBeVisible()
  }
  async function checkAges(ages: string) {
    await page.getByRole('link', { name: 'Occupancy & ages' }).click()
    await setAges(page, 'age', agesOf(ages))
    await page.getByTestId('check-occupancy').click()
    await expect(page.getByTestId('occupancy-result')).toBeVisible()
  }

  test('E2E-05 administrator signs in with MFA and sees the administration menu', async () => {
    await login(page, 'admin1', { shots: 'E2E-05' })
    await expect(page.getByTestId('who')).toContainText('Asha Admin')
    await expect(page.getByRole('link', { name: 'Resort configuration' })).toBeVisible()
    await expect(page.getByRole('link', { name: 'Audit log' })).toBeVisible()
    await shot(page, 'E2E-05-c-admin-dashboard')
  })

  test('E2E-06 configuration page shows database-driven values; open decisions are flagged', async () => {
    await openConfig()
    await expect(page.getByTestId('cfg-max_total_guests')).toHaveValue('12')
    await expect(page.getByTestId('cfg-child_max_age')).toHaveValue('12')
    await expect(page.getByTestId('cfg-check_in_time')).toHaveValue('12:00')
    await expect(page.getByTestId('cfg-check_out_time')).toHaveValue('11:00')
    await expect(page.getByTestId('cfg-advance_amount')).toHaveValue('1000')
    await expect(page.getByTestId('cfg-hold_duration_minutes')).toHaveValue('30') // item 12 decided: 30 minutes
    await expect(page.getByTestId('cfg-standard_guest_count')).toHaveValue('')
    await expect(page.getByTestId('cfg-rounding_rule')).toHaveValue('NEAREST_10') // D-28 decided 28 Nov 2026
    await shot(page, 'E2E-06-configuration-page', true)
  })

  test('E2E-07 (A16-1, DB-008) administrator changes maximum occupancy without a code change', async () => {
    await checkAges('30,30,30,30,30,30,30,30,30,30,8,8,8') // 13 guests: 10 adults, 3 children
    await expect(page.getByTestId('occupancy-verdict')).toContainText('Total guests 13 exceeds the maximum of 12')
    await shot(page, 'E2E-07-a-13-guests-rejected-at-max-12')

    await openConfig()
    await setField('max_total_guests', '14')
    await save()
    await expect(page.getByTestId('config-message')).toContainText('Configuration saved')
    await shot(page, 'E2E-07-b-max-guests-saved-14')

    await checkAges('30,30,30,30,30,30,30,30,30,30,8,8,8')
    await expect(page.getByTestId('occupancy-verdict')).toContainText('Within the configured occupancy limits')
    await shot(page, 'E2E-07-c-13-guests-accepted-at-max-14')
  })

  test('E2E-08 (DB-038) payment-link validity outside 15 minutes to 1 day is rejected', async () => {
    await openConfig()
    await setField('payment_link_validity_minutes', '14')
    await save()
    await expect(page.getByTestId('config-message')).toContainText('greater than or equal to 15')
    await shot(page, 'E2E-08-a-link-validity-14-rejected')
    await setField('payment_link_validity_minutes', '1441')
    await save()
    await expect(page.getByTestId('config-message')).toContainText('less than or equal to 1440')
    await shot(page, 'E2E-08-b-link-validity-1441-rejected')
    await setField('payment_link_validity_minutes', '1440')
    await save()
    await expect(page.getByTestId('config-message')).toContainText('Configuration saved')
  })

  test('E2E-09 (A16-29c, DB-062) a guest aged 12 is a child and a guest aged 13 is an adult', async () => {
    await checkAges('12, 13')
    const rows = page.getByTestId('guest-table').locator('tbody tr')
    await expect(rows.nth(0)).toContainText('CHILD')
    await expect(rows.nth(1)).toContainText('ADULT')
    await expect(page.getByTestId('adult-count')).toHaveText('1')
    await expect(page.getByTestId('child-count')).toHaveText('1')
    await shot(page, 'E2E-09-age-12-child-age-13-adult')
  })

  test('E2E-10 (DB-063) the child age limit is configuration: set to 10, an 11-year-old is an adult', async () => {
    await checkAges('11')
    await expect(page.getByTestId('guest-table')).toContainText('CHILD')
    await openConfig()
    await setField('child_max_age', '10')
    await save()
    await checkAges('11')
    await expect(page.getByTestId('guest-table')).toContainText('ADULT')
    await expect(page.getByTestId('child-max-age')).toHaveText('10')
    await shot(page, 'E2E-10-a-child-limit-10-age-11-adult')
    await openConfig()
    await setField('child_max_age', '12') // restore the decided value
    await save()
  })

  test('E2E-11 (A16-29b) house rules are shown with every placeholder filled from configuration', async () => {
    await page.getByRole('link', { name: 'House rules' }).first().click()
    const doc = page.getByTestId('house-rules')
    await expect(doc).toContainText('Welcome to Lakshmi Resort!')
    await expect(doc).toContainText('Check-In: From 12:00 PM')
    await expect(doc).toContainText('Quiet Hours are strictly observed from 10:00 PM to 7:00 AM')
    await expect(doc).toContainText('A cleaning fee of ₹3,000')
    await expect(doc).toContainText('Pets are not permitted on the resort premises.')
    await expect(doc).not.toContainText('{{')
    await shot(page, 'E2E-11-house-rules-rendered', true)
  })

  test('E2E-12 (DB-064) house rules cannot be published while a placeholder has no value', async () => {
    await openConfig()
    await setField('pool_hours_start', '')
    await setField('pool_hours_end', '')
    await save()
    await expect(page.getByTestId('config-message')).toContainText('Configuration saved')

    await page.getByRole('link', { name: 'Terms & house rules' }).click()
    await expect(page.getByTestId('terms-content')).not.toHaveValue('')
    await page.getByTestId('terms-label').fill('v2')
    await page.getByTestId('terms-publish').click()
    await expect(page.getByTestId('terms-message')).toContainText('422')
    await expect(page.getByTestId('terms-message')).toContainText('pool_hours_start')
    await expect(page.getByTestId('terms-preview-panel')).toContainText('Cannot publish')
    await shot(page, 'E2E-12-a-publish-blocked-missing-pool-hours', true)

    await page.getByRole('link', { name: 'House rules' }).first().click()
    await expect(page.getByTestId('error-banner')).toContainText('cannot be shown')
    await shot(page, 'E2E-12-b-house-rules-withheld-from-guests')

    await openConfig()
    await setField('pool_hours_start', '06:30')
    await setField('pool_hours_end', '19:30')
    await save()
    await page.getByRole('link', { name: 'Terms & house rules' }).click()
    await expect(page.getByTestId('terms-content')).not.toHaveValue('')
    await page.getByTestId('terms-label').fill('v2')
    await page.getByTestId('terms-preview').click()
    await expect(page.getByTestId('terms-preview-panel')).toContainText('All placeholders filled')
    await page.getByTestId('terms-publish').click()
    await expect(page.getByTestId('terms-message')).toContainText('Published HOUSE_RULES v2')
    await shot(page, 'E2E-12-c-v2-published-after-values-set', true)

    await page.getByRole('link', { name: 'House rules' }).first().click()
    await expect(page.getByTestId('house-rules-version')).toContainText('Version v2')
    await expect(page.getByTestId('house-rules')).toContainText('Pool Hours: 6:30 AM – 7:30 PM')
    await shot(page, 'E2E-12-d-house-rules-v2-new-pool-hours')
  })

  test('E2E-13 (DB-034) effective-dated configuration; an overlapping period is rejected', async () => {
    await openConfig()
    await page.getByTestId('new-version-from').fill('2027-04-01')
    await page.getByTestId('create-version').click()
    await expect(page.getByTestId('config-message')).toContainText('effective from 2027-04-01')
    await expect(page.getByTestId('config-versions')).toContainText('2027-03-31')
    await shot(page, 'E2E-13-a-future-version-created', true)

    await page.getByTestId('new-version-from').fill('2027-05-01')
    await page.getByTestId('close-previous').uncheck()
    await page.getByTestId('create-version').click()
    await expect(page.getByTestId('config-message')).toContainText('409')
    await expect(page.getByTestId('config-message')).toContainText('overlaps an existing configuration period')
    await page.getByTestId('config-message').scrollIntoViewIfNeeded()
    await shot(page, 'E2E-13-b-overlapping-period-rejected')
  })

  test('E2E-14 (A2.1) permission matrix: date change and configuration are Administrator-only', async () => {
    await page.getByRole('link', { name: 'User access configuration' }).click()
    const row = (code: string) => page.getByTestId('permission-matrix').locator('tr', { hasText: code })
    // Columns: permission, GUEST, RESERVATIONS, FRONT_DESK, ACCOUNTS, ADMIN
    for (const code of ['booking.change_dates', 'config.manage']) {
      const cells = row(code).locator('td')
      await expect(cells.nth(1)).toHaveText('·')
      await expect(cells.nth(2)).toHaveText('·')
      await expect(cells.nth(5)).toHaveText('✓')
    }
    await expect(row('booking.create_first').locator('td').nth(1)).toHaveText('✓')
    await expect(row('booking.cancel_on_behalf').locator('td').nth(1)).toHaveText('·')
    await expect(page.getByTestId('users-table')).toContainText('Asha Admin')
    await shot(page, 'E2E-14-permission-matrix', true)
  })

  test('E2E-15 (A13) every configuration change is in the audit log with before and after values', async () => {
    await page.getByRole('link', { name: 'Audit log' }).click()
    const table = page.getByTestId('audit-table')
    await expect(table).toContainText('max_total_guests')
    await expect(table).toContainText('CREATE_VERSION')
    await expect(table).toContainText('CLOSE_PERIOD')
    await expect(table).toContainText('PUBLISH')
    await expect(table).toContainText('Asha Admin')
    await shot(page, 'E2E-15-audit-log', true)
  })
})
