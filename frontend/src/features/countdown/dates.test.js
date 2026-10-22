import test from 'node:test';
import assert from 'node:assert/strict';
import { bigNumber, fullDayText, isToday, nextDayText, progressOf } from './dates.js';

test('date text includes weekday and handles missing dates', () => {
  assert.equal(fullDayText('2026-10-22'), '2026年10月22日 · 星期四');
  assert.equal(fullDayText(''), '');
  assert.equal(fullDayText('invalid'), '');
});

test('progress formats server values without consulting the browser clock', () => {
  const result = progressOf({ progress: {
    mode: 'countdown', pct: 50, start_day: '2026-12-21', end_day: '2027-01-10',
    elapsed_days: 10, total_days: 20, remaining_days: 10,
  } });
  assert.equal(result.pct, 50);
  assert.equal(result.fromText, '2026.12.21');
  assert.equal(result.toText, '2027.01.10');
  assert.equal(result.fromLabel, '开始记录');
  assert.equal(result.caption, '已走过 10 天 · 还剩 10 天');
});

test('cycle and completed progress have explicit labels', () => {
  const progress = { mode: 'cycle', pct: 100, start_day: '2026-10-15',
    end_day: '2026-10-22', elapsed_days: 7, total_days: 7, remaining_days: 0 };
  assert.equal(progressOf({ progress }).caption, '已走过 7 天 · 今天就是这一天');
  assert.equal(progressOf({ progress }).title, '本轮进度');
  assert.equal(progressOf({ progress: { ...progress, mode: 'passed' } }).caption, '这一天已经过去 7 天');
});

test('missing progress is not fabricated from dates', () => {
  assert.equal(progressOf(null), null);
  assert.equal(progressOf({ day: '2026-11-01', next_day: '2026-11-01' }), null);
});

test('future anniversaries use their starting date, not an earlier annual recurrence', () => {
  const item = { kind: 'anniversary', day: '2027-12-01', next_day: '2026-12-01', days_left: 0, days_since: -365 };
  assert.equal(isToday(item), false);
  assert.equal(nextDayText(item), '2027年12月1日');
  assert.deepEqual(bigNumber(item), { big: 365, unit: '天后' });
});

test('existing day counts retain their meaning', () => {
  assert.deepEqual(bigNumber({ kind: 'anniversary', days_since: 365 }), { big: 365, unit: '天' });
  assert.deepEqual(bigNumber({ days_left: null, days_since: 7 }), { big: 7, unit: '天前' });
  assert.deepEqual(bigNumber({ days_left: 10 }), { big: 10, unit: '天后' });
});
