/**
 * Writes a JSON value as YAML for reading. The text is never parsed back by
 * the console: the JSON that is copied comes from the same value, not from
 * this text. It still has to mean the same value to any YAML reader, so the
 * writer is conservative:
 *
 * - null, booleans and numbers are bare; every string that a YAML 1.1 or 1.2
 *   reader could take for another type (`"false"`, `"001"`, `"null"`, dates,
 *   anything not starting with a letter) is double-quoted;
 * - a multi-line string is a literal block with its lines untouched, and the
 *   header says how the text ends (`|-` no final line break, `|` one, `|+`
 *   more); a text a block cannot carry exactly is an escaped string instead;
 * - empty collections are `[]` and `{}`, distinct from null;
 * - a value that is not JSON (undefined, NaN, a function) throws, as does a
 *   key too long for a single-line YAML key, so the caller shows the original.
 */

/** Characters YAML does not allow unescaped anywhere, or that readers treat as line breaks. */
const UNSAFE = /[\u{0}-\u{8}\u{b}-\u{1f}\u{7f}-\u{9f}\u{2028}\u{2029}\u{feff}\u{fffe}\u{ffff}]|\p{Cs}/u;
const ESCAPED_BY_HAND = /[\u{7f}-\u{9f}\u{2028}\u{2029}\u{feff}\u{fffe}\u{ffff}]/gu;
/** Words a YAML 1.1 reader takes for null or a boolean. */
const RESERVED = new Set(['null', 'true', 'false', 'yes', 'no', 'on', 'off', 'y', 'n']);
/** YAML's limit for a key written on one line. */
const MAX_KEY = 1024;
const STEP = 2;

const quote = (value: string): string =>
	JSON.stringify(value).replace(ESCAPED_BY_HAND, (char) => `\\u${char.charCodeAt(0).toString(16).padStart(4, '0')}`);

/** Bare only when it starts with a letter and holds nothing a reader could take for syntax or another type. */
function plain(value: string): boolean {
	return /^[\p{L}_]/u.test(value) && !UNSAFE.test(value) && !/[\n\t]|: | #|[: ]$/.test(value) &&
		!RESERVED.has(value.toLowerCase());
}

const scalar = (value: string): string => (plain(value) ? value : quote(value));

/** A literal block carries the text exactly when it has visible content and nothing that needs an escape. */
const blockable = (value: string): boolean => value.includes('\n') && /\S/.test(value) && !UNSAFE.test(value);

/** The block header and its lines, indented under the key or item that owns it. */
function block(value: string, indent: number): string[] {
	const ending = /\n*$/.exec(value)![0].length;
	const body = (ending === 0 ? value : value.slice(0, -1)).split('\n');
	// Without the indentation mark a reader would measure it from a first line that is blank or indented.
	const mark = /^[ \n]/.test(value) ? String(STEP) : '';
	const pad = ' '.repeat(indent + STEP);
	return [`|${mark}${ending === 0 ? '-' : ending === 1 ? '' : '+'}`, ...body.map((line) => (line === '' ? '' : pad + line))];
}

/** A value that fits on its owner's line, or null when it needs lines of its own. */
function inline(value: unknown): string | null {
	if (value === null) return 'null';
	if (typeof value === 'boolean') return String(value);
	if (typeof value === 'number') {
		if (!Number.isFinite(value)) throw new TypeError('not a JSON number');
		// A YAML 1.1 reader takes an exponent without a decimal point (`1e+21`) for a string.
		return String(value).replace(/^(-?\d+)e/, '$1.0e');
	}
	if (typeof value === 'string') return blockable(value) ? null : scalar(value);
	if (typeof value !== 'object') throw new TypeError(`not a JSON value: ${typeof value}`);
	if (Array.isArray(value)) return value.length === 0 ? '[]' : null;
	return Object.keys(value).length === 0 ? '{}' : null;
}

/** The lines of one value after `head` (a key with its colon, or an item dash) at `indent`. */
function entry(head: string, value: unknown, indent: number, dash: boolean): string[] {
	const pad = ' '.repeat(indent);
	const short = inline(value);
	if (short !== null) return [`${pad}${head} ${short}`];
	if (typeof value === 'string') {
		const [header, ...body] = block(value, indent);
		return [`${pad}${head} ${header}`, ...body];
	}
	const nested = collection(value as object, indent + STEP);
	// An item's collection starts on the dash line; a key's collection starts below it.
	return dash ? [`${pad}${head} ${nested[0].slice(indent + STEP)}`, ...nested.slice(1)] : [`${pad}${head}`, ...nested];
}

function key(name: string): string {
	const written = scalar(name);
	// The limit applies to the key as written, quotes and escapes included.
	if (written.length > MAX_KEY) throw new RangeError('key too long for YAML');
	return `${written}:`;
}

/** A non-empty array or object as block lines at `indent`. */
function collection(value: object, indent: number): string[] {
	return Array.isArray(value)
		? value.flatMap((item) => entry('-', item, indent, true))
		: Object.entries(value).flatMap(([name, item]) => entry(key(name), item, indent, false));
}

/** YAML text for one JSON value, ending with a line break. */
export function toYaml(value: unknown): string {
	const short = inline(value);
	// A top-level text has no key or item to hang a block on.
	const lines = short !== null ? [short] : typeof value === 'string' ? [quote(value)] : collection(value as object, 0);
	return `${lines.join('\n')}\n`;
}
