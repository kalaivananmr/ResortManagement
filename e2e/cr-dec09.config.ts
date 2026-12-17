import { defineConfig } from '@playwright/test'
import base from './playwright.config'

/** Change requests of 9 and 10 Dec 2026 only: no global setup, so it runs on the data already in the database. */
export default defineConfig({
  ...base,
  globalSetup: undefined,
  testMatch: /(14-cr-dec09|15-accounts|16-mobile-apps|17-cr-dec12|18-cr-dec13|19-cr-dec14|20-cr-dec18)\.spec\.ts/,
  reporter: [['list']],
})
