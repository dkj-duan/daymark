import test from 'node:test';
import assert from 'node:assert/strict';
import { EXCERPT_LIMIT, readExcerpt } from './fileExcerpt.js';

function sample(name, content) {
  const file = new Blob([content]);
  return Object.assign(file, { name });
}

test('日志截取最新内容，CSV 保留表头', async () => {
  const input = 'start' + 'a'.repeat(EXCERPT_LIMIT) + 'end';
  const log = await readExcerpt(sample('app.LOG', input));
  const csv = await readExcerpt(sample('data.csv', input));
  assert.equal(log.text.length, EXCERPT_LIMIT);
  assert.ok(log.text.endsWith('end'));
  assert.ok(csv.text.startsWith('start'));
  assert.ok(log.clipped && csv.clipped);
});

test('预览遮盖常见凭据，保留可读字段', async () => {
  const file = await readExcerpt(sample('demo.json', '{"password":"secret-123","name":"演示","api_key":"abc"}'));
  assert.equal(file.masked, true);
  assert.doesNotMatch(file.text, /secret-123|abc/);
  assert.match(file.text, /演示/);
});

test('拒绝私钥、敏感文件名、空文件、二进制和超大文件', async () => {
  for (const [name, value] of [['notes.txt', '-----BEGIN PRIVATE KEY-----'], ['.env.txt', 'secret'],
    ['a.log', ''], ['a.md', 'a\0b'], ['a.csv', 'a'.repeat(5 * 1024 * 1024 + 1)]]) {
    await assert.rejects(readExcerpt(sample(name, value)));
  }
});
