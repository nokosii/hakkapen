import { describe, expect, it } from 'vitest';

import { toYaml } from '../../src/console/yaml';

const lines = (...rows: string[]) => `${rows.join('\n')}\n`;

describe('scalars keep their JSON type', () => {
	it('writes null, booleans and numbers bare', () => {
		expect(toYaml({ a: null, b: true, c: false, d: 0, e: -1.5, f: 1e21, g: 2048, h: 1e-7, i: 1.5e300 })).toBe(lines(
			'a: null', 'b: true', 'c: false', 'd: 0', 'e: -1.5', 'f: 1.0e+21', 'g: 2048', 'h: 1.0e-7', 'i: 1.5e+300'));
	});

	it('quotes every string a YAML reader would take for another type', () => {
		expect(toYaml(['false', 'true', 'null', '~', '001', '12', '-1.5', '1e3', '0x1F', '.inf', 'yes', 'No', 'ON', 'off', 'y', 'N',
			'2031-03-01', '2031-03-01T08:00:00Z', ''])).toBe(lines(
			'- "false"', '- "true"', '- "null"', '- "~"', '- "001"', '- "12"', '- "-1.5"', '- "1e3"', '- "0x1F"', '- ".inf"',
			'- "yes"', '- "No"', '- "ON"', '- "off"', '- "y"', '- "N"', '- "2031-03-01"', '- "2031-03-01T08:00:00Z"', '- ""'));
	});

	it('quotes strings that carry YAML syntax, and leaves plain words and CJK text bare', () => {
		expect(toYaml(['plain words', '已儲存的對話', 'a: b', 'a #b', '- item', '[x]', '{x}', '#x', '&a', '*a', '!t', '|', '>', "'q'", '"q"',
			'%d', '@h', '`c`', ' lead', 'trail ', 'end:', 'tab\tin', 'http://example.test/a?b=c#d', 'e2e-usage-cache', 'a,b']))
			.toBe(lines(
				'- plain words', '- 已儲存的對話', '- "a: b"', '- "a #b"', '- "- item"', '- "[x]"', '- "{x}"', '- "#x"', '- "&a"', '- "*a"',
				'- "!t"', '- "|"', '- ">"', '- "\'q\'"', '- "\\"q\\""', '- "%d"', '- "@h"', '- "`c`"', '- " lead"', '- "trail "',
				'- "end:"', '- "tab\\tin"', '- http://example.test/a?b=c#d', '- e2e-usage-cache', '- a,b'));
	});

	it('escapes control and separator characters instead of emitting them', () => {
		expect(toYaml({ a: 'x\u0000y', b: 'x\u2028y', c: 'x\u007fy', d: '\ufeffx', e: 'x\ry' })).toBe(lines(
			'a: "x\\u0000y"', 'b: "x\\u2028y"', 'c: "x\\u007fy"', 'd: "\\ufeffx"', 'e: "x\\ry"'));
	});
});

describe('collections', () => {
	it('keeps empty collections distinct from null and from each other', () => {
		expect(toYaml({ a: [], b: {}, c: null, d: '' })).toBe(lines('a: []', 'b: {}', 'c: null', 'd: ""'));
		expect(toYaml([])).toBe('[]\n');
		expect(toYaml({})).toBe('{}\n');
	});

	it('nests mappings and sequences by two spaces, in stored order', () => {
		expect(toYaml({ usage: { input_tokens: 1200, output_tokens: 0 }, content: [{ type: 'text', text: 'hi' }, { type: 'tool_call', input: { a: [1, [2, 3], {}] } }] }))
			.toBe(lines(
				'usage:',
				'  input_tokens: 1200',
				'  output_tokens: 0',
				'content:',
				'  - type: text',
				'    text: hi',
				'  - type: tool_call',
				'    input:',
				'      a:',
				'        - 1',
				'        - - 2',
				'          - 3',
				'        - {}'));
	});

	it('quotes keys under the same rules as values', () => {
		expect(toYaml({ '': 1, 'true': 2, '12': 3, 'a b': 4, 'a: b': 5, 'line\nbreak': 6 })).toBe(lines(
			'"12": 3', '"": 1', '"true": 2', 'a b: 4', '"a: b": 5', '"line\\nbreak": 6'));
	});
});

describe('multi-line strings stay readable', () => {
	it('writes a block with the lines as they are, and marks how the text ends', () => {
		expect(toYaml({ none: 'a\nb', one: 'a\nb\n', two: 'a\n\nb\n\n' })).toBe(lines(
			'none: |-', '  a', '  b',
			'one: |', '  a', '  b',
			'two: |+', '  a', '', '  b', ''));
	});

	it('keeps leading spaces, blank first lines and YAML-looking lines as text', () => {
		expect(toYaml({ code: '  indented\nkey: value\n# not a comment', blank: '\nafter' })).toBe(lines(
			'code: |2-', '    indented', '  key: value', '  # not a comment',
			'blank: |2-', '', '  after'));
	});

	it('nests a block inside a sequence item', () => {
		expect(toYaml([{ text: 'a\nb' }, 'c\nd'])).toBe(lines('- text: |-', '    a', '    b', '- |-', '  c', '  d'));
	});

	it('falls back to an escaped string when a block could not carry the text exactly', () => {
		expect(toYaml({ a: 'x\r\ny', b: '\n\n', c: 'x\u0000\ny', d: 'a \nb' })).toBe(lines(
			'a: "x\\r\\ny"', 'b: "\\n\\n"', 'c: "x\\u0000\\ny"', 'd: |-', '  a ', '  b'));
		// A top-level text has no key to hang a block on.
		expect(toYaml('a\nb')).toBe('"a\\nb"\n');
	});
});

describe('keys too long for one line', () => {
	it('counts the key as it is written, escapes included', () => {
		expect(toYaml({ ['k'.repeat(1024)]: 1 })).toBe(`${'k'.repeat(1024)}: 1\n`);
		expect(() => toYaml({ ['k'.repeat(1025)]: 1 })).toThrow(RangeError);
		// 600 line breaks are 1200 characters once escaped, plus the quotes.
		expect(() => toYaml({ ['\n'.repeat(600)]: 1 })).toThrow(RangeError);
	});
});

describe('values that are not JSON', () => {
	it('refuses them instead of writing something that reads back differently', () => {
		expect(() => toYaml(undefined)).toThrow();
		expect(() => toYaml({ a: Number.NaN })).toThrow();
		expect(() => toYaml({ a: () => 1 })).toThrow();
	});
});
