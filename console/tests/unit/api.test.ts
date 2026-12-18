import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
	vi.resetModules();
	fetchMock = vi.fn(async () => new Response('{"items":[],"has_more":false}', { status: 200 }));
	vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => vi.unstubAllGlobals());

const signal = () => new AbortController().signal;

describe('console reads', () => {
	it('uses only the three fixed GET paths of its own server', async () => {
		const api = await import('../../src/console/api');
		await api.listSessions(signal());
		await api.readSession('s/1', signal());
		await api.readHistory('sid', null, signal());
		await api.readHistory('sid', 'as1.cur=', signal());
		expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
			'api/sessions?limit=500',
			'api/sessions/s%2F1',
			'api/sessions/sid/messages?limit=50',
			'api/sessions/sid/messages?limit=100&cursor=as1.cur%3D',
		]);
		// Every read is a body-less, uncached GET with no credential of its own: the server holds the key.
		for (const [, init] of fetchMock.mock.calls) {
			expect(init.method).toBe('GET');
			expect(init.body).toBeUndefined();
			expect(init.cache).toBe('no-store');
			expect(init.headers).toBeUndefined();
		}
	});

	it.each([[401, 'forbidden'], [403, 'forbidden'], [404, 'not_found'], [422, 'invalid'], [500, 'unavailable'], [503, 'unavailable']])(
		'maps status %i to the fixed code %s without the response body', async (status, code) => {
			fetchMock.mockResolvedValueOnce(new Response('{"message":"E2E secret detail"}', { status }));
			const api = await import('../../src/console/api');
			const error = (await api.listSessions(signal()).catch((e: unknown) => e)) as { code: string; message: string };
			expect(error.code).toBe(code);
			expect(error.message).toBe(code);
		});

	it('maps a network failure to unavailable', async () => {
		fetchMock.mockRejectedValueOnce(new TypeError('network down'));
		const api = await import('../../src/console/api');
		const error = (await api.listSessions(signal()).catch((e: unknown) => e)) as { code: string };
		expect(error.code).toBe('unavailable');
	});
});
