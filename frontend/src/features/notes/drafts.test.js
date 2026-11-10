import test from 'node:test';
import assert from 'node:assert/strict';
import { clearDraft, draftMatchesBase, readDraft, writeDraft } from './drafts.js';

test('草稿按笔记隔离，旧的保存回包不能删除新草稿', () => {
  const values = new Map();
  const storage = { getItem: (k) => values.get(k) || null,
    setItem: (k, v) => values.set(k, v), removeItem: (k) => values.delete(k) };
  const base = { rev: 2, rev_at: 123, device_id: 'a' };
  const saved = { title: '题', body: '旧', tags: '', folder: '' };
  const latest = { ...saved, body: '新' };
  writeDraft(storage, 'a', latest, base);
  writeDraft(storage, 'b', saved, base);
  assert.equal(clearDraft(storage, 'a', saved), false);
  assert.equal(readDraft(storage, 'a').snapshot.body, '新');
  assert.equal(draftMatchesBase(readDraft(storage, 'a'), base), true);
  assert.equal(draftMatchesBase(readDraft(storage, 'a'), { ...base, rev_at: 124 }), false);
  assert.equal(clearDraft(storage, 'a', latest), true);
  assert.equal(readDraft(storage, 'b').snapshot.body, '旧');
});
