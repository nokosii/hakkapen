import { defineConfig } from '@playwright/test';

/** The kit-rules run (e2e/run.sh with TESTUI_E2E_KIT_RULES=1, #47): real speech services, each clip in its own browser. */
export default defineConfig({
	testDir: '.',
	testMatch: 'kit-rules.e2e.ts',
	timeout: 240_000,
	expect: { timeout: 20_000 },
	workers: 1,
	retries: 0,
	reporter: [['list']],
	outputDir: '../test-results/playwright-kit-rules',
	use: { baseURL: process.env.TESTUI_URL, trace: 'retain-on-failure' }
});
