import { describe, expect, it } from 'vitest';

import { detailsOpen, detailsStep, type DetailsState } from '../../src/console/details';

const CLOSED: DetailsState = { pinned: false, hover: false, focus: false };
const run = (...events: Parameters<typeof detailsStep>[1][]) => events.reduce(detailsStep, CLOSED);

describe('message details disclosure', () => {
	it('is closed until something opens it', () => {
		expect(detailsOpen(CLOSED)).toBe(false);
	});

	it('peeks while the pointer is over it and closes when the pointer leaves', () => {
		expect(detailsOpen(run('enter'))).toBe(true);
		expect(run('enter', 'leave')).toEqual(CLOSED);
	});

	it('peeks while keyboard focus is inside and closes when focus leaves', () => {
		expect(detailsOpen(run('focus'))).toBe(true);
		expect(run('focus', 'blur')).toEqual(CLOSED);
	});

	it('stays open after a click or Enter even when the pointer and focus leave', () => {
		expect(detailsOpen(run('enter', 'toggle', 'leave'))).toBe(true);
		expect(detailsOpen(run('focus', 'toggle', 'blur'))).toBe(true);
		// A touch has no hover: the tap alone opens it.
		expect(detailsOpen(run('toggle'))).toBe(true);
	});

	it('closes on the second click or Enter although the pointer or focus is still there', () => {
		expect(run('enter', 'toggle', 'toggle')).toEqual(CLOSED);
		expect(run('focus', 'toggle', 'toggle')).toEqual(CLOSED);
	});

	it('closes on Escape however it was opened, and peeks again on the next visit', () => {
		expect(run('enter', 'focus', 'toggle', 'dismiss')).toEqual(CLOSED);
		expect(detailsOpen(run('enter', 'dismiss', 'leave', 'enter'))).toBe(true);
	});
});
