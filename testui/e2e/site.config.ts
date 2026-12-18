import { defineConfig } from '@playwright/test';

/**
 * The acceptance run against the deployed test site (deploy/test-site/acceptance.sh): its HTTPS entry, its
 * real model and speech services, so it runs once and spends real quota.
 */
export default defineConfig({
	testDir: '.',
	testMatch: ['site-*.e2e.ts', 'site-login.setup.ts'],
	timeout: 600_000,
	expect: { timeout: 30_000 },
	workers: 1,
	retries: 0,
	reporter: [['list']],
	outputDir: '../test-results/playwright-site',
	use: {
		baseURL: process.env.TESTUI_URL,
		// The local site's certificate is self-signed.
		ignoreHTTPSErrors: true,
		trace: 'retain-on-failure'
	},
	projects: [
		// The site is behind its login (#19): log in once, then every test starts logged in.
		{ name: 'site-login', testMatch: 'site-login.setup.ts', use: { browserName: 'chromium' } },
		{
			name: 'site-desktop',
			testMatch: 'site-*.e2e.ts',
			dependencies: ['site-login'],
			use: { browserName: 'chromium', viewport: { width: 1440, height: 900 }, storageState: 'test-results/playwright-site/login-state.json' }
		}
	]
});
