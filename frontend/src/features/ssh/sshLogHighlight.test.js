import test from 'node:test';
import assert from 'node:assert/strict';
import * as hl from './sshLogHighlight.js';

test('sshLogHighlight exposes callable exports', () => {
  const fns = Object.values(hl).filter((v) => typeof v === 'function');
  assert.ok(fns.length >= 1);
});
