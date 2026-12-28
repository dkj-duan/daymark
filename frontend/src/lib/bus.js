/* 跨窗口域变更广播总线：让独立小窗与主窗口数据实时同步。
 * 优先走 BroadcastChannel，同时写入 localStorage 时间戳兜底（兼容跨 WebView2 实例）。
 */

const CHANNEL_NAME = 'vigil-domain-bus';
const STORAGE_KEY = 'vigil_bus_evt';
const TAB_ID = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`;

let sharedChannel = null;
function getChannel() {
  if (sharedChannel) return sharedChannel;
  if (typeof BroadcastChannel !== 'undefined') {
    try {
      sharedChannel = new BroadcastChannel(CHANNEL_NAME);
    } catch {
      sharedChannel = null;
    }
  }
  return sharedChannel;
}

export function emitDomainChange(domain, detail = {}) {
  const payload = {
    domain: String(domain || ''),
    detail,
    ts: Date.now(),
    sender: TAB_ID,
  };
  const ch = getChannel();
  if (ch) {
    try { ch.postMessage(payload); } catch { /* 通道关闭时忽略 */ }
  }
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(payload));
  } catch { /* 存储受限时忽略 */ }
  try {
    window.dispatchEvent(new CustomEvent('vigil-domain-change', { detail: payload }));
  } catch { /* 忽略 */ }
}

export function onDomainChange(domains, handler) {
  const wanted = new Set(Array.isArray(domains) ? domains : [domains]);
  const accept = (msg) => {
    if (!msg || !msg.domain) return;
    if (!wanted.has('*') && !wanted.has(msg.domain)) return;
    handler(msg);
  };

  let lastSeenTs = 0;
  const dedupAccept = (msg) => {
    if (!msg || typeof msg !== 'object') return;
    const stamp = Number(msg.ts || 0);
    if (stamp && stamp === lastSeenTs && msg.domain) return;
    lastSeenTs = stamp;
    accept(msg);
  };

  const onLocal = (e) => dedupAccept(e?.detail);
  const onStorage = (e) => {
    if (e.key !== STORAGE_KEY || !e.newValue) return;
    try {
      const parsed = JSON.parse(e.newValue);
      if (parsed.sender === TAB_ID) return;
      dedupAccept(parsed);
    } catch { /* 忽略坏数据 */ }
  };
  const onBc = (e) => {
    const parsed = e?.data;
    if (!parsed || parsed.sender === TAB_ID) return;
    dedupAccept(parsed);
  };

  const ch = getChannel();
  window.addEventListener('vigil-domain-change', onLocal);
  window.addEventListener('storage', onStorage);
  if (ch) ch.addEventListener('message', onBc);
  return () => {
    window.removeEventListener('vigil-domain-change', onLocal);
    window.removeEventListener('storage', onStorage);
    if (ch) ch.removeEventListener('message', onBc);
  };
}
