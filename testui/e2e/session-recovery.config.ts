import { defineConfig } from '@playwright/test';

export default defineConfig({
 testDir: '.', testMatch: ['session-recovery.e2e.ts', 'speech-download.e2e.ts', 'scenario-context.e2e.ts', 'sovereignty.e2e.ts'], workers: 1,
 timeout: 60_000, expect: { timeout: 20_000 },
 use: { baseURL: process.env.TESTUI_URL ?? 'http://127.0.0.1:5173',
  browserName: 'chromium', channel: process.platform === 'win32' ? 'msedge' : undefined }
});
