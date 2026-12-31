/* SSH AI 面板按终端 key 重挂（SshPage 给面板加了 key={activeId}），在途的协作 job
 * 不能跟着组件 state 一起消失：这里按「终端 sessionId（没有就退到主机键）」登记活着的
 * job，面板卸载时留下快照，重挂时领回去接着轮询——待审批卡也靠它跨标签活着。 */

const jobs = new Map();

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
