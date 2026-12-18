/**
 * Stored-snapshot shapes of the administrator reads, and the pure adapters
 * the shell uses. Nothing here guesses: a missing value stays missing.
 */

/** One session of any user, as the gateway's `/api/v2/admin/sessions` returns it. */
export interface ConsoleSession {
	session_id: string;
	user_id: string;
	title: string | null;
	created_at: string;
	activity_at: string;
	message_count: number;
	deleted: boolean;
	deleted_at: string | null;
}

/** The users who own the listed sessions, in first-seen (newest activity) order. */
export function usersOf(sessions: ConsoleSession[]): string[] {
	return [...new Set(sessions.map((session) => session.user_id))];
}

/** The listed sessions of one user, or all of them for `null`. */
export function sessionsForUser(sessions: ConsoleSession[], userId: string | null): ConsoleSession[] {
	return userId === null ? sessions : sessions.filter((session) => session.user_id === userId);
}
