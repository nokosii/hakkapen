import { defineConfig } from '@playwright/test';

/** The raw-level run (e2e/run.sh with TESTUI_E2E_RAW_LEVEL=1, #46): real speech services, each clip in its own browser. */
export default defineConfig({
	testDir: '.',
	testMatch: 'raw-level.e2e.ts',
	timeout: 180_000,
	expect: { timeout: 20_000 },
	workers: 1,
	retries: 0,
	reporter: [['list']],
	outputDir: '../test-results/playwright-raw-level',
	use: { baseURL: process.env.TESTUI_URL, trace: 'retain-on-failure' }
});
