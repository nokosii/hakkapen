/**
 * Exchanges the test front end's API key for a short-lived V2 user token (`POST /api/v2/auth/tokens`).
 * The key stays on this server; the browser gets only the token.
 */
import { USER_ID_PATTERN } from '@aihakkalab/agent-client';
import type { MintedUsers } from './minted-users';
import { revokeUser } from './revoke';

export interface ExchangeConfig {
	gatewayUrl: string;
	apiKey: string;
	fetch?: typeof fetch;
}

export type Exchange =
	| { ok: true; body: { token: string; expires_at: string; user_id: string } }
	| { ok: false; status: number; body: { error: string; message: string } };

export async function exchangeToken(config: ExchangeConfig, ledger: MintedUsers, loginId: string, userId: unknown): Promise<Exchange> {
	if (typeof userId !== 'string' || !USER_ID_PATTERN.test(userId)) {
		return { ok: false, status: 400, body: { error: 'invalid_user_id', message: 'The user ID is invalid.' } };
	}
	if (!config.apiKey || !config.gatewayUrl) {
		return { ok: false, status: 503, body: { error: 'testui_not_configured', message: 'The test front end has no API key.' } };
	}
	if (ledger.hasEnded(loginId)) return { ok: false, status: 401, body: { error: 'login_required', message: 'Log in first.' } };
	// Record before minting: a login that ends while the token is being issued still revokes this user.
	const known = ledger.usersOf(loginId).includes(userId);
	ledger.record(loginId, userId);
	const send = config.fetch ?? fetch;
	let response: Response;
	try {
		response = await send(config.gatewayUrl.replace(/\/$/, '') + '/api/v2/auth/tokens', {
			method: 'POST',
			headers: { Authorization: `Bearer ${config.apiKey}`, 'X-User-ID': userId }
		});
	} catch {
		if (!known) ledger.unrecord(loginId, userId);
		return { ok: false, status: 503, body: { error: 'gateway_unavailable', message: 'The V2 gateway is unreachable.' } };
	}
	if (!response.ok) {
		if (!known) ledger.unrecord(loginId, userId);
		// Never pass the gateway's answer through: it concerns our API key, not the browser.
		await response.body?.cancel();
		return { ok: false, status: 503, body: { error: 'token_exchange_failed', message: 'The token could not be issued.' } };
	}
	const issued = (await response.json()) as { token: string; expires_at: string; user_id: string };
	if (ledger.hasEnded(loginId)) {
		// The login ended while this token was being issued, maybe after its users were revoked: revoke again.
		if (!(await revokeUser(config, userId))) {
			// Not handed out either way; it expires on its own (15 minutes by default).
			console.error(JSON.stringify({ ts: new Date().toISOString(), level: 'ERROR', logger: 'testui.tokens', layer: 'testui', message: 'late_token_revoke_failed', login_id: loginId }));
		}
		return { ok: false, status: 401, body: { error: 'login_required', message: 'Log in first.' } };
	}
	return { ok: true, body: { token: issued.token, expires_at: issued.expires_at, user_id: issued.user_id } };
}
