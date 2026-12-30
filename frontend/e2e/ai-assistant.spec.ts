import { test, expect, Page } from '@playwright/test';

const email = process.env.E2E_EMAIL;
const password = process.env.E2E_PASSWORD;

/**
 * Authenticated AI assistant flow against the seeded production-build stack.
 * Without DEEPSEEK_API_KEY the backend runs its deterministic graph, so the
 * test is stable and still exercises retrieval, data-quality scan intent,
 * citation rendering and the chat UI/API/CORS wiring.
 */
test.describe('project AI assistant', () => {
  test.skip(!email || !password, 'Set E2E_EMAIL and E2E_PASSWORD to run the authenticated flow');

  async function signInAndEnterProject(page: Page) {
    await page.goto('/login');
    await page.getByLabel('Email').fill(email!);
    await page.getByLabel('Password').fill(password!);
    await page.getByRole('button', { name: 'Sign In' }).click();
    await expect(page).toHaveURL(/\/projects$/);
    const enter = page.getByRole('button', { name: /^enter$/i }).first();
    await expect(enter).toBeVisible({ timeout: 20_000 });
    await enter.click();
    await expect(page).toHaveURL(/\/dashboard$/);
  }

  test('answers a deterministic typo scan through the chat panel', async ({ page }) => {
    await signInAndEnterProject(page);

    await page.getByRole('button', { name: 'Open AI assistant' }).click();
    await expect(page.getByRole('heading', { name: 'Project AI Assistant' })).toBeVisible();

    const input = page.getByLabel('Message the project assistant');
    await expect(input).toBeVisible();
    await input.fill('Check welder and WPS numbers for typos');
    await page.getByRole('button', { name: 'Send message' }).click();

    await expect(page.getByText(/Data-quality scan found/i)).toBeVisible({ timeout: 20_000 });
    await expect(page.getByText(/running without a live model/i)).toBeVisible();
    await expect(page.getByText(/\d+ findings?$/i).first()).toBeVisible();
    await expect(page.getByRole('alert').filter({ hasText: /something went wrong|failed/i })).toHaveCount(0);
  });
});
