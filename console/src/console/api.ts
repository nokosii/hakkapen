/**
 * The console's only data access: three fixed GET reads of its own server,
 * which holds the administrator API key and relays to the gateway's
 * `/api/v2/admin` reads. The page never sees, stores or sends a key, never
 * writes and never opens a stream.
 *
 * Errors carry a fixed code and never the response body, so no conversation
 * content can reach an error message, log or URL.
 */
import type { ConsoleSession } from './model';

export type ConsoleErrorCode = 'forbidden' | 'not_found' | 'invalid' | 'unavailable';

export class ConsoleError extends Error {
	readonly code: ConsoleErrorCode;
	constructor(code: ConsoleErrorCode) {
		super(code);
		this.name = 'ConsoleError';
		this.code = code;
	}
}

export interface MessagePage {
	items: unknown[];
	next_cursor: string | null;
	has_more: boolean;
}

export interface SessionPage {
	items: ConsoleSession[];
	has_more: boolean;
}

/** Relative to the page, so the console works under whatever path its server is mounted. */
export const BASE = 'api';

/** The only paths the console reads; anything else is a programming error. */
export const READ_PATHS = [/^api\/sessions(\?.*)?$/, /^api\/sessions\/[^/?]+(\?.*)?$/, /^api\/sessions\/[^/?]+\/messages(\?.*)?$/];

/** Status → fixed code. 401 and 403 both mean the server's key cannot read: shown as no access. */
export function errorCode(status: number): ConsoleErrorCode | null {
	if (status >= 200 && status < 300) return null;
	if (status === 401 || status === 403) return 'forbidden';
	if (status === 404) return 'not_found';
	if (status === 422) return 'invalid';
	return 'unavailable';
}

async function get<T>(path: string, signal: AbortSignal): Promise<T> {
	if (!READ_PATHS.some((pattern) => pattern.test(path))) throw new ConsoleError('invalid');
	let response: Response;
	try {
		response = await fetch(path, { method: 'GET', signal, cache: 'no-store', credentials: 'same-origin' });
	} catch (error) {
		if (signal.aborted) throw error;
		throw new ConsoleError('unavailable');
	}
	const code = errorCode(response.status);
	if (code) throw new ConsoleError(code);
	try {
		return (await response.json()) as T;
	} catch (error) {
		if (signal.aborted) throw error;
		throw new ConsoleError('unavailable');
	}
}

/** Optional filters are sent only when set. */
function query(filters: Record<string, string | null | undefined>): string {
	const params = new URLSearchParams();
	for (const [key, value] of Object.entries(filters)) if (value) params.set(key, value);
	const text = params.toString();
	return text ? `?${text}` : '';
}

const session = (sessionId: string) => `${BASE}/sessions/${encodeURIComponent(sessionId)}`;

/** Every user's sessions, deleted ones included, newest stored activity first. */
export function listSessions(signal: AbortSignal): Promise<SessionPage> {
	return get(`${BASE}/sessions${query({ limit: '500' })}`, signal);
}

export function readSession(sessionId: string, signal: AbortSignal): Promise<ConsoleSession> {
	return get(session(sessionId), signal);
}

/** The cursor is the server's opaque value, passed back unchanged. */
export function readHistory(sessionId: string, cursor: string | null, signal: AbortSignal): Promise<MessagePage> {
	return get(`${session(sessionId)}/messages${query({ limit: cursor ? '100' : '50', cursor })}`, signal);
}
