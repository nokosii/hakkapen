import type { Handle } from '@sveltejs/kit';
import { config } from '$lib/server/config';
import { PROXIED_PREFIX, proxyToGateway } from '$lib/server/proxy';
import { DEVICE_PATTERN } from '$lib/server/revoke';

const LOGIN_COOKIE = 'hakka_testui_login';
const GUARD_HOOK = '/testui/guard/ended';

export const handle: Handle = async ({ event, resolve }) => {
	const settings = config();
	if (event.url.pathname === GUARD_HOOK) return resolve(event); // the guard itself; checks its token

	if (settings.guard) {
		// Behind the test site's login (#19) the front nginx asked the guard first and passes the logged-in
		// device's ID; the minted-user ledger is kept per device, so its logout revokes its V2 users.
		const device = event.request.headers.get('x-guard-device') ?? '';
		if (!DEVICE_PATTERN.test(device)) {
			return Response.json({ error: 'login_required', message: 'Log in first.' }, { status: 401 });
		}
		event.locals.loginId = device;
	} else {
		// Local development without the login: one ID per browser.
		let loginId = event.cookies.get(LOGIN_COOKIE);
		if (!loginId || !/^[0-9a-f-]{36}$/.test(loginId)) {
			loginId = crypto.randomUUID();
		}
		// Keep the same anonymous owner across browser restarts; never trust a URL user ID.
		event.cookies.set(LOGIN_COOKIE, loginId, { path: '/', httpOnly: true, sameSite: 'strict', secure: event.url.protocol === 'https:', maxAge: 60 * 60 * 24 * 365 });
		event.locals.loginId = loginId;
	}

	if (settings.proxy && event.url.pathname.startsWith(PROXIED_PREFIX)) {
		return proxyToGateway(event.request, settings.gatewayUrl, fetch, `visitor-${event.locals.loginId}`);
	}
	return resolve(event);
};
