import test from 'node:test';
import assert from 'node:assert/strict';
import { Schema } from '@tiptap/pm/model';
import { findInNote, findNoteMatches } from './findInNote.js';

const schema = new Schema({
  nodes: { doc: { content: 'paragraph+' }, paragraph: { content: 'text*' }, text: {} },
  marks: { strong: {} },
});
const paragraph = (...text) => schema.node('paragraph', null, text);
const documentOf = (...blocks) => schema.node('doc', null, blocks);

test('定位首个文本节点命中，找不到时不改变选区', () => {
  const doc = documentOf(paragraph(schema.text('前文')), paragraph(schema.text('Hello World')));
  assert.deepEqual(findInNote(doc, 'WORLD other'), { from: 11, to: 16 });
  assert.equal(findInNote(doc, 'missing'), null);
});

test('篇内查找统计字面匹配，支持跨格式，避免跨段落', () => {
  const mark = schema.mark('strong');
  const doc = documentOf(paragraph(schema.text('a.'), schema.text('B', [mark]), schema.text(' a.b')),
    paragraph(schema.text('a.')), paragraph(schema.text('b')));
  assert.deepEqual(findNoteMatches(doc, 'a.b'), [{ from: 1, to: 4 }, { from: 5, to: 8 }]);
  assert.deepEqual(findNoteMatches(doc, 'a b'), []);
});
