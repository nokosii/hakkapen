import { describe, expect, test } from 'bun:test';
import { MintedUsers } from './minted-users';
import { exchangeToken } from './tokens';

const KEY = 'hk_test_key_never_in_browser';

function gateway(status = 201) {
	const calls: { url: string; init: RequestInit }[] = [];
	const fetcher = (async (url: string, init: RequestInit) => {
		calls.push({ url, init });
		const userId = new Headers(init.headers).get('X-User-ID');
		return status === 201
			? Response.json({ token: `hkt_${userId}`, token_type: 'Bearer', user_id: userId, expires_at: '2026-11-18T08:15:00Z', expires_in: 900 }, { status })
			: Response.json({ error: 'invalid_api_key', message: 'A valid API key is required.' }, { status });
	}) as unknown as typeof fetch;
	return { calls, config: { gatewayUrl: 'http://gw.local/', apiKey: KEY, fetch: fetcher } };
}

describe('exchangeToken', () => {
	test('calls the gateway with the API key and returns only the token to the browser', async () => {
		const { calls, config } = gateway();
		const result = await exchangeToken(config, new MintedUsers(), 'login-1', 'user-a');
		expect(calls[0].url).toBe('http://gw.local/api/v2/auth/tokens');
		expect(new Headers(calls[0].init.headers).get('Authorization')).toBe(`Bearer ${KEY}`);
		expect(result).toEqual({ ok: true, body: { token: 'hkt_user-a', expires_at: '2026-11-18T08:15:00Z', user_id: 'user-a' } });
		expect(JSON.stringify(result)).not.toContain(KEY);
	});

	test('records minted users per login session, correctly across user switches', async () => {
		const { config } = gateway();
		const ledger = new MintedUsers();
		await exchangeToken(config, ledger, 'login-1', 'user-a');
		await exchangeToken(config, ledger, 'login-1', 'user-b'); // switch user
		await exchangeToken(config, ledger, 'login-1', 'user-a'); // switch back, renew
		await exchangeToken(config, ledger, 'login-2', 'user-c');
		expect(ledger.usersOf('login-1')).toEqual(['user-a', 'user-b']);
		expect(ledger.usersOf('login-2')).toEqual(['user-c']);
		expect(ledger.forget('login-1')).toEqual(['user-a', 'user-b']);
		expect(ledger.usersOf('login-1')).toEqual([]);
		expect(ledger.usersOf('login-2')).toEqual(['user-c']);
	});

	test('records nothing when the exchange fails or the user ID is invalid, and never relays the gateway error', async () => {
		const ledger = new MintedUsers();
		const refused = await exchangeToken(gateway(401).config, ledger, 'login-1', 'user-a');
		expect(refused).toEqual({ ok: false, status: 503, body: { error: 'token_exchange_failed', message: 'The token could not be issued.' } });
		const invalid = await exchangeToken(gateway().config, ledger, 'login-1', 'bad id!');
		expect(invalid.ok ? 0 : invalid.status).toBe(400);
		expect(ledger.usersOf('login-1')).toEqual([]);
	});

	test('without an API key it refuses instead of calling the gateway', async () => {
		const { calls, config } = gateway();
		const result = await exchangeToken({ ...config, apiKey: '' }, new MintedUsers(), 'login-1', 'user-a');
		expect(result.ok).toBe(false);
		expect(calls).toEqual([]);
	});
});
