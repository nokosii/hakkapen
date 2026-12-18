import { expect, test } from 'bun:test';
import { proxyToGateway } from './proxy';

test('passes only the browser token and body through, and streams the answer back', async () => {
	let seen!: { url: string; init: RequestInit };
	const fetcher = (async (url: string, init: RequestInit) => {
		seen = { url, init };
		return new Response('event: final\ndata: {}\n\n', { headers: { 'content-type': 'text/event-stream', 'set-cookie': 'x=1', 'x-request-id': 'r' } });
	}) as unknown as typeof fetch;
	const request = new Request('http://testui.local/api/v2/assistant/text/stream?x=1', {
		method: 'POST',
		headers: { authorization: 'Bearer hkt_user', 'content-type': 'application/json', cookie: 'hakka_testui_login=abc', 'x-user-id': 'other' },
		body: '{"text":"hi"}'
	});
	const response = await proxyToGateway(request, 'http://gw.local', fetcher);
	const headers = new Headers(seen.init.headers);
	expect(seen.url).toBe('http://gw.local/api/v2/assistant/text/stream?x=1');
	expect([...headers.keys()].sort()).toEqual(['authorization', 'content-type']);
	expect(headers.get('authorization')).toBe('Bearer hkt_user');
	expect(new TextDecoder().decode(seen.init.body as ArrayBuffer)).toBe('{"text":"hi"}');
	expect(response.headers.get('set-cookie')).toBeNull();
	expect(response.headers.get('x-request-id')).toBe('r');
	expect(await response.text()).toBe('event: final\ndata: {}\n\n');
});

test('an unreachable gateway is a short 503 JSON error', async () => {
	const fetcher = (async () => {
		throw new TypeError('connect ECONNREFUSED 127.0.0.1:25262');
	}) as unknown as typeof fetch;
	const response = await proxyToGateway(new Request('http://t/api/v2/assistant/sessions'), 'http://gw.local', fetcher);
	expect(response.status).toBe(503);
	expect(await response.text()).not.toContain('127.0.0.1');
});
