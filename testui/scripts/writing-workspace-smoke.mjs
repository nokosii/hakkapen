import { chromium, expect } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';
const out = 'test-results/writing-workspace';
await mkdir(out, { recursive: true });
const browser = await chromium.launch({ channel: 'msedge', headless: true });
try {
 const page = await browser.newPage({ viewport: { width: 1512, height: 1080 } });
 const errors = []; page.on('pageerror', e => errors.push(e.message));
 let request, auth;
 page.on('request', r => { if (new URL(r.url()).pathname === '/api/v2/assistant/text/stream') { request = r.postDataJSON(); auth = r.headers().authorization; } });
 await page.goto('http://127.0.0.1:5173/?user=writing-design-proof');
 await expect(page.getByTestId('conversation-toggle')).toHaveAttribute('aria-pressed', 'true');
 await expect(page.getByTestId('message-input')).toBeVisible();
 await page.getByTestId('writing-desk-toggle').click();
 const desk = page.getByTestId('writing-desk'); await expect(desk).toBeVisible();
 for (const label of ['學生', '老師', '文學創作者', '客語研究者']) {
  await desk.getByRole('button', { name: label, exact: true }).click();
  await expect(desk.getByRole('button', { name: label, exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(desk.getByText(`給${label}的書寫起點`)).toBeVisible();
 }
 await desk.getByRole('button', { name: '文學創作者', exact: true }).click();
 const original = '阿婆說，做人毋好火上加油。';
 const draft = page.getByTestId('writing-draft'); await draft.fill(original);
 await page.reload(); await page.getByTestId('writing-desk-toggle').click(); await expect(page.getByTestId('writing-draft')).toHaveValue(original);
 await expect(desk.getByRole('button', { name: '文學創作者', exact: true })).toHaveAttribute('aria-pressed', 'true');
 await page.screenshot({ path: `${out}/desktop.png`, fullPage: true });
 await page.getByTestId('writing-draft').evaluate(el => { const start = el.value.indexOf('火上加油'); el.focus(); el.setSelectionRange(start, start + 4); el.dispatchEvent(new Event('select', { bubbles: true })); });
 await desk.getByRole('button', { name: '帶入草稿選取文字' }).click();
 await expect(page.getByTestId('writing-meaning')).toHaveValue('火上加油');
 await page.getByTestId('prepare-lookup').click();
 await expect(page.getByTestId('message-input')).toHaveValue('火上加油有哪些客語的說法');
 if (request) throw Error('Preparation sent a request before confirmation');
 await page.getByTestId('send').click();
 const answer = page.locator('[data-testid=history-message][data-role=assistant]').last();
 await expect(answer).toContainText('火缽添油', { timeout: 20000 });
 await expect(answer.locator('strong').first()).toHaveText('火缽添油');
 const text = await answer.innerText(); if (/參考資料|來源[:：]|\*/.test(text)) throw Error('Source or markup leakage');
 const trace = await (await page.request.get(`http://127.0.0.1:5173/api/v2/assistant/sessions/${request.session_id}/requests/${request.request_id}`, { headers: { Authorization: auth } })).json();
 if (trace.source_trace.length !== 1 || trace.source_trace[0].status !== 'matched') throw Error('Expected knowledge-only response');
 await page.screenshot({ path: `${out}/lookup.png`, fullPage: true });
 await answer.getByRole('button', { name: '將火缽添油加入草稿末尾', exact: true }).click();
 await expect(page.getByTestId('writing-draft')).toHaveValue(original + '\n火缽添油');
 const downloadPromise = page.waitForEvent('download'); await desk.getByRole('button', { name: /下載文字檔/ }).click();
 const download = await downloadPromise; await download.saveAs(`${out}/draft.txt`);
 // The other local user must never inherit the manuscript.
 await page.goto('http://127.0.0.1:5173/?user=writing-design-empty'); await page.getByTestId('writing-desk-toggle').click(); await expect(page.getByTestId('writing-draft')).toHaveValue('');
 await page.setViewportSize({ width: 390, height: 844 });
 await page.goto('http://127.0.0.1:5173/?user=writing-design-proof'); await page.getByTestId('writing-desk-toggle').click();
 await expect(page.getByTestId('writing-draft')).toHaveValue(original + '\n火缽添油');
 await page.getByTestId('writing-desk-toggle').click();
 const overflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth);
 if (overflow) throw Error('Mobile document overflows');
 await page.screenshot({ path: `${out}/mobile.png`, fullPage: true });
 await page.getByTestId('writing-meaning').fill('火上加油');
 await page.getByTestId('prepare-lookup').click(); await expect(page.getByTestId('message-input')).toHaveValue('火上加油有哪些客語的說法');
 if (errors.length) throw Error(errors.join('\n'));
 const report = { passed: true, audiences: 4, local_draft_restored: true, user_drafts_isolated: true, selection_lookup: true, confirmation_before_send: true, source_trace: trace.source_trace, returned_to_draft: true, exported: download.suggestedFilename(), mobile_width: 390, browser_errors: errors };
 await writeFile(`${out}/report.json`, JSON.stringify(report, null, 2)); console.log(JSON.stringify(report, null, 2));
} finally { await browser.close(); }
