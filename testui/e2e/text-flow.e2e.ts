/**
 * The test front end's text flow against a real local V2 backend (e2e/run.sh), one screenshot per step
 * in light and dark at the project's width. Each shot also checks the layout bounds: no horizontal
 * scroll, every visible text at least 16px, every visible control at least 44×44px.
 */
import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page, type TestInfo } from '@playwright/test';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { layoutProblems } from './layout';

const SHOTS = process.env.TESTUI_SHOTS_DIR ?? join(import.meta.dirname, '../test-results/shots');
const API_KEY = process.env.TESTUI_API_KEY_CHECK ?? '';

let step = 0;
async function shot(page: Page, info: TestInfo, name: string, options: { layout?: boolean; axe?: boolean } = {}) {
	step += 1;
	const dir = join(SHOTS, info.project.name);
	mkdirSync(dir, { recursive: true });
	const label = `${String(step).padStart(2, '0')}-${name}`;
	for (const scheme of ['light', 'dark'] as const) {
		await page.emulateMedia({ colorScheme: scheme });
		await page.screenshot({ path: join(dir, `${label}-${scheme}.png`) });
	}
	await page.emulateMedia({ colorScheme: 'light' });
	if (options.layout === false) return;
	expect(await layoutProblems(page), `layout at step ${label}`).toEqual([]);
	if (options.axe) {
		for (const scheme of ['light', 'dark'] as const) {
			await page.emulateMedia({ colorScheme: scheme });
			const result = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
			expect(result.violations.map((v) => `${scheme} ${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`), `axe at step ${label}`).toEqual([]);
		}
		await page.emulateMedia({ colorScheme: 'light' });
	}
}

async function sidebar(page: Page) {
	const menu = page.getByTestId('open-drawer');
	if (await menu.isVisible()) {
		await menu.click();
		await expect(page.getByTestId('sidebar')).toBeInViewport();
	}
}

async function send(page: Page, text: string) {
	await page.getByTestId('message-input').fill(text);
	await page.getByTestId('send').click();
}

const liveReply = (page: Page) => page.getByTestId('live-reply');

test('text flow: sessions, streaming, queue, promote, stop, recovery, user isolation', async ({ page }, info) => {
	step = 0;
	const requests: string[] = [];
	page.on('request', (request) => {
		requests.push([request.url(), JSON.stringify(request.headers()), request.postData() ?? ''].join('\n'));
	});
	const bodies: Promise<string>[] = [];
	page.on('response', (response) => {
		if (!(response.headers()['content-type'] ?? '').includes('event-stream')) bodies.push(response.text().catch(() => ''));
	});
	const user = `tester-${info.project.name}-${Date.now()}`;
	const other = `${user}-b`;

	// 1. A fresh simulated user has no sessions.
	await page.goto(`/?user=${user}`);
	await expect(page.getByTestId('current-user')).toHaveText(user);
	await expect(page.getByTestId('new-session-empty')).toBeVisible();
	await shot(page, info, 'empty', { axe: true });

	// 2. Create a session.
	await page.getByTestId('new-session-empty').click();
	await expect(page.getByTestId('message-input')).toBeVisible();
	await expect(page.getByText('還沒有訊息')).toBeVisible();
	await shot(page, info, 'new-session');

	// 3. Streaming: text grows while the turn runs, then history replaces it.
	await send(page, '你好，客語怎麼講？');
	await expect(liveReply(page)).toContainText('收到');
	const early = await liveReply(page).innerText();
	await expect.poll(async () => (await liveReply(page).innerText()).length).toBeGreaterThan(early.length);
	await shot(page, info, 'streaming');
	await expect(liveReply(page)).toHaveCount(0, { timeout: 30_000 });
	await expect(page.getByTestId('history-message')).toHaveCount(2);
	await expect(page.getByTestId('history-message').last()).toContainText('承蒙你');
	await expect(page.getByTestId('session-title')).toHaveText('你好，客語怎麼講'); // V1 title rules drop the trailing question mark
	// Message times are shown in Taiwan time: within a few minutes of now.
	const shown = await page.getByTestId('history-message').first().locator('.meta').innerText();
	const now = new Date();
	// The same moments as Taiwan wall-clock minutes, formatted the way the page formats them.
	const taipei = new Intl.DateTimeFormat('zh-TW', { timeZone: 'Asia/Taipei', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false });
	const nearby = Array.from({ length: 11 }, (_, i) => taipei.format(new Date(now.getTime() + (i - 5) * 60_000)));
	expect(nearby).toContain(shown.match(/\d+\/\d+\s+\d+:\d+/)![0]);
	await shot(page, info, 'reply-done');

	// 4. Queue: messages sent while answering wait in order.
	await send(page, '第一題：請介紹客家擂茶');
	await expect(liveReply(page)).toContainText('收到');
	await send(page, '第二題：客家小炒怎麼做');
	await send(page, '第三題：桐花季在幾月');
	await expect(page.getByTestId('queue-item')).toHaveCount(2);
	await expect(page.getByTestId('queue-item').first()).toContainText('第二題');
	await shot(page, info, 'queue', { axe: true });

	// 5. Promote the third: the running answer is stopped and the third is answered next.
	await page.getByTestId('queue-item').filter({ hasText: '第三題' }).getByTestId('promote').click();
	// 第一題's reply streams for a minute (scripted), so it is still running when promote is clicked.
	await expect(page.getByTestId('notice').filter({ hasText: '第一題' })).toHaveAttribute('data-outcome', 'cancelled');
	// The running message is shown once, whether from stored history or live.
	await expect(page.locator('[data-role="user"], [data-testid="live-user"]').filter({ hasText: '第三題' })).toHaveCount(1);
	await shot(page, info, 'promoted');
	await expect(page.getByTestId('queue')).toHaveCount(0, { timeout: 30_000 });
	await expect(page.getByTestId('history-message').last()).toContainText('第二題', { timeout: 30_000 });
	await expect(liveReply(page)).toHaveCount(0);
	// The third was answered next, before the second: read from history, not from a live moment that a fast
	// reply can finish before it is seen.
	const asked = await page.locator('[data-testid="history-message"][data-role="user"]').allInnerTexts();
	const third = asked.findIndex((text) => text.includes('第三題'));
	expect(third).toBeGreaterThan(-1);
	expect(third).toBeLessThan(asked.findIndex((text) => text.includes('第二題')));

	// 6. Stop: "stopping" until the server confirms, then the confirmed result.
	await send(page, '請講一個很長的故事');
	await expect(liveReply(page)).toContainText('收到');
	await page.getByTestId('stop').click();
	await expect(page.getByTestId('stop-result')).toHaveAttribute('data-outcome', 'cancelled');
	await expect(page.getByTestId('stop-result')).toContainText('已停止（伺服器已確認）');
	await expect(page.getByTestId('notice').filter({ hasText: '很長的故事' })).toContainText('已停止');
	await shot(page, info, 'stopped', { axe: true });

	// 7. Disconnect: the stream drops (browser offline), the turn recovers and still completes.
	await send(page, '斷線測試：客家花布');
	await expect(liveReply(page)).toContainText('收到');
	await page.context().setOffline(true);
	await expect(page.getByTestId('connection')).toBeVisible();
	await expect(page.getByTestId('turn-phase')).toHaveText(/重新連線中|確認結果中/);
	await shot(page, info, 'offline-recovering');
	await page.context().setOffline(false);
	await expect(liveReply(page)).toHaveCount(0, { timeout: 30_000 });
	await expect(page.getByTestId('history-message').last()).toContainText('斷線測試');
	await expect(page.getByTestId('connection')).toHaveCount(0);
	await shot(page, info, 'recovered');

	// 8. The "simulate disconnect" button: same recovery, triggered from the screen.
	await send(page, '模擬斷線：客家圓樓');
	await expect(liveReply(page)).toContainText('收到');
	await page.getByTestId('drop-connection').click();
	await expect(liveReply(page)).toHaveCount(0, { timeout: 30_000 });
	await expect(page.getByTestId('history-message').last()).toContainText('客家圓樓');

	// 9. Reload mid-answer: the page reopens the session and follows the running answer.
	await send(page, '重新整理測試：客家山歌');
	await expect(liveReply(page)).toContainText('收到');
	await page.reload();
	await expect(liveReply(page)).toBeVisible();
	// History already holds the running message; it must not be shown a second time from the live turn.
	await expect(page.locator('[data-role="user"], [data-testid="live-user"]').filter({ hasText: '客家山歌' })).toHaveCount(1);
	await shot(page, info, 'reload-resumed');
	await expect(liveReply(page)).toHaveCount(0, { timeout: 30_000 });
	await expect(page.getByTestId('history-message').last()).toContainText('客家山歌');
	const sessionId = new URL(page.url()).searchParams.get('session');
	expect(sessionId).toBeTruthy();

	// 10. Another simulated user sees none of these sessions, and cannot read them by ID.
	await sidebar(page);
	await page.getByTestId('user-input').fill(other);
	await page.getByTestId('user-switch').click();
	await expect(page.getByTestId('current-user')).toHaveText(other);
	await expect(page.getByTestId('session-item')).toHaveCount(0);
	await expect(page.getByTestId('new-session-empty')).toBeVisible();
	await shot(page, info, 'other-user');
	const peek = await page.evaluate(async (target) => {
		const minted = await (await fetch('/testui/token', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ user_id: target.user }) })).json();
		const response = await fetch(`/api/v2/assistant/sessions/${target.session}/messages`, { headers: { Authorization: `Bearer ${minted.token}` } });
		return { status: response.status, body: await response.json() };
	}, { user: other, session: sessionId });
	expect(peek).toEqual({ status: 404, body: { error: 'session_not_found', message: expect.any(String) } });

	// 11. Back to the first user: the sessions and history are there.
	await sidebar(page);
	await page.getByTestId('user-input').fill(user);
	await page.getByTestId('user-switch').click();
	await expect(page.getByTestId('current-user')).toHaveText(user);
	await sidebar(page);
	await expect(page.getByTestId('session-item')).toHaveCount(1);
	await page.getByTestId('session-item').click();
	await expect(page.getByTestId('history-message').first()).toContainText('你好，客語怎麼講？');
	await shot(page, info, 'history');
	if (await page.getByTestId('open-drawer').isVisible()) {
		// One frame while the drawer slides in, one once it has settled.
		await page.getByTestId('open-drawer').click();
		await page.waitForTimeout(80);
		await shot(page, info, 'drawer-sliding', { layout: false });
		await expect.poll(async () => (await page.getByTestId('sidebar').boundingBox())?.x).toBe(0);
		await shot(page, info, 'drawer', { axe: true });
	}

	// The API key never appears in what the browser sent or received.
	expect(API_KEY.length).toBeGreaterThan(10);
	expect(requests.filter((r) => r.includes(API_KEY))).toEqual([]);
	expect((await Promise.all(bodies)).filter((b) => b.includes(API_KEY))).toEqual([]);
	expect(requests.some((r) => r.includes('Bearer hkt_'))).toBe(true);
});

test('a refused message shows why and the next step', async ({ page }, info) => {
	const user = `tester-${info.project.name}-full-${Date.now()}`;
	await page.goto(`/?user=${user}`);
	await page.getByTestId('new-session-empty').click();
	await expect(page.getByTestId('message-input')).toBeVisible();
	// One running plus five queued is the limit; the seventh is refused with 429.
	for (let n = 1; n <= 7; n += 1) await send(page, `排隊上限測試 ${n}`);
	await expect(page.getByTestId('error')).toContainText('排隊已滿');
	await expect(page.getByTestId('queue-item')).toHaveCount(5);
	// The refused message is given back, ready to send again. The sends race to the server, so the refused one
	// is whichever arrived last: the one message neither running nor queued.
	await expect(page.getByTestId('message-input')).toHaveValue(/^排隊上限測試 \d$/);
	const accepted = [...(await page.getByTestId('queue-item').allInnerTexts()), ...(await page.getByTestId('transcript').allInnerTexts())].join('\n');
	const refused = Array.from({ length: 7 }, (_, i) => `排隊上限測試 ${i + 1}`).filter((text) => !accepted.includes(text));
	expect(refused).toEqual([await page.getByTestId('message-input').inputValue()]);
	// Every waiting message is fully visible without scrolling the list (desktop has room for all five).
	if (info.project.name === 'desktop') {
		const last = await page.getByTestId('queue-item').last().boundingBox();
		const list = await page.getByTestId('queue').boundingBox();
		expect(last!.y + last!.height).toBeLessThanOrEqual(list!.y + list!.height + 1);
	}
	step = 20;
	await shot(page, info, 'queue-full', { axe: true });
});
