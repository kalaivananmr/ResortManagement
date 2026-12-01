import { defineConfig } from '@playwright/test'
import base from './playwright.config'

/** Layout audit only: no global setup, so it never resets the data in the Docker database. */
export default defineConfig({
  ...base,
  globalSetup: undefined,
  testMatch: /11-layout\.spec\.ts/,
  reporter: [['list']],
})
