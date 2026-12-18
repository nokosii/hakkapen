/**
 * Acceptance of the deployed V2 test site (#17), through its one HTTPS entry with the real model and speech
 * services: a text turn in 華語 and one in 客語, a voice turn in 華語 and one in 客語 (Chromium's fake
 * microphone plays real clips), then the read-only console shows this conversation and its tool calls.
 * Run by deploy/test-site/acceptance.sh, which points TESTUI_URL at the site.
 *
 * The fake microphone plays one recording from when it opens: the Mandarin question at 4 s, the Hakka one at
 * 75 s. The language is switched to 客語 as soon as the Mandarin question is recognised, so the Hakka clip is
 * recognised as Hakka whether or not the first reply is still playing.
 */
import { expect, test, type Page } from '@playwright/test';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { CLIPS, SHOTS, microphone, newSession, phase, replyPeak, shot, timeline } from './voice-helpers';

test.use(microphone(timeline('site', [[4, CLIPS.zh], [75, CLIPS.hak]], 150)));

const liveReply = (page: Page) => page.getByTestId('live-reply');
const history = (page: Page) => page.getByTestId('history-message');

async function textTurn(page: Page, text: string, count: number) {
	await page.getByTestId('message-input').fill(text);
	await page.getByTestId('send').click();
	await expect(history(page).filter({ hasText: text })).toHaveCount(1, { timeout: 60_000 });
	await expect(liveReply(page)).toHaveCount(0, { timeout: 180_000 });
	await expect(history(page)).toHaveCount(count, { timeout: 30_000 });
	const reply = (await history(page).last().locator('.bubble').innerText()).trim();
	expect(reply.length, 'the assistant answered').toBeGreaterThan(2);
	return reply;
}

test('the test site: text and voice in 華語 and 客語, then the console shows the tool calls', async ({ page }, info) => {
	const problems: string[] = [];
	page.on('console', (message) => {
		if (message.type() === 'error') problems.push(`console: ${message.text()}`);
	});
	page.on('pageerror', (error) => problems.push(`page: ${error.message}`));
	page.on('requestfailed', (request) => {
		const error = request.failure()?.errorText ?? '';
		// A closed voice room ends its media requests, and the page itself cancels a reply stream it no longer
		// follows (net::ERR_ABORTED, e.g. a voice turn that ended or leaving for the console): not failures.
		if (/\/rtc/.test(request.url()) || (/\/stream$/.test(request.url()) && error === 'net::ERR_ABORTED')) return;
		problems.push(`request: ${request.url()} ${error}`);
	});
	const insecure: string[] = [];
	page.on('request', (request) => {
		if (/^(http|ws):/.test(request.url())) insecure.push(request.url());
	});

	const user = `site-${Date.now()}`;
	await newSession(page, user);
	expect(page.url()).toMatch(/^https:/);
	await shot(page, info, '01-new-session');

	// Text: 華語, then 客語 (the assistant translates with its Hakka tool).
	await textTurn(page, '請用兩句話介紹客家擂茶。', 2);
	await shot(page, info, '02-text-zh');
	await textTurn(page, '「今天天氣很好」用四縣客語怎麼講？', 4);
	await shot(page, info, '03-text-hak');

	// Voice: 華語.
	await expect(page.getByTestId('voice-language-zh')).toHaveAttribute('aria-checked', 'true');
	await page.getByTestId('voice-start').click();
	await expect(phase(page)).toHaveAttribute('data-phase', 'listening', { timeout: 90_000 });
	await shot(page, info, '04-voice-listening');
	await expect(page.getByTestId('caption-heard')).toContainText(/台北|臺北/, { timeout: 60_000 });
	await expect(page.getByTestId('live-user').filter({ hasText: /台北|臺北/ })).toHaveAttribute('data-origin', 'voice');
	// Switch to 客語 for the next utterance, mid-call (the RPC to the worker).
	await page.getByTestId('voice-language-hak').click();
	await expect(page.getByTestId('voice-language-hak')).toHaveAttribute('data-status', 'applied', { timeout: 30_000 });
	await expect(phase(page)).toHaveAttribute('data-phase', 'speaking', { timeout: 90_000 });
	expect(await replyPeak(page, 1500), 'the Mandarin reply is heard').toBeGreaterThan(0.02);
	await shot(page, info, '05-voice-zh-speaking');

	// Voice: 客語, recognised by gohakka-infra's Hakka model, answered unit by unit in Hakka speech.
	await expect(page.getByTestId('caption-heard')).toContainText('客語', { timeout: 120_000 });
	await expect(phase(page)).toHaveAttribute('data-phase', 'speaking', { timeout: 120_000 });
	expect(await replyPeak(page, 1500), 'the Hakka reply is heard').toBeGreaterThan(0.02);
	await expect(page.getByTestId('caption-speaking')).toBeVisible();
	await shot(page, info, '06-voice-hak-speaking');
	await expect(liveReply(page)).toHaveCount(0, { timeout: 180_000 });
	await expect(phase(page)).toHaveAttribute('data-phase', 'listening', { timeout: 120_000 });
	const voiceTurns = page.locator('[data-testid="history-message"][data-role="user"]');
	await expect(voiceTurns).toHaveCount(4, { timeout: 30_000 });
	await page.getByTestId('voice-stop').click();
	await expect(phase(page)).toHaveAttribute('data-phase', 'off');
	await shot(page, info, '07-history');
	const session = new URL(page.url()).searchParams.get('session');
	expect(session).toBeTruthy();

	// TZ=UTC in the services: stored message times (kept without a zone by AgentScope) are UTC, the same
	// clock as the session's activity time, and both are within this run.
	const token = (await (await page.request.post('/testui/token', { data: { user_id: user } })).json()).token as string;
	const auth = { Authorization: `Bearer ${token}` };
	const sessions = (await (await page.request.get('/api/v2/assistant/sessions', { headers: auth })).json()) as {
		session_id: string;
		activity_at: string;
	}[];
	const summary = sessions.find((one) => one.session_id === session);
	expect(summary).toBeTruthy();
	const page1 = (await (await page.request.get(`/api/v2/assistant/sessions/${session}/messages?limit=50`, { headers: auth })).json()) as {
		items: { role: string; created_at: string }[];
	};
	const asUtc = (stamp: string) => Date.parse(/Z|[+-]\d\d:\d\d$/.test(stamp) ? stamp : `${stamp}Z`);
	const lastReply = Math.max(...page1.items.filter((m) => m.role === 'assistant').map((m) => asUtc(m.created_at)));
	const activity = Date.parse(summary!.activity_at);
	console.log(JSON.stringify({ activity_at: summary!.activity_at, last_reply_created_at: new Date(lastReply).toISOString() }));
	expect(Math.abs(activity - lastReply), 'the last reply and the activity time are one clock (UTC)').toBeLessThan(120_000);
	expect(Math.abs(Date.now() - lastReply), 'stored times are UTC, not shifted by a zone').toBeLessThan(15 * 60_000);

	// The read-only console: this user's conversation, with the Hakka tool call's input and output.
	await page.goto('/console/');
	await page.getByRole('button', { name: '選擇使用者' }).click();
	await page.getByRole('menuitem', { name: `使用者 ${user}` }).click();
	// The one session row of this user (the sidebar also holds the user picker and the app's own button).
	const rows = page.getByRole('button', { name: new RegExp(`使用者 ${user} · `) });
	await expect(rows).toHaveCount(1);
	await rows.click();
	const main = page.locator('main main');
	await expect(main.getByText('請用兩句話介紹客家擂茶。')).toBeVisible();
	for (let round = 0; round < 4; round += 1) {
		const closed = main.locator('[data-slot="collapsible-trigger"][data-state="closed"]');
		const count = await closed.count();
		if (!count) break;
		for (let i = count - 1; i >= 0; i -= 1) await closed.nth(i).click();
	}
	await expect(main.getByText(/hakka_translate/).first()).toBeVisible();
	await main.getByText(/hakka_translate/).first().scrollIntoViewIfNeeded();
	const dir = join(SHOTS, 'site-acceptance');
	mkdirSync(dir, { recursive: true });
	await page.screenshot({ path: join(dir, '08-console-tool-calls-w1440-light.png') });
	await page.emulateMedia({ colorScheme: 'dark' });
	await page.screenshot({ path: join(dir, '08-console-tool-calls-w1440-dark.png') });

	expect(insecure, 'no plain http or ws request (mixed content)').toEqual([]);
	expect(problems).toEqual([]);
	console.log(JSON.stringify({ user, session }));
});
