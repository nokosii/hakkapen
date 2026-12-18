import { defineConfig, devices } from '@playwright/test';

// Browser tests against a running console server on a disposable stack
// (tests/e2e/run.sh). CONSOLE_E2E_BASE_URL is that server's /console/ origin.
export default defineConfig({
	testDir: 'tests/e2e',
	workers: 1,
	fullyParallel: false,
	retries: 0,
	use: {
		baseURL: process.env.CONSOLE_E2E_BASE_URL,
		trace: { mode: 'retain-on-failure', snapshots: false },
		screenshot: 'off',
		timezoneId: 'Asia/Taipei',
		// The owner reads Traditional Chinese: the official UI strings follow the browser language.
		locale: 'zh-TW',
	},
	projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
});
