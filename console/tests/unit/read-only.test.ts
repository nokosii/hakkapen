/**
 * The compiled console source has one way to reach a server (the read API
 * module, three fixed GETs) and no way to write, execute, stream, hold a
 * credential or store preferences. This scans every compiled source file,
 * adopted or local.
 */
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';

import { describe, expect, it } from 'vitest';

const SRC = join(__dirname, '../../src');

function walk(dir: string): string[] {
	return readdirSync(dir).flatMap((name) => {
		const path = join(dir, name);
		return statSync(path).isDirectory() ? walk(path) : [path];
	});
}

const files = walk(SRC).filter((path) => /\.tsx?$/.test(path) && !path.endsWith('.d.ts'))
	.map((path) => ({ rel: relative(SRC, path), text: readFileSync(path, 'utf8') }));
const using = (pattern: RegExp) => files.filter((file) => pattern.test(file.text)).map((file) => file.rel).sort();

describe('read-only console source', () => {
	it('reaches the network only through the read API module', () => {
		expect(using(/\bfetch\(/)).toEqual(['console/api.ts']);
		expect(using(/\b(EventSource|WebSocket|XMLHttpRequest|sendBeacon|ReadableStream)\b/)).toEqual([]);
	});

	it('sends no write method: its only request method is GET', () => {
		expect(using(/method:\s*['"`](?!GET['"`])/)).toEqual([]);
		expect(using(/['"`](PUT|PATCH|DELETE)['"`]/)).toEqual([]);
	});

	it('compiles none of the official write, live or removed-page modules', () => {
		expect(using(/from '@\/(api\/(?!types)|hooks\/use(?!-mobile)|context\/|pages\/(?!chat)|lib\/(api-error|query-client))/)).toEqual([]);
		expect(using(/@tanstack\/react-query|react-router|onborda|sonner/)).toEqual([]);
	});

	it('stores nothing and holds no credential: the console server holds the administrator key', () => {
		expect(using(/\b(localStorage|sessionStorage)\b/)).toEqual([]);
		expect(using(/\bAuthorization\b|\bBearer\b|hkg_|hkt_/)).toEqual([]);
		expect(using(/document\.cookie|indexedDB/)).toEqual([]);
	});
});

describe('no cut-off text', () => {
	it('the session list, header and user picker wrap instead of truncating (fonts differ between browsers)', () => {
		for (const rel of ['pages/chat/index.tsx', 'pages/chat/ChatViewport.tsx', 'console/OwnerSelect.tsx']) {
			const file = files.find((f) => f.rel === rel)!;
			expect(file.text.match(/className="[^"]*\btruncate\b[^"]*"/g) ?? [], rel).toEqual([]);
		}
	});
});
