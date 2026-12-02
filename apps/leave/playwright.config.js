// HR-021 browser test: the whole leave path against a real Postgres. Needs LEAVE_DATABASE_URL (apps/leave/run.sh --no-serve
// prepares the database and prints it). Kept apart from the site smoke tests in e2e/, which need no database.
import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
  testDir: 'e2e',
  timeout: 60_000,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never', outputFolder: '../../playwright-report-leave' }]] : 'list',
  use: { baseURL: 'http://127.0.0.1:4100', trace: 'off', screenshot: 'only-on-failure' },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: {
    command: 'node server.mjs',
    url: 'http://127.0.0.1:4100/healthz',
    reuseExistingServer: !process.env.CI,
    env: { LEAVE_DATABASE_URL: process.env.LEAVE_DATABASE_URL || '' },
  },
});
