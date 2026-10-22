import assert from 'node:assert/strict';
import test from 'node:test';
import { looksLikeMarkdown } from './markdownPaste.js';

test('识别块级 Markdown', () => {
  for (const text of [
    '# 标题\n\n正文',
    '- 一\n- 二',
    '1. 一\n2. 二',
    '> 引用',
    '```js\nconst x = 1;\n```',
    '| a | b |\n| --- | --- |\n| 1 | 2 |',
    '标题\n===',
    '---',
  ]) {
    assert.equal(looksLikeMarkdown(text), true, text);
  }
});

test('识别行内 Markdown', () => {
  for (const text of ['**加粗**', '`code`', '[链接](https://example.com)']) {
    assert.equal(looksLikeMarkdown(text), true, text);
  }
});

test('普通段落不误判', () => {
  for (const text of [
    'hello world',
    '这句话里有 # 号但不是标题',
    '一个短横线 - 在句中',
    '2 * 3 = 6',
    '',
  ]) {
    assert.equal(looksLikeMarkdown(text), false, text);
  }
});
