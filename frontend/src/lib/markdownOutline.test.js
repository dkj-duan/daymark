import assert from 'node:assert/strict';
import test from 'node:test';
import { markdownHeadings } from './markdownOutline.js';

test('提取 ATX 与 Setext 标题，忽略代码围栏里的井号', () => {
  const md = [
    '# 总览',
    '',
    '正文',
    '',
    '## 二级',
    '',
    '```md',
    '# 这不是标题',
    '```',
    '',
    '三级标题',
    '---',
    '',
    '### 带 **格式** 的标题',
  ].join('\n');
  assert.deepEqual(markdownHeadings(md), [
    { level: 1, text: '总览' },
    { level: 2, text: '二级' },
    { level: 2, text: '三级标题' },
    { level: 3, text: '带 格式 的标题' },
  ]);
});

test('没有标题返回空数组', () => {
  assert.deepEqual(markdownHeadings('正文\n\n- 列表'), []);
});
