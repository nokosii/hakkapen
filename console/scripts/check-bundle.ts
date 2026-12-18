/**
 * The built console bundle reaches no server but its own three GET reads:
 * no stream, socket, beacon, write method, browser storage or credential.
 * Run after `vite build`; scans every built script, the libraries included.
 */
import { readdirSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const assets = join(root, 'build/assets');
const FORBIDDEN: Array<[string, RegExp]> = [
	['server-sent events', /\bEventSource\b/],
	['web socket', /\bWebSocket\b/],
	['XMLHttpRequest', /\bXMLHttpRequest\b/],
	['beacon', /\bsendBeacon\b/],
	['write method', /method\s*:\s*["'`](POST|PUT|PATCH|DELETE)["'`]/],
	['browser storage', /\b(localStorage|sessionStorage|indexedDB)\b/],
	['cookie', /document\.cookie/],
	['credential', /\bhkg_[A-Za-z0-9_-]{8,}|\bhkt_[A-Za-z0-9_-]{8,}/],
];
const scripts = readdirSync(assets).filter((name) => name.endsWith('.js'));
if (!scripts.length) {
	console.error('No built scripts: run `bun run build` first.');
	process.exit(1);
}
const errors = scripts.flatMap((name) => {
	const text = readFileSync(join(assets, name), 'utf8');
	return FORBIDDEN.filter(([, pattern]) => pattern.test(text)).map(([what]) => `${name}: ${what}`);
});
if (errors.length) {
	console.error(`Console bundle check failed:\n${errors.map((e) => `  - ${e}`).join('\n')}`);
	process.exit(1);
}
console.log(`Console bundle check passed (${scripts.length} scripts).`);
