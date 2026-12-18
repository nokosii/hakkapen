/**
 * What a raw-data view shows and copies for one stored value. The YAML is for
 * reading; the JSON to copy is written from the same value (the server's
 * projection as received), never from the YAML text. Free text stays as it
 * is, and a value that cannot be written as YAML is shown as its original
 * with a note, so one bad record does not take the page with it.
 */
import { text } from './text';
import { toYaml } from './yaml';

export interface RawText {
	/** What to read. */
	text: string;
	/** What 複製 JSON copies; null when there is nothing that can be copied. */
	json: string | null;
	/** Why the text is not YAML, when it is not. */
	note: string | null;
}

function json(value: unknown): string | null {
	try {
		return JSON.stringify(value, null, 2) ?? null;
	} catch {
		return null;
	}
}

export function rawText(value: unknown): RawText {
	if (value === undefined) return { text: text.noRecord, json: null, note: null };
	const copy = json(value);
	if (typeof value === 'string') return { text: value, json: copy, note: text.raw.freeText };
	try {
		return { text: toYaml(value), json: copy, note: null };
	} catch {
		return copy === null
			? { text: String(value), json: null, note: text.raw.unreadable }
			: { text: copy, json: copy, note: text.raw.malformed };
	}
}
