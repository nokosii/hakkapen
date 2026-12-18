import { defineConfig } from '@playwright/test';

export default defineConfig({
	testDir: '.',
	testMatch: '*.e2e.ts',
	// The voice runs (e2e/voice.config.ts, TESTUI_E2E_VOICE=1) and the test site's acceptance run
	// (e2e/site.config.ts) spend real quota.
	testIgnore: ['voice-*.e2e.ts', 'site-*.e2e.ts', 'guard-*.e2e.ts', 'raw-level.e2e.ts', 'kit-rules.e2e.ts', 'session-recovery.e2e.ts', 'speech-download.e2e.ts', 'scenario-context.e2e.ts'],
	timeout: 120_000,
	expect: { timeout: 20_000 },
	workers: 1,
	reporter: [['list']],
	outputDir: '../test-results/playwright',
	use: {
		baseURL: process.env.TESTUI_URL,
		trace: 'retain-on-failure'
	},
	projects: [
		{ name: 'desktop', use: { browserName: 'chromium', viewport: { width: 1440, height: 900 } } },
		{ name: 'mobile', use: { browserName: 'chromium', viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 } }
	]
});
