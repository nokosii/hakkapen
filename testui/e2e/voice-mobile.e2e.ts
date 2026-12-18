/**
 * Voice at phone width against the real local V2: a Mandarin turn, a recognition failure and the next
 * utterance working again, then a lost connection and getting voice back.
 */
import { expect, test } from '@playwright/test';
import { CLIPS, closeRoomsOf, failNext, microphone, newSession, phase, replyPeak, shot, speakAgain, timeline } from './voice-helpers';

test.use(microphone(timeline('zh-once', [[4, CLIPS.zh]], 40)));
test.setTimeout(240_000);

test('手機：a voice turn, recovery after a voice error and after a lost connection', async ({ page }, info) => {
	const user = `voice-mobile-${Date.now()}`;
	await newSession(page, user);
	await page.getByTestId('voice-start').click();
	await expect(page.getByTestId('caption-heard')).toContainText(/台北|臺北/, { timeout: 90_000 });
	await expect(phase(page)).toHaveAttribute('data-phase', 'speaking', { timeout: 30_000 });
	expect(await replyPeak(page, 1500)).toBeGreaterThan(0.02);
	await shot(page, info, '01-reply-playing');
	await expect(page.getByTestId('live-reply')).toHaveCount(0, { timeout: 60_000 });
	await expect(page.getByTestId('history-message').last()).toContainText(/台北|臺北/);

	// Recognition fails (relay): the error says to speak again, and the next utterance works.
	await expect(phase(page)).toHaveAttribute('data-phase', 'listening', { timeout: 60_000 });
	await failNext('asr', 2);
	await speakAgain(page);
	await expect(page.getByTestId('voice-error')).toHaveAttribute('data-kind', 'stt_unavailable', { timeout: 60_000 });
	await shot(page, info, '02-stt-unavailable', { axe: true });
	await speakAgain(page);
	await expect(page.getByTestId('live-user').filter({ hasText: /台北|臺北/ })).toBeVisible({ timeout: 60_000 });
	await page.getByTestId('voice-error').getByRole('button').click();
	await expect(page.getByTestId('history-message').filter({ hasText: /台北|臺北/ })).toHaveCount(2 * 2, { timeout: 90_000 });
	await shot(page, info, '03-recovered-after-error');

	// The connection drops (microphone off first, so nothing is said meanwhile). LiveKit restores it by itself.
	await expect(phase(page)).toHaveAttribute('data-phase', 'listening', { timeout: 60_000 });
	await page.getByTestId('voice-mic').click();
	await expect(phase(page)).toHaveAttribute('data-phase', 'muted');
	// Every phase the panel shows from here on, with its status text, recorded in the page: locally LiveKit
	// restores the connection in about 150 ms, shorter than one Playwright call on a busy host (#34).
	await page.evaluate(() => {
		const panel = document.querySelector('[data-testid="voice-panel"]')!;
		const seen: string[] = ((window as unknown as { voicePhases: string[] }).voicePhases = []);
		const shown: string[] = ((window as unknown as { voiceBadges: string[] }).voiceBadges = []);
		new MutationObserver(() => {
			const now = panel.getAttribute('data-phase') ?? '';
			const badge = `${now}:${panel.querySelector('[data-testid="voice-phase"]')?.textContent?.trim() ?? ''}`;
			if (seen.at(-1) !== now) seen.push(now);
			if (shown.at(-1) !== badge) shown.push(badge);
		}).observe(panel, { attributes: true, attributeFilter: ['data-phase'], subtree: true, childList: true, characterData: true });
	});
	await page.getByTestId('drop-connection').click();
	const recorded = () => page.evaluate(() => (window as unknown as { voicePhases: string[] }).voicePhases);
	await expect.poll(recorded, { timeout: 30_000 }).toContain('reconnecting');
	await expect(phase(page)).toHaveAttribute('data-phase', 'muted', { timeout: 60_000 });
	await shot(page, info, '04-reconnected');
	// Reconnecting was shown with its status text, and the panel came back to muted after it.
	const phases = await recorded();
	expect(phases.slice(phases.indexOf('reconnecting')), phases.join(' > ')).toContain('muted');
	const badges = await page.evaluate(() => (window as unknown as { voiceBadges: string[] }).voiceBadges);
	expect(badges, badges.join(' > ')).toContain('reconnecting:語音重新連線中');

	// The server closes the room: voice says so and starts anew in a new room.
	await closeRoomsOf(user);
	await expect(phase(page)).toHaveAttribute('data-phase', 'ended', { timeout: 30_000 });
	await expect(page.getByTestId('voice-ended')).toHaveAttribute('data-reason', 'closed');
	await expect(page.getByTestId('voice-start')).toHaveText(/重新開始語音/);
	await shot(page, info, '05-ended-restart', { axe: true });
	await page.getByTestId('voice-start').click();
	await expect(phase(page)).toHaveAttribute('data-phase', 'muted', { timeout: 90_000 });
	await shot(page, info, '06-voice-back');
	await page.getByTestId('voice-stop').click();
	await expect(phase(page)).toHaveAttribute('data-phase', 'off');
});
