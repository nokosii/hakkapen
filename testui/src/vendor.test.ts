/**
 * The client package comes from a tarball in vendor/ (#36). bun does not check a local tarball against the
 * integrity in bun.lock, so this does: the lock must name the vendored file and its SHA-512.
 */
import { expect, test } from 'bun:test';
import { createHash } from 'node:crypto';
import { readdirSync, readFileSync } from 'node:fs';

const root = new URL('..', import.meta.url).pathname;

test('bun.lock holds the SHA-512 of the one vendored agent-client tarball', () => {
	const tarballs = readdirSync(root + 'vendor').filter((name) => name.startsWith('aihakkalab-agent-client-'));
	expect(tarballs).toHaveLength(1);
	const manifest = JSON.parse(readFileSync(root + 'package.json', 'utf8'));
	expect(manifest.dependencies['@aihakkalab/agent-client']).toBe(`file:vendor/${tarballs[0]}`);
	const lock = readFileSync(root + 'bun.lock', 'utf8');
	const entry = lock.split('\n').find((line) => line.includes(`"@aihakkalab/agent-client@vendor/${tarballs[0]}"`));
	expect(entry).toBeDefined();
	const integrity = `sha512-${createHash('sha512').update(readFileSync(root + 'vendor/' + tarballs[0])).digest('base64')}`;
	expect(entry).toContain(`"${integrity}"`);
});
