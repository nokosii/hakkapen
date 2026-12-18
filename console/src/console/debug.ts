/**
 * Pure readers for the stored debug facts shown beside the official shell:
 * per-message usage and status, and original text beside what the user was shown.
 *
 * Every value is the stored one. Nothing missing is filled in: an absent
 * record is 無紀錄 (never 0), and a value the server withheld keeps its marker.
 * Usage is the one exception in how it is read, not in what is stored: a count
 * with nothing to show has no line at all (see `format.ts`).
 */
import { count, percent, stamp } from './format';
import { text } from './text';

export interface Row {
	label: string;
	value: string;
}

export interface FailurePair {
	label: string;
	original: string;
	display: string;
}

export type Item = Record<string, unknown>;

export const isRecord = (value: unknown): value is Item => typeof value === 'object' && value !== null && !Array.isArray(value);
const field = (value: unknown, key: string): unknown => (isRecord(value) ? value[key] : undefined);

/** One stored value as inert text: missing, empty, yes/no, or the value itself. */
export function fact(value: unknown): string {
	if (value === undefined) return text.noRecord;
	if (value === null) return text.none;
	if (typeof value === 'boolean') return value ? text.yes : text.no;
	if (typeof value === 'string') return value;
	if (typeof value === 'number') return String(value);
	return JSON.stringify(value, null, 2);
}

/**
 * Input, output, cache write and cache hit tokens, by the native usage field
 * names. A count that is missing, null or 0 has no row, and the hit ratio only
 * exists over a valid input count; a message with nothing to count has no rows.
 * The raw data keeps every stored value.
 */
export function usageRows(item: Item): Row[] {
	const usage = item.usage;
	const input = field(usage, 'input_tokens');
	const hit = field(usage, 'cache_input_tokens');
	const rows: Array<[string, string | null]> = [
		[text.usage.input, count(input)],
		[text.usage.output, count(field(usage, 'output_tokens'))],
		[text.usage.cacheWrite, count(field(usage, 'cache_creation_input_tokens'))],
		[text.usage.cacheHit, count(hit)],
		[text.usage.cacheRatio, percent(hit, input)],
	];
	return rows.flatMap(([label, value]) => (value === null ? [] : [{ label, value }]));
}

/** A stored value, or 無紀錄 when it was never stored. */
export const stored = (value: unknown): string => (value === undefined || value === null ? text.noRecord : fact(value));

/** A stored time: text with its zone note, anything else by the ordinary stored-value rules. */
const time = (value: unknown): string => (typeof value === 'string' ? stamp(value) : stored(value));

export function messageStatus(item: Item): Row[] {
	return [
		{ label: text.status.finishReason, value: stored(item.finished_reason) },
		{ label: text.status.errorType, value: stored(field(item.error, 'type')) },
		{ label: text.status.startedAt, value: time(item.created_at) },
		{ label: text.status.finishedAt, value: time(item.finished_at) },
	];
}

/** A stored tool output as text: a string as it is, text blocks joined, anything else as JSON. */
function outputText(output: unknown): string {
	if (output === undefined || output === null) return text.noRecord;
	if (typeof output === 'string') return output;
	if (Array.isArray(output) && output.every((block) => isRecord(block) && typeof block.text === 'string'))
		return output.map((block) => (block as { text: string }).text).join('\n');
	return JSON.stringify(output, null, 2);
}

const errorMessage = (message: unknown): string => {
	const value = field(field(message, 'error'), 'message');
	return typeof value === 'string' ? value : text.noRecord;
};

/**
 * Every stored error and every interrupted tool result, with the stored
 * original beside the user-side presentation the server derived from it.
 * Both sides are always present: a side that cannot be read is 無紀錄.
 */
export function failurePairs(item: Item): FailurePair[] {
	const original = item.raw_json ?? item;
	const shown = item.user_display;
	const pairs: FailurePair[] = [];
	const error = field(original, 'error');
	if (isRecord(error)) {
		pairs.push({ label: text.failure.error(fact(error.type ?? text.noRecord)), original: errorMessage(original),
			display: errorMessage(shown) });
	}
	const content = field(original, 'content');
	const shownContent = field(shown, 'content');
	if (Array.isArray(content)) {
		content.forEach((block, index) => {
			if (!isRecord(block) || block.type !== 'tool_result' || block.state !== 'interrupted') return;
			// The presentation is a copy of the stored message: blocks keep their positions.
			const twin = Array.isArray(shownContent) ? shownContent[index] : undefined;
			pairs.push({ label: text.failure.interrupted(fact(block.name), fact(block.id)), original: outputText(block.output),
				display: outputText(field(twin, 'output')) });
		});
	}
	return pairs;
}
