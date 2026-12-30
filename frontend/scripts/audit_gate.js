#!/usr/bin/env node
/**
 * OPS-001 production dependency audit gate.
 *
 * Runs `npm audit --omit=dev --json` and fails on high/critical findings unless
 * every advisory for that finding is listed in ALLOWED_ADVISORIES with a
 * matching entry in docs/security-exceptions.md.
 */
const { spawnSync } = require('child_process');

// Documented exceptions (see docs/security-exceptions.md). Keep the GHSA IDs
// in sync with that file and remove entries when upgrading the dependency.
const ALLOWED_ADVISORIES = new Set([
  'GHSA-wrjc-x8rr-h8h6',
  'GHSA-337j-9hxr-rhxg',
  'GHSA-7m2v-44vx-v55w',
  'GHSA-x8j4-g9rr-8j87',
]);

function advisoryIds(via) {
  const ids = [];
  for (const entry of via || []) {
    if (entry && typeof entry === 'object' && entry.url) {
      const match = String(entry.url).match(/GHSA-[a-z0-9-]+/i);
      if (match) ids.push(match[0]);
    }
  }
  return ids;
}

function main() {
  const result = spawnSync(
    process.platform === 'win32' ? 'npm.cmd' : 'npm',
    ['audit', '--omit=dev', '--json'],
    { encoding: 'utf8', shell: process.platform === 'win32' }
  );
  let report;
  try {
    report = JSON.parse(result.stdout || '{}');
  } catch (error) {
    console.error('audit_gate: could not parse npm audit JSON:', error.message);
    return 2;
  }
  const vulnerabilities = report.vulnerabilities || {};
  const failures = [];
  for (const [name, vuln] of Object.entries(vulnerabilities)) {
    const severity = String(vuln.severity || '').toLowerCase();
    if (!['high', 'critical'].includes(severity)) continue;
    const ids = advisoryIds(vuln.via);
    const disallowed = ids.filter((id) => !ALLOWED_ADVISORIES.has(id));
    // A finding with no advisory IDs (e.g. a transitive roll-up) is allowed only
    // when all of its underlying advisories are allowlisted via its via entries.
    if (ids.length === 0 || disallowed.length > 0) {
      failures.push(`${name} (${severity}) advisories=${ids.join(',') || 'unknown'}`);
    }
  }
  if (failures.length) {
    console.error('Dependency audit FAILED (unapproved high/critical findings):');
    for (const failure of failures) console.error(`  - ${failure}`);
    return 1;
  }
  console.log(
    `Dependency audit PASS (production deps; ${Object.keys(vulnerabilities).length} total entries, ` +
    `${ALLOWED_ADVISORIES.size} documented advisory exception(s)).`
  );
  return 0;
}

process.exit(main());
