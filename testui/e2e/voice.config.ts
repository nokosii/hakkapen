import { defineConfig } from '@playwright/test';

/** The voice runs (e2e/run.sh with TESTUI_E2E_VOICE=1): real speech services, so each runs once. */
export default defineConfig({
	testDir: '.',
	testMatch: 'voice-*.e2e.ts',
	timeout: 240_000,
	expect: { timeout: 20_000 },
	workers: 1,
	retries: 0,
	reporter: [['list']],
	outputDir: '../test-results/playwright-voice',
	use: {
		baseURL: process.env.TESTUI_URL,
		trace: 'retain-on-failure'
	},
	projects: [
		{ name: 'voice-desktop', testIgnore: 'voice-mobile.e2e.ts', use: { browserName: 'chromium', viewport: { width: 1440, height: 900 } } },
		{ name: 'voice-mobile', testMatch: 'voice-mobile.e2e.ts', use: { browserName: 'chromium', viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 } }
	]
});
