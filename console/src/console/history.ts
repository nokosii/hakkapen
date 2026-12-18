/**
 * Turns stored history pages into renderer input without inventing content.
 *
 * Pages arrive newest-last; an older page is prepended. Items are keyed by
 * their stored message ID so an overlapping page never duplicates a message.
 * A stored item the official renderer cannot take is kept as an inert record.
 */
import type { Msg } from '@agentscope-ai/agentscope/message';

export type HistoryEntry =
	| { kind: 'message'; key: string; message: Msg }
	| { kind: 'record'; key: string; value: unknown };

function isRecord(value: unknown): value is Record<string, unknown> {
	return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function toEntry(item: unknown): HistoryEntry {
	if (isRecord(item) && typeof item.id === 'string' && item.id && Array.isArray(item.content) &&
		typeof item.role === 'string' && typeof item.created_at === 'string' &&
		item.content.every((block) => isRecord(block) && typeof block.type === 'string')) {
		return { kind: 'message', key: `message:${item.id}`, message: item as unknown as Msg };
	}
	const id = isRecord(item) && typeof item.id === 'string' && item.id ? item.id : null;
	return { kind: 'record', key: id ? `message:${id}` : `record:${JSON.stringify(item)}`, value: item };
}

/** Prepend an older page, keeping the first occurrence of every key in order. */
export function prependPage(older: unknown[], current: HistoryEntry[]): HistoryEntry[] {
	const merged: HistoryEntry[] = [];
	const seen = new Set<string>();
	for (const entry of [...older.map(toEntry), ...current]) {
		if (seen.has(entry.key)) continue;
		seen.add(entry.key);
		merged.push(entry);
	}
	return merged;
}

export function firstPage(items: unknown[]): HistoryEntry[] {
	return prependPage(items, []);
}
