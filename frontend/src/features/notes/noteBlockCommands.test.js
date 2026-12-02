import test from 'node:test';
import assert from 'node:assert/strict';
import { matchNoteBlocks, readEmptyNoteRange, readSlashRange } from './noteBlockCommands.js';

function selection(text, type = 'paragraph', overrides = {}) {
  return { empty: true, $from: { depth: 1, start: () => 4, pos: 4 + text.length,
    parentOffset: text.length, parent: { textContent: text, content: { size: text.length }, type: { name: type } },
    ...overrides } };
}

test('斜杠只在独立正文段落中触发，兼容全角输入', () => {
  assert.deepEqual(readSlashRange(selection('／表格')), { from: 4, to: 7, query: '表格' });
  assert.equal(readSlashRange(selection('前文 /h1')), null);
  assert.equal(readSlashRange(selection('/h1', 'codeBlock')), null);
  assert.equal(readSlashRange(selection('/h1', 'paragraph', { depth: 3 })), null);
  assert.deepEqual(matchNoteBlocks('标题2').map(({ id }) => id), ['h2']);
});

test('空行加号只在正文空段落出现，图片命令要求当前编辑器支持附件', () => {
  assert.deepEqual(readEmptyNoteRange(selection('')), { from: 4, to: 4, query: '' });
  assert.equal(readEmptyNoteRange(selection('正文')), null);
  assert.equal(readEmptyNoteRange(selection('', 'paragraph', { depth: 2 })), null);
  assert.equal(readEmptyNoteRange(selection('', 'codeBlock')), null);
  assert.deepEqual(matchNoteBlocks('图片'), []);
  assert.deepEqual(matchNoteBlocks('图片', { canInsertImages: true }).map(({ id }) => id), ['image']);
});
