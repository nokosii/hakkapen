import { describe, expect, it } from 'vitest';

import { firstPage, prependPage, toEntry } from '../../src/console/history';

const msg = (id: string, extra: Record<string, unknown> = {}) => ({
	id, role: 'assistant', name: 'Morari', created_at: '2030-01-01T00:00:00',
	content: [{ type: 'text', id: `t-${id}`, text: id }], metadata: {}, ...extra,
});

describe('history pages', () => {
	it('prepends older pages in order without duplicating overlapping IDs', () => {
		const current = firstPage([msg('c'), msg('d')]);
		const merged = prependPage([msg('a'), msg('b'), msg('c')], current);
		expect(merged.map((e) => e.key)).toEqual(['message:a', 'message:b', 'message:c', 'message:d']);
	});

	it('keeps malformed stored items as inert records instead of dropping them', () => {
		const odd = { id: 'x', content: 'not an array' };
		expect(toEntry(odd)).toEqual({ kind: 'record', key: 'message:x', value: odd });
		expect(toEntry('text').kind).toBe('record');
		expect(toEntry(msg('ok', { content: [{ id: 'no-type' }] })).kind).toBe('record');
		expect(toEntry(msg('ok')).kind).toBe('message');
	});
});
