import test from 'node:test';
import assert from 'node:assert/strict';
import { hasNewNoteContent } from './newNote.js';

test('空白或仅选择分组不会创建笔记', () => {
  assert.equal(hasNewNoteContent({ title: '  ', body: '\n ', folder: '工作' }), false);
  assert.equal(hasNewNoteContent(null), false);
});
test('有标题或正文时允许创建', () => {
  assert.equal(hasNewNoteContent({ title: '标题', body: '' }), true);
  assert.equal(hasNewNoteContent({ title: '', body: '正文' }), true);
});
