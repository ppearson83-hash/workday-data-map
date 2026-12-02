// Smoke tests for the explorer and the public /mcp endpoint.
// BASE_URL unset: runs against a local copy of the site (e2e/serve.mjs), as on pull requests.
// BASE_URL set (e.g. https://workday-data-map.wdmap.workers.dev): runs against that deployment, no local server.
import { defineConfig, devices } from '@playwright/test';

const BASE_URL = process.env.BASE_URL;

export default defineConfig({
  testDir: 'e2e',
  timeout: 90_000,
  expect: { timeout: 30_000 },
  fullyParallel: true,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: BASE_URL || 'http://127.0.0.1:4173',
    trace: 'off',
    screenshot: 'only-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: BASE_URL ? undefined : {
    command: 'node e2e/serve.mjs',
    url: 'http://127.0.0.1:4173/index.html',
    reuseExistingServer: !process.env.CI,
  },
});
