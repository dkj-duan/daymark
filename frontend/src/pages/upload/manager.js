/* 全局上传管理器（模块级单例）：上传状态不挂在页面组件上，
   切换菜单 / 页面卸载都不丢，进度浮层在 App 级订阅展示。
   两阶段：XHR 本机接收（upload.onprogress）→ 轮询 /api/uploads
   里本行 progress（真实 OSS 进度）；状态变化通过 subscribe 广播。
   event 带自增 seq，订阅方用它跳过挂载前的旧事件（避免重复提示）。 */

import { api } from '../../lib/api.js';

const state = {
  phase: 'idle',    // idle | send | put
  stage: 'send',    // send | put
  pct: 0,
  name: '',
  size: 0,
  jobId: null,
  minimized: false, // 全屏浮层是否已收到角落悬浮球
  event: null,      // { seq, type: done|error|cancelled, id, msg }
};

let seq = 0;
const listeners = new Set();
let pollTimer = null;
let xhr = null;

const emit = (rows) => { listeners.forEach((fn) => fn({ ...state }, rows)); };
const set = (patch, rows) => { Object.assign(state, patch); emit(rows); };

export function getUploadState() { return { ...state }; }
export function subscribeUpload(fn) { listeners.add(fn); return () => listeners.delete(fn); }
export function uploadBusy() { return state.phase !== 'idle'; }
export function setUploadMinimized(v) { set({ minimized: v }); }

const stopPoll = () => { if (pollTimer) { clearInterval(pollTimer); pollTimer = null; } };

function finish(event, rows) {
  stopPoll();
  state.event = { seq: ++seq, ...event };
  set({ phase: 'idle', stage: 'send', pct: 0, name: '', size: 0, jobId: null }, rows);
}

/* 轮询文件库拿本任务真实 OSS 进度；结束时把最新列表一并广播给订阅方 */
function startPoll() {
  stopPoll();
  pollTimer = setInterval(async () => {
    let rows = [];
    try {
      rows = (await api('GET', '/api/uploads')).files || [];
    } catch {
      return; // 单次拉取失败不打断，下个周期再试
    }
    const mine = rows.find((r) => r.id === state.jobId);
    if (mine && mine.state === 'uploading') {
      set({ pct: mine.progress || 0 }, rows);
    } else if (mine && mine.state === 'done') {
      finish({ type: 'done', id: mine.id }, rows);
    } else if (mine && mine.state === 'error') {
      finish({ type: 'error', id: mine.id, msg: mine.error || '未知错误' }, rows);
    } else {
      // 行已消失（被其它端删除/取消），按取消收尾
      finish({ type: 'cancelled', id: state.jobId }, rows);
    }
  }, 500);
}

export function startUpload(file, { name, type, desc }) {
  if (state.phase !== 'idle' || !file) return;
  set({ phase: 'send', stage: 'send', pct: 0, name, size: file.size, jobId: null, minimized: false });
  const x = new XMLHttpRequest();
  xhr = x;
  x.open('POST', `/api/upload/file?name=${encodeURIComponent(name)}`
    + `&type=${encodeURIComponent(type)}&desc=${encodeURIComponent(desc)}`);
  x.upload.onprogress = (e) => {
    if (e.lengthComputable) set({ pct: Math.round((e.loaded * 100) / e.total) });
  };
  x.onload = () => {
    if (xhr !== x) return; // 已被取消，忽略迟到响应
    xhr = null;
    let d = {};
    try { d = JSON.parse(x.responseText); } catch { /* 非 JSON 当失败 */ }
    if (x.status >= 200 && x.status < 300 && d.job_id) {
      // 进入 OSS 转传阶段：进度归零重新计数，只展示云端进度
      set({ stage: 'put', pct: 0, jobId: d.job_id });
      startPoll();
    } else {
      finish({ type: 'error', msg: d.error || `接收失败（HTTP ${x.status}）` });
    }
  };
  x.onerror = () => {
    if (xhr !== x) return;
    xhr = null;
    finish({ type: 'error', msg: '接收失败：本机服务连接中断' });
  };
  x.send(file);
}

export function cancelUpload() {
  if (state.phase === 'send') {
    if (xhr) {
      const x = xhr;
      xhr = null;
      x.onabort = null;
      x.abort();
    }
    finish({ type: 'cancelled' });
  } else if (state.phase === 'put' && state.jobId) {
    const id = state.jobId;
    stopPoll();
    finish({ type: 'cancelled', id });
    // 串行：等取消请求处理完再拉列表，否则 GET 可能带回取消前的旧状态
    api('POST', '/api/upload/cancel', { job_id: id })
      .catch(() => {})
      .then(() => api('GET', '/api/uploads'))
      .then((d) => emit(d.files || []))
      .catch(() => {});
  }
}
