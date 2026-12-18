import { json, type RequestHandler } from '@sveltejs/kit';
import { config } from '$lib/server/config';
import { mintedUsers } from '$lib/server/minted-users';
import { exchangeToken } from '$lib/server/tokens';

/**
 * `POST {user_id}` → a short-lived V2 token for that simulated user; recorded under this login session.
 *
 * Anyone who reaches this route can act as any simulated user: that is the point of a test front end, and
 * why the test site must not be exposed before its login (#19) sits in front of every route, this one included.
 */
export const POST: RequestHandler = async ({ request, locals }) => {
	let userId: unknown;
	try {
		userId = ((await request.json()) as { user_id?: unknown }).user_id;
	} catch {
		userId = undefined;
	}
	const settings = config();
	if (settings.anonymousVisitors) userId = `visitor-${locals.loginId}`;
	const result = await exchangeToken(settings, mintedUsers, locals.loginId, userId);
	return json(result.body, { status: result.ok ? 200 : result.status, headers: { 'Cache-Control': 'no-store' } });
};
