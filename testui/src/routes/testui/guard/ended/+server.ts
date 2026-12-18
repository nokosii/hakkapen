import { json, type RequestHandler } from '@sveltejs/kit';
import { config } from '$lib/server/config';
import { mintedUsers } from '$lib/server/minted-users';
import { DEVICE_PATTERN, hookAuthorized, revokeLogin } from '$lib/server/revoke';

/** One JSON log line in the V2 shape (ts in UTC, level, logger, layer, message, fields). */
const logLine = (level: string, message: string, fields: Record<string, unknown>) =>
	JSON.stringify({ ts: new Date().toISOString(), level, logger: 'testui.guard', layer: 'testui', message, ...fields });

/**
 * `POST {device}` from the test site's guard (#19) when a login ended: revoke its simulated users in V2.
 * Called on the compose network only; the front nginx answers 404 for this path from outside.
 */
export const POST: RequestHandler = async ({ request }) => {
	const settings = config();
	if (!hookAuthorized(request.headers.get('authorization'), settings.guardHookToken)) {
		return json({ error: 'forbidden', message: 'Not allowed.' }, { status: 403 });
	}
	let device: unknown;
	try {
		device = ((await request.json()) as { device?: unknown }).device;
	} catch {
		device = undefined;
	}
	if (typeof device !== 'string' || !DEVICE_PATTERN.test(device)) {
		return json({ error: 'invalid_request', message: 'The request is invalid.' }, { status: 400 });
	}
	const result = await revokeLogin(settings, mintedUsers, device);
	if (!result.ok) {
		console.error(logLine('ERROR', 'login_revoke_incomplete', { device_id: device, left: result.left }));
		return json({ error: 'revoke_incomplete', message: 'Some users could not be revoked.' }, { status: 503 });
	}
	console.log(logLine('INFO', 'login_revoked', { device_id: device, revoked: result.revoked }));
	return json({ revoked: result.revoked });
};
