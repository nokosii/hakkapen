import { env } from '$env/dynamic/private';

/** Server-only settings. The API key is read here and never reaches browser code. */
export const config = () => ({
 gatewayUrl: env.HAKKA_TESTUI_LOCAL_CHAT_URL || env.HAKKA_TESTUI_GATEWAY_URL || 'https://hakkagpt.ouob.net',
 apiKey: env.HAKKA_TESTUI_LOCAL_CHAT_URL ? (env.HAKKA_LOCAL_API_KEY || 'local-prototype') : (env.HAKKA_TESTUI_API_KEY ?? ''),
 anonymousVisitors: env.HAKKA_DEPLOYMENT_MODE === 'render',
	/** `0` when a front proxy already routes `/api/v2/assistant/` to the gateway. */
	proxy: env.HAKKA_TESTUI_PROXY !== '0',
	/** `1` behind the test site's login (#19): the front nginx names the logged-in device. */
	guard: env.HAKKA_TESTUI_GUARD === '1',
	/** The token the guard sends when a login ended (`/testui/guard/ended`). */
	guardHookToken: env.HAKKA_TESTUI_GUARD_HOOK_TOKEN ?? ''
});
