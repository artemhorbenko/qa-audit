// qa-audit post-deploy tests. Run: npm install && npx playwright install chromium && npx playwright test
// Another host (staging, a launch candidate): QA_BASE_URL=https://staging.example.com npx playwright test
// Candidate vs baseline: set suite.baseline (or QA_BASELINE_URL); every check also runs on the
//   baseline host and the summary prints both results side by side.
// Installed Chrome instead of a download: QA_CHROME=/path/to/chrome npx playwright test
// Cross-browser: BROWSERS=all npx playwright test   (adds Firefox and WebKit/Safari)
// Flaky checks: retries are 0 on purpose; run a new suite with --repeat-each=3 to find flakes.
const { defineConfig, devices } = require('@playwright/test');
const suite = require('./qa-suite.json');

const base = process.env.QA_BASE_URL || suite.baseURL;
const baseline = process.env.QA_BASELINE_URL || suite.baseline;
// Device presets set their own userAgent: suite.userAgent goes after them so it really applies.
const ua = suite.userAgent ? { userAgent: suite.userAgent } : {};
const engines = [['chromium', 'Desktop Chrome']];
if (process.env.BROWSERS === 'all') engines.push(['firefox', 'Desktop Firefox'], ['webkit', 'Desktop Safari']);
const projects = [];
for (const [name, dev] of engines) {
  projects.push({ name, use: { ...devices[dev], ...ua, baseURL: base } });
  if (baseline) projects.push({ name: `baseline-${name}`, use: { ...devices[dev], ...ua, baseURL: baseline } });
}

module.exports = defineConfig({
  testDir: '.',
  testMatch: 'qa.spec.js',
  workers: 1,               // one request at a time: hosts block fast crawlers
  fullyParallel: false,
  retries: 0,               // a pass on retry hides a flake; use --repeat-each=3 instead
  timeout: 120000,
  reporter: [['list'], ['./qa-reporter.js'], ['html', { open: 'never', outputFolder: 'qa-report' }]],
  use: {
    baseURL: base,
    locale: suite.locale || 'uk-UA',
    reducedMotion: 'reduce', // reveal-on-scroll fades otherwise read as contrast failures in axe
    serviceWorkers: 'block', // service-worker requests bypass page.route: the write guard must see them all
    actionTimeout: 15000,
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
    // QA_CHROME=/path/to/chrome uses an installed browser instead of 'npx playwright install'
    launchOptions: process.env.QA_CHROME ? { executablePath: process.env.QA_CHROME } : {},
  },
  projects,
});
