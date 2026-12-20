/**
 * Same-origin pass-through of `/api/v2/assistant/*` to the V2 gateway, for running the test front end
 * without the test site's front nginx (which routes these paths to the gateway itself).
 *
 * It forwards only what the browser sent (its user token, body and content headers) and adds nothing:
 * the API key never travels this way. Auth routes (`/api/v2/auth/*`) are not passed through.
 */
const FORWARDED_REQUEST = ['authorization', 'content-type', 'accept'];
const FORWARDED_RESPONSE = ['content-type', 'cache-control', 'x-request-id', 'x-accel-buffering'];
export const PROXIED_PREFIX = '/api/v2/assistant/';

export async function proxyToGateway(request: Request, gatewayUrl: string, send: typeof fetch = fetch, owner?: string): Promise<Response> {
	const url = new URL(request.url);
	const headers = new Headers();
	for (const name of FORWARDED_REQUEST) {
		const value = request.headers.get(name);
		if (value) headers.set(name, value);
	}
	const hasBody = !['GET', 'HEAD'].includes(request.method);
	if (owner) headers.set('X-Hakka-Owner', owner);
	let upstream: Response;
	try {
		upstream = await send(gatewayUrl.replace(/\/$/, '') + url.pathname + url.search, {
			method: request.method,
			headers,
			body: hasBody ? await request.arrayBuffer() : undefined,
			signal: request.signal
		});
	} catch {
		return Response.json({ error: 'gateway_unavailable', message: 'The V2 gateway is unreachable.' }, { status: 503 });
	}
	const out = new Headers();
	for (const name of FORWARDED_RESPONSE) {
		const value = upstream.headers.get(name);
		if (value) out.set(name, value);
	}
	return new Response(upstream.body, { status: upstream.status, headers: out });
}
