import { test, expect, Page } from '@playwright/test';

const email = process.env.E2E_EMAIL;
const password = process.env.E2E_PASSWORD;

/**
 * End-to-end walk through the structure inspection pipeline.
 *
 * Needs a stack with at least one structure project visible to the account in
 * `E2E_EMAIL`/`E2E_PASSWORD`. Each screen is asserted by its heading and by the
 * absence of the shared error state, so a failing API call fails the test —
 * which is exactly what the jsdom suites cannot detect.
 */
test.describe('structure inspection flow', () => {
  test.skip(!email || !password, 'Set E2E_EMAIL and E2E_PASSWORD to run the authenticated flow');

  async function signIn(page: Page) {
    await page.goto('/login');
    await page.getByLabel('Email').fill(email!);
    await page.getByLabel('Password').fill(password!);
    await page.getByRole('button', { name: 'Sign In' }).click();
    await expect(page).toHaveURL(/\/projects$/);
  }

  async function openFirstProject(page: Page) {
    const enter = page.getByRole('button', { name: /^enter$/i }).first();
    await expect(enter).toBeVisible({ timeout: 20_000 });
    await enter.click();
    await expect(page).toHaveURL(/\/dashboard$/);
  }

  async function expectLoaded(page: Page, path: string, heading: RegExp) {
    await page.goto(path);
    await expect(page.getByRole('heading', { level: 1, name: heading })).toBeVisible({ timeout: 20_000 });
    await expect(page.getByRole('alert').filter({ hasText: /something went wrong/i })).toHaveCount(0);
  }

  test('material → fit-up → final → NDT screens all load', async ({ page }) => {
    await signIn(page);
    await openFirstProject(page);

    await expectLoaded(page, '/structureproject/material-register', /material register/i);
    await expectLoaded(page, '/structureproject/fitup-inspection', /fit-up inspection/i);
    await expectLoaded(page, '/structureproject/final-inspection', /final inspection/i);
    await expectLoaded(page, '/structureproject/ndt-requests', /ndt requests/i);
    await expectLoaded(page, '/structureproject/ndt-status', /ndt status/i);
  });

  test('keeps the selected project after a page reload', async ({ page }) => {
    await signIn(page);
    await openFirstProject(page);

    await page.goto('/structureproject/material-register');
    await expect(page.getByRole('heading', { level: 1, name: /material register/i })).toBeVisible();

    // Reload: the selected project is persisted, so the guard must not bounce us to /projects.
    await page.reload();
    await expect(page.getByRole('heading', { level: 1, name: /material register/i })).toBeVisible();
  });
});
