import { describe, expect, it } from 'vitest';

import { type ConsoleSession, sessionsForUser, usersOf } from '../../src/console/model';

const session = (id: string, user: string): ConsoleSession => ({
	session_id: id, user_id: user, title: null, created_at: '2031-01-01T00:00:00Z',
	activity_at: '2031-01-01T00:00:00Z', message_count: 0, deleted: false, deleted_at: null,
});

describe('user filter', () => {
	const sessions = [session('a', 'u2'), session('b', 'u1'), session('c', 'u2')];

	it('lists each owner once, newest activity first', () => {
		expect(usersOf(sessions)).toEqual(['u2', 'u1']);
	});

	it('keeps every session for all users and only that user’s otherwise', () => {
		expect(sessionsForUser(sessions, null).map((s) => s.session_id)).toEqual(['a', 'b', 'c']);
		expect(sessionsForUser(sessions, 'u2').map((s) => s.session_id)).toEqual(['a', 'c']);
		expect(sessionsForUser(sessions, 'nobody')).toEqual([]);
	});
});
