/**
 * Voice in Mandarin against the real local V2 (e2e/run.sh, TESTUI_E2E_VOICE=1): a question, "停" over the
 * playing reply, a new question over the next reply, and a typed message while the voice turn is answered.
 * The fake microphone plays one recording from when it opens: the question at 4 s, 停 at 18 s, the new
 * question at 32 s. Each reply is spoken for about 20 s, so both interruptions land while one is playing.
 */
import { expect, test } from '@playwright/test';
import { CLIPS, microphone, newSession, phase, replyPeak, shot, timeline } from './voice-helpers';

test.use(microphone(timeline('zh-barge', [[4, CLIPS.zh], [18, CLIPS.stop], [32, CLIPS.barge]], 120)));
test.setTimeout(240_000);

test('華語: one turn heard and stored, barge-in by 停 and by a new question, typing while answering', async ({ page }, info) => {
	const user = `voice-zh-${Date.now()}`;
	await newSession(page, user);
	await expect(page.getByTestId('voice-language-zh')).toHaveAttribute('aria-checked', 'true');
	await shot(page, info, '01-choose-language', { axe: true });

	await page.getByTestId('voice-start').click();
	await expect(phase(page)).toHaveAttribute('data-phase', /waiting|connecting|listening/);
	await expect(phase(page)).toHaveAttribute('data-phase', 'listening', { timeout: 90_000 });
	await shot(page, info, '02-listening', { axe: true });

	// The question: hearing, recognised, a turn of this session streaming its reply.
	await expect(phase(page)).toHaveAttribute('data-phase', 'hearing', { timeout: 15_000 });
	await shot(page, info, '03-hearing');
	await expect(page.getByTestId('caption-heard')).toContainText(/台北|臺北/, { timeout: 20_000 });
	await expect(page.getByTestId('live-user').filter({ hasText: /台北|臺北/ })).toHaveAttribute('data-origin', 'voice');
	await expect(page.getByTestId('live-reply')).toContainText('收到');
	await shot(page, info, '04-heard-reply-streaming');

	// The reply is heard: the browser receives the assistant's audio with sound in it.
	await expect(phase(page)).toHaveAttribute('data-phase', 'speaking', { timeout: 20_000 });
	expect(await replyPeak(page, 1500)).toBeGreaterThan(0.02);
	await shot(page, info, '05-reply-playing');

	// 停 over the playing reply stops it; the cut is shown, and the reply is not playing any more.
	await expect(page.getByTestId('barge-in')).toBeVisible({ timeout: 30_000 });
	await expect(phase(page)).toHaveAttribute('data-interrupted', '1');
	await expect(page.getByTestId('caption-heard')).toContainText('停', { timeout: 15_000 });
	await shot(page, info, '06-barge-in-stop');

	// 停 becomes the next turn, whose reply plays; the new question at 32 s cuts it too.
	await expect(page.getByTestId('caption-heard')).toContainText('改說一下', { timeout: 40_000 });
	// The new question cut the reply to 停 that was playing.
	await expect(phase(page)).toHaveAttribute('data-interrupted', '2');
	await expect(page.getByTestId('barge-in')).toBeVisible();
	// While the new question is answered, a typed message waits in the queue, then runs after it.
	await page.getByTestId('message-input').fill('打字插進來：客家花布有什麼特色？');
	await page.getByTestId('send').click();
	await expect(page.getByTestId('queue-item').filter({ hasText: '客家花布' })).toBeVisible();
	await shot(page, info, '07-barge-in-question-typed-queued');
	await expect(page.getByTestId('queue')).toHaveCount(0, { timeout: 60_000 });
	await expect(page.getByTestId('history-message').last()).toContainText('客家花布', { timeout: 60_000 });

	// History holds every turn in order, voice and typed alike; the captions match it.
	const users = await page.locator('[data-testid="history-message"][data-role="user"]').allInnerTexts();
	const order = [/台北|臺北/, /停/, /改說一下/, /客家花布/].map((word) => users.findIndex((text) => word.test(text)));
	expect(order.every((index, n) => index >= 0 && (n === 0 || index > order[n - 1])), users.join(' | ')).toBe(true);
	await expect(phase(page)).toHaveAttribute('data-phase', /listening|speaking/);
	await expect(phase(page)).toHaveAttribute('data-phase', 'listening', { timeout: 60_000 });
	await shot(page, info, '08-history', { axe: true });

	await page.getByTestId('voice-stop').click();
	await expect(phase(page)).toHaveAttribute('data-phase', 'off');
	await expect(page.locator('audio[data-hakka-voice]')).toHaveCount(0);
});
