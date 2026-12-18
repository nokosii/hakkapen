/**
 * Record upstream original hashes and regenerate saved diffs for patched files.
 * Review every resulting diff: the contract checker validates content rules
 * independently, so regenerating here never turns a new style into upstream.
 */
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { createTwoFilesPatch } from 'diff';

import { type Manifest, originalPath, sha256 } from './console-contract';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const manifestPath = join(root, 'upstream/manifest.json');
const manifest = JSON.parse(readFileSync(manifestPath, 'utf8')) as Manifest;
manifest.source.licenseSha256 = sha256(readFileSync(join(root, manifest.source.license)));
for (const entry of manifest.files) {
	const original = readFileSync(originalPath(root, entry), 'utf8');
	entry.sha256 = sha256(original);
	if (entry.status !== 'patched') {
		delete entry.patch;
		continue;
	}
	entry.patch = `upstream/patches/${entry.local}.diff`;
	const local = readFileSync(join(root, entry.local!), 'utf8');
	mkdirSync(dirname(join(root, entry.patch)), { recursive: true });
	writeFileSync(join(root, entry.patch),
		createTwoFilesPatch(`a/${entry.upstream}`, `b/console/${entry.local}`, original, local, entry.upstream, entry.local!));
}
writeFileSync(manifestPath, JSON.stringify(manifest, null, '\t') + '\n');
console.log(`Recorded ${manifest.files.length} upstream files.`);
