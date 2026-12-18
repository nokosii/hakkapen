/**
 * Shared steps of the voice runs (e2e/run.sh with TESTUI_E2E_VOICE=1): a fake microphone made of real speech
 * clips, screenshots at both widths, the voice layout bounds, and the gohakka-infra relay's controls.
 */
import AxeBuilder from '@axe-core/playwright';
import { expect, type Page, type TestInfo } from '@playwright/test';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { basename, join } from 'node:path';
import { layoutProblems } from './layout';

const HERE = import.meta.dirname;
export const SHOTS = process.env.TESTUI_SHOTS_DIR ?? join(HERE, '../test-results/shots');
const RELAY = process.env.TESTUI_GOHAKKA_RELAY ?? '';

/** Real speech, 16 kHz mono 16-bit WAV. */
export const CLIPS = {
	/** 請問明天早上台北會不會下雨？ (xAI) */
	zh: join(HERE, '../../voice/tests/e2e/fixtures/zh.wav'),
	/** 請問天光日朝晨台北會落水無？ (gohakka-infra OmniVoice, sixian) */
	hak: join(HERE, '../../voice/tests/e2e/fixtures/hak.wav'),
	/** 停！ (xAI) */
	stop: join(HERE, 'clips/stop.wav'),
	/** 那改說一下客家擂茶怎麼做。 (xAI) */
	barge: join(HERE, 'clips/barge.wav')
};

function pcm(path: string): Buffer {
	const file = readFileSync(path);
	let at = 12;
	while (at < file.length) {
		const id = file.toString('ascii', at, at + 4);
		const size = file.readUInt32LE(at + 4);
		if (id === 'data') return file.subarray(at + 8, at + 8 + size);
		at += 8 + size + (size % 2);
	}
	throw new Error(`no data chunk in ${path}`);
}

/**
 * A fake microphone recording: each clip starts at its second (from when the microphone opens), silence
 * elsewhere, `total` seconds long. Chromium plays it once per microphone opening (`%noloop`).
 */
export function timeline(name: string, parts: [number, string][], total: number): string {
	const rate = 16000;
	const data = Buffer.alloc(total * rate * 2);
	for (const [second, clip] of parts) pcm(clip).copy(data, Math.round(second * rate) * 2);
	const header = Buffer.alloc(44);
	header.write('RIFF', 0);
	header.writeUInt32LE(36 + data.length, 4);
	header.write('WAVEfmt ', 8);
	header.writeUInt32LE(16, 16);
	header.writeUInt16LE(1, 20);
	header.writeUInt16LE(1, 22);
	header.writeUInt32LE(rate, 24);
	header.writeUInt32LE(rate * 2, 28);
	header.writeUInt16LE(2, 32);
	header.writeUInt16LE(16, 34);
	header.write('data', 36);
	header.writeUInt32LE(data.length, 40);
	const dir = join(HERE, '../test-results/voice-clips');
	mkdirSync(dir, { recursive: true });
	const path = join(dir, `${name}.wav`);
	writeFileSync(path, Buffer.concat([header, data]));
	return path;
}

/** Chromium with a fake microphone playing `recording` once each time the microphone opens. */
export const microphone = (recording: string) => ({
	launchOptions: {
		args: [
			'--use-fake-ui-for-media-stream',
			'--use-fake-device-for-media-stream',
			`--use-file-for-fake-audio-capture=${recording}%noloop`,
			'--autoplay-policy=no-user-gesture-required'
		]
	},
	permissions: ['microphone']
});

/** Voice-specific bounds: the state badge visible, captions, label and controls neither cut off nor overlapping. */
export async function voiceProblems(page: Page): Promise<string[]> {
	return page.evaluate(() => {
		const problems: string[] = [];
		const panel = document.querySelector('[data-testid="voice-panel"]');
		if (!panel) return ['no voice panel'];
		const inView = (el: Element) => {
			const box = el.getBoundingClientRect();
			return box.width > 0 && box.height > 0 && box.top >= 0 && box.bottom <= innerHeight + 1 && box.left >= 0 && box.right <= innerWidth + 1;
		};
		if (!inView(panel)) problems.push('voice panel not fully on screen');
		const phase = panel.getAttribute('data-phase');
		const badge = panel.querySelector('[data-testid="voice-phase"]');
		const shown = phase === 'ended' ? panel.querySelector('[data-testid="voice-ended"], [data-testid="voice-error"]') : badge;
		if (phase !== 'off' && (!shown || !inView(shown))) problems.push(`voice state ${phase} not visible`);
		const parts = [...panel.querySelectorAll('.status, .caption, .problem, .controls > *, [data-testid="caption-label"]')].filter(
			(el) => el.getBoundingClientRect().width > 0
		);
		for (const el of parts) {
			if (!inView(el)) problems.push(`cut off: ${el.className || el.getAttribute('data-testid')}`);
		}
		// Siblings must not overlap (a label inside a caption is its child, not a sibling).
		for (let i = 0; i < parts.length; i += 1) {
			for (let j = i + 1; j < parts.length; j += 1) {
				if (parts[i].contains(parts[j]) || parts[j].contains(parts[i])) continue;
				const a = parts[i].getBoundingClientRect();
				const b = parts[j].getBoundingClientRect();
				const overlap = Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1;
				if (overlap) problems.push(`overlap: ${parts[i].className || parts[i].tagName} / ${parts[j].className || parts[j].tagName}`);
			}
		}
		for (const label of document.querySelectorAll('[data-testid="mandarin-unit"] .badge, [data-testid="caption-label"]')) {
			const box = label.getBoundingClientRect();
			const style = getComputedStyle(label);
			if (box.width < 20 || box.height < 16 || style.visibility === 'hidden' || Number(style.opacity) < 0.9) problems.push('Mandarin label not visible');
		}
		return problems;
	});
}

const WIDTHS = [
	{ name: 'w1440', width: 1440, height: 900 },
	{ name: 'w390', width: 390, height: 844 }
];

/** One step: screenshots at 1440 and 390, light and dark, each checked against the layout bounds. */
export async function shot(page: Page, info: TestInfo, label: string, options: { axe?: boolean; voice?: boolean } = {}) {
	const dir = join(SHOTS, basename(info.file, '.e2e.ts'));
	mkdirSync(dir, { recursive: true });
	const original = page.viewportSize()!;
	for (const size of WIDTHS) {
		await page.setViewportSize({ width: size.width, height: size.height });
		await page.waitForTimeout(150);
		for (const scheme of ['light', 'dark'] as const) {
			await page.emulateMedia({ colorScheme: scheme });
			await page.screenshot({ path: join(dir, `${label}-${size.name}-${scheme}.png`) });
		}
		await page.emulateMedia({ colorScheme: 'light' });
		expect(await layoutProblems(page), `layout at ${label} ${size.name}`).toEqual([]);
		if (options.voice !== false) expect(await voiceProblems(page), `voice layout at ${label} ${size.name}`).toEqual([]);
		if (options.axe) {
			for (const scheme of ['light', 'dark'] as const) {
				await page.emulateMedia({ colorScheme: scheme });
				const result = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
				expect(result.violations.map((v) => `${scheme} ${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`), `axe at ${label} ${size.name}`).toEqual([]);
			}
			await page.emulateMedia({ colorScheme: 'light' });
		}
	}
	await page.setViewportSize(original);
}

/** Make the next `count` recognition or Hakka synthesis requests fail before they reach gohakka-infra. */
export async function failNext(kind: 'asr' | 'tts', count: number) {
	const response = await fetch(`${RELAY}/__e2e/fail`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kind, count }) });
	expect(response.ok).toBe(true);
}

/** Requests that reached the real gohakka-infra so far. */
export async function relayCalls(): Promise<{ asr: number; tts: number }> {
	return (await fetch(`${RELAY}/__e2e/calls`)).json();
}

export async function newSession(page: Page, user: string) {
	await page.goto(`/?user=${user}`);
	await page.getByTestId('new-session-empty').click();
	await expect(page.getByTestId('voice-start')).toBeVisible();
}

export const phase = (page: Page) => page.getByTestId('voice-panel');

/**
 * Peak level of the assistant's reply audio as the browser receives it, over `ms`: the remote track attached
 * to the page's `<audio>` element, read frame by frame (WebAudio is silent in headless Chromium).
 */
export async function replyPeak(page: Page, ms: number): Promise<number> {
	return page.evaluate(async (duration) => {
		const element = document.querySelector('audio[data-hakka-voice="reply"]') as HTMLAudioElement | null;
		const track = (element?.srcObject as MediaStream | null)?.getAudioTracks()[0];
		if (!track) return -1;
		// @ts-expect-error Chromium's insertable streams
		const reader = new MediaStreamTrackProcessor({ track: track.clone() }).readable.getReader();
		let peak = 0;
		const start = performance.now();
		while (performance.now() - start < duration) {
			const { value } = await reader.read();
			if (!value) break;
			const buffer = new Float32Array(value.numberOfFrames);
			value.copyTo(buffer, { planeIndex: 0, format: 'f32-planar' });
			value.close();
			for (const sample of buffer) peak = Math.max(peak, Math.abs(sample));
		}
		await reader.cancel();
		return peak;
	}, ms);
}

/** Turn the microphone off and on: the fake recording plays again from its start. */
export async function speakAgain(page: Page) {
	await page.getByTestId('voice-mic').click();
	await expect(phase(page)).toHaveAttribute('data-phase', 'muted');
	await page.getByTestId('voice-mic').click();
}

/** LiveKit's server API (Twirp) with a short-lived admin token, as the gateway calls it. */
async function livekit(method: string, body: Record<string, unknown>) {
	const { createHmac } = await import('node:crypto');
	const encode = (value: object) => Buffer.from(JSON.stringify(value)).toString('base64url');
	const now = Math.floor(Date.now() / 1000);
	const claims = { iss: process.env.TESTUI_LIVEKIT_API_KEY, nbf: now - 5, exp: now + 60, video: { roomList: true, roomAdmin: true, roomCreate: true } };
	const unsigned = `${encode({ alg: 'HS256', typ: 'JWT' })}.${encode(claims)}`;
	const signature = createHmac('sha256', process.env.TESTUI_LIVEKIT_API_SECRET ?? '').update(unsigned).digest('base64url');
	const response = await fetch(`${process.env.TESTUI_LIVEKIT_URL}/twirp/livekit.RoomService/${method}`, {
		method: 'POST',
		headers: { Authorization: `Bearer ${unsigned}.${signature}`, 'Content-Type': 'application/json' },
		body: JSON.stringify(body)
	});
	expect(response.ok, `LiveKit ${method}`).toBe(true);
	return response.json();
}

/** Close the user's voice rooms from the server side, as a revocation or the idle timeout would. */
export async function closeRoomsOf(user: string) {
	const { rooms = [] } = (await livekit('ListRooms', {})) as { rooms?: { name: string }[] };
	const mine = rooms.filter((room) => room.name.startsWith(`hakka-${user}-`));
	expect(mine.length).toBeGreaterThan(0);
	for (const room of mine) await livekit('DeleteRoom', { room: room.name });
}
