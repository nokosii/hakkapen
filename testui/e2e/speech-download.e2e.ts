import { test, expect, type Page } from '@playwright/test';
import { readFile } from 'node:fs/promises';

function wav(seconds = 1, value = 1000) {
 const rate = 8000, frames = Math.round(rate * seconds);
 const bytes = Buffer.alloc(44 + frames * 2);
 bytes.write('RIFF', 0); bytes.writeUInt32LE(bytes.length - 8, 4); bytes.write('WAVEfmt ', 8);
 bytes.writeUInt32LE(16, 16); bytes.writeUInt16LE(1, 20); bytes.writeUInt16LE(1, 22);
 bytes.writeUInt32LE(rate, 24); bytes.writeUInt32LE(rate * 2, 28);
 bytes.writeUInt16LE(2, 32); bytes.writeUInt16LE(16, 34); bytes.write('data', 36); bytes.writeUInt32LE(frames * 2, 40);
 for (let frame = 0; frame < frames; frame++) bytes.writeInt16LE(value, 44 + frame * 2);
 return bytes;
}

async function draft(page: Page, text: string) {
 await page.route('**/testui/writing/generate', route => route.fulfill({ json: { text, dialect: 'sixian' } }));
 await page.goto(`/?user=speech-${crypto.randomUUID()}`);
 await page.getByTestId('writing-desk-toggle').click();
 await page.getByTestId('ai-draft-topic').fill('客庄生活');
 await page.getByTestId('ai-draft-keywords').fill('阿婆');
 await page.getByTestId('ai-draft-generate').click();
 await expect(page.getByTestId('ai-draft-preview')).toHaveValue(text);
 return page.getByTestId('ai-draft-panel');
}

test('completed audio is immediately downloadable, survives stop, and is cached per dialect', async ({ page }) => {
 const requests: string[] = [], bytes = wav(2);
 await page.route('**/testui/speech', async route => {
  requests.push(route.request().postDataJSON().dialect);
  await route.fulfill({ contentType: 'audio/wav', body: bytes });
 });
 const panel = await draft(page, '𠊎聽阿婆講話。');
 const download = panel.getByRole('button', { name: '下載此段客語音檔' });
 await expect(download).toBeDisabled();
 await panel.getByRole('button', { name: '以客語朗讀此段' }).click();
 await expect(download).toBeEnabled();
 await expect(panel.getByRole('button', { name: '停止朗讀' })).toBeVisible();
 const pending = page.waitForEvent('download'); await download.click(); const file = await pending;
 expect(file.suggestedFilename()).toContain('四縣'); expect(file.suggestedFilename()).toMatch(/\.wav$/);
 expect(await readFile((await file.path())!)).toEqual(bytes);
 await panel.getByRole('button', { name: '停止朗讀' }).click();
 await expect(download).toBeEnabled();
 await panel.getByRole('button', { name: '以客語朗讀此段' }).click();
 await panel.getByRole('button', { name: '停止朗讀' }).click();
 expect(requests).toEqual(['sixian']);
 await panel.getByLabel('朗讀腔調').selectOption('hailu'); await expect(download).toBeDisabled();
 await panel.getByRole('button', { name: '以客語朗讀此段' }).click(); await expect(download).toBeEnabled();
 const next = page.waitForEvent('download'); await download.click(); expect((await next).suggestedFilename()).toContain('海陸');
 await panel.getByRole('button', { name: '停止朗讀' }).click();
 await panel.getByLabel('朗讀腔調').selectOption('sixian'); await expect(download).toBeEnabled();
 expect(requests).toEqual(['sixian', 'hailu']);
 await panel.getByTestId('ai-draft-preview').fill('𠊎轉屋下。');
 await expect(download).toHaveCount(0);
 await panel.getByRole('checkbox',{name:'確認全文為客語，開啟朗讀'}).check();
 await expect(download).toBeDisabled();
});

test('long passage downloads every segment in order as a single WAV', async ({ page }) => {
 let requests = 0;
 await page.route('**/testui/speech', async route => {
  requests++;
  expect(Array.from(route.request().postDataJSON().text).length).toBeLessThanOrEqual(250);
  await route.fulfill({ contentType: 'audio/wav', body: wav(0.2, requests === 1 ? 4000 : -4000) });
 });
 const panel = await draft(page, '𠊎聽阿婆講話。'.repeat(40));
 const download = panel.getByRole('button', { name: '下載此段客語音檔' });
 await panel.getByRole('button', { name: '以客語朗讀此段' }).click();
 await expect(download).toBeEnabled(); expect(requests).toBe(2);
 const pending = page.waitForEvent('download'); await download.click(); const file = await pending;
 const bytes = await readFile((await file.path())!);
 expect(bytes.subarray(0, 4).toString()).toBe('RIFF');
 const rate = bytes.readUInt32LE(24), data = bytes.readUInt32LE(40);
 expect(data / 2 / rate).toBeCloseTo(0.4, 2);
 // The first and second segments have opposite samples, so order is observable.
 expect(bytes.readInt16LE(44 + Math.round(rate * 0.1) * 2)).toBeGreaterThan(0);
 expect(bytes.readInt16LE(44 + Math.round(rate * 0.3) * 2)).toBeLessThan(0);
 await page.setViewportSize({ width: 390, height: 844 });
 await download.scrollIntoViewIfNeeded(); await expect(download).toBeInViewport();
 expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false);
});

test('failed generation never enables a partial download', async ({ page }) => {
 let requests = 0;
 await page.route('**/testui/speech', async route => {
  requests++;
  if (requests === 1) await route.fulfill({ contentType: 'audio/wav', body: wav(0.15) });
  else await route.fulfill({ status: 503, json: { error: 'speech_unauthorized' } });
 });
 const panel = await draft(page, '𠊎聽阿婆講話。'.repeat(40));
 await panel.getByRole('button', { name: '以客語朗讀此段' }).click();
 await expect(panel.getByRole('alert')).toContainText('授權失敗');
 await expect(panel.getByRole('button', { name: '下載此段客語音檔' })).toBeDisabled();
});

test('stopping a long passage before all segments finish leaves download disabled', async ({ page }) => {
 let requests = 0;
 await page.route('**/testui/speech', async route => { requests++; await route.fulfill({ contentType: 'audio/wav', body: wav(2) }); });
 const panel = await draft(page, '𠊎聽阿婆講話。'.repeat(40));
 const first = page.waitForResponse(response => response.url().endsWith('/testui/speech'));
 await panel.getByRole('button', { name: '以客語朗讀此段' }).click(); await first;
 await panel.getByRole('button', { name: '停止朗讀' }).click();
 await expect(panel.getByRole('button', { name: '以客語朗讀此段' })).toBeVisible();
 await expect(panel.getByRole('button', { name: '下載此段客語音檔' })).toBeDisabled();
 expect(requests).toBe(1);
});
