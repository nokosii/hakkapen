/**
 * Display rules shared by every stored fact the console shows: seconds to one
 * decimal, token counts that are only shown when there is something to count,
 * and ratios that need a valid denominator.
 *
 * These only shape what is read on screen. Sorting, thresholds and statistics
 * keep the stored number, and the raw data keeps every stored value.
 */
import { text } from './text';

/** Tenths of a second, rounded half up: 0.04 is 0, never a missing value. */
const tenths = (value: number): number => Math.round(value * 10);

/** A duration in seconds, to one decimal. */
export function seconds(value: number): string {
	return Number.isFinite(value) ? text.seconds((tenths(value) / 10).toFixed(1)) : text.noRecord;
}

/**
 * A compact elapsed time for badges: seconds to one decimal (`4.5s`,
 * `2m30.5s`), and only the leading whole unit from an hour up, where a
 * fraction of a second says nothing. Stored times that cannot be read give
 * no duration (null) rather than a made-up one.
 */
export function elapsed(value: number): string | null {
	if (!Number.isFinite(value)) return null;
	const total = tenths(value);
	if (total < 600) return `${(total / 10).toFixed(1)}s`;
	if (total < 36_000) {
		const rest = total % 600;
		return `${Math.floor(total / 600)}m${rest === 0 ? '' : `${(rest / 10).toFixed(1)}s`}`;
	}
	const whole = total / 10;
	if (whole < 86_400) return `${Math.floor(whole / 3600)}h`;
	// 30.44 and 365.25 days: the average month and year.
	if (whole < 2_629_746) return `${Math.floor(whole / 86_400)}d`;
	if (whole < 31_556_952) return `${Math.floor(whole / 2_629_746)}mo`;
	return `${Math.floor(whole / 31_556_952)}y`;
}

const positive = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value) && value > 0;

/** A stored count worth a line: missing, null, 0 and anything that is not a count have none. */
export function count(value: unknown): string | null {
	return positive(value) ? String(value) : null;
}

/** `part ÷ whole` as a percentage, only when both are counts and the part fits in the whole. */
export function percent(part: unknown, whole: unknown): string | null {
	return positive(part) && positive(whole) && part <= whole ? `${((part / whole) * 100).toFixed(1)}%` : null;
}

const ZONELESS = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/;

/**
 * A stored timestamp text, verbatim. One stored without a zone says so: the
 * zone is not in the record, so none is added or assumed.
 */
export function stamp(value: string): string {
	return ZONELESS.test(value) ? text.zoneless(value) : value;
}

/**
 * A recorded UTC time (Unix seconds) as text that carries its zone. A value
 * that is not a readable time gives none, so the caller says it is unrecorded.
 */
export function utc(value: unknown): string | null {
	if (typeof value !== 'number' || !Number.isFinite(value)) return null;
	const date = new Date(value * 1000);
	return Number.isNaN(date.getTime()) ? null : date.toISOString();
}
