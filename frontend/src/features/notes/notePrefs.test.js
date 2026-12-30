import test from 'node:test';
import assert from 'node:assert/strict';

function installStorage(initial = {}) {
  const data = new Map(Object.entries(initial));
  globalThis.localStorage = {
    getItem: (k) => (data.has(k) ? data.get(k) : null),
    setItem: (k, v) => { data.set(k, String(v)); },
    removeItem: (k) => { data.delete(k); },
  };
  return data;
}

const mod = await import('./notePrefs.js');

test('last note uid round trips and clears', () => {
  const data = installStorage();
  assert.equal(mod.readLastNoteUid(), '');
  mod.writeLastNoteUid('abc');
  assert.equal(data.get(mod.LAST_NOTE_KEY), 'abc');
  assert.equal(mod.readLastNoteUid(), 'abc');
  mod.writeLastNoteUid('');
  assert.equal(mod.readLastNoteUid(), '');
});

test('prefBool treats "0" as false and missing as fallback', () => {
  installStorage({ a: '0', b: '1' });
  assert.equal(mod.prefBool('a', true), false);
  assert.equal(mod.prefBool('b', false), true);
  assert.equal(mod.prefBool('missing', true), true);
});

test('prefNum clamps and ignores garbage', () => {
  installStorage({ n: '9999', m: 'abc', k: '300' });
  assert.equal(mod.prefNum('n', 292, 220, 420), 420);
  assert.equal(mod.prefNum('m', 292, 220, 420), 292);
  assert.equal(mod.prefNum('k', 292, 220, 420), 300);
  assert.equal(mod.prefNum('none', 292, 220, 420), 292);
});

test('storage failures fall back instead of throwing', () => {
  globalThis.localStorage = {
    getItem() { throw new Error('denied'); },
    setItem() { throw new Error('denied'); },
    removeItem() { throw new Error('denied'); },
  };
  assert.equal(mod.readLastNoteUid(), '');
  assert.equal(mod.prefBool('x', true), true);
  assert.equal(mod.prefNum('x', 5, 1, 9), 5);
  assert.doesNotThrow(() => mod.writeLastNoteUid('z'));
});

test('isImageFile checks mime then extension', () => {
  assert.equal(mod.isImageFile({ type: 'image/png', name: 'x' }), true);
  assert.equal(mod.isImageFile({ type: '', name: 'a.WEBP' }), true);
  assert.equal(mod.isImageFile({ type: 'text/plain', name: 'a.txt' }), false);
  assert.equal(mod.isImageFile(null), false);
});
