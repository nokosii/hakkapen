/**
 * When the details of one message are open. Three things can hold them open:
 * the pointer resting on them, keyboard focus inside them, and a click or
 * Enter that pins them. Hover and focus only peek; a pin stays until the
 * second click, and Escape closes everything.
 */
export interface DetailsState {
	pinned: boolean;
	hover: boolean;
	focus: boolean;
}

export type DetailsEvent = 'enter' | 'leave' | 'focus' | 'blur' | 'toggle' | 'dismiss';

export const DETAILS_CLOSED: DetailsState = { pinned: false, hover: false, focus: false };

export const detailsOpen = (state: DetailsState): boolean => state.pinned || state.hover || state.focus;

export function detailsStep(state: DetailsState, event: DetailsEvent): DetailsState {
	switch (event) {
		case 'enter': return { ...state, hover: true };
		case 'leave': return { ...state, hover: false };
		case 'focus': return { ...state, focus: true };
		case 'blur': return { ...state, focus: false };
		// Unpinning closes it although the pointer or focus is still there; the next visit peeks again.
		case 'toggle': return state.pinned ? DETAILS_CLOSED : { ...state, pinned: true };
		case 'dismiss': return DETAILS_CLOSED;
	}
}
