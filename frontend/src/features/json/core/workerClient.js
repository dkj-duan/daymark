/* JSON 解析 worker 的轻客户端：解析/格式化超过阈值时把主线程让出来。
 * worker 不可用（极老 WebView）由调用方同步兜底，主路径不因此挂掉。
 */
let worker = null;
let seq = 0;
const pending = new Map();

function rejectAll(error) {
  for (const item of pending.values()) item.reject(error);
  pending.clear();
}

function ensureWorker() {
  if (worker) return worker;
  worker = new Worker(new URL('../json.worker.js', import.meta.url), { type: 'module' });
  worker.onmessage = (event) => {
    const data = event.data || {};
    const hit = pending.get(data.id);
    if (!hit) return;
    pending.delete(data.id);
    if (data.ok) hit.resolve(data);
    else hit.reject(new Error(data.error || '后台解析失败'));
  };
  worker.onerror = () => {
    rejectAll(new Error('JSON 后台线程不可用'));
    try { worker.terminate(); } catch { /* ignore */ }
    worker = null;
  };
  return worker;
}

export function workerRequest(kind, payload) {
  return new Promise((resolve, reject) => {
    let w;
    try {
      w = ensureWorker();
    } catch (e) {
      reject(e);
      return;
    }
    const id = ++seq;
    pending.set(id, { resolve, reject });
    try {
      w.postMessage({ id, kind, ...payload });
    } catch (e) {
      pending.delete(id);
      reject(e);
    }
  });
}
