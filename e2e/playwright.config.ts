import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './tests',
  fullyParallel: false,
  workers: 1, // shared database and TOTP codes: run sequentially
  timeout: 120_000,
  expect: { timeout: 15_000 },
  globalSetup: './global-setup.ts',
  reporter: [
    ['list'],
    ['json', { outputFile: '../reports/playwright-results.json' }],
    ['html', { outputFolder: '../reports/playwright-html', open: 'never' }],
  ],
  use: {
    baseURL: process.env.WEB_URL ?? 'http://localhost:5180',
    channel: 'chrome', // system Chrome (signed); avoids downloading browser binaries
    viewport: { width: 1440, height: 900 },
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
    locale: 'en-IN',
    timezoneId: 'Asia/Kolkata',
  },
})
