import { test, expect, type Page } from '@playwright/test';

async function openDesk(page: Page) {
 await page.goto(`/?user=scenario-${crypto.randomUUID()}`);
 await page.getByTestId('scenario-desk-toggle').click();
 return page.getByTestId('scenario-desk');
}

test('all eight uses have distinct context examples and preserve their own context', async ({ page }) => {
 const desk = await openDesk(page);
 const contexts = new Map<string, string>();
 for (const task of ['vocabulary', 'sentence', 'grammar', 'examples', 'daily', 'literature', 'research', 'history']) {
  await desk.getByTestId('use-' + task).click();
  const field = desk.locator('#scenario-context');
  await expect(field).toHaveValue('');
  const example = (await field.getAttribute('placeholder'))!.replace(/^例如：/, '');
  expect(example.length).toBeGreaterThan(15);
  await desk.getByRole('button', { name: '填入情境範例', exact: true }).click();
  await expect(field).toHaveValue(example);
  await desk.getByRole('button', { name: '填入範例', exact: true }).click();
  await expect(desk.getByTestId('prompt-preview')).toHaveValue(new RegExp('情境：' + example));
  contexts.set(task, example);
 }
 expect(new Set(contexts.values()).size).toBe(8);
 expect(contexts.get('research')).toContain('訪談設計');
 expect(contexts.get('history')).toContain('地方口述');
 await desk.getByTestId('use-sentence').click();
 await desk.locator('#scenario-context').fill('孫女對阿婆說話，語氣親切，我們包含聽話者。');
 await desk.getByTestId('use-research').click();
 await expect(desk.locator('#scenario-context')).toHaveValue(contexts.get('research')!);
 await desk.getByTestId('use-sentence').click();
 await expect(desk.locator('#scenario-context')).toHaveValue('孫女對阿婆說話，語氣親切，我們包含聽話者。');
 await page.reload(); await page.getByTestId('scenario-desk-toggle').click();
 await expect(desk.locator('#scenario-context')).toHaveValue('孫女對阿婆說話，語氣親切，我們包含聽話者。');
 await page.setViewportSize({ width: 390, height: 844 });
 expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false);
});

test('custom context appears in preview and explicit submission without automatic sending', async ({ page }) => {
 let text = '';
 await page.route('**/api/v2/assistant/text/stream', route => {
  text = route.request().postDataJSON().text;
  return route.fulfill({ status: 400, json: { error: 'invalid_input' } });
 });
 const desk = await openDesk(page);
 await desk.getByTestId('use-history').click();
 const context = '高中生導覽北埔客庄，想區分文獻史實與地方口述。';
 await desk.locator('#scenario-context').fill(context);
 await desk.getByRole('button', { name: '填入範例', exact: true }).click();
 await expect(desk.locator('#scenario-context')).toHaveValue(context);
 const preview = await desk.getByTestId('prompt-preview').inputValue();
 expect(preview).toContain('情境：' + context);
 await desk.getByTestId('prepare-prompt').click();
 await expect(page.getByTestId('message-input')).toHaveValue(preview); expect(text).toBe('');
 await page.getByTestId('send').click(); await expect.poll(() => text).toBe(preview);
});

test('existing saved single-context forms migrate without losing edits', async ({ page }) => {
 await openDesk(page);
 const user = new URL(page.url()).searchParams.get('user')!;
 await page.evaluate(({ user }) => localStorage.setItem(`hakkagpt-scenario-v1:${user}:scenario`, JSON.stringify({ task: 'research', context: '已有訪談資料，要整理田野問題。', materials: { research: '研究客庄的語言傳承。' } })), { user });
 await page.reload(); await page.getByTestId('scenario-desk-toggle').click();
 const field = page.locator('#scenario-context');
 await expect(field).toHaveValue('已有訪談資料，要整理田野問題。');
 await field.fill('修改後保留：訪談苗栗四縣長輩。');
 await expect(page.getByTestId('prompt-preview')).toHaveValue(/修改後保留：訪談苗栗四縣長輩。/);
 await page.reload(); await page.getByTestId('scenario-desk-toggle').click();
 await expect(field).toHaveValue('修改後保留：訪談苗栗四縣長輩。');
});
