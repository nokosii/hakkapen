/**
 * The recognition rules of voice-agent-kit / gohakka-kit 0.5 (#47) through the product's voice path: the test front
 * end in Chromium with a fake microphone, the real voice worker (e2e/run.sh, TESTUI_E2E_KIT_RULES=1), recognition by
 * a gohakka-infra that returns per-segment confidence (an isolated stack behind the counting relay). Each case gets
 * its own browser, session and room, so every recognition the relay records belongs to that case.
 *
 * TESTUI_KIT_RULES_EXPECT says what the worker has:
 * - `on`: HAKKAGPT_VOICE_REUSE_LAST_LANGUAGE, _CONFIDENCE_DROP and _NOISE_THRESHOLD on, raw level on, and an
 *   @aihakkalab/agent-client that reports the microphone raw (0.2.0 or later).
 * - `off`: the three off, raw level still on: each must behave as before #47.
 *
 * Language identification timing out is made by a test double (e2e/lid_double, the file TESTUI_LID_SLOW_FILE);
 * the identification itself and recognition stay real. The low-confidence answer is a controlled response: the
 * relay replaces the scores of a real recognition answer (POST /__e2e/confidence).
 * Every case's result goes to test-results/kit-rules/<TESTUI_KIT_RULES_LABEL>.json.
 */
import { chromium, expect, test, type Page } from '@playwright/test';
import { mkdirSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join } from 'node:path';
import { type Clip, recording } from './raw-level-clips';
import { newSession, phase } from './voice-helpers';

const EXPECT = process.env.TESTUI_KIT_RULES_EXPECT === 'off' ? 'off' : 'on';
const LABEL = process.env.TESTUI_KIT_RULES_LABEL ?? `${EXPECT}-${Date.now()}`;
const RELAY = process.env.TESTUI_GOHAKKA_RELAY ?? '';
const LID_SLOW_FILE = process.env.TESTUI_LID_SLOW_FILE ?? '';
const ONLY = process.env.TESTUI_KIT_RULES_ONLY ? new RegExp(process.env.TESTUI_KIT_RULES_ONLY) : undefined;
const HAKKA = 'whisper-large-v2-taiwanese-hakka-v1';
const TURBO = 'whisper-large-v3-turbo';
const TAIPEI = /台北|臺北|Taipei/i;
const LEAD = 3;

type Recognition = { model_id: string | null; status: number; segments: Record<string, number | null>[] | null; controlled: boolean };
type Calls = { asr: number; tts: number; recognitions: Recognition[] };
type Language = 'zh' | 'en' | 'hak' | 'auto';
type Case = {
	name: string;
	language: Language;
	parts: [number, Clip][];
	runs: ('on' | 'off')[];
	/** A caption that must appear (the last one for several utterances). */
	heard?: RegExp;
	/** How many recognitions the case must make (both runs unless `requestsOn`). */
	requests?: number;
	requestsOn?: number;
	models?: Partial<Record<'on' | 'off', string[]>>;
	barge?: boolean;
	lidTimeout?: boolean;
	lowConfidence?: boolean;
};

const steady = (noise: string, level: number): Case => ({
	// 2 s quiet, the noise for 12 s, 5 s quiet, then Mandarin at -45 dBFS on the same microphone track.
	name: `steady-${noise}@${level}-then-zh@-45`,
	language: 'zh',
	parts: [[2, { name: noise, level, seconds: 12 }], [19, { name: 'zh', level: -45 }]],
	runs: ['on', 'off'],
	heard: TAIPEI,
	requestsOn: 1
});

const CASES: Case[] = [
	steady('musan13', -40),
	steady('musan06', -30),
	{ name: 'soft-zh@-45-on-joining', language: 'zh', parts: [[LEAD, { name: 'zh', level: -45 }]], runs: ['on'], heard: TAIPEI, requests: 1 },
	// 停 14 s after the question: its reply (about 20 s) is playing.
	{ name: 'barge-stop', language: 'zh', parts: [[LEAD, { name: 'zh' }], [LEAD + 14, { name: 'stop' }]], runs: ['on'], heard: /停/, barge: true },
	{ name: 'manual-en', language: 'en', parts: [[LEAD, { name: 'en' }]], runs: ['on'], heard: TAIPEI, requests: 1, models: { on: [TURBO] } },
	{ name: 'manual-hak', language: 'hak', parts: [[LEAD, { name: 'hak' }]], runs: ['on'], heard: /\S/, requests: 1, models: { on: [HAKKA] } },
	{ name: 'auto-zh', language: 'auto', parts: [[LEAD, { name: 'zh' }]], runs: ['on'], heard: TAIPEI, requests: 1, models: { on: [TURBO] } },
	{ name: 'auto-en', language: 'auto', parts: [[LEAD, { name: 'en' }]], runs: ['on'], heard: TAIPEI, requests: 1, models: { on: [TURBO] } },
	{ name: 'auto-hak', language: 'auto', parts: [[LEAD, { name: 'hak' }]], runs: ['on'], heard: /\S/, requests: 1, models: { on: [HAKKA] } },
	// Hakka identified, then the next Hakka utterance's identification times out (the double).
	{
		name: 'auto-hak-then-identification-timeout',
		language: 'auto',
		parts: [[LEAD, { name: 'hak' }], [LEAD + 25, { name: 'hak' }]],
		runs: ['on', 'off'],
		requests: 2,
		models: { on: [HAKKA, HAKKA], off: [HAKKA, TURBO] },
		lidTimeout: true
	},
	// A real Mandarin recognition whose answer says every segment is unsure (a controlled response).
	{ name: 'low-confidence-zh', language: 'zh', parts: [[LEAD, { name: 'zh' }]], runs: ['on', 'off'], requests: 1, lowConfidence: true }
];

type Seen = { heard: string[]; replies: number; interrupted: boolean };
const results: (Seen & { name: string; requests: number; recognitions: Recognition[]; tts: number })[] = [];

async function calls(): Promise<Calls> {
	return (await fetch(`${RELAY}/__e2e/calls`)).json();
}

async function control(path: string, body: unknown) {
	const response = await fetch(`${RELAY}${path}`, { method: 'POST', body: JSON.stringify(body) });
	expect(response.ok, `relay ${path}`).toBe(true);
}

/** Watch the page for `ms`: every caption of what the user said, how many replies showed, and whether one was interrupted. */
async function watch(page: Page, ms: number, seen: Seen, until?: () => boolean) {
	const heard = new Set(seen.heard);
	const end = Date.now() + ms;
	while (Date.now() < end) {
		const now = await page.evaluate(() => ({
			captions: [...document.querySelectorAll('[data-testid="caption-heard"], [data-testid="live-user"][data-origin="voice"]')].map((el) => el.textContent?.trim() ?? ''),
			replies: document.querySelectorAll('[data-testid="live-reply"], [data-testid="caption-speaking"]').length,
			interrupted: document.querySelector('[data-testid="voice-panel"]')?.getAttribute('data-interrupted') ?? '0'
		}));
		for (const caption of now.captions) if (caption) heard.add(caption);
		seen.replies = Math.max(seen.replies, now.replies);
		seen.interrupted ||= now.interrupted !== '0';
		seen.heard = [...heard];
		if (until?.()) break;
		await page.waitForTimeout(250);
	}
}

function slowIdentification(on: boolean) {
	writeFileSync(LID_SLOW_FILE, on ? 'slow' : '');
}

test.describe.configure({ mode: 'serial' });
test.setTimeout(240_000);

test.beforeAll(() => {
	expect(RELAY, 'TESTUI_GOHAKKA_RELAY').not.toBe('');
	expect(LID_SLOW_FILE, 'TESTUI_LID_SLOW_FILE (run.sh sets it)').not.toBe('');
	slowIdentification(false);
	if (EXPECT !== 'on') return;
	// `on` needs a client that reports the microphone raw; with an older one the noise cases would fail late and unclearly.
	const version = (createRequire(import.meta.url)('@aihakkalab/agent-client/package.json') as { version: string }).version;
	const [major, minor] = version.split('.').map(Number);
	expect(major > 0 || minor >= 2, `TESTUI_KIT_RULES_EXPECT=on needs @aihakkalab/agent-client 0.2.0 or later, this app has ${version} (see testui/README.md)`).toBe(true);
});

for (const item of CASES.filter((c) => c.runs.includes(EXPECT) && (!ONLY || ONLY.test(c.name)))) {
	test(`${EXPECT}: ${item.name}`, async ({ baseURL }) => {
		const { path, playing } = recording(`kit-rules-${LABEL}-${item.name}`, item.parts);
		const browser = await chromium.launch({
			args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', `--use-file-for-fake-audio-capture=${path}%noloop`, '--autoplay-policy=no-user-gesture-required']
		});
		try {
			const context = await browser.newContext({ baseURL, permissions: ['microphone'], viewport: { width: 1440, height: 900 } });
			const page = await context.newPage();
			await newSession(page, `kit-${item.name.replace(/[^a-z0-9]/gi, '')}-${Date.now()}`);
			if (item.language !== 'zh') await page.getByTestId(`voice-language-${item.language}`).click();
			if (item.lowConfidence) await control('/__e2e/confidence', { count: 1, scores: { no_speech_prob: 0.95, avg_logprob: -3.0 } });
			const before = await calls();
			await page.getByTestId('voice-start').click();
			await expect(phase(page)).toHaveAttribute('data-phase', 'listening', { timeout: 90_000 });
			const seen: Seen = { heard: [], replies: 0, interrupted: false };
			if (item.lidTimeout) {
				// The first utterance is identified for real; once it is captioned, the next identification times out.
				await watch(page, (LEAD + 20) * 1000, seen, () => seen.heard.length > 0);
				slowIdentification(true);
			}
			try {
				await watch(page, (playing + 15) * 1000, seen);
			} finally {
				if (item.lidTimeout) slowIdentification(false);
			}
			const after = await calls();
			const recognitions = after.recognitions.slice(before.recognitions.length);
			const result = { name: item.name, requests: after.asr - before.asr, recognitions, tts: after.tts - before.tts, ...seen };
			results.push(result);
			await page.getByTestId('voice-stop').click().catch(() => {});

			const requests = EXPECT === 'on' && item.requestsOn !== undefined ? item.requestsOn : item.requests;
			if (requests !== undefined) expect(result.requests, `${item.name}: recognition requests`).toBe(requests);
			if (item.heard) expect(result.heard.join(' | '), `${item.name}: recognised`).toMatch(item.heard);
			const models = item.models?.[EXPECT];
			if (models) expect(recognitions.map((r) => r.model_id), `${item.name}: models`).toEqual(models);
			if (item.barge) expect(result.interrupted, '停 interrupts the playing reply').toBe(true);
			if (item.lowConfidence) {
				expect(recognitions.map((r) => r.controlled), 'the answer was the controlled one').toEqual([true]);
				if (EXPECT === 'on') {
					expect(result.heard, 'a low-confidence utterance shows no caption').toEqual([]);
					expect(result.replies, 'and gets no reply').toBe(0);
				} else {
					expect(result.heard.join(' | '), 'off: the same answer is kept').toMatch(TAIPEI);
					expect(result.replies, 'off: and answered').toBeGreaterThan(0);
				}
			}
		} finally {
			await browser.close();
		}
	});
}

test.afterAll(() => {
	const dir = join(import.meta.dirname, '../test-results/kit-rules');
	mkdirSync(dir, { recursive: true });
	writeFileSync(join(dir, `${LABEL}.json`), JSON.stringify({ label: LABEL, expect: EXPECT, results }, null, 2));
});
