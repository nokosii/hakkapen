/**
 * The read-only console on a real disposable stack (tests/e2e/run.sh): every
 * user's sessions with the deleted mark, a conversation with its translation
 * and search tool calls, and nothing but GET reads of its own server.
 */
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { expect, type Page, test } from '@playwright/test';

interface Seed { sessions: Record<'chat' | 'deleted' | 'tools' | 'empty', string> }
const seed = (): Seed => JSON.parse(readFileSync(process.env.CONSOLE_E2E_SEED!, 'utf8'));
const SHOTS = process.env.CONSOLE_E2E_SHOTS;

const TOOL_TITLE = '吃飯了沒的客語與桐花祭活動';

/** The conversation viewport (the page shell is a <main> too). */
const view = (page: Page) => page.locator('main main');

/** Every request the page makes, and every socket it opens. */
function watch(page: Page) {
	const requests: { method: string; url: string }[] = [];
	const sockets: string[] = [];
	page.on('request', (request) => requests.push({ method: request.method(), url: request.url() }));
	page.on('websocket', (socket) => sockets.push(socket.url()));
	return { requests, sockets };
}

async function noHorizontalScroll(page: Page) {
	const overflow = await page.evaluate(() => {
		const root = document.scrollingElement!;
		return root.scrollWidth - root.clientWidth;
	});
	expect(overflow).toBeLessThanOrEqual(0);
}

/** Wait until every finite running animation (drawer slide, disclosure) has finished. */
async function settled(page: Page) {
	await page.evaluate(() => Promise.race([
		Promise.all(document.getAnimations()
			.filter((animation) => animation.playState === 'running'
				&& animation.effect?.getComputedTiming().iterations !== Infinity)
			.map((animation) => animation.finished.catch(() => undefined))),
		new Promise((resolve) => setTimeout(resolve, 2000)),
	]));
}

/** Frames of the whole conversation: the viewport, then one frame per screen of scrolling. */
async function conversationFrames(page: Page, prefix: string) {
	const scroller = view(page).locator('.overflow-y-auto').first();
	const { height, client } = await scroller.evaluate((el) => ({ height: el.scrollHeight, client: el.clientHeight }));
	await scroller.evaluate((el) => { el.scrollTop = 0; });
	for (let frame = 0, top = 0; top < height && frame < 12; frame += 1, top += client - 40) {
		await scroller.evaluate((el, y) => { el.scrollTop = y; }, top);
		await page.screenshot({ path: `${prefix}-${String(frame + 1).padStart(2, '0')}.png` });
	}
}

/** No visible text is cut off with an ellipsis: long titles and IDs wrap instead. */
async function noTruncatedText(page: Page) {
	const cut = await page.evaluate(() => [...document.querySelectorAll<HTMLElement>('body *')]
		.filter((el) => el.offsetParent !== null && el.textContent?.trim() && !el.classList.contains('sr-only')
			&& getComputedStyle(el).textOverflow === 'ellipsis' && el.scrollWidth > el.clientWidth + 1)
		.map((el) => el.textContent!.trim().slice(0, 40)));
	expect(cut).toEqual([]);
}

/**
 * The session list keeps every line whole even with a wider font than this
 * machine's: no element holding text in a row may be set to one line, and with letters spaced
 * wider nothing in a row may be clipped.
 */
async function sessionRowsWrap(page: Page) {
	const rows = page.locator('[data-sidebar="menu-button"]');
	await expect(rows.first()).toBeVisible();
	const nowrap = await rows.evaluateAll((buttons) => buttons.flatMap((button) => [...button.querySelectorAll<HTMLElement>('*')]
		.filter((el) => [...el.childNodes].some((node) => node.nodeType === Node.TEXT_NODE && node.textContent!.trim())
			&& getComputedStyle(el).whiteSpace === 'nowrap' && !el.closest('[data-slot="badge"]'))
		.map((el) => el.textContent!.trim().slice(0, 30))));
	expect(nowrap).toEqual([]);
	await page.addStyleTag({ content: '[data-sidebar="menu-button"] * { letter-spacing: 0.12em; }' });
	const clipped = await rows.evaluateAll((buttons) => buttons.flatMap((button) => [button, ...button.querySelectorAll<HTMLElement>('*')]
		.filter((el) => getComputedStyle(el).overflowX !== 'visible' && el.scrollWidth > el.clientWidth + 1)
		.map((el) => el.textContent!.trim().slice(0, 30))));
	expect(clipped).toEqual([]);
}

/** Open the tool conversation and expand every tool call, so each input and output is on screen. */
async function openTools(page: Page) {
	const isMobile = (page.viewportSize()?.width ?? 1440) < 768;
	if (isMobile) await page.getByRole('button', { name: '開啟對話清單' }).click();
	await page.getByRole('button', { name: new RegExp(TOOL_TITLE) }).click();
	await expect(page.getByText('「吃飯了沒？」客語怎麼講？', { exact: false })).toBeVisible();
	await settled(page);
	// The official renderer may group several calls under one disclosure; open every closed one.
	for (let round = 0; round < 4; round += 1) {
		const closed = view(page).locator('[data-slot="collapsible-trigger"][data-state="closed"]');
		const count = await closed.count();
		if (!count) break;
		for (let i = count - 1; i >= 0; i -= 1) await closed.nth(i).click();
	}
	await settled(page);
}

test.describe('read-only console', () => {
	test('lists every user’s sessions, deleted ones marked', async ({ page }) => {
		await page.goto('');
		const list = page.locator('[data-sidebar="menu"]');
		await expect(list.getByText(TOOL_TITLE)).toBeVisible();
		await expect(list.getByText('謝謝的海陸腔說法')).toBeVisible();
		const deleted = list.getByRole('button', { name: /早安問候/ });
		await expect(deleted.getByText('已刪除', { exact: true })).toBeVisible();
		await expect(list.getByText(/使用者 teacher-chen/)).toBeVisible();
		await expect(list.getByText(/使用者 student-lin/).first()).toBeVisible();
		await expect(list.getByText(/使用者 guest-01/)).toBeVisible();
		await sessionRowsWrap(page);
		// The user filter narrows the same list.
		await page.getByRole('button', { name: '選擇使用者' }).click();
		await page.getByRole('menuitem', { name: '使用者 teacher-chen' }).click();
		await expect(list.getByText(TOOL_TITLE)).toHaveCount(0);
		await expect(list.getByText('謝謝的海陸腔說法')).toBeVisible();
	});

	test('opens a conversation with every tool call’s input and output', async ({ page }) => {
		await page.goto('');
		await openTools(page);
		const main = view(page);
		for (const name of ['hakka_translate', 'search_web', 'read_url']) await expect(main.getByText(name).first()).toBeVisible();
		await expect(main.getByText('{"text": "吃飯了沒？"}')).toBeVisible();
		await expect(main.getByText('食飯了無？').first()).toBeVisible();
		await expect(main.getByText(/"query": "客家委員會 最新活動"/)).toBeVisible();
		await expect(main.getByText(/講客廣播電臺 - 節目表/)).toBeVisible();
		await expect(main.getByText(/2026 客家桐花祭將於四月至五月/)).toBeVisible();
		await expect(main.getByText('成功').first()).toBeVisible();
	});

	test('reads a deleted conversation', async ({ page }) => {
		await page.goto('');
		await page.getByRole('button', { name: /早安問候/ }).click();
		await expect(view(page).getByText('早安', { exact: true })).toBeVisible();
		await expect(view(page).getByText(/^已刪除 · /)).toBeVisible();
	});

	test('has no write control and makes only GET reads of its own server', async ({ page, baseURL }) => {
		const seen = watch(page);
		await page.goto('');
		await openTools(page);
		await page.getByRole('button', { name: '重新整理' }).click();
		await expect(page.getByText('食飯了無？').first()).toBeVisible();
		await expect(page.locator('textarea, input:not([type="hidden"]), [contenteditable="true"], form')).toHaveCount(0);
		// Action names only: a session titled or marked 已刪除 is not a delete button.
		for (const name of [/^(傳送|送出|Send)/, /^(刪除|Delete)/, /^(新增|New)/, /^(停止|Stop)/, /^(編輯|Edit|Rename)/])
			await expect(page.getByRole('button', { name })).toHaveCount(0);
		const origin = new URL(baseURL!).origin;
		expect(seen.sockets).toEqual([]);
		expect(seen.requests.length).toBeGreaterThan(0);
		for (const request of seen.requests) {
			expect(request.method).toBe('GET');
			expect(new URL(request.url).origin).toBe(origin);
		}
		const reads = seen.requests.map((r) => new URL(r.url).pathname).filter((path) => path.includes('/api/'));
		expect(reads.length).toBeGreaterThan(0);
		for (const path of reads) expect(path).toMatch(/^\/console\/api\/sessions(\/[0-9a-f-]{36}(\/messages)?)?$/);
		expect(reads).toContain(`/console/api/sessions/${seed().sessions.tools}/messages`);
	});

	test('shows no data when the server has no administrator key', async ({ page }) => {
		// A refusal from the server is shown as no access, never as an empty list.
		await page.route('**/console/api/sessions?*', (route) => route.fulfill({
			status: 403, contentType: 'application/json', body: '{"error":"admin_key_required","message":"x"}' }));
		await page.goto('');
		await expect(page.getByRole('alert')).toContainText('管理者金鑰');
		await expect(page.getByText(TOOL_TITLE)).toHaveCount(0);
	});
});

for (const { name, width, height } of [
	{ name: 'desktop', width: 1440, height: 900 },
	{ name: 'phone', width: 390, height: 844 },
]) {
	for (const scheme of ['light', 'dark'] as const) {
		test(`${name} ${scheme}: list and tool conversation fit the width`, async ({ browser }) => {
			const context = await browser.newContext({ viewport: { width, height }, colorScheme: scheme, locale: 'zh-TW',
				isMobile: name === 'phone', hasTouch: name === 'phone', deviceScaleFactor: name === 'phone' ? 2 : 1 });
			const page = await context.newPage();
			await page.goto(process.env.CONSOLE_E2E_BASE_URL!);
			if (SHOTS) mkdirSync(SHOTS, { recursive: true });
			if (name === 'phone') {
				await expect(page.getByRole('button', { name: '開啟對話清單' })).toBeVisible();
				await page.getByRole('button', { name: '開啟對話清單' }).click();
				// A frame while the list drawer is still sliding in.
				if (SHOTS) await page.screenshot({ path: join(SHOTS, `${name}-${width}-${scheme}-list-opening.png`) });
			}
			await expect(page.getByText(TOOL_TITLE).first()).toBeVisible();
			await settled(page);
			await noHorizontalScroll(page);
			await noTruncatedText(page);
			if (SHOTS) await page.screenshot({ path: join(SHOTS, `${name}-${width}-${scheme}-list.png`) });
			if (name === 'phone') await page.keyboard.press('Escape');
			await page.goto(process.env.CONSOLE_E2E_BASE_URL!);
			await openTools(page);
			await expect(page.getByText('食飯了無？').first()).toBeVisible();
			await noHorizontalScroll(page);
			await noTruncatedText(page);
			// Nothing inside the conversation scrolls sideways either (a wide row would hide the left of the page).
			const sideways = await view(page).evaluate((root) => [root, ...root.querySelectorAll<HTMLElement>('*')]
				.filter((el) => el.scrollWidth > el.clientWidth + 1 && el.scrollLeft > 0).length);
			expect(sideways).toBe(0);
			// Tool bodies wrap instead of running past their box.
			for (const pre of await view(page).locator('pre').all()) {
				const overflow = await pre.evaluate((el) => el.scrollWidth - el.clientWidth);
				expect(overflow).toBeLessThanOrEqual(0);
			}
			if (SHOTS) await conversationFrames(page, join(SHOTS, `${name}-${width}-${scheme}-conversation`));
			await context.close();
		});
	}
}
