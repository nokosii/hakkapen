import { execFileSync } from 'node:child_process';
import { cpSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, relative } from 'node:path';

import { createTwoFilesPatch } from 'diff';
import { afterEach, describe, expect, it } from 'vitest';

import { checkConsoleContract, type Manifest, originalPath } from '../../scripts/console-contract';

const ROOT = join(__dirname, '../..');
const copies: string[] = [];

function copy(): string {
	const dir = mkdtempSync(join(tmpdir(), 'console-contract-'));
	copies.push(dir);
	cpSync(ROOT, dir, {
		recursive: true,
		filter: (src) => !/\/(node_modules|build|tests|\.env[^/]*)(\/|$)/.test(src.slice(ROOT.length)),
	});
	return dir;
}

const edit = (dir: string, rel: string, fn: (text: string) => string) =>
	writeFileSync(join(dir, rel), fn(readFileSync(join(dir, rel), 'utf8')));

/** Change a patched upstream file and record the change as its saved diff. */
function repatch(dir: string, rel: string, fn: (text: string) => string) {
	edit(dir, rel, fn);
	const manifest = JSON.parse(readFileSync(join(dir, 'upstream/manifest.json'), 'utf8')) as Manifest;
	const entry = manifest.files.find((f) => f.local === rel)!;
	if (entry.status !== 'patched') {
		entry.status = 'patched';
		entry.patch = `upstream/patches/${rel}.diff`;
		writeFileSync(join(dir, 'upstream/manifest.json'), JSON.stringify(manifest));
	}
	const original = readFileSync(originalPath(dir, entry), 'utf8');
	writeFileSync(join(dir, entry.patch!), createTwoFilesPatch('a', 'b', original, readFileSync(join(dir, rel), 'utf8')));
}

const LOCAL = 'src/console/ConsoleApp.tsx';

afterEach(() => {
	for (const dir of copies.splice(0)) rmSync(dir, { recursive: true, force: true });
});

describe('console style and provenance contract', () => {
	it('passes for the committed console', () => {
		expect(checkConsoleContract(copy())).toEqual([]);
	});

	it('rejects a class token that upstream never used', () => {
		const dir = copy();
		edit(dir, LOCAL, (t) => t.replace('"flex h-svh w-full items-center justify-center p-4"', '"flex h-svh w-full items-center justify-center p-4 bg-pink-500"'));
		expect(checkConsoleContract(dir).join('\n')).toMatch(/"bg-pink-500" is not in the upstream token set/);
	});

	it('rejects an upstream arbitrary value reused in a local file', () => {
		const dir = copy();
		edit(dir, LOCAL, (t) => t.replace('"flex h-svh w-full items-center justify-center p-4"', '"flex h-svh w-full items-center justify-center p-4 rounded-[22px]"'));
		expect(checkConsoleContract(dir).join('\n')).toMatch(/arbitrary value "rounded-\[22px\]"/);
	});

	it('rejects inline styles, runtime style writes and unresolvable classes locally', () => {
		const dir = copy();
		edit(dir, LOCAL, (t) => t
			.replace('<Empty>', '<Empty style={{ color: "red" }}>')
			.replace('function ConsoleShell() {', 'function ConsoleShell() {\n\tdocument.body.style.color = "red";\n\tconst dynamic = "p-2";\n\tvoid (<div className={dynamic} />);'));
		const errors = checkConsoleContract(dir).join('\n');
		expect(errors).toMatch(/inline style\/HTML injection/);
		expect(errors).toMatch(/document\.body\.style|inline style/);
		expect(errors).toMatch(/cannot be resolved to a finite token set/);
	});

	it('rejects new CSS files, unregistered style imports and media elements', () => {
		const dir = copy();
		writeFileSync(join(dir, 'src/console/extra.css'), '.x { color: red; }\n');
		edit(dir, LOCAL, (t) => `import './extra.css';\n${t}`.replace('</EmptyHeader>', '</EmptyHeader>\n\t\t\t\t<img src="x" />'));
		const errors = checkConsoleContract(dir).join('\n');
		expect(errors).toMatch(/src\/console\/extra\.css: only TypeScript may be added locally/);
		expect(errors).toMatch(/unregistered style import \.\/extra\.css/);
		expect(errors).toMatch(/<img> is not allowed in local files/);
	});

	it('rejects drift from an unmodified upstream file and a tampered original', () => {
		const dir = copy();
		edit(dir, 'src/components/ui/button.tsx', (t) => t.replace('rounded-lg border', 'rounded-full border'));
		edit(dir, 'upstream/original/src/lib/utils.ts', (t) => `${t}\n`);
		const errors = checkConsoleContract(dir).join('\n');
		expect(errors).toMatch(/button\.tsx: differs from the pinned upstream original/);
		expect(errors).toMatch(/src\/lib\/utils\.ts: original does not match recorded sha256/);
	});

	it('rejects an edit to a patched file that is not its saved diff', () => {
		const dir = copy();
		edit(dir, 'src/components/chat/ASMessageBubble.tsx', (t) => t.replace('text-muted-foreground', 'text-foreground'));
		expect(checkConsoleContract(dir).join('\n')).toMatch(/ASMessageBubble\.tsx: is not the saved original plus its saved diff/);
	});

	it('rejects a patch that adds or moves an arbitrary value or inline style', () => {
		const dir = copy();
		repatch(dir, 'src/components/chat/ASMessageBubble.tsx', (t) => t
			.replace("'group w-full flex items-center gap-2 text-left text-sm text-muted-foreground cursor-pointer',",
				"'group w-full flex items-center gap-2 text-left text-sm text-muted-foreground cursor-pointer w-[calc(100%-1rem)]',")
			.replace('<Bubble key={index}', '<Bubble style={{ padding: 3 }} key={index}'));
		const errors = checkConsoleContract(dir).join('\n');
		expect(errors).toMatch(/arbitrary value moved or added by patch .*w-\[calc\(100%-1rem\)\]/);
		expect(errors).toMatch(/inline style added or moved by patch/);
	});

	it('rejects a patch that adds an unresolvable class expression to an upstream file', () => {
		const dir = copy();
		repatch(dir, 'src/components/chat/ASMessageBubble.tsx', (t) => t
			.replace('<Bubble key={index}', '<Bubble className={window.name} key={index}'));
		expect(checkConsoleContract(dir).join('\n')).toMatch(/patch adds a class expression that cannot be resolved .*window\.name/);
	});

	it('rejects a CSS patch that adds a value or an unregistered directive', () => {
		const dir = copy();
		repatch(dir, 'src/index.css', (t) => t.replace("@import 'tw-animate-css';", "@import 'tw-animate-css';\n@import 'https://example.com/x.css';\n.x { color: red; }"));
		const errors = checkConsoleContract(dir).join('\n');
		expect(errors).toMatch(/a CSS patch may only delete upstream lines/);
		expect(errors).toMatch(/unregistered style directive @import 'https:\/\/example\.com\/x\.css';/);
	});

	it('accepts a purely functional patch that deletes an upstream control', () => {
		const dir = copy();
		repatch(dir, 'src/components/chat/ASMessageBubble.tsx', (t) =>
			t.replace('\t\t\t\t\t\t{plainText && <CopyButton text={plainText} />}\n', ''));
		expect(checkConsoleContract(dir)).toEqual([]);
	});

	it('rejects floating dependency versions', () => {
		const dir = copy();
		edit(dir, 'package.json', (t) => t.replace('"tailwindcss": "4.3.0"', '"tailwindcss": "^4.3.0"'));
		const errors = checkConsoleContract(dir).join('\n');
		expect(errors).toMatch(/tailwindcss must be pinned exactly/);
		expect(errors).toMatch(/tailwindcss must be the official 4\.3\.0/);
	});
});

describe('adopted surface', () => {
	it('rejects SVG geometry and media in local files: no chart or player is adopted', () => {
		const dir = copy();
		edit(dir, LOCAL, (t) => t.replace('</EmptyHeader>', '</EmptyHeader>\n\t\t\t\t<svg><rect x={1} /></svg>\n\t\t\t\t<audio src="x" />'));
		const errors = checkConsoleContract(dir).join('\n');
		expect(errors).toMatch(/<svg> is only allowed in/);
		expect(errors).toMatch(/<audio> is not allowed in local files/);
	});

	it('records the AgentScope source and the Morari copy it came through', () => {
		const manifest = JSON.parse(readFileSync(join(ROOT, 'upstream/manifest.json'), 'utf8'));
		expect(manifest.source.commit).toBe('c7d8e31bfd0a2f85e67b6235bd44c09fce259106');
		expect(manifest.source.via.commit).toMatch(/^[0-9a-f]{40}$/);
		for (const entry of manifest.files) expect(entry.sha256).toMatch(/^[0-9a-f]{64}$/);
	});
});

describe('committed files', () => {
	it('tracks every adopted file and saved original in git, so a clean checkout builds', () => {
		const manifest = JSON.parse(readFileSync(join(ROOT, 'upstream/manifest.json'), 'utf8')) as Manifest;
		const paths = manifest.files.flatMap((entry) => [
			...(entry.local ? [entry.local] : []), relative(ROOT, originalPath(ROOT, entry)), ...(entry.patch ? [entry.patch] : []),
		]);
		const tracked = new Set(execFileSync('git', ['ls-files', '-z', '--', '.'], { cwd: ROOT, encoding: 'utf8' }).split('\0'));
		expect(paths.filter((path) => !tracked.has(path))).toEqual([]);
		// Nothing the build compiles may be hidden by an ignore rule (the root .gitignore ignores lib/).
		const ignored = execFileSync('git', ['ls-files', '-z', '--others', '--ignored', '--exclude-standard', '--', 'src', 'scripts', 'tests', 'upstream'],
			{ cwd: ROOT, encoding: 'utf8' }).split('\0').filter(Boolean);
		expect(ignored).toEqual([]);
	});
});
