/**
 * Voice in Hakka against the real local V2: gohakka-infra Hakka recognition, gohakka Pro translation per unit
 * (one sentence's translation fails on purpose, so it stays Mandarin with 此段為華語), OmniVoice speech. Then
 * the language changes to auto by RPC, and Hakka synthesis is made to fail: `tts_hakka_unavailable`.
 */
import { expect, test } from '@playwright/test';
import { CLIPS, failNext, microphone, newSession, phase, replyPeak, shot, speakAgain, timeline } from './voice-helpers';

test.use(microphone(timeline('hak', [[4, CLIPS.hak]], 60)));
test.setTimeout(300_000);

test('客語: a Hakka turn with a Mandarin unit labelled, language change by RPC, Hakka speech failing', async ({ page }, info) => {
	const user = `voice-hak-${Date.now()}`;
	await newSession(page, user);
	await page.getByTestId('voice-language-hak').click();
	await expect(page.getByTestId('voice-language-hak')).toHaveAttribute('aria-checked', 'true');
	await shot(page, info, '01-choose-hakka');

	await page.getByTestId('voice-start').click();
	await expect(phase(page)).toHaveAttribute('data-phase', 'listening', { timeout: 90_000 });
	await expect(phase(page)).toHaveAttribute('data-phase', /hearing|recognizing/, { timeout: 15_000 });
	await shot(page, info, '02-hearing');
	await expect(page.getByTestId('caption-heard')).toContainText('客語', { timeout: 30_000 });
	await expect(page.getByTestId('live-user')).toHaveAttribute('data-origin', 'voice');

	// The reply plays unit by unit; each unit is captioned as it is spoken, the Mandarin one with its label.
	await expect(phase(page)).toHaveAttribute('data-phase', 'speaking', { timeout: 60_000 });
	expect(await replyPeak(page, 1500)).toBeGreaterThan(0.02);
	await expect(page.getByTestId('caption-speaking')).toBeVisible();
	await shot(page, info, '03-hakka-reply-playing');
	const captions = new Map<string, boolean>();
	let labelShot = false;
	// Phase and caption are read together in one call: the caption goes when the reply ends, and a locator
	// call made after that would wait for it until the test times out (#34).
	const speakingCaption = () =>
		page.evaluate(() => {
			const panel = document.querySelector('[data-testid="voice-panel"]');
			const shown = (el: Element | null | undefined): el is HTMLElement => !!el && el.getClientRects().length > 0;
			const caption = document.querySelector('[data-testid="caption-speaking"]');
			const visible = shown(caption);
			const said = caption?.querySelector('.said');
			return {
				phase: panel?.getAttribute('data-phase') ?? null,
				text: visible && shown(said) ? said.innerText.trim() : '',
				labelled: visible && shown(caption.querySelector('[data-testid="caption-label"]'))
			};
		});
	for (let now = await speakingCaption(); now.phase === 'speaking'; now = await speakingCaption()) {
		if (now.text) captions.set(now.text, now.labelled);
		if (now.labelled && !labelShot) {
			await shot(page, info, '04-mandarin-unit-caption');
			labelShot = true;
		}
		await page.waitForTimeout(200);
	}
	expect([...captions.values()], 'a Mandarin unit was captioned with its label').toContain(true);

	// History holds the same units: every caption's text, the labelled one marked in place.
	await expect(page.getByTestId('live-reply')).toHaveCount(0, { timeout: 60_000 });
	const stored = page.getByTestId('history-message').last();
	await expect(stored.getByTestId('mandarin-unit')).toContainText('此段為華語');
	const storedText = await stored.locator('.bubble').innerText();
	for (const [text, labelled] of captions) {
		expect(storedText).toContain(text);
		if (labelled) await expect(stored.getByTestId('mandarin-unit')).toContainText(text);
	}
	await expect(phase(page)).toHaveAttribute('data-phase', 'listening', { timeout: 90_000 });
	await shot(page, info, '05-hakka-history', { axe: true });

	// Change the spoken language mid-call: the assistant confirms the selection.
	await page.getByTestId('voice-language-auto').click();
	await expect(page.getByTestId('voice-language-auto')).toHaveAttribute('data-status', 'applied');
	await shot(page, info, '06-language-auto');

	// Hakka synthesis fails twice (relay): the rest of the turn is silent, and the page says so. Auto mode
	// identifies the same recording as Hakka.
	await failNext('tts', 2);
	await speakAgain(page);
	await expect(page.getByTestId('voice-error')).toHaveAttribute('data-kind', 'tts_hakka_unavailable', { timeout: 90_000 });
	await expect(page.getByTestId('caption-heard')).toContainText('客語');
	// Nothing of that reply is being spoken, so no "speaking" caption stays up.
	await expect(page.getByTestId('caption-speaking')).toHaveCount(0);
	await shot(page, info, '07-tts-hakka-unavailable', { axe: true });
	// Its later units arrive as captions but are never shown as being spoken.
	await expect(page.getByTestId('live-reply')).toHaveCount(0, { timeout: 60_000 });
	await expect(page.getByTestId('caption-speaking')).toHaveCount(0);
	// The reply's text is still shown, then stored.
	await expect(page.getByTestId('history-message').filter({ has: page.getByTestId('mandarin-unit') })).toHaveCount(2, { timeout: 90_000 });
	await page.getByTestId('voice-error').getByRole('button').click();
	await page.getByTestId('voice-stop').click();
	await expect(phase(page)).toHaveAttribute('data-phase', 'off');
});
