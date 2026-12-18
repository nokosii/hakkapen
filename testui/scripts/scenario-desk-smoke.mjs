import { chromium, expect } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';
const out = 'test-results/scenario-desk'; await mkdir(out, { recursive: true });
const browser = await chromium.launch({ channel: 'msedge', headless: true });
try {
 const page = await browser.newPage({ viewport: { width: 1512, height: 1080 } });
 const errors = []; const sent = [];
 page.on('pageerror', error => errors.push(error.message));
 page.on('request', request => { if (new URL(request.url()).pathname === '/api/v2/assistant/text/stream') sent.push(request.postDataJSON()); });
 await page.goto('http://127.0.0.1:5173/?user=scenario-proof');
 await expect(page.getByTestId('conversation-toggle')).toHaveAttribute('aria-pressed', 'true');
 await page.getByRole('button', { name: '自由寫字桌', exact: true }).click();
 await expect(page.getByRole('region', { name: '自由寫字桌', exact: true })).toBeVisible();
 const freeDraft = '留在自由寫字桌的原稿。'; await page.getByTestId('writing-draft').fill(freeDraft);
 await page.getByRole('button', { name: '情境寫字桌', exact: true }).click();
 await expect(page.getByTestId('scenario-desk')).toBeVisible();
 const desk = page.getByTestId('scenario-desk');
 const uses = [['vocabulary', '詞彙查詢'], ['sentence', '文句翻譯'], ['grammar', '語法查詢'], ['examples', '造句'], ['daily', '日常生活翻譯'], ['literature', '文學創作'], ['research', '研究輔助'], ['history', '客家文史典故']];
 await expect(desk.getByRole('group', { name: '八種用法' }).getByRole('button')).toHaveCount(8);
 await expect(desk.getByTestId('prepare-prompt')).toBeDisabled();
 for (const [id, name] of uses) {
  await desk.getByTestId('use-' + id).click();
  await expect(desk.getByTestId('use-' + id)).toHaveAttribute('aria-pressed', 'true');
  await desk.getByRole('button', { name: '填入範例', exact: true }).click();
  await desk.locator('#scenario-dialect').selectOption({ label: '海陸' });
  await desk.locator('#scenario-context').fill('在客庄，阿婆對孫女說話。');
  const preview = await desk.getByTestId('prompt-preview').inputValue();
  if (!preview.includes('任務：' + name) || !preview.includes('客語腔調：海陸') || !preview.includes('情境：在客庄，阿婆對孫女說話。')) throw Error('Missing form context for ' + name);
  if (['sentence', 'daily'].includes(id)) {
   await desk.locator('#scenario-direction').selectOption({ label: '客語轉華語' });
   await expect(desk.getByTestId('prompt-preview')).toHaveValue(/客語轉華語/);
  }
 }
 await desk.getByTestId('use-vocabulary').click();
 await expect(desk.getByTestId('prompt-material')).toHaveValue('形容火上加油，有哪些客語說法？');
 const customized = (await desk.getByTestId('prompt-preview').inputValue()) + '\n\n請保留原意，簡短回答。';
 await desk.getByTestId('prompt-preview').fill(customized);
 if (sent.length) throw Error('Generation happened while filling or previewing');
 await desk.getByTestId('prepare-prompt').click();
 await expect(page.getByTestId('message-input')).toHaveValue(customized);
 await expect(page.getByTestId('message-input')).toBeFocused();
 if (sent.length) throw Error('Bringing the prompt to chat sent it automatically');
 // Returning to the desk retains fields and the manually edited preview.
 await page.getByTestId('scenario-desk-toggle').click();
 await expect(desk.getByTestId('prompt-preview')).toHaveValue(customized);
 await page.screenshot({ path: out + '/desktop.png', fullPage: true });
 await page.reload(); await expect(page.getByTestId('conversation-toggle')).toHaveAttribute('aria-pressed', 'true');
 await page.getByTestId('scenario-desk-toggle').click(); await expect(desk.getByTestId('prompt-preview')).toHaveValue(customized);
 await page.getByTestId('writing-desk-toggle').click(); await expect(page.getByTestId('writing-draft')).toHaveValue(freeDraft);
 await page.getByTestId('scenario-desk-toggle').click();
 await page.setViewportSize({ width: 390, height: 844 });
 if (await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)) throw Error('Mobile document overflow');
 await desk.locator('#scenario-context').scrollIntoViewIfNeeded(); await page.screenshot({ path: out + '/mobile.png', fullPage: true });
 await desk.getByTestId('prepare-prompt').click(); await expect(page.getByTestId('message-input')).toHaveValue(customized);
 // Only the final explicit Send action may issue an assistant request.
 await page.route('**/api/v2/assistant/text/stream', route => route.abort());
 await page.getByTestId('send').click(); await expect.poll(() => sent.length).toBe(1);
 if (sent[0].text !== customized) throw Error('Submitted text differed from the confirmed prompt');
 if (errors.length) throw Error(errors.join('\n'));
 const report = { passed: true, uses: uses.map(([, label]) => label), dialect_and_context_in_preview: true, prompt_editing: true, automatic_send: false, only_explicit_send_issues_request: true, submission_transport: 'aborted fixture after verifying request; no paid model call', scenario_fields_restored: true, free_draft_preserved: true, default_conversation_preserved: true, mobile_width: 390, browser_errors: errors };
 await writeFile(out + '/report.json', JSON.stringify(report, null, 2)); console.log(JSON.stringify(report, null, 2));
} finally { await browser.close(); }
