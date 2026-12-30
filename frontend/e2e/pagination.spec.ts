import { test, expect, Page } from '@playwright/test';

const email = process.env.E2E_EMAIL;
const password = process.env.E2E_PASSWORD;

/**
 * Verifies the server-side paging/filtering wiring on Material Register against
 * a stack seeded with `--bulk 60` (so page 1 is full and page 2 has 10 rows).
 */
test.describe('server pagination', () => {
  test.skip(!email || !password, 'Set E2E_EMAIL and E2E_PASSWORD to run the authenticated flow');

  async function signInAndOpenMaterialRegister(page: Page) {
    await page.goto('/login');
    await page.getByLabel('Email').fill(email!);
    await page.getByLabel('Password').fill(password!);
    await page.getByRole('button', { name: 'Sign In' }).click();
    await expect(page).toHaveURL(/\/projects$/);
    const enter = page.getByRole('button', { name: /^enter$/i }).first();
    await expect(enter).toBeVisible({ timeout: 20_000 });
    await enter.click();
    await expect(page).toHaveURL(/\/dashboard$/);
    await page.goto('/structureproject/material-register');
    await expect(page.getByRole('heading', { level: 1, name: /material register/i })).toBeVisible({
      timeout: 20_000,
    });
  }

  test('material register pages server-side and searches across data', async ({ page }) => {
    await signInAndOpenMaterialRegister(page);
    await expect(page.getByText(/Page 1:/)).toBeVisible();

    const next = page.getByRole('button', { name: 'Go to next page' });
    await expect(next).toBeEnabled({ timeout: 20_000 });
    await next.click();
    await expect(page.getByText(/Page 2:/)).toBeVisible();
    // Base seed has one material plus 60 bulk rows (61 total) => 11 on page 2.
    await expect(page.getByText(/Page 2:\s*11\s*materials/i)).toBeVisible();
    await expect(page.getByText('BULK-PM-0060')).toBeVisible();

    // Server-side search resets to page 1 and finds a record from the first page.
    await page.getByLabel('Piece Mark No').fill('BULK-PM-0001');
    await expect(page.getByText('BULK-PM-0001')).toBeVisible({ timeout: 20_000 });
    await expect(page.getByText(/Page 1:/)).toBeVisible();
    await expect(page.getByText('BULK-PM-0060')).toHaveCount(0);
  });
});
