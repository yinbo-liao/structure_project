import { test, expect, Page } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';

const email = process.env.E2E_EMAIL;
const password = process.env.E2E_PASSWORD;
const baseURL = process.env.E2E_BASE_URL || 'http://localhost:5000';
const apiBase = process.env.E2E_API_URL || baseURL;

/**
 * Runtime endpoint audit.
 *
 * Signs in as a real admin account, walks every routed screen and records
 * every /api/v1 request the UI makes together with its HTTP status. Any
 * unexpected 4xx/5xx fails the test, so a frontend call without a backend
 * route (or a broken query) surfaces here instead of as a silent toast.
 *
 * Needs E2E_EMAIL/E2E_PASSWORD with access to at least one project. When the
 * account sees no project the spec creates a temporary one through the API.
 */

const ROUTES: { path: string; heading: RegExp }[] = [
  { path: '/projects', heading: /project/i },
  { path: '/structureproject/dashboard', heading: /dashboard/i },
  { path: '/structureproject/master-joint-list', heading: /master joint/i },
  { path: '/structureproject/material-register', heading: /material register/i },
  { path: '/structureproject/fitup-inspection', heading: /fit-?up inspection/i },
  { path: '/structureproject/final-inspection', heading: /final inspection/i },
  { path: '/structureproject/ndt-requests', heading: /ndt request/i },
  { path: '/structureproject/ndt-status', heading: /ndt status/i },
  { path: '/structureproject/wps-register', heading: /wps/i },
  { path: '/structureproject/welder-register', heading: /welder/i },
  { path: '/user-management', heading: /user management/i },
  { path: '/project-management', heading: /project management/i },
  { path: '/audit-logs', heading: /audit log/i },
];

type Hit = { method: string; path: string; status: number };

test.describe('endpoint audit', () => {
  test.skip(!email || !password, 'Set E2E_EMAIL and E2E_PASSWORD to run the endpoint audit');

  test('every API call made by every screen succeeds', async ({ page, request }) => {
    test.setTimeout(180_000);

    // Ensure there is at least one project visible to the account.
    const loginRes = await request.post(`${apiBase}/api/v1/login`, {
      data: { username: email, password },
    });
    expect(loginRes.ok(), await loginRes.text()).toBeTruthy();
    const loginBody = await loginRes.json();
    const token: string = loginBody.access_token;
    const auth = { Authorization: `Bearer ${token}` };
    let tempProjectId: number | null = null;
    const projectsRes = await request.get(`${apiBase}/api/v1/projects`, { headers: auth });
    const projects = await projectsRes.json();
    if (!Array.isArray(projects) || projects.length === 0) {
      const suffix = Date.now().toString(36);
      const created = await request.post(`${apiBase}/api/v1/projects`, {
        headers: auth,
        data: { name: `E2E Audit ${suffix}`, code: `E2E-${suffix}`, project_type: 'structure' },
      });
      expect(created.ok(), await created.text()).toBeTruthy();
      tempProjectId = (await created.json()).id;
    }

    const hits: Hit[] = [];
    page.on('response', (response) => {
      const url = new URL(response.url());
      if (!url.pathname.startsWith('/api/v1')) return;
      hits.push({ method: response.request().method(), path: url.pathname + url.search, status: response.status() });
    });

    try {
      await page.goto(`${baseURL}/login`);
      await page.getByLabel('Email').fill(email!);
      await page.getByLabel('Password').fill(password!);
      await page.getByRole('button', { name: /sign in/i }).click();
      await expect(page).toHaveURL(/\/projects$/, { timeout: 20_000 });

      // Enter the first project so the project-scoped screens are reachable.
      const enter = page.getByRole('button', { name: /^enter$/i }).first();
      await expect(enter).toBeVisible({ timeout: 20_000 });
      await enter.click();
      await expect(page).toHaveURL(/\/dashboard$/, { timeout: 20_000 });

      for (const route of ROUTES) {
        await page.goto(`${baseURL}${route.path}`);
        await expect(
          page.getByRole('heading', { name: route.heading }).first(),
          `heading for ${route.path}`
        ).toBeVisible({ timeout: 25_000 });
        await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => undefined);
      }
    } finally {
      if (tempProjectId !== null) {
        await request.delete(`${apiBase}/api/v1/projects/${tempProjectId}`, { headers: auth });
      }
    }

    // Backend is intentionally offline in some dev setups; treat 5xx network
    // failures as real failures, but allow auth 401 only for the pre-login probe.
    const unexpected = hits.filter(
      (h) => h.status >= 400 && !(h.status === 401 && h.path.startsWith('/api/v1/verify-token'))
    );

    const unique = Array.from(new Set(hits.map((h) => `${h.method} ${h.path.split('?')[0]} -> ${h.status}`))).sort();
    console.log(`\nEndpoint audit: ${hits.length} API calls, ${unique.length} unique endpoints`);
    for (const line of unique) console.log(`  ${line}`);

    // Surface frontend API calls that were never exercised from the UI.
    try {
      const apiTs = fs.readFileSync(path.join(__dirname, '..', 'src', 'services', 'api.ts'), 'utf8');
      const declared = Array.from(
        apiTs.matchAll(/axios\.(get|post|put|patch|delete)\(\s*[`'"]([^`'"]+)[`'"]/g)
      ).map((m) => `${m[1].toUpperCase()} ${m[2].split('?')[0].replace(/\$\{[^}]+\}/g, '{p}')}`);
      const exercised = new Set(hits.map((h) => `${h.method} ${h.path.split('?')[0].replace(/\/\d+(?=\/|$)/g, '/{p}')}`));
      const unexercised = declared.filter((d) => !exercised.has(d));
      if (unexercised.length) {
        console.log(`\nNot exercised through the UI (${unexercised.length}):`);
        for (const d of unexercised) console.log(`  ${d}`);
      }
    } catch {
      // api.ts missing is not a test failure
    }

    expect(unexpected, `unexpected API failures:\n${unexpected.map((h) => `${h.method} ${h.path} -> ${h.status}`).join('\n')}`).toEqual([]);
  });
});
