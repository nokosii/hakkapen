import { describe, expect, test } from 'bun:test';
import { MintedUsers } from './minted-users';
import { hookAuthorized, revokeLogin } from './revoke';

const KEY = 'hk_test_key_never_in_browser';

function gateway(failFor: string[] = []) {
	const calls: { url: string; user: string | null; auth: string | null }[] = [];
	const fetcher = (async (url: string, init: RequestInit) => {
		const headers = new Headers(init.headers);
		const user = headers.get('X-User-ID');
		calls.push({ url, user, auth: headers.get('Authorization') });
		if (user && failFor.includes(user)) throw new Error('down');
		return Response.json({ user_id: user, revoked_at: '2026-11-19T00:00:00Z' });
	}) as unknown as typeof fetch;
	return { calls, config: { gatewayUrl: 'http://gw.local/', apiKey: KEY, fetch: fetcher } };
}

describe('revokeLogin', () => {
	test('revokes every simulated user the login minted for, then forgets the login', async () => {
		const ledger = new MintedUsers();
		ledger.record('0123456789abcdef', 'user-a');
		ledger.record('0123456789abcdef', 'user-b');
		ledger.record('fedcba9876543210', 'user-c');
		const { calls, config } = gateway();
		expect(await revokeLogin(config, ledger, '0123456789abcdef')).toEqual({ ok: true, revoked: 2 });
		expect(calls.map((c) => [c.url, c.user, c.auth])).toEqual([
			['http://gw.local/api/v2/auth/users/revoke', 'user-a', `Bearer ${KEY}`],
			['http://gw.local/api/v2/auth/users/revoke', 'user-b', `Bearer ${KEY}`]
		]);
		expect(ledger.usersOf('0123456789abcdef')).toEqual([]);
		expect(ledger.usersOf('fedcba9876543210')).toEqual(['user-c']);
	});

	test('keeps the users it could not revoke, so the retry revokes them', async () => {
		const ledger = new MintedUsers();
		ledger.record('0123456789abcdef', 'user-a');
		ledger.record('0123456789abcdef', 'user-b');
		expect(await revokeLogin(gateway(['user-b']).config, ledger, '0123456789abcdef')).toEqual({ ok: false, left: 1 });
		expect(ledger.usersOf('0123456789abcdef')).toEqual(['user-b']);
		const retry = gateway();
		expect(await revokeLogin(retry.config, ledger, '0123456789abcdef')).toEqual({ ok: true, revoked: 1 });
		expect(retry.calls.map((c) => c.user)).toEqual(['user-b']);
	});

	test('a login that minted nothing has nothing to revoke', async () => {
		const { calls, config } = gateway();
		expect(await revokeLogin(config, new MintedUsers(), '0123456789abcdef')).toEqual({ ok: true, revoked: 0 });
		expect(calls).toEqual([]);
	});
});

describe('hookAuthorized', () => {
	test('accepts only the exact bearer token, and nothing when no token is set', () => {
		expect(hookAuthorized('Bearer s3cret-token', 's3cret-token')).toBe(true);
		expect(hookAuthorized('Bearer s3cret-tokem', 's3cret-token')).toBe(false);
		expect(hookAuthorized('s3cret-token', 's3cret-token')).toBe(false);
		expect(hookAuthorized(null, 's3cret-token')).toBe(false);
		expect(hookAuthorized('Bearer ', '')).toBe(false);
	});
});

describe('the ledger across restarts and races', () => {
	test('is kept in its file, owner-only, so a restarted server still revokes the login', async () => {
		const { mkdtempSync, statSync } = await import('node:fs');
		const { tmpdir } = await import('node:os');
		const file = `${mkdtempSync(`${tmpdir()}/ledger-`)}/ledger.json`;
		const before = new MintedUsers(file);
		before.record('0123456789abcdef', 'user-a');
		before.record('0123456789abcdef', 'user-b');
		expect(statSync(file).mode & 0o777).toBe(0o600);
		const after = new MintedUsers(file); // the server restarted
		const { calls, config } = gateway();
		expect(await revokeLogin(config, after, '0123456789abcdef')).toEqual({ ok: true, revoked: 2 });
		expect(calls.map((c) => c.user)).toEqual(['user-a', 'user-b']);
		expect(new MintedUsers(file).usersOf('0123456789abcdef')).toEqual([]);
	});

	test('a login that ended gets no new token', async () => {
		const ledger = new MintedUsers();
		await revokeLogin(gateway().config, ledger, '0123456789abcdef');
		const { exchangeToken } = await import('./tokens');
		const { calls, config } = gateway();
		const result = await exchangeToken(config, ledger, '0123456789abcdef', 'user-a');
		expect(result).toEqual({ ok: false, status: 401, body: { error: 'login_required', message: 'Log in first.' } });
		expect(calls).toEqual([]);
	});

	test('a token being minted while its login ends is revoked: the user was recorded before minting', async () => {
		const ledger = new MintedUsers();
		const revoked: string[] = [];
		let release!: () => void;
		const held = new Promise<void>((resolve) => (release = resolve));
		const fetcher = (async (url: string, init: RequestInit) => {
			const user = new Headers(init.headers).get('X-User-ID')!;
			if (url.endsWith('/tokens')) {
				await held; // the gateway is still issuing when the logout arrives
				return Response.json({ token: `hkt_${user}`, user_id: user, expires_at: '2026-11-19T00:15:00Z' }, { status: 201 });
			}
			revoked.push(user);
			return Response.json({ user_id: user });
		}) as unknown as typeof fetch;
		const config = { gatewayUrl: 'http://gw.local', apiKey: KEY, fetch: fetcher };
		const { exchangeToken } = await import('./tokens');
		const minting = exchangeToken(config, ledger, '0123456789abcdef', 'user-a');
		const ended = await revokeLogin(config, ledger, '0123456789abcdef');
		release();
		const result = await minting;
		expect(ended).toEqual({ ok: true, revoked: 1 });
		expect(result.ok).toBe(false);
		expect(revoked).toEqual(['user-a', 'user-a']); // at logout, and again once the late token existed
	});
});

describe('an unreadable ledger file', () => {
	test('is put aside and the server starts with an empty ledger', async () => {
		const { mkdtempSync, writeFileSync, readdirSync } = await import('node:fs');
		const { tmpdir } = await import('node:os');
		const dir = mkdtempSync(`${tmpdir()}/ledger-`);
		writeFileSync(`${dir}/ledger.json`, '{"0123456789abcdef": ["user-a"');
		const ledger = new MintedUsers(`${dir}/ledger.json`);
		expect(ledger.usersOf('0123456789abcdef')).toEqual([]);
		expect(readdirSync(dir).some((name) => name.startsWith('ledger.json.unreadable-'))).toBe(true);
	});
});
