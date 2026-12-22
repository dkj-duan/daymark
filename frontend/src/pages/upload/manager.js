/* 全局上传管理器（模块级单例）：支持单文件与多文件顺序队列上传，
   切换菜单 / 页面卸载都不丢，进度浮层在 App 级订阅展示。
   两阶段：XHR 本机接收（upload.onprogress）→ 轮询 /api/uploads
   里本行 progress（真实 OSS 进度）；状态变化通过 subscribe 广播。
   event 带自增 seq，订阅方用它跳过挂载前的旧事件（避免重复提示）。 */

import { api } from '../../lib/api.js';

const state = {
  phase: 'idle',      // idle | send | put
  stage: 'send',      // send | put
  pct: 0,
  name: '',
  size: 0,
  jobId: null,
  minimized: false,   // 全屏浮层是否已收到角落悬浮球
  queue: [],          // 待传队列 [{ file, meta: { name, type, desc } }]
  queueIndex: 0,      // 当前正在传第几个（1-based，仅队列 > 1 时有意义）
  queueTotal: 0,      // 本批次总数
  batchDone: 0,
  batchFailed: 0,
  event: null,        // { seq, type: done|error|cancelled, id, msg, batchSummary? }
};

let seq = 0;
const listeners = new Set();
let pollTimer = null;
let xhr = null;

const snapshot = () => ({
  ...state,
  queueCount: state.queue.length,
  queue: state.queue.map((it) => ({
    name: it.meta?.name || it.file?.name || '',
    size: it.file?.size || 0,
    type: it.meta?.type || 'other',
  })),
});

const emit = (rows) => { listeners.forEach((fn) => fn(snapshot(), rows)); };
const set = (patch, rows) => { Object.assign(state, patch); emit(rows); };

export function getUploadState() { return snapshot(); }
export function subscribeUpload(fn) { listeners.add(fn); return () => listeners.delete(fn); }
export function uploadBusy() { return state.phase !== 'idle'; }
export function setUploadMinimized(v) { set({ minimized: v }); }

const stopPoll = () => { if (pollTimer) { clearInterval(pollTimer); pollTimer = null; } };

function resetBatch() {
  state.queue = [];
  state.queueIndex = 0;
  state.queueTotal = 0;
  state.batchDone = 0;
  state.batchFailed = 0;
}

function runNext(rows) {
  const next = state.queue.shift();
  if (!next) {
    resetBatch();
    set({ phase: 'idle', stage: 'send', pct: 0, name: '', size: 0, jobId: null }, rows);
    return;
  }
  state.queueIndex += 1;
  _sendOne(next.file, next.meta, rows);
}

function finishCurrent(event, rows) {
  stopPoll();
  if (event.type === 'done') state.batchDone += 1;
  if (event.type === 'error') state.batchFailed += 1;

  const hasMore = state.queue.length > 0 && event.type !== 'cancelled';
  const batchSummary = !hasMore && state.queueTotal > 1
    ? { total: state.queueTotal, done: state.batchDone, failed: state.batchFailed }
    : null;

  state.event = { seq: ++seq, ...event, batchSummary };

  if (hasMore) {
    // 队列继续上传下一项（保留 minimized 状态，不打扰用户）
    runNext(rows);
  } else {
    resetBatch();
    set({ phase: 'idle', stage: 'send', pct: 0, name: '', size: 0, jobId: null }, rows);
  }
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
      finishCurrent({ type: 'done', id: mine.id, name: state.name }, rows);
    } else if (mine && mine.state === 'error') {
      finishCurrent({ type: 'error', id: mine.id, name: state.name, msg: mine.error || '未知错误' }, rows);
    } else {
      finishCurrent({ type: 'cancelled', id: state.jobId, name: state.name }, rows);
    }
  }, 500);
}

function _sendOne(file, { name, type, desc }, rows) {
  set({
    phase: 'send',
    stage: 'send',
    pct: 0,
    name: name || file.name,
    size: file.size,
    jobId: null,
  }, rows);
  const x = new XMLHttpRequest();
  xhr = x;
  x.open(
    'POST',
    `/api/upload/file?name=${encodeURIComponent(name || file.name)}`
    + `&type=${encodeURIComponent(type || '')}&desc=${encodeURIComponent(desc || '')}`,
  );
  x.upload.onprogress = (e) => {
    if (e.lengthComputable) set({ pct: Math.round((e.loaded * 100) / e.total) });
  };
  x.onload = () => {
    if (xhr !== x) return; // 已被取消，忽略迟到响应
    xhr = null;
    let d = {};
    try { d = JSON.parse(x.responseText); } catch { /* 非 JSON 当失败 */ }
    if (x.status >= 200 && x.status < 300 && d.job_id) {
      set({ stage: 'put', pct: 0, jobId: d.job_id });
      startPoll();
    } else {
      finishCurrent({ type: 'error', name: state.name, msg: d.error || `接收失败（HTTP ${x.status}）` });
    }
  };
  x.onerror = () => {
    if (xhr !== x) return;
    xhr = null;
    finishCurrent({ type: 'error', name: state.name, msg: '接收失败：本机服务连接中断' });
  };
  x.send(file);
}

/* 批量入队：entries = [{ file, meta: { name, type, desc } }]；空闲时立即开传 */
export function enqueueUploads(entries) {
  const valid = (entries || []).filter((it) => it && it.file);
  if (!valid.length) return;
  if (state.phase === 'idle') {
    state.queue = valid.slice(1);
    state.queueIndex = 1;
    state.queueTotal = valid.length;
    state.batchDone = 0;
    state.batchFailed = 0;
    state.minimized = false;
    _sendOne(valid[0].file, valid[0].meta || { name: valid[0].file.name, type: '', desc: '' });
  } else {
    state.queue.push(...valid);
    state.queueTotal += valid.length;
    emit();
  }
}

/* 兼容旧单文件入口 */
export function startUpload(file, meta) {
  if (!file) return;
  enqueueUploads([{ file, meta }]);
}

export function clearUploadQueue() {
  state.queue = [];
  emit();
}

export function cancelUpload(cancelAll = true) {
  if (cancelAll) {
    state.queue = [];
  }
  if (state.phase === 'send') {
    if (xhr) {
      const x = xhr;
      xhr = null;
      x.onabort = null;
      x.abort();
    }
    finishCurrent({ type: 'cancelled', name: state.name });
  } else if (state.phase === 'put' && state.jobId) {
    const id = state.jobId;
    stopPoll();
    finishCurrent({ type: 'cancelled', id, name: state.name });
    api('POST', '/api/upload/cancel', { job_id: id })
      .catch(() => {})
      .then(() => api('GET', '/api/uploads'))
      .then((d) => emit(d.files || []))
      .catch(() => {});
  }
}
