/**
 * Clips for the raw-level run (raw-level.e2e.ts, #46): real speech and noise scaled so the loudest 32 ms window
 * (512 samples at 16 kHz, RMS) is at a given dBFS, the same measure as the voice worker's speech gate.
 * Speech comes from the repository's fixtures; noise is the repository's recorded noise or made here from a fixed
 * seed (white noise, a fan, chords, a distant television made from the English question).
 */
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

const HERE = import.meta.dirname;
const RATE = 16000;
const FIXTURES = join(HERE, '../../voice/tests/e2e/fixtures');
/** Steady MUSAN noises of the Morari-work#524 bench set (kit-rules run, #47); not in this repository. */
function noise(file: string): Float64Array {
	const dir = process.env.TESTUI_NOISE_DIR;
	if (!dir) throw new Error('TESTUI_NOISE_DIR must name the directory holding the bench noises (testui/README.md)');
	return samples(join(dir, file));
}
const WINDOW = 512;

function samples(path: string): Float64Array {
	const file = readFileSync(path);
	let at = 12;
	while (at < file.length) {
		const id = file.toString('ascii', at, at + 4);
		const size = file.readUInt32LE(at + 4);
		if (id === 'data') {
			const out = new Float64Array(size / 2);
			for (let i = 0; i < out.length; i += 1) out[i] = file.readInt16LE(at + 8 + 2 * i);
			return out;
		}
		at += 8 + size + (size % 2);
	}
	throw new Error(`no data chunk in ${path}`);
}

/** dBFS of the loudest 32 ms window. */
export function loudest(s: Float64Array): number {
	let best = 0;
	for (let start = 0; start + WINDOW <= s.length; start += WINDOW) {
		let sum = 0;
		for (let i = start; i < start + WINDOW; i += 1) sum += (s[i] / 32768) ** 2;
		best = Math.max(best, Math.sqrt(sum / WINDOW));
	}
	return best > 0 ? 20 * Math.log10(best) : -Infinity;
}

function at(s: Float64Array, dbfs: number): Float64Array {
	const gain = 10 ** ((dbfs - loudest(s)) / 20);
	return s.map((v) => v * gain);
}

/** A seeded PRNG (mulberry32) and Gaussian noise from it. */
function gaussian(seed: number, n: number): Float64Array {
	let state = seed >>> 0;
	const next = () => {
		state = (state + 0x6d2b79f5) >>> 0;
		let t = state;
		t = Math.imul(t ^ (t >>> 15), t | 1);
		t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
		return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
	};
	const out = new Float64Array(n);
	for (let i = 0; i < n; i += 1) out[i] = Math.sqrt(-2 * Math.log(next() + 1e-12)) * Math.cos(2 * Math.PI * next()) * 1000;
	return out;
}

function lowPass(s: Float64Array, cutoffHz: number): Float64Array {
	const alpha = 1 - Math.exp((-2 * Math.PI * cutoffHz) / RATE);
	const out = new Float64Array(s.length);
	let y = 0;
	for (let i = 0; i < s.length; i += 1) out[i] = y += alpha * (s[i] - y);
	return out;
}

/** A room's echo: two feedback combs, as heard from another room. */
function smear(s: Float64Array): Float64Array {
	const out = new Float64Array(s.length + RATE);
	out.set(s);
	for (const [ms, gain] of [[37, 0.55], [53, 0.45]]) {
		const delay = Math.round((ms / 1000) * RATE);
		for (let i = delay; i < out.length; i += 1) out[i] += gain * out[i - delay];
	}
	return out;
}

const SOURCES: Record<string, () => Float64Array> = {
	zh: () => samples(join(FIXTURES, 'zh.wav')),
	en: () => samples(join(FIXTURES, 'en.wav')),
	hak: () => samples(join(FIXTURES, 'hak.wav')),
	stop: () => samples(join(HERE, 'clips/stop.wav')),
	keyboard: () => samples(join(FIXTURES, 'gate/keyboard.wav')),
	knock: () => samples(join(FIXTURES, 'gate/knock.wav')),
	white: () => gaussian(5, 3 * RATE),
	fan: () => {
		const hum = Float64Array.from({ length: 4 * RATE }, (_, i) => 300 * Math.sin((2 * Math.PI * 60 * i) / RATE));
		return lowPass(gaussian(7, 4 * RATE), 400).map((v, i) => v * 4 + hum[i]);
	},
	chords: () =>
		Float64Array.from({ length: 4 * RATE }, (_, i) => {
			const t = i / RATE;
			const notes = t % 2 < 1 ? [220, 277.18, 329.63] : [196, 246.94, 293.66];
			const envelope = Math.exp(-3 * (t % 1));
			return notes.reduce((sum, f) => sum + Math.sin(2 * Math.PI * f * t), 0) * 1000 * envelope;
		}),
	/** The English question low-passed and smeared, as a television in another room. */
	tv: () => smear(lowPass(samples(join(FIXTURES, 'en.wav')), 900)),
	musan06: () => noise('h-musan06.wav'),
	musan13: () => noise('h-musan13.wav')
};

/** `seconds`: the clip repeated to this length (a steady noise). */
export type Clip = { name: string; level?: number; seconds?: number };

function looped(s: Float64Array, seconds: number): Float64Array {
	const out = new Float64Array(Math.round(seconds * RATE));
	for (let i = 0; i < out.length; i += 1) out[i] = s[i % s.length];
	return out;
}

/** `name` at `level` dBFS (or its own level), in a fake-microphone recording: `parts` start at their seconds. */
/** Returns the file and how long its clips play (the silence after them, `tail` seconds, is not counted). */
export function recording(label: string, parts: [number, Clip][], tail = 25): { path: string; playing: number } {
	const scaled = parts.map(([second, clip]) => {
		const source = SOURCES[clip.name]();
		const s = clip.seconds === undefined ? source : looped(source, clip.seconds);
		return [second, clip.level === undefined ? s : at(s, clip.level)] as const;
	});
	const seconds = Math.ceil(Math.max(...scaled.map(([second, s]) => second + s.length / RATE)) + tail);
	const data = Buffer.alloc(seconds * RATE * 2);
	for (const [second, s] of scaled) {
		const offset = Math.round(second * RATE);
		for (let i = 0; i < s.length && offset + i < seconds * RATE; i += 1) {
			data.writeInt16LE(Math.max(-32768, Math.min(32767, Math.round(s[i]))), 2 * (offset + i));
		}
	}
	const header = Buffer.alloc(44);
	header.write('RIFF', 0);
	header.writeUInt32LE(36 + data.length, 4);
	header.write('WAVEfmt ', 8);
	header.writeUInt32LE(16, 16);
	header.writeUInt16LE(1, 20);
	header.writeUInt16LE(1, 22);
	header.writeUInt32LE(RATE, 24);
	header.writeUInt32LE(RATE * 2, 28);
	header.writeUInt16LE(2, 32);
	header.writeUInt16LE(16, 34);
	header.write('data', 36);
	header.writeUInt32LE(data.length, 40);
	const dir = join(HERE, '../test-results/raw-level-clips');
	mkdirSync(dir, { recursive: true });
	const path = join(dir, `${label}.wav`);
	writeFileSync(path, Buffer.concat([header, data]));
	return { path, playing: seconds - tail };
}
