import { defineConfig } from '@playwright/test';
import { trustCertificateArg } from './guard-helpers';

/**
 * The test site's login (#19) on a running site: password + TOTP, passkeys (Chrome's virtual authenticator),
 * logout, device list and revocation. It resets the site's login (password, TOTP, passkeys, devices), so run
 * it on a disposable copy or before handing the site over.
 *
 *   TESTUI_URL=https://localhost:25500 GUARD_E2E_SITE_ENV=<env file> GUARD_E2E_CERT=<site.crt> \
 *   GUARD_E2E_PASSWORD=<new password> [GUARD_E2E_FORWARDED_FOR=168.95.1.1] bunx playwright test --config e2e/guard.config.ts
 *
 * GUARD_E2E_FORWARDED_FOR: when the site treats this host as its outer proxy, the Taiwan address to claim.
 */
const forwarded = process.env.GUARD_E2E_FORWARDED_FOR;
export default defineConfig({
	testDir: '.',
	testMatch: 'guard-*.e2e.ts',
	timeout: 180_000,
	expect: { timeout: 15_000 },
	workers: 1,
	retries: 0,
	reporter: [['list']],
	outputDir: '../test-results/playwright-guard',
	use: {
		baseURL: process.env.TESTUI_URL,
		trace: 'retain-on-failure',
		// API requests from the test; the browser itself trusts the certificate through the flag below.
		ignoreHTTPSErrors: true,
		extraHTTPHeaders: forwarded ? { 'X-Forwarded-For': forwarded } : {},
		launchOptions: { args: process.env.GUARD_E2E_CERT ? [trustCertificateArg(process.env.GUARD_E2E_CERT)] : [] }
	},
	projects: [{ name: 'guard', use: { browserName: 'chromium', viewport: { width: 1440, height: 900 } } }]
});
