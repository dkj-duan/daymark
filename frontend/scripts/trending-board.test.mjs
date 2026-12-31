import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createBoardRequests } from '../src/features/trending/boardRequests.js';

function fakeClock() {
  const pending = new Set();
  return {
    pending,
    setTimeout(fn, ms) {
      assert.equal(ms, 5000);
      pending.add(fn);
      return fn;
    },
    clearTimeout(fn) { pending.delete(fn); },
    tick() {
      const [fn] = pending;
      pending.delete(fn);
      fn();
    },
  };
}

test('切换语言时旧轮询即使已入队也不能覆盖新榜', () => {
  const clock = fakeClock();
  const requests = createBoardRequests(clock);
  const all = requests.begin();
  const loaded = [];
  all.repoll(() => loaded.push('all'));
  const [queued] = clock.pending;
  const python = requests.begin();
  assert.equal(clock.pending.size, 0);
  python.repoll(() => loaded.push('Python'));
  queued();
  assert.equal(all.current(), false);
  assert.equal(python.current(), true);
  clock.tick();
  assert.deepEqual(loaded, ['Python']);
});

test('切榜、手动刷新和卸载都会使在途响应失效', () => {
  const clock = fakeClock();
  const requests = createBoardRequests(clock);
  const old = requests.begin(true);
  const active = requests.begin();
  old.repoll(assert.fail);
  assert.equal(clock.pending.size, 0);
  active.repoll(assert.fail);
  requests.cancel();
  assert.equal(active.current(), false);
  assert.equal(clock.pending.size, 0);
  active.repoll(assert.fail);
  assert.equal(clock.pending.size, 0);
});

test('同一榜最多追 24 次，切换榜单后重新计数', () => {
  const clock = fakeClock();
  const requests = createBoardRequests(clock);
  let current = requests.begin();
  for (let i = 0; i < 24; i += 1) {
    assert.equal(current.repoll(() => { current = requests.begin(true); }), true);
    clock.tick();
  }
  assert.equal(current.repoll(assert.fail), false);
  assert.equal(clock.pending.size, 0);
  requests.begin().repoll(assert.fail);
  assert.equal(clock.pending.size, 1);
});
