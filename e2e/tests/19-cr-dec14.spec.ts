import { expect, test } from '@playwright/test'
import { login, shot } from './helpers'

// Change request of 14 Dec 2026 (release 1.8.0): child charges by age band and the GST switch on Villa & pricing.
// Runs on the data in the database and leaves it as it found it.

test('E2E-CR14-01 child charges by age and GST add/remove on Villa & pricing', async ({ page }) => {
  page.on('dialog', (d) => d.accept())
  await login(page, 'admin1')
  await page.goto('/admin/pricing')
  const bands = page.getByTestId('child-bands')
  await expect(bands).toBeVisible()
  // a band 0-1 free (no other band may cover those ages; skip if this database already has one)
  if (await page.getByTestId('band-0-1').count() === 0 && !(await bands.textContent())?.match(/\b0 – \d/)) {
    await page.getByTestId('band-from').fill('0')
    await page.getByTestId('band-to').fill('1')
    await page.getByTestId('band-charge').fill('0')
    await page.getByTestId('band-label').fill('Infants (test)')
    await page.getByTestId('band-add').click()
    await expect(page.getByTestId('pricing-message')).toContainText('Age band added')
    const row = page.getByTestId('band-0-1')
    await expect(row).toContainText('Free')
    await expect(row).toContainText('Infants (test)')
    await shot(page, 'cr14-01-child-bands')
    // a band past the child maximum age is refused
    await page.getByTestId('band-from').fill('16')
    await page.getByTestId('band-to').fill('17')
    await page.getByTestId('band-charge').fill('100')
    await page.getByTestId('band-add').click()
    await expect(page.getByTestId('pricing-message')).toContainText('422')
    await row.getByRole('button', { name: 'Remove' }).click()
    await expect(page.getByTestId('pricing-message')).toContainText('Age band removed')
    await expect(page.getByTestId('band-0-1')).toHaveCount(0)
  }

  const state = page.getByTestId('gst-state')
  await expect(state).not.toHaveText('…')
  const wasOn = (await state.textContent()) === 'Added'
  if (wasOn) {
    await page.getByTestId('gst-remove').click()
    await expect(state).toHaveText('Removed (no GST)')
    await expect(page.getByTestId('gst-off')).toBeVisible()
    await shot(page, 'cr14-02-gst-removed')
    await page.getByTestId('gst-add').click()
    await expect(state).toHaveText('Added')
  } else {
    await page.getByTestId('gst-add').click()
    await expect(state).toHaveText('Added')
    await page.getByTestId('gst-remove').click()
    await expect(state).toHaveText('Removed (no GST)')
  }
})
