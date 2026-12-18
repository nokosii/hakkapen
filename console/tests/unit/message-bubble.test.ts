import type { Msg } from '@agentscope-ai/agentscope/message';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import '../../src/i18n';
import { ASMessageBubble } from '../../src/components/chat/ASMessageBubble';

const AT = '2031-03-01T08:00:00';

const message = {
	id: 'msg-1', role: 'assistant', name: 'Morari', metadata: {}, created_at: AT,
	content: [
		{ type: 'thinking', id: 'th', thinking: 'stored thinking', created_at: AT },
		{ type: 'hint', id: 'hi', hint: 'stored hint', source: null, created_at: AT },
		{ type: 'tool_call', id: 'c1', name: 'Bash', input: '{"command":"ls"}', state: 'finished', created_at: AT },
		{ type: 'tool_result', id: 'c1', name: 'Bash', output: 'out', state: 'success', created_at: AT },
	],
} as unknown as Msg;

describe('message bubble disclosures', () => {
	it('opens thinking, hints and tool groups from real buttons, never a spinner', () => {
		const html = renderToStaticMarkup(createElement(ASMessageBubble, { message }));
		const triggers = html.match(/<[a-z]+[^>]*data-slot="collapsible-trigger"/g) ?? [];
		expect(triggers).toHaveLength(3);
		for (const trigger of triggers) expect(trigger).toMatch(/^<button type="button"/);
		expect(html).not.toContain('animate-spin');
		expect(html).not.toContain('shimmer');
		expect(html).toContain('msg-1');
	});
});

describe('message bubble durations', () => {
	const timed = (finished: string | undefined, thinkingEnd: string | undefined) => ({
		id: 'msg-2', role: 'assistant', name: 'Morari', metadata: {}, created_at: '2031-03-01T08:00:00.000', finished_at: finished,
		content: [{ type: 'thinking', id: 'th', thinking: 'stored thinking', created_at: '2031-03-01T08:00:00.000', finished_at: thinkingEnd }],
	}) as unknown as Msg;

	it('shows seconds to one decimal on the reply badge and the thinking header', () => {
		const html = renderToStaticMarkup(createElement(ASMessageBubble, { message: timed('2031-03-01T08:00:05.260', '2031-03-01T08:00:01.240') }));
		expect(html).toContain('>5.3s<');
		expect(html).toContain('1.2s');
		expect(html).not.toMatch(/>5s<|>1s</);
	});

	it('shows a thinking block that took 0.04s as 0.0s, and only an unfinished one without a duration', () => {
		const quick = renderToStaticMarkup(createElement(ASMessageBubble, { message: timed('2031-03-01T08:00:05.000', '2031-03-01T08:00:00.040') }));
		expect(quick).toContain('0.0s');
		const unfinished = renderToStaticMarkup(createElement(ASMessageBubble, { message: timed(undefined, undefined) }));
		expect(unfinished).not.toMatch(/\d+(\.\d)?s</);
	});
});

describe('message bubble token badge', () => {
	const counted = (usage: Record<string, unknown> | undefined) => renderToStaticMarkup(createElement(ASMessageBubble, { message: {
		id: 'msg-3', role: 'assistant', name: 'Morari', metadata: {}, created_at: AT, finished_at: AT, content: [], usage,
	} as unknown as Msg }));
	const arrows = (html: string) => ['lucide-arrow-up', 'lucide-arrow-down'].map((icon) => html.includes(icon));

	it('shows the input and the output count each only when it is above zero', () => {
		expect(arrows(counted({ input_tokens: 1000, output_tokens: 340 }))).toEqual([true, true]);
		const inputOnly = counted({ input_tokens: 1000, output_tokens: 0 });
		expect(arrows(inputOnly)).toEqual([true, false]);
		expect(inputOnly).toContain('>1k<');
		expect(inputOnly).not.toMatch(/>0</);
		expect(arrows(counted({ input_tokens: null, output_tokens: 7 }))).toEqual([false, true]);
	});

	it('shows no count for a message without usage or with zeros only', () => {
		expect(arrows(counted(undefined))).toEqual([false, false]);
		expect(arrows(counted({ input_tokens: 0, output_tokens: 0 }))).toEqual([false, false]);
	});
});

describe('stored block without a renderer', () => {
	it('stays visible as raw data with the JSON copy, not as a JSON dump', () => {
		const html = renderToStaticMarkup(createElement(ASMessageBubble, { message: {
			id: 'msg-4', role: 'assistant', name: 'Morari', metadata: {}, created_at: AT, finished_at: AT,
			content: [{ type: 'future_block', id: 'fb', flag: 'false', note: 'stored note' }],
		} as unknown as Msg }));
		expect(html).toContain('type: future_block\nid: fb\nflag: &quot;false&quot;\nnote: stored note');
		expect(html).toContain('複製 JSON');
		expect(html).not.toContain('{\n');
	});
});
