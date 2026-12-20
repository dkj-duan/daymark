import assert from 'node:assert/strict';
import test from 'node:test';
import { formattedJson, textMatches, textPages } from './previewText.js';

test('分段优先换行，超长行不拆开表情符号', () => {
  const text = '1234\n12345😀123456';
  const pages = textPages(text, 6);
  assert.deepEqual(pages, [0, 5, 10, 16]);
  const parts = pages.map((offset, i) => text.slice(offset, pages[i + 1]));
  assert.equal(parts.join(''), text);
  assert.ok(parts.every(part => !/^[\uDC00-\uDFFF]/.test(part)));
});

test('按字面量匹配并限制命中数量', () => {
  assert.deepEqual(textMatches('LOG[a.*] log[A.*]', '[a.*]'), [3, 12]);
  assert.deepEqual(textMatches('abc', ''), []);
  assert.equal(textMatches('x'.repeat(512 * 1024), 'x').length, 5000);
});

test('JSON 排版保留重复字段、整数精度、转义和空容器', () => {
  const input = '{"x":1234567890123456789,"x":{},"s":["a\\"b,[]",true,null,[]]}';
  const pretty = formattedJson(input);
  assert.match(pretty, /1234567890123456789/);
  assert.equal(pretty.match(/"x"/g).length, 2);
  assert.deepEqual(JSON.parse(pretty), JSON.parse(input));
  assert.equal(formattedJson('{"a":'), '');
  assert.equal(formattedJson('['.repeat(1000) + ']'.repeat(1000)), '');
});
