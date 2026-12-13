import { test } from 'node:test';
import assert from 'node:assert/strict';
import { belongsToHost, queueInput } from '../src/features/ssh/session.js';

test('同名主机和同一地址不同端口不会互相复用', () => {
  const host = { id: 1, host: 'example', username: 'user', port: 22, name: 'dev' };
  assert.equal(belongsToHost({ host_key: 'h2', label: 'dev' }, host), false);
  assert.equal(belongsToHost({ host_key: 'user@example:2222' }, host), false);
  assert.equal(belongsToHost({ host_key: 'h1', label: 'old' }, host), true);
  assert.equal(belongsToHost({ host_key: 'h1', closed: true }, host), false);
});

test('输入状态不明时阻止排队回车，不自动重发', async () => {
  const pending = {};
  const sent = [];
  let resume;
  const send = async (chunk) => { sent.push(chunk); throw Error('offline'); };
  const fail = (_, reset) => { resume = reset; };
  const first = queueInput(pending, 's', 'abc', send, fail);
  queueInput(pending, 's', '\r', send, fail);
  await first;
  queueInput(pending, 's', '\r', send, fail);
  assert.deepEqual(sent, ['abc']);
  resume();
  await queueInput(pending, 's', 'x', async (chunk) => sent.push(chunk), fail);
  assert.deepEqual(sent, ['abc', 'x']);
});
