/**
 * Voice on the deployed test site as through an SSH tunnel, where LiveKit's UDP port cannot be reached: Chromium
 * may not send media over plain UDP, so it connects with ICE over TCP to the HTTPS entry's port, which the front
 * nginx hands to LiveKit. One 華語 voice turn, heard back. Run by deploy/test-site/acceptance.sh; the
 * script checks LiveKit's log that this participant's connection was TCP.
 */
import { expect, test } from '@playwright/test';
import { CLIPS, microphone, newSession, phase, replyPeak, shot, timeline } from './voice-helpers';

const mic = microphone(timeline('site-tcp', [[4, CLIPS.zh]], 90));
test.use({
	...mic,
	launchOptions: { args: [...mic.launchOptions.args, '--force-webrtc-ip-handling-policy=disable_non_proxied_udp'] }
});

test('the test site: a voice turn with media over TCP only (as through an SSH tunnel)', async ({ page }, info) => {
	const user = `site-tcp-${Date.now()}`;
	await newSession(page, user);
	await page.getByTestId('voice-start').click();
	await expect(phase(page)).toHaveAttribute('data-phase', 'listening', { timeout: 90_000 });
	await expect(page.getByTestId('caption-heard')).toContainText(/台北|臺北/, { timeout: 60_000 });
	await expect(phase(page)).toHaveAttribute('data-phase', 'speaking', { timeout: 90_000 });
	expect(await replyPeak(page, 1500), 'the reply is heard over TCP').toBeGreaterThan(0.02);
	await shot(page, info, '01-voice-over-tcp-speaking');
	await expect(phase(page)).toHaveAttribute('data-phase', 'listening', { timeout: 120_000 });
	await page.getByTestId('voice-stop').click();
	await expect(phase(page)).toHaveAttribute('data-phase', 'off');
	console.log(JSON.stringify({ tcp_user: user }));
});
