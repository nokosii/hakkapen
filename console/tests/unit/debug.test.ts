import { describe, expect, it } from 'vitest';

import {
	failurePairs,
	fact,
	messageStatus,
	usageRows,
} from '../../src/console/debug';

const NATIVE_SETUP = "The session could not be prepared — check the agent's model, tools and knowledge bases.";
const SHOWN_SETUP = 'The assistant could not complete this request. Please try again.';
const NATIVE_STOP = '<system-reminder>The tool call has been interrupted by the user.</system-reminder>';
const SHOWN_STOP = '<system-reminder>The tool call was interrupted.</system-reminder>';

/** A debug history item as the server sends it: native fields, raw_json and user_display. */
function item(message: Record<string, unknown>, display: Record<string, unknown> = message) {
	return { ...message, raw_json: message, user_display: display };
}

describe('usage', () => {
	it('lists each stored count that has something to show, and the cache hit ratio of the input', () => {
		expect(usageRows(item({ usage: { input_tokens: 120, output_tokens: 340, cache_creation_input_tokens: 40,
			cache_input_tokens: 80 } }))).toEqual([
			{ label: '輸入', value: '120' }, { label: '輸出', value: '340' },
			{ label: '快取寫入', value: '40' }, { label: '快取命中', value: '80' },
			{ label: '快取命中比率（命中 ÷ 輸入）', value: '66.7%' },
		]);
	});

	it('hides each count that is missing, null or 0 on its own', () => {
		expect(usageRows(item({ usage: { input_tokens: 120, output_tokens: 0, cache_creation_input_tokens: null } })))
			.toEqual([{ label: '輸入', value: '120' }]);
		expect(usageRows(item({ usage: { input_tokens: 0, output_tokens: 2, cache_input_tokens: 0 } })))
			.toEqual([{ label: '輸出', value: '2' }]);
	});

	it('has no row at all for a message without usage, or with nothing but zeros', () => {
		expect(usageRows(item({}))).toEqual([]);
		expect(usageRows(item({ usage: null }))).toEqual([]);
		expect(usageRows(item({ usage: { input_tokens: 0, output_tokens: 0, cache_creation_input_tokens: 0,
			cache_input_tokens: 0 } }))).toEqual([]);
	});

	it('shows no ratio without a valid denominator, and keeps the counts', () => {
		// No input count to divide by.
		expect(usageRows(item({ usage: { input_tokens: 0, cache_input_tokens: 80 } })))
			.toEqual([{ label: '快取命中', value: '80' }]);
		// Stored history where the cached count exceeds the input count.
		expect(usageRows(item({ usage: { input_tokens: 1200, cache_input_tokens: 2048 } })))
			.toEqual([{ label: '輸入', value: '1200' }, { label: '快取命中', value: '2048' }]);
	});
});

describe('message status', () => {
	it('lists the stored finish reason, error type and start/end times verbatim', () => {
		expect(messageStatus(item({ finished_reason: 'error', error: { type: 'setup', message: 'x' },
			created_at: '2031-03-01T08:00:00', finished_at: '2031-03-01T08:00:05' }))).toEqual([
			{ label: '結束原因', value: 'error' }, { label: '錯誤類型', value: 'setup' },
			{ label: '開始時間', value: '2031-03-01T08:00:00（儲存值未含時區）' }, { label: '結束時間', value: '2031-03-01T08:00:05（儲存值未含時區）' },
		]);
	});

	it('reads a stored time that is not text by the ordinary stored-value rules', () => {
		const rows = messageStatus(item({ created_at: 1893484800, finished_at: { at: 'x' } }));
		expect(rows[2].value).toBe('1893484800');
		expect(rows[3].value).toBe('{\n  "at": "x"\n}');
	});

	it('says 無紀錄 for what was not stored', () => {
		expect(messageStatus(item({ created_at: '2031-03-01T08:00:00' })).map((row) => row.value))
			.toEqual(['無紀錄', '無紀錄', '2031-03-01T08:00:00（儲存值未含時區）', '無紀錄']);
	});
});

describe('original and user-side text', () => {
	it('pairs a rewritten setup failure with what the user was shown', () => {
		const stored = { error: { type: 'setup', message: NATIVE_SETUP }, content: [] };
		expect(failurePairs(item(stored, { ...stored, error: { type: 'setup', message: SHOWN_SETUP } }))).toEqual([
			{ label: '錯誤訊息（setup）', original: NATIVE_SETUP, display: SHOWN_SETUP },
		]);
	});

	it('pairs every interrupted tool result, string or block output, and nothing else', () => {
		const stored = { content: [
			{ type: 'tool_result', id: 'a', name: 'Bash', state: 'interrupted', output: NATIVE_STOP },
			{ type: 'tool_result', id: 'b', name: 'Read', state: 'success', output: 'fine' },
			{ type: 'tool_result', id: 'c', name: 'Grep', state: 'interrupted',
				output: [{ type: 'text', text: NATIVE_STOP }, { type: 'text', text: 'partial' }] },
		] };
		const shown = { content: [
			{ ...stored.content[0], output: SHOWN_STOP }, stored.content[1],
			{ ...stored.content[2], output: [{ type: 'text', text: SHOWN_STOP }, { type: 'text', text: 'partial' }] },
		] };
		expect(failurePairs(item(stored, shown))).toEqual([
			{ label: '工具中斷：Bash（a）', original: NATIVE_STOP, display: SHOWN_STOP },
			{ label: '工具中斷：Grep（c）', original: `${NATIVE_STOP}\npartial`, display: `${SHOWN_STOP}\npartial` },
		]);
	});

	it('still pairs an error whose user-side text is the same as the original', () => {
		const stored = { error: { type: 'rate_limit', message: 'quota' }, content: [] };
		expect(failurePairs(item(stored))).toEqual([{ label: '錯誤訊息（rate_limit）', original: 'quota', display: 'quota' }]);
	});

	it('says 無紀錄 for a side that is missing instead of leaving it blank', () => {
		const stored = { error: { type: 'setup' }, content: [] };
		expect(failurePairs({ ...stored, raw_json: stored, user_display: null })).toEqual([
			{ label: '錯誤訊息（setup）', original: '無紀錄', display: '無紀錄' },
		]);
	});
});

describe('stored facts', () => {
	it('renders missing, empty, boolean and structured values without guessing', () => {
		expect(fact(undefined)).toBe('無紀錄');
		expect(fact(null)).toBe('無');
		expect(fact(true)).toBe('是');
		expect(fact(false)).toBe('否');
		expect(fact(7)).toBe('7');
		expect(fact({ a: 1 })).toBe('{\n  "a": 1\n}');
	});
});
