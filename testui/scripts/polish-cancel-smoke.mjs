import { chromium, expect } from '@playwright/test';
const browser = await chromium.launch({ channel: 'msedge', headless: true });
try {
 const page = await browser.newPage();
 await page.goto('http://127.0.0.1:5173/?user=polish-cancel-proof'); await page.getByTestId('writing-desk-toggle').click();
 const draft = '我想記下今天的生活。';
 await page.getByTestId('writing-draft').fill(draft);
 let release;
 await page.route('**/testui/writing', async route => {
  await new Promise(resolve => release = resolve);
  await route.fulfill({ json: { text: '不應套用的延遲回覆', terms: [], knowledge_matched: false } }).catch(() => {});
 });
 await page.getByTestId('polish-start').click(); await expect.poll(() => !!release).toBe(true);
 await page.getByRole('button', { name: '取消潤稿', exact: true }).click();
 await expect(page.getByTestId('polish-start')).toBeEnabled(); release();
 await expect(page.getByTestId('writing-draft')).toHaveValue(draft);
 await expect(page.getByTestId('polish-preview')).toHaveCount(0);
 console.log(JSON.stringify({ passed: true, cancellation_preserves_draft: true, cancelled_reply_never_applied: true }));
} finally { await browser.close(); }
