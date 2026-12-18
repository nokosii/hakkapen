import { createContext, useContext } from 'react';

import type { ConsoleState } from './useConsole';

/** The one console state, shared with the adopted official shell components. */
export const ConsoleContext = createContext<ConsoleState | null>(null);

export function useConsoleState(): ConsoleState {
	const state = useContext(ConsoleContext);
	if (!state) throw new Error('console state is missing');
	return state;
}
