import { describe, expect, it } from 'vitest';

import { count, elapsed, percent, seconds, stamp } from '../../src/console/format';

describe('seconds', () => {
	it('rounds to one decimal and keeps a tiny duration as 0.0, never as missing', () => {
		expect(seconds(0.04)).toBe('0.0 秒');
		expect(seconds(1.24)).toBe('1.2 秒');
		expect(seconds(1.26)).toBe('1.3 秒');
		expect(seconds(30)).toBe('30.0 秒');
		expect(seconds(0)).toBe('0.0 秒');
	});

	it('says 無紀錄 for a value that is not a finite number', () => {
		expect(seconds(Number.NaN)).toBe('無紀錄');
		expect(seconds(Number.POSITIVE_INFINITY)).toBe('無紀錄');
	});
});

describe('compact elapsed time', () => {
	it('shows seconds to one decimal below a minute', () => {
		expect(elapsed(0.04)).toBe('0.0s');
		expect(elapsed(5)).toBe('5.0s');
		expect(elapsed(1.26)).toBe('1.3s');
		expect(elapsed(59.94)).toBe('59.9s');
	});

	it('carries a rounded-up minute instead of showing 60.0s', () => {
		expect(elapsed(59.96)).toBe('1m');
		expect(elapsed(119.96)).toBe('2m');
	});

	it('keeps one decimal on the seconds part of minutes and whole units above an hour', () => {
		expect(elapsed(150.26)).toBe('2m30.3s');
		expect(elapsed(120)).toBe('2m');
		expect(elapsed(3 * 3600 + 59)).toBe('3h');
		expect(elapsed(2 * 86400)).toBe('2d');
		expect(elapsed(45 * 86400)).toBe('1mo');
		expect(elapsed(800 * 86400)).toBe('2y');
	});

	it('has no duration for times that cannot be read', () => {
		expect(elapsed(Number.NaN)).toBeNull();
		expect(elapsed(Number.POSITIVE_INFINITY)).toBeNull();
	});
});

describe('token counts', () => {
	it('has nothing to show for a missing, null, zero or non-numeric count', () => {
		for (const value of [undefined, null, 0, '12', Number.NaN, -3]) expect(count(value)).toBeNull();
	});

	it('shows a positive count as stored', () => {
		expect(count(1200)).toBe('1200');
	});
});

describe('percent', () => {
	it('is a percentage to one decimal when the denominator is valid', () => {
		expect(percent(2, 3)).toBe('66.7%');
		expect(percent(80, 80)).toBe('100.0%');
	});

	it('is absent for a missing, zero or smaller denominator and for an empty part', () => {
		expect(percent(5, 0)).toBeNull();
		expect(percent(5, null)).toBeNull();
		expect(percent(5, undefined)).toBeNull();
		expect(percent(0, 10)).toBeNull();
		expect(percent(null, 10)).toBeNull();
		// Stored history has rows whose cached count exceeds the input count: no ratio is guessed.
		expect(percent(2048, 1200)).toBeNull();
	});
});

describe('stored timestamps', () => {
	it('keeps a timestamp with its zone exactly as stored', () => {
		expect(stamp('2031-03-01T08:00:00Z')).toBe('2031-03-01T08:00:00Z');
		expect(stamp('2031-03-01T08:00:00.123+08:00')).toBe('2031-03-01T08:00:00.123+08:00');
	});

	it('says so when the stored timestamp has no zone, and never adds one', () => {
		expect(stamp('2031-03-01T08:00:00')).toBe('2031-03-01T08:00:00（儲存值未含時區）');
		expect(stamp('2031-03-01 08:00:00.123456')).toBe('2031-03-01 08:00:00.123456（儲存值未含時區）');
	});

	it('leaves text that is not a timestamp alone', () => {
		expect(stamp('not a time')).toBe('not a time');
		expect(stamp('')).toBe('');
	});
});

describe('display zone', () => {
	it('shows stored UTC times as Taiwan time and groups days by Taiwan’s date', async () => {
		const { formatActivity, isTodayInTaiwan } = await import('../../src/console/text');
		// 16:30 UTC is 00:30 the next day in Taipei.
		const at = new Date('2031-03-01T16:30:00Z');
		const inZone = (timeZone: string) =>
			new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short', timeZone }).format(at);
		expect(formatActivity(at.toISOString())).toBe(inZone('Asia/Taipei'));
		expect(formatActivity(at.toISOString())).not.toBe(inZone('UTC'));
		const now = new Date('2031-03-02T01:00:00Z');
		expect(isTodayInTaiwan('2031-03-01T16:30:00Z', now)).toBe(true);
		expect(isTodayInTaiwan('2031-03-01T15:30:00Z', now)).toBe(false);
		expect(isTodayInTaiwan('not a time', now)).toBe(false);
	});
});
