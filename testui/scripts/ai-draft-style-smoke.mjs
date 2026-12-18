import { chromium, expect } from '@playwright/test';
import { mkdir, writeFile, readdir, readFile } from 'node:fs/promises';
const out = 'test-results/ai-draft-style'; await mkdir(out, { recursive: true });
const browser = await chromium.launch({ channel: 'msedge', headless: true });
try {
 const page = await browser.newPage({ viewport: { width: 1512, height: 1080 } });
 const errors = []; page.on('pageerror', e => errors.push(e.message));
 await page.goto('http://127.0.0.1:5173/?user=ai-draft-style-proof');
 await page.getByTestId('writing-desk-toggle').click();
 const original = '我自己的原稿。'; await page.getByTestId('writing-draft').fill(original);
 await page.getByTestId('ai-draft-topic').fill('陂塘邊的雨');
 await page.getByTestId('ai-draft-keywords').fill('阿婆、落水、陂塘、青蛙');
 await page.locator('#ai-draft-length').selectOption('150');
 const audience = '國小高年級學生'; const tone = '輕柔、有童心';
 await page.locator('#ai-draft-audience').fill(audience); await page.locator('#ai-draft-tone').fill(tone);
 const payloads = [];
 await page.route('**/testui/writing/generate', route => {
  const body = route.request().postDataJSON(); payloads.push(body);
  return route.fulfill({ json: { text: '𠊎聽阿婆講雨天个故事。', dialect: 'sixian', terms: [], warnings: [], genre: body.genre, audience: body.audience, tone: body.tone } });
 });
 for (const genre of ['prose', 'story', 'poetry']) {
  await page.locator('#ai-draft-genre').selectOption(genre);
  await page.getByTestId('ai-draft-generate').click();
  await expect(page.getByTestId('ai-draft-preview')).toHaveValue('𠊎聽阿婆講雨天个故事。');
  await expect.poll(() => payloads.at(-1)?.genre).toBe(genre);
  if (payloads.at(-1).audience !== audience || payloads.at(-1).tone !== tone) throw Error('Missing writing settings in request');
 }
 await page.reload(); await page.getByTestId('writing-desk-toggle').click();
 await expect(page.locator('#ai-draft-genre')).toHaveValue('poetry');
 await expect(page.locator('#ai-draft-audience')).toHaveValue(audience);
 await expect(page.locator('#ai-draft-tone')).toHaveValue(tone);
 await page.unroute('**/testui/writing/generate');
 const actual = page.waitForResponse(r => r.url().endsWith('/testui/writing/generate') && r.request().method() === 'POST', { timeout: 300000 });
 await page.getByTestId('ai-draft-generate').click();
 const response = await actual; const result = await response.json();
 await writeFile(out + '/live-response.json', JSON.stringify({ status: response.status(), ...result }, null, 2));
 if (!response.ok()) throw Error(result.message || `HTTP ${response.status()}`);
 await expect(page.getByTestId('ai-draft-preview')).toHaveValue(result.text);
 const lines = result.text.split('\n').filter(line => line.trim());
 if (lines.length < 4 || !result.text.includes('\n\n')) throw Error('New poem lost lines or stanzas');
 if (result.genre !== 'poetry' || result.audience !== audience || result.tone !== tone) throw Error('Writing settings lost in backend');
 await expect(page.getByTestId('writing-draft')).toHaveValue(original);
 const directory = 'C:/Codex/HakkaGPT/outputs/priority-knowledge/ai-drafts';
 const audits = await Promise.all((await readdir(directory)).filter(f => f.endsWith('.json')).map(async f => JSON.parse(await readFile(directory + '/' + f, 'utf8'))));
 const audit = audits.find(a => a.reviewed_hakka === result.text && a.genre === 'poetry' && a.audience === audience && a.tone === tone);
 if (!audit || audit.translations.length !== lines.length) throw Error('Missing line-by-line translation audit');
 await page.getByTestId('ai-draft-panel').scrollIntoViewIfNeeded(); await page.screenshot({ path: out + '/desktop.png', fullPage: true });
 await page.setViewportSize({ width: 390, height: 844 }); await page.locator('#ai-draft-genre').scrollIntoViewIfNeeded();
 if (await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)) throw Error('Mobile overflow');
 await page.screenshot({ path: out + '/mobile.png', fullPage: true });
 if (errors.length) throw Error(errors.join('\n'));
 const report = { passed: true, genre_controls: ['散文', '故事', '新詩'], writing_settings_in_all_requests: true, settings_restored: true, live_generated_genre: 'poetry', audience, tone, lines: lines.length, stanzas_preserved: true, raw_translation_segments: audit.translations.length, text: result.text, original_unchanged: true, mobile_width: 390, browser_errors: errors };
 await writeFile(out + '/report.json', JSON.stringify(report, null, 2)); console.log(JSON.stringify(report, null, 2));
} finally { await browser.close(); }
