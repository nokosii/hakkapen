/**
 * Console state: the cross-user session list and the open conversation.
 *
 * Every request belongs to a generation. Opening another conversation or
 * refreshing starts a new one and aborts the old requests, so a late response
 * can never land in another conversation. A refusal (the server's key cannot
 * read) clears every panel. Only non-content selection state (user filter,
 * open conversation ID) and the view switches (list open, all details shown)
 * live outside responses, and only in memory: a reload starts from the
 * defaults. Nothing polls and nothing streams: data is the last successful
 * read until the reader refreshes.
 */
import { useCallback, useEffect, useRef, useState } from 'react';

import { ConsoleError, type ConsoleErrorCode, listSessions, readHistory, readSession, type SessionPage } from './api';
import { firstPage, type HistoryEntry, prependPage } from './history';
import type { ConsoleSession } from './model';

export type Phase = 'checking' | 'ready' | 'forbidden' | 'unavailable';

/** One stored snapshot. A failed read shows its error and no stale data. */
export interface Resource<T> {
	status: 'idle' | 'loading' | 'ready' | 'error';
	data: T;
	error: ConsoleErrorCode | null;
}

export type ListState = Resource<SessionPage>;

export interface ConversationState {
	sessionId: string;
	status: 'loading' | 'ready' | 'error';
	error: ConsoleErrorCode | null;
	entries: HistoryEntry[];
	cursor: string | null;
	hasMore: boolean;
	older: 'idle' | 'loading' | 'error';
	olderError: ConsoleErrorCode | null;
	/** Bumped when the history is replaced by the latest page. */
	resetCount: number;
	/** Bumped when an older page is prepended. */
	prependCount: number;
	/** The session's own summary, read beside its history. */
	detail: Resource<ConsoleSession | null>;
}

const KEYS = ['list', 'history', 'detail'] as const;
type Key = (typeof KEYS)[number];

const EMPTY_LIST: SessionPage = { items: [], has_more: false };
const idle = <T,>(data: T): Resource<T> => ({ status: 'idle', data, error: null });

function codeOf(error: unknown): ConsoleErrorCode | null {
	if (error instanceof ConsoleError) return error.code;
	// Aborted by a newer generation: not an error to show.
	if (error instanceof DOMException && error.name === 'AbortError') return null;
	return 'unavailable';
}

export function useConsole() {
	const [phase, setPhase] = useState<Phase>('checking');
	const [userId, setUserId] = useState<string | null>(null);
	const [list, setList] = useState<ListState>(idle(EMPTY_LIST));
	const [conversation, setConversation] = useState<ConversationState | null>(null);
	// View switches of this page load: never written to the URL, a cookie or browser storage.
	const [listOpen, setListOpen] = useState(true);
	const [allDetails, setAllDetails] = useState(false);

	const generation = useRef(0);
	const conversationRun = useRef(0);
	const controllers = useRef(Object.fromEntries(KEYS.map((key) => [key, new AbortController()])) as Record<Key, AbortController>);

	const abort = (keys: readonly Key[]) => keys.forEach((key) => controllers.current[key].abort());

	const renew = (key: Key) => {
		controllers.current[key].abort();
		controllers.current[key] = new AbortController();
		return controllers.current[key].signal;
	};

	/** No access anywhere clears every panel and voids every pending read. */
	const failGlobally = useCallback((code: ConsoleErrorCode) => {
		if (code !== 'forbidden') return false;
		generation.current += 1;
		conversationRun.current += 1;
		abort(KEYS);
		setList(idle(EMPTY_LIST));
		setConversation(null);
		setUserId(null);
		setListOpen(true);
		setAllDetails(false);
		setPhase(code);
		return true;
	}, []);

	const loadList = useCallback((first: boolean) => {
		const owner = generation.current;
		const signal = renew('list');
		setList((previous) => ({ ...previous, status: 'loading', error: null }));
		listSessions(signal).then(
			(data) => {
				if (owner !== generation.current || signal.aborted) return;
				setList({ status: 'ready', data, error: null });
				if (first) setPhase('ready');
			},
			(error) => {
				const code = codeOf(error);
				if (!code || owner !== generation.current) return;
				if (failGlobally(code)) return;
				if (first) setPhase('unavailable');
				else setList({ status: 'error', data: EMPTY_LIST, error: code });
			},
		);
	}, [failGlobally]);

	const select = useCallback((sessionId: string) => {
		const owner = generation.current;
		const run = ++conversationRun.current;
		const current = () => owner === generation.current && run === conversationRun.current;
		const history = renew('history');
		const detail = renew('detail');
		setConversation((previous) => ({
			sessionId, status: 'loading', error: null, entries: [], cursor: null, hasMore: false,
			older: 'idle', olderError: null,
			resetCount: (previous?.resetCount ?? 0) + 1, prependCount: previous?.prependCount ?? 0,
			detail: { status: 'loading', data: null, error: null },
		}));
		readHistory(sessionId, null, history).then(
			(page) => {
				if (!current()) return;
				setConversation((latest) => latest && {
					...latest, status: 'ready', entries: firstPage(page.items),
					cursor: page.next_cursor, hasMore: page.has_more, resetCount: latest.resetCount + 1,
				});
			},
			(error) => {
				const code = codeOf(error);
				if (!code || !current()) return;
				if (!failGlobally(code)) setConversation((latest) => latest && { ...latest, status: 'error', error: code });
			},
		);
		readSession(sessionId, detail).then(
			(data) => {
				if (current()) setConversation((latest) => latest && { ...latest, detail: { status: 'ready', data, error: null } });
			},
			(error) => {
				const code = codeOf(error);
				if (!code || !current()) return;
				if (!failGlobally(code)) setConversation((latest) => latest && { ...latest, detail: { status: 'error', data: null, error: code } });
			},
		);
	}, [failGlobally]);

	const loadOlder = useCallback(() => {
		const current = conversation;
		if (!current || current.status !== 'ready' || !current.hasMore || !current.cursor || current.older === 'loading') return;
		const owner = generation.current;
		const run = conversationRun.current;
		const signal = renew('history');
		setConversation({ ...current, older: 'loading', olderError: null });
		readHistory(current.sessionId, current.cursor, signal).then(
			(page) => {
				if (owner !== generation.current || run !== conversationRun.current) return;
				setConversation((latest) => latest && {
					...latest, entries: prependPage(page.items, latest.entries), cursor: page.next_cursor,
					hasMore: page.has_more, older: 'idle', prependCount: latest.prependCount + 1,
				});
			},
			(error) => {
				const code = codeOf(error);
				if (!code || owner !== generation.current || run !== conversationRun.current) return;
				if (!failGlobally(code)) setConversation((latest) => latest && { ...latest, older: 'error', olderError: code });
			},
		);
	}, [conversation, failGlobally]);

	const start = useCallback(() => {
		generation.current += 1;
		conversationRun.current += 1;
		abort(KEYS);
		setList(idle(EMPTY_LIST));
		setConversation(null);
		setUserId(null);
		setListOpen(true);
		setAllDetails(false);
		setPhase('checking');
		loadList(true);
	}, [loadList]);

	/** Manual refresh: every visible snapshot is read again; nothing refreshes on its own. */
	const refresh = useCallback(() => {
		loadList(false);
		if (conversation) select(conversation.sessionId);
	}, [conversation, loadList, select]);

	useEffect(() => {
		start();
		return () => {
			generation.current += 1;
			abort(KEYS);
		};
	}, [start]);

	return {
		phase, userId, list, conversation, listOpen, setListOpen, allDetails, setAllDetails,
		start, refresh, select, loadOlder, selectUser: setUserId,
	};
}

export type ConsoleState = ReturnType<typeof useConsole>;
