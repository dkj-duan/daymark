/* SSH AI 面板按终端 key 重挂（SshPage 给面板加了 key={activeId}），在途的协作 job
 * 不能跟着组件 state 一起消失：这里按「终端 sessionId（没有就退到主机键）」登记活着的
 * job，面板卸载时留下快照，重挂时领回去接着轮询——待审批卡也靠它跨标签活着。 */

const jobs = new Map();

// 面板重挂需要完整的展示记录。发给模型时才过滤执行回显和错误、裁剪历史。
export function createSshAiJob(chat, userMsg, chatSid) {
  return {
    messages: [...chat, userMsg], chatSid, pendingApproval: null,
    reply: { content: '', reasoning: '', actions: [], statusLabel: '' },
    startedAt: Date.now(),
  };
}

export function sshAiMessages(job) {
  return [...job.messages, { role: 'assistant', ...job.reply, streaming: true, startedAt: job.startedAt }];
}

export function sshAiHistory(chat) {
  return chat.filter((m) => !m.error && m.role !== 'exec').slice(-60)
    .map((m) => ({ role: m.role, content: m.content }));
}

export function sshAiJobKey(sessionId, hostKey) {
  return sessionId || hostKey || '';
}

export function takeSshAiJob(key) {
  return jobs.get(key) || null;
}

export function putSshAiJob(key, job) {
  if (key) jobs.set(key, job);
}

export function dropSshAiJob(key) {
  jobs.delete(key);
}
