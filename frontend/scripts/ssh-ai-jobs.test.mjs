import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  createSshAiJob, dropSshAiJob, putSshAiJob, sshAiHistory, sshAiJobKey, sshAiMessages, takeSshAiJob,
} from '../src/features/ssh/sshAiJobs.js';

test('切换同一主机的终端标签后保留历史、流式回复、审批和下一轮上下文', () => {
  const previous = [
    { role: 'user', content: '第一问', attachments: [{ name: '附件' }] },
    { role: 'assistant', content: '第一答', reasoning: '分析' },
    { role: 'exec', content: '执行回显' },
    { role: 'assistant', content: '一次失败', error: true },
  ];
  const key = sshAiJobKey('session-a', 'host');
  const job = createSshAiJob(previous, { role: 'user', content: '追问' }, 123);
  putSshAiJob(key, job);
  assert.equal(takeSshAiJob(sshAiJobKey('session-b', 'host')), null);
  job.reply.content = '正在排查';
  job.pendingApproval = { id: 'approval' };
  const restored = takeSshAiJob(key);
  assert.equal(restored.chatSid, 123);
  assert.equal(restored.pendingApproval.id, 'approval');
  const chat = sshAiMessages(restored);
  assert.deepEqual(chat.slice(0, 4), previous);
  assert.equal(chat.at(-1).content, '正在排查');
  assert.equal(chat.at(-1).startedAt, job.startedAt);
  assert.deepEqual(sshAiMessages(restored), chat);
  chat[chat.length - 1] = { role: 'assistant', content: '追答', streaming: false };
  assert.deepEqual(sshAiHistory(chat), [
    { role: 'user', content: '第一问' }, { role: 'assistant', content: '第一答' },
    { role: 'user', content: '追问' }, { role: 'assistant', content: '追答' },
  ]);
  dropSshAiJob(key);
  assert.equal(takeSshAiJob(key), null);
});

test('展示记录保留全部消息，仅发给模型的上下文受 60 条上限约束', () => {
  const history = Array.from({ length: 64 }, (_, i) => ({ role: 'user', content: String(i) }));
  const job = createSshAiJob(history, { role: 'user', content: '继续' }, 1);
  assert.equal(sshAiMessages(job).length, 66);
  assert.deepEqual(sshAiHistory(history), history.slice(4));
});
