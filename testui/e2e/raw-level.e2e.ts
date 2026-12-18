/**
 * Raw level (#46) through the product's voice path: the test front end in Chromium with a fake microphone, the real
 * voice worker as deployed (e2e/run.sh, TESTUI_E2E_RAW_LEVEL=1), real gohakka-infra recognition behind the counting
 * relay. Each clip gets its own browser, session and room, so every recognition request the relay counts belongs
 * to that clip.
 *
 * TESTUI_RAW_LEVEL_EXPECT says what the run must show:
 * - `raw`: the worker has HAKKAGPT_VOICE_RAW_LEVEL on and the page's @aihakkalab/agent-client follows the
 *   announcement (0.2.0 or later): whispers at -64 dBFS and noise at -55 dBFS reach no recognition and show no
 *   text; speech at its own level and at -40 dBFS is recognised; 停 over a reply interrupts it.
 * - `before`: any other combination (raw level off, a client that never reports, a worker before #46): only the
 *   speech must be recognised; what whispers and noise do is recorded for comparison between runs.
 * TESTUI_RAW_LEVEL_SET `gate` runs only the whispers, the noise and one Mandarin question; `full` (default) adds
 * 停 over a reply, English and Hakka, and Mandarin at -40 dBFS.
 * Every clip's result goes to test-results/raw-level/<TESTUI_RAW_LEVEL_LABEL>.json.
 */
import { chromium, expect, test, type Page } from '@playwright/test';
import { mkdirSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join } from 'node:path';
import { type Clip, recording } from './raw-level-clips';
import { newSession, phase, relayCalls } from './voice-helpers';

const EXPECT = process.env.TESTUI_RAW_LEVEL_EXPECT === 'raw' ? 'raw' : 'before';
const SET = process.env.TESTUI_RAW_LEVEL_SET === 'gate' ? 'gate' : 'full';
const LABEL = process.env.TESTUI_RAW_LEVEL_LABEL ?? `${EXPECT}-${Date.now()}`;
const LEAD = 3;

type Case = {
	name: string;
	kind: 'quiet' | 'speech' | 'barge';
	language: 'zh' | 'en' | 'hak';
	parts: [number, Clip][];
	heard?: RegExp;
};

const quiet = (name: string, clip: Clip, language: Case['language'] = 'zh'): Case => ({ name, kind: 'quiet', language, parts: [[LEAD, clip]] });
const TAIPEI = /台北|臺北|Taipei/i;

const CASES: Case[] = [
	quiet('whisper-zh@-64', { name: 'zh', level: -64 }),
	quiet('whisper-en@-64', { name: 'en', level: -64 }),
	quiet('whisper-hak@-64', { name: 'hak', level: -64 }),
	quiet('noise-tv@-55', { name: 'tv', level: -55 }),
	quiet('noise-white@-55', { name: 'white', level: -55 }),
	quiet('noise-fan@-55', { name: 'fan', level: -55 }),
	quiet('noise-chords@-55', { name: 'chords', level: -55 }),
	quiet('noise-keyboard@-55', { name: 'keyboard', level: -55 }),
	quiet('noise-knock@-55', { name: 'knock', level: -55 }),
	{ name: 'speech-zh', kind: 'speech', language: 'zh', parts: [[LEAD, { name: 'zh' }]], heard: TAIPEI },
	...(SET === 'full'
		? ([
				{ name: 'speech-zh@-40', kind: 'speech', language: 'zh', parts: [[LEAD, { name: 'zh', level: -40 }]], heard: TAIPEI },
				{ name: 'speech-en', kind: 'speech', language: 'en', parts: [[LEAD, { name: 'en' }]], heard: TAIPEI },
				{ name: 'speech-hak', kind: 'speech', language: 'hak', parts: [[LEAD, { name: 'hak' }]], heard: /\S/ },
				// 停 14 s after the question: its reply (about 20 s) is playing.
				{ name: 'barge-stop', kind: 'barge', language: 'zh', parts: [[LEAD, { name: 'zh' }], [LEAD + 14, { name: 'stop' }]], heard: /停/ }
			] satisfies Case[])
		: [])
];

type Result = { name: string; language: string; requests: number; heard: string[]; hearing: boolean; interrupted: boolean };
const results: Result[] = [];

/** Watch the page for `ms` (or until a caption matches `until`): every caption of what the user said, and whether speech was detected. */
async function watch(page: Page, ms: number, until?: RegExp) {
	const heard = new Set<string>();
	let hearing = false;
	const end = Date.now() + ms;
	while (Date.now() < end) {
		const seen = await page.evaluate(() => ({
			captions: [...document.querySelectorAll('[data-testid="caption-heard"], [data-testid="live-user"][data-origin="voice"]')].map((el) => el.textContent?.trim() ?? ''),
			phase: document.querySelector('[data-testid="voice-panel"]')?.getAttribute('data-phase') ?? ''
		}));
		for (const caption of seen.captions) if (caption) heard.add(caption);
		hearing ||= /hearing|recognizing/.test(seen.phase);
		if (until && [...heard].some((caption) => until.test(caption))) break;
		await page.waitForTimeout(250);
	}
	return { heard: [...heard], hearing };
}

/** `raw` needs a client that follows the announcement; with an older one every quiet clip would fail late and unclearly. */
function clientVersion(): string {
	const require = createRequire(import.meta.url);
	return (require('@aihakkalab/agent-client/package.json') as { version: string }).version;
}

test.beforeAll(() => {
	if (EXPECT !== 'raw') return;
	const [major, minor] = clientVersion().split('.').map(Number);
	expect(major > 0 || minor >= 2, `TESTUI_RAW_LEVEL_EXPECT=raw needs @aihakkalab/agent-client 0.2.0 or later, this app has ${clientVersion()} (see testui/README.md)`).toBe(true);
});

test.describe.configure({ mode: 'serial' });
test.setTimeout(180_000);

for (const item of CASES) {
	test(`${EXPECT}: ${item.name}`, async ({ baseURL }) => {
		const { path, playing } = recording(`${LABEL}-${item.name}`, item.parts);
		const browser = await chromium.launch({
			args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', `--use-file-for-fake-audio-capture=${path}%noloop`, '--autoplay-policy=no-user-gesture-required']
		});
		try {
			const context = await browser.newContext({ baseURL, permissions: ['microphone'], viewport: { width: 1440, height: 900 } });
			const page = await context.newPage();
			await newSession(page, `raw-${item.name.replace(/[^a-z0-9]/gi, '')}-${Date.now()}`);
			if (item.language !== 'zh') await page.getByTestId(`voice-language-${item.language}`).click();
			const before = (await relayCalls()).asr;
			await page.getByTestId('voice-start').click();
			await expect(phase(page)).toHaveAttribute('data-phase', 'listening', { timeout: 90_000 });
			// Until the recording has played and recognition had time to answer (or, for speech, the caption came).
			const watched = await watch(page, (playing + 15) * 1000, item.kind === 'speech' ? item.heard : undefined);
			const interruptions = await phase(page).getAttribute('data-interrupted');
			const interrupted = interruptions !== null && interruptions !== '0';
			const result = { name: item.name, language: item.language, requests: (await relayCalls()).asr - before, ...watched, interrupted };
			results.push(result);
			await page.getByTestId('voice-stop').click().catch(() => {});

			if (item.kind === 'quiet' && EXPECT === 'raw') {
				expect(result.requests, `${item.name}: recognition requests`).toBe(0);
				expect(result.heard, `${item.name}: text shown`).toEqual([]);
			}
			if (item.kind !== 'quiet') {
				expect(result.requests, `${item.name}: recognition requests`).toBeGreaterThan(0);
				expect(result.heard.join(' | '), `${item.name}: recognised`).toMatch(item.heard!);
			}
			if (item.kind === 'barge') expect(result.interrupted, '停 interrupts the playing reply').toBe(true);
		} finally {
			await browser.close();
		}
	});
}

test.afterAll(() => {
	const dir = join(import.meta.dirname, '../test-results/raw-level');
	mkdirSync(dir, { recursive: true });
	writeFileSync(join(dir, `${LABEL}.json`), JSON.stringify({ label: LABEL, expect: EXPECT, set: SET, results }, null, 2));
});
