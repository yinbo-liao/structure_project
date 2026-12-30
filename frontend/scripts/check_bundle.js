#!/usr/bin/env node
/**
 * Deterministic frontend bundle budget check for the CRA production build.
 *
 * Budgets (gzip):
 *   - main entry JS <= 200 KB
 *   - initial entrypoints (entry JS + CSS) <= 250 KB
 *   - all JS chunks total <= 350 KB
 *
 * Writes artifacts/qa/bundle-report.json and exits 1 on a budget breach.
 */
const fs = require('fs');
const path = require('path');
const zlib = require('zlib');

function arg(name, fallback) {
  const index = process.argv.indexOf(name);
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback;
}

const buildDir = path.resolve(arg('--dir', 'build'));
const manifestPath = path.join(buildDir, 'asset-manifest.json');
const outPath = path.resolve(arg('--out', path.join(__dirname, '..', '..', 'artifacts', 'qa', 'bundle-report.json')));
const budgets = {
  mainJsKb: Number(arg('--main-budget-kb', '200')),
  initialKb: Number(arg('--initial-budget-kb', '250')),
  totalJsKb: Number(arg('--total-js-budget-kb', '350')),
};

if (!fs.existsSync(manifestPath)) {
  console.error(`asset-manifest.json not found in ${buildDir}; run npm run build first`);
  process.exit(2);
}

const gzipSize = (relativePath) => {
  const file = path.join(buildDir, relativePath);
  if (!fs.existsSync(file)) return 0;
  return zlib.gzipSync(fs.readFileSync(file)).length;
};
const kb = (bytes) => Math.round((bytes / 1024) * 10) / 10;

const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
const entrypoints = Array.isArray(manifest.entrypoints) ? manifest.entrypoints : [];

const jsDir = path.join(buildDir, 'static', 'js');
const jsFiles = fs.existsSync(jsDir)
  ? fs.readdirSync(jsDir).filter((name) => name.endsWith('.js'))
  : [];
const mainFile = jsFiles.find((name) => /^main\.[0-9a-f]+\.js$/i.test(name));
const mainGzip = mainFile ? gzipSize(path.join('static', 'js', mainFile)) : 0;
const totalJsGzip = jsFiles.reduce((sum, name) => sum + gzipSize(path.join('static', 'js', name)), 0);
const initialGzip = entrypoints.reduce((sum, rel) => sum + gzipSize(rel), 0);

const checks = [
  { name: 'main_js_gzip', actualKb: kb(mainGzip), budgetKb: budgets.mainJsKb, file: mainFile || null },
  { name: 'initial_entrypoints_gzip', actualKb: kb(initialGzip), budgetKb: budgets.initialKb, files: entrypoints },
  { name: 'all_js_chunks_gzip', actualKb: kb(totalJsGzip), budgetKb: budgets.totalJsKb, fileCount: jsFiles.length },
];
const failures = checks.filter((check) => check.actualKb > check.budgetKb);
const report = {
  generatedAt: new Date().toISOString(),
  buildDir,
  budgetsKb: budgets,
  checks,
  passed: failures.length === 0,
  failures: failures.map((check) => `${check.name} ${check.actualKb} KB > ${check.budgetKb} KB`),
};

fs.mkdirSync(path.dirname(outPath), { recursive: true });
fs.writeFileSync(outPath, JSON.stringify(report, null, 2) + '\n');

console.log(`Bundle budget: ${report.passed ? 'PASS' : 'FAIL'} (${buildDir})`);
for (const check of checks) {
  console.log(`  ${check.name}: ${check.actualKb} KB / ${check.budgetKb} KB`);
}
console.log(`Report: ${outPath}`);
if (!report.passed) {
  for (const failure of report.failures) console.error(`BUDGET FAIL: ${failure}`);
  process.exit(1);
}
