import { test, expect } from '@playwright/test';

const question = '求人不如求己有哪些客語的說法';

test('missing active session retries the rejected question once in a new session', async ({ page }) => {
 const sends: string[] = [];
 await page.route('**/api/v2/assistant/text/stream', async route => {
  sends.push(JSON.parse(route.request().postData()!).session_id);
  if (sends.length === 1) await route.fulfill({ status: 404, json: { error: 'session_not_found' } });
  else await route.continue();
 });
 await page.goto(`/?user=recovery-${crypto.randomUUID()}`);
 await page.getByTestId('message-input').fill(question);
 await page.getByTestId('send').click();
 await expect(page.getByTestId('transcript')).toContainText('看人面毋當看泥面');
 expect(sends).toHaveLength(2);
 expect(sends[0]).not.toBe(sends[1]);
 await expect(page.getByTestId('message-input')).toHaveValue('');
 await expect(page.locator('.banner.error')).toHaveCount(0);
});

test('expired deep link is cleared and allows a new question', async ({ page }) => {
 const stale = crypto.randomUUID();
 await page.goto(`/?user=recovery-${crypto.randomUUID()}&session=${stale}`);
 await expect(page).not.toHaveURL(new RegExp(stale));
 await page.getByTestId('message-input').fill(question);
 await page.getByTestId('send').click();
 await expect(page.getByTestId('transcript')).toContainText('看人面毋當看泥面');
});

test('repeated missing-session errors stop after one automatic retry and preserve the question', async ({ page }) => {
 let sends = 0;
 await page.route('**/api/v2/assistant/text/stream', async route => {
  sends++;
  await route.fulfill({ status: 404, json: { error: 'session_not_found' } });
 });
 await page.goto(`/?user=recovery-${crypto.randomUUID()}`);
 await page.getByTestId('message-input').fill(question);
 await page.getByTestId('send').click();
 await expect(page.getByTestId('message-input')).toHaveValue(question);
 expect(sends).toBe(2);
});

test('other rejected sends preserve input without creating another session', async ({ page }) => {
 let sessions = 0;
 page.on('request', req => { if (req.method() === 'POST' && req.url().endsWith('/assistant/sessions')) sessions++; });
 await page.route('**/api/v2/assistant/text/stream', route => route.fulfill({ status: 400, json: { error: 'invalid_input' } }));
 await page.goto(`/?user=recovery-${crypto.randomUUID()}`);
 await page.getByTestId('message-input').fill(question);
 await page.getByTestId('send').click();
 await expect(page.getByTestId('message-input')).toHaveValue(question);
 expect(sessions).toBe(1);
});
