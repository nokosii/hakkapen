/**
 * When a test-site login ends (logout, revoked device, expiry; #19), revoke in V2 every simulated user that
 * login exchanged tokens for (`POST /api/v2/auth/users/revoke`): its tokens return 401, its streams close
 * within 5 s, its voice rooms go within 10 s and its unused voice passes are refused.
 */
import { timingSafeEqual } from 'node:crypto';
import type { MintedUsers } from './minted-users';

export interface RevokeConfig {
	gatewayUrl: string;
	apiKey: string;
	fetch?: typeof fetch;
}

/** The device IDs the guard issues: 16 hex characters (`secrets.token_hex(8)` in hakka_guard/app.py). */
export const DEVICE_PATTERN = /^[0-9a-f]{16}$/;

/** Constant-time check of the guard's `Authorization: Bearer <token>`; an unset token accepts nothing. */
export function hookAuthorized(header: string | null, token: string): boolean {
	if (!token || !header?.startsWith('Bearer ')) return false;
	const given = Buffer.from(header.slice(7));
	const expected = Buffer.from(token);
	return given.length === expected.length && timingSafeEqual(given, expected);
}

export type Revoked = { ok: true; revoked: number } | { ok: false; left: number };

/** V2 "revoke user": true when the gateway confirmed it. */
export async function revokeUser(config: RevokeConfig, userId: string): Promise<boolean> {
	const send = config.fetch ?? fetch;
	try {
		const response = await send(config.gatewayUrl.replace(/\/$/, '') + '/api/v2/auth/users/revoke', {
			method: 'POST',
			headers: { Authorization: `Bearer ${config.apiKey}`, 'X-User-ID': userId }
		});
		await response.body?.cancel();
		return response.ok;
	} catch {
		return false;
	}
}

/** Revoke each user of the login; forget the login only when all succeeded (the guard retries otherwise). */
export async function revokeLogin(config: RevokeConfig, ledger: MintedUsers, loginId: string): Promise<Revoked> {
	ledger.end(loginId); // from now on a token minted for this login is revoked at once (tokens.ts)
	const users = ledger.usersOf(loginId);
	const left: string[] = [];
	for (const userId of users) if (!(await revokeUser(config, userId))) left.push(userId);
	ledger.keepOnly(loginId, left);
	if (left.length) return { ok: false, left: left.length };
	return { ok: true, revoked: users.length };
}
