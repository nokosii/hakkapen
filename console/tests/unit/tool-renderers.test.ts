import type { ToolCallBlock, ToolResultBlock } from '@agentscope-ai/agentscope/message';
import { isValidElement, type ReactElement, type ReactNode } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import { renderToolCall } from '../../src/components/chat/tool-renderers';
import { ToolCallRow } from '../../src/components/chat/tool-renderers/_shared';
import { toolStateText } from '../../src/console/text';

const t = (key: string) => key;
const AT = '2031-03-01T08:00:00';

const call = (name: string, input: string): ToolCallBlock =>
	({ type: 'tool_call', id: `call-${name}`, name, input, state: 'finished', created_at: AT }) as ToolCallBlock;

const result = (name: string, state: string, output: ToolResultBlock['output'], extra: object = {}) =>
	({ type: 'tool_result', id: `call-${name}`, name, state, output, created_at: AT, ...extra }) as ToolResultBlock;

type RowProps = { header: ReactNode; body?: ReactNode };

function row(pair: { call: ToolCallBlock; result?: ToolResultBlock }) {
	const element = renderToolCall(pair, t) as ReactElement<RowProps>;
	expect(isValidElement(element) && element.type).toBe(ToolCallRow);
	return {
		header: renderToStaticMarkup(element.props.header as ReactElement),
		body: renderToStaticMarkup(element.props.body as ReactElement),
		trigger: renderToStaticMarkup(element),
	};
}

const occurrences = (haystack: string, needle: string) => haystack.split(needle).length - 1;

// hakkaGPT's tools, each with input that tool takes; all use the generic renderer.
const TOOLS: Record<string, string> = {
	hakka_translate: '{"text":"stored 你好"}',
	hakka_to_chinese: '{"text":"stored 汝好","include_pinyin":true}',
	search_web: '{"query":"stored 客家 搜尋"}',
	read_url: '{"url":"https://example.com/stored"}',
	unknown_tool: '{"stored":"generic input"}',
};

const STATES = ['success', 'error', 'interrupted', 'denied', 'running'] as const;

describe('tool state labels', () => {
	it('label every stored state statically in Traditional Chinese', () => {
		expect(STATES.map(toolStateText)).toEqual(['成功', '失敗', '已中斷', '已拒絕', '儲存時尚未完成']);
		expect(toolStateText(undefined)).toBe('結果未知');
		expect(toolStateText('mystery')).toBe('結果未知');
		expect(toolStateText('toString')).toBe('結果未知');
	});
});

describe('stored tool rows', () => {
	for (const [name, input] of Object.entries(TOOLS)) {
		for (const state of STATES) {
			it(`${name} ${state} keeps IDs, stored input and output once`, () => {
				const stored = result(name, state, `stored output of ${name}`);
				const { body, trigger } = row({ call: call(name, input), result: stored });
				expect(body).toContain(`${name} · call-${name}`);
				expect(body).toContain(`${name} · call-${name} · ${state}`);
				expect(body).toContain(`stored output of ${name}`);
				// The stored record appears exactly once, never repeated by a dedicated fallback.
				expect(occurrences(body, `${name} · call-${name} · ${state}`)).toBe(1);
				expect(trigger).toContain(toolStateText(state));
				expect(trigger).toMatch(/^<div data-state="closed" data-slot="collapsible"><button type="button"/);
				expect(trigger).not.toContain('animate-spin');
				expect(trigger).not.toContain('shimmer');
			});
		}

		it(`${name} call without a result keeps its input and reads 結果未知`, () => {
			const { body, trigger } = row({ call: call(name, input) });
			expect(body).toContain(`${name} · call-${name}`);
			expect(body).toContain(input.replace(/"/g, '&quot;'));
			expect(trigger).toContain('結果未知');
			expect(trigger).toMatch(/^<div data-state="closed" data-slot="collapsible"><button type="button"/);
		});
	}

	it('presents every hakkaGPT tool through the generic renderer with its stored input', () => {
		for (const [name, input] of Object.entries(TOOLS)) {
			const { header, body } = row({ call: call(name, input), result: result(name, 'success', `stored ${name} output`) });
			expect(header).toContain('tool.callGeneric');
			expect(body).toContain(`stored ${name} output`);
		}
	});

	it('keeps a terminal state without finished_at terminal', () => {
		const { trigger } = row({ call: call('search_web', TOOLS.search_web), result: result('search_web', 'success', 'done') });
		expect(trigger).toContain('成功');
		expect(trigger).not.toContain('結果未知');
	});

	it('shows non-text output blocks as static type hints, never as media', () => {
		const output = [
			{ type: 'text', id: 'o-t', text: 'stored interrupted text' },
			{ type: 'data', id: 'o-d', source: { type: 'url', url: 'http://127.0.0.1:1/x.png', media_type: 'image/png' } },
		] as ToolResultBlock['output'];
		const { body } = row({ call: call('read_url', TOOLS.read_url), result: result('read_url', 'interrupted', output) });
		expect(body).toContain('stored interrupted text');
		expect(body).not.toContain('<img');
		expect(body).not.toContain('127.0.0.1:1');
	});
});
