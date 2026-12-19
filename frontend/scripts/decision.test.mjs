/** node --test frontend/scripts/decision.test.mjs */
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  COIN_HITS, DICE_HITS, DICE_REST, coinNextRotation, coinPose, dicePose,
  rollDice, wheelAngle, wheelIndexOf, wheelSpin,
} from '../src/features/decision/roll.js';

const close = (a, b) => assert.ok(Math.abs(a - b) < 1e-7, `${a} != ${b}`);

test('连续抛掷始终从上一面出发，三次触地与声音同帧', () => {
  for (const start of [0, 180]) {
    for (const face of [0, 1]) {
      const end = coinNextRotation(start, face, { turns: 2 });
      close(coinPose(0, start, end).spin, start);
      close(coinPose(1, start, end).spin % 360, face * 180);
      for (const t of COIN_HITS) close(coinPose(t, start, end).h, 0);
    }
  }
});

test('骰子终态与上报顶面一致，逐颗延迟不改变终态', () => {
  const prev = { rx: -270, ry: -180, rz: 7 };
  for (let n = 1; n <= 6; n++) {
    const dice = rollDice(n);
    assert.equal(dice.length, n);
    for (const die of dice) {
      const a = dicePose(0, die, prev);
      const b = dicePose(1, die, prev);
      assert.deepEqual([a.spinX, a.spinY, a.spinZ], [prev.rx, prev.ry, prev.rz]);
      const [rx, ry] = DICE_REST[die.value];
      close((b.spinX-rx) % 360, 0);
      close((b.spinY-ry) % 360, 0);
      close(b.spinZ, die.rz);
      for (const t of DICE_HITS) {
        const u = die.delay + t * (1-die.delay);
        close(dicePose(u, die, prev).h, 0);
      }
    }
  }
});

test('2 至 16 格连续旋转始终向前，指针落在选中格中心', () => {
  let from = 0;
  for (let n = 2; n <= 16; n++) {
    for (let round = 0; round < 10; round++) {
      const { index, rotation } = wheelSpin(n, from);
      let last = from;
      for (let frame = 1; frame <= 200; frame++) {
        const angle = wheelAngle(frame / 200, from, rotation);
        assert.ok(angle >= last);
        last = angle;
      }
      close(last, rotation);
      assert.equal(wheelIndexOf(last, n), index);
      close(360 - last % 360, (index + .5) * 360 / n);
      from = last % 360;
    }
  }
});
