import { defineConfig, devices } from '@playwright/test';

/**
 * Playwright E2E configuration.
 *
 * The specs run against a *running* stack (frontend + backend) rather than a
 * mocked API, because they exist to catch wiring that jsdom tests cannot see
 * (proxy config, CORS, token storage, route guards). Start the stack first:
 *
 *   npm start                       # frontend on :5000
 *   python -m uvicorn app.main:app  # backend on :8000 (from backend/)
 *
 * Point `E2E_BASE_URL` at another origin when testing a deployed environment.
 * The authenticated flow additionally needs `E2E_EMAIL` and `E2E_PASSWORD`;
 * without them it is skipped instead of failing.
 */
const baseURL = process.env.E2E_BASE_URL || 'http://localhost:5000';

export default defineConfig({
  testDir: './e2e',
  timeout: 60_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
});
