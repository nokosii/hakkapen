import { describe, expect, it } from 'vitest';

import { rawText } from '../../src/console/raw';

describe('raw data text', () => {
	it('shows a record as YAML and copies the same value as JSON', () => {
		const value = { id: 'm1', usage: { input_tokens: 0 }, flag: 'false', text: 'a\nb' };
		const raw = rawText(value);
		expect(raw.text).toBe('id: m1\nusage:\n  input_tokens: 0\nflag: "false"\ntext: |-\n  a\n  b\n');
		expect(raw.note).toBeNull();
		// The copy is the value itself, not the YAML text wrapped in a string.
		expect(JSON.parse(raw.json!)).toEqual(value);
		expect(raw.json).toBe(JSON.stringify(value, null, 2));
	});

	it('keeps free text as it is instead of forcing it into YAML', () => {
		const raw = rawText('{"broken": json\nsecond line');
		expect(raw.text).toBe('{"broken": json\nsecond line');
		expect(raw.note).toBe('這筆資料是文字原文，未轉成 YAML。');
		expect(JSON.parse(raw.json!)).toBe('{"broken": json\nsecond line');
	});

	it('shows the original with an explanation when a record cannot be written as YAML', () => {
		const raw = rawText({ ['k'.repeat(2000)]: 1 });
		expect(raw.note).toBe('這筆資料無法轉成 YAML，以下為 JSON 原文。');
		expect(raw.text).toBe(raw.json);
		expect(JSON.parse(raw.json!)).toEqual({ ['k'.repeat(2000)]: 1 });
	});

	it('has nothing to copy when nothing was stored, or when the value is not JSON at all', () => {
		expect(rawText(undefined)).toEqual({ text: '無紀錄', json: null, note: null });
		const loop: Record<string, unknown> = {};
		loop.self = loop;
		const raw = rawText(loop);
		expect(raw.json).toBeNull();
		expect(raw.note).toBe('這筆資料無法轉成 YAML，也無法轉成 JSON。');
	});
});
