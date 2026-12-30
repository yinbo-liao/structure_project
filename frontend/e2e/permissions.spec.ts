import { test, expect, Page } from '@playwright/test';

const visitorEmail = process.env.E2E_VISITOR_EMAIL;
const visitorPassword = process.env.E2E_VISITOR_PASSWORD;

/**
 * Permission-denied/read-only states for a visitor assigned to the seeded
 * project: admin-only navigation is hidden, admin routes redirect, and edit
 * controls are replaced by the shared read-only banner.
 */
test.describe('permission states', () => {
  test.skip(
    !visitorEmail || !visitorPassword,
    'Set E2E_VISITOR_EMAIL and E2E_VISITOR_PASSWORD to run the visitor flow'
  );

  async function signInAsVisitor(page: Page) {
    await page.goto('/login');
    await page.getByLabel('Email').fill(visitorEmail!);
    await page.getByLabel('Password').fill(visitorPassword!);
    await page.getByRole('button', { name: 'Sign In' }).click();
    await expect(page).toHaveURL(/\/projects$/);
  }

  test('visitor gets read-only material register and no admin routes', async ({ page }) => {
    await signInAsVisitor(page);

    // Admin-only navigation entries are not rendered for visitors.
    await expect(page.getByRole('button', { name: 'User Management' })).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Project Management' })).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Audit Logs' })).toHaveCount(0);

    const enter = page.getByRole('button', { name: /^enter$/i }).first();
    await expect(enter).toBeVisible({ timeout: 20_000 });
    await enter.click();
    await expect(page).toHaveURL(/\/dashboard$/);

    await page.goto('/structureproject/material-register');
    await expect(page.getByRole('heading', { level: 1, name: /material register/i })).toBeVisible({
      timeout: 20_000,
    });
    await expect(page.getByText(/Viewer access: you can browse this data but not change it/i)).toBeVisible();
    await expect(page.getByRole('button', { name: 'Add Material' })).toHaveCount(0);

    // Direct navigation to an admin page redirects to project selection.
    await page.goto('/user-management');
    await expect(page).toHaveURL(/\/projects$/);
    await expect(page.getByRole('heading', { level: 1, name: /select project/i })).toBeVisible();
    await expect(page.getByText(/User Management/i)).toHaveCount(0);
  });
});
