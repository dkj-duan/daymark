import test from 'node:test';
import assert from 'node:assert/strict';
import { findInNote } from './findInNote.js';

test('定位首个文本节点命中，找不到时不改变选区', () => {
  const doc = { descendants: (visit) => {
    visit({ isText: true, text: '前文' }, 1);
    visit({ isText: true, text: 'Hello World' }, 8);
  } };
  assert.deepEqual(findInNote(doc, 'WORLD other'), { from: 14, to: 19 });
  assert.equal(findInNote(doc, 'missing'), null);
});
