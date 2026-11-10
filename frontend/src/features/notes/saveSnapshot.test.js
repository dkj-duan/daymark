import test from 'node:test';
import assert from 'node:assert/strict';
import { isSameNoteSnapshot } from './saveSnapshot.js';

test('保存回包不能确认之后修改的正文、标签或分组', () => {
  const saved = { title: '笔记', body: '正文', tags: '工作', folder: '' };
  assert.equal(isSameNoteSnapshot({ ...saved }, saved), true);
  for (const change of [{ body: '新正文' }, { tags: '生活' }, { folder: '项目' }]) {
    assert.equal(isSameNoteSnapshot({ ...saved, ...change }, saved), false);
  }
});
