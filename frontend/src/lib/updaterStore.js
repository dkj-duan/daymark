/* 全站应用更新状态仓库：在顶栏胶囊、更新弹窗、关于页与设置页之间共享单一事实源。
 *
 * 约定：纯 .js 模块，不写 JSX；注释避免尖括号组件名。
 */
import { useSyncExternalStore } from 'react';
import { api } from './api.js';

export const CHANNEL_OPTIONS = [
  { value: 'auto', label: '自动跟随当前安装包（推荐）' },
  { value: 'slim', label: '精简版（约 142 MB，大模型按需下载）' },
  { value: 'lite', label: '轻量版（约 530 MB，含常用视觉模型）' },
  { value: 'full', label: '完整版（离线全模型随包）' },
];

export const CHANNEL_LABEL = {
  auto: '自动',
  slim: '精简版',
  lite: '轻量版',
  full: '完整版',
};

export const PACK_MODE_LABEL = {
  slim: '精简版',
  lite: '轻量版',
  full: '完整版',
  source: '源码运行',
};

export const INSTALL_MODE_OPTIONS = [
  { value: 'silent', label: '极简进度条静默安装（推荐，装完自动重启）' },
  { value: 'wizard', label: '完整安装向导（手动逐步确认）' },
];

export function fmtBytesShort(bytes) {
  const n = Number(bytes) || 0;
  if (n <= 0) return '0 B';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  return `${(n / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export function fmtSpeed(bps) {
  const n = Number(bps) || 0;
  if (n <= 0) return '';
  return `${fmtBytesShort(n)}/s`;
}

export function fmtEta(sec) {
  const s = Math.max(0, Math.round(Number(sec) || 0));
  if (s <= 0) return '';
  if (s < 60) return `剩余约 ${s} 秒`;
  const m = Math.floor(s / 60);
  const r = s % 60;
  return r > 0 ? `剩余约 ${m} 分 ${r} 秒` : `剩余约 ${m} 分钟`;
}

let snapshot = {
  loaded: false,
  current: '',
  pack_mode: 'source',
  pack_mode_label: '源码运行',
  is_frozen: false,
  channel: 'slim',
  config: {
    auto_check: true,
    auto_download: false,
    channel: 'auto',
    include_prerelease: false,
    install_mode: 'silent',
    skipped_version: '',
  },
  last_check: null,
  download: {
    status: 'idle',
    percent: 0,
    downloaded: 0,
    total: 0,
    speed_bps: 0,
    eta_sec: 0,
    error: '',
    path: '',
    version: '',
  },
  checking: false,
  checkError: '',
  installing: false,
  modalOpen: false,
};

const listeners = new Set();
let pollTimer = null;
let autoInitDone = false;
let startupTimer = null;
let periodicTimer = null;

function emit() {
  listeners.forEach((fn) => {
    try { fn(); } catch { /* ignore listener errors */ }
  });
}

function patch(partial) {
  snapshot = { ...snapshot, ...partial };
  emit();
}

function stopProgressPoll() {
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

function ensureProgressPoll() {
  if (pollTimer) return;
  pollTimer = setInterval(async () => {
    try {
      const dl = await api('GET', '/api/update/progress');
      if (!dl || typeof dl !== 'object') return;
      patch({ download: { ...snapshot.download, ...dl } });
      if (dl.status !== 'downloading') {
        stopProgressPoll();
      }
    } catch {
      /* 轮询偶发失败保留现场，下一拍重试 */
    }
  }, 500);
}

export async function refreshUpdaterState() {
  try {
    const d = await api('GET', '/api/update/state');
    if (!d || typeof d !== 'object') return snapshot;
    const dl = d.download || snapshot.download;
    patch({
      loaded: true,
      current: d.current || snapshot.current,
      pack_mode: d.pack_mode || snapshot.pack_mode,
      pack_mode_label: d.pack_mode_label || PACK_MODE_LABEL[d.pack_mode] || '源码运行',
      is_frozen: !!d.is_frozen,
      channel: d.channel || snapshot.channel,
      config: d.config ? { ...snapshot.config, ...d.config } : snapshot.config,
      last_check: d.last_check !== undefined ? d.last_check : snapshot.last_check,
      download: { ...snapshot.download, ...dl },
    });
    if (dl?.status === 'downloading') ensureProgressPoll();
    else stopProgressPoll();
    return snapshot;
  } catch {
    return snapshot;
  }
}

export async function checkAppUpdate({ manual = true, channel = '' } = {}) {
  if (snapshot.checking) return snapshot.last_check;
  patch({ checking: true, checkError: '' });
  try {
    const params = new URLSearchParams();
    if (manual) params.set('manual', '1');
    if (channel) params.set('channel', channel);
    const qs = params.toString();
    const res = await api('GET', `/api/update/check${qs ? `?${qs}` : ''}`);
    if (!res?.ok) {
      patch({
        checking: false,
        checkError: res?.error || '检查更新失败，请稍后重试',
      });
      return res;
    }
    const { ok: _ok, download, ...checkInfo } = res;
    const nextDl = download ? { ...snapshot.download, ...download } : snapshot.download;
    patch({
      loaded: true,
      checking: false,
      checkError: '',
      current: checkInfo.current || snapshot.current,
      pack_mode: checkInfo.pack_mode || snapshot.pack_mode,
      pack_mode_label: PACK_MODE_LABEL[checkInfo.pack_mode] || snapshot.pack_mode_label,
      is_frozen: checkInfo.is_frozen !== undefined ? !!checkInfo.is_frozen : snapshot.is_frozen,
      channel: checkInfo.channel || snapshot.channel,
      config: checkInfo.include_prerelease !== undefined
        ? { ...snapshot.config, include_prerelease: !!checkInfo.include_prerelease }
        : snapshot.config,
      last_check: checkInfo,
      download: nextDl,
    });
    if (nextDl?.status === 'downloading') ensureProgressPoll();
    else stopProgressPoll();
    return res;
  } catch (e) {
    patch({
      checking: false,
      checkError: e?.message || '检查更新失败，请检查网络连接',
    });
    return { ok: false, error: e?.message || '检查更新失败' };
  }
}

export async function startUpdateDownload() {
  const url = snapshot.last_check?.url || '';
  await api('POST', '/api/update/download', url ? { url } : {});
  patch({
    download: {
      ...snapshot.download,
      status: 'downloading',
      error: '',
      version: snapshot.last_check?.latest || snapshot.download.version,
      total: snapshot.last_check?.size || snapshot.download.total,
    },
  });
  ensureProgressPoll();
}

export async function cancelUpdateDownload() {
  const res = await api('POST', '/api/update/cancel', {});
  stopProgressPoll();
  if (res?.download) {
    patch({ download: { ...snapshot.download, ...res.download } });
  } else {
    patch({ download: { ...snapshot.download, status: 'cancelled', speed_bps: 0, eta_sec: 0 } });
  }
}

export async function installAppUpdate(mode = '') {
  patch({ installing: true });
  try {
    const body = mode ? { mode } : {};
    const res = await api('POST', '/api/update/install', body);
    patch({
      download: { ...snapshot.download, status: 'installing' },
    });
    return res;
  } catch (e) {
    patch({ installing: false });
    throw e;
  }
}

export async function skipUpdateVersion(version) {
  const ver = String(version || '').trim();
  await api('POST', '/api/update/skip', { version: ver });
  const nextLast = snapshot.last_check
    ? {
        ...snapshot.last_check,
        skipped: !!ver && snapshot.last_check.latest === ver,
      }
    : null;
  patch({
    config: { ...snapshot.config, skipped_version: ver },
    last_check: nextLast,
  });
}

export async function openInstallerFolder() {
  return api('POST', '/api/update/open-folder', {});
}

export function openUpdateModal({ check = false } = {}) {
  patch({ modalOpen: true });
  if (check || !snapshot.last_check) {
    checkAppUpdate({ manual: true });
  }
}

export function closeUpdateModal() {
  patch({ modalOpen: false });
}

export function initUpdaterAutoCheck() {
  if (autoInitDone) return;
  autoInitDone = true;

  window.addEventListener('vigil-open-update', (ev) => {
    const wantCheck = ev?.detail?.check !== false;
    openUpdateModal({ check: wantCheck });
  });

  refreshUpdaterState().then((st) => {
    if (st?.config?.auto_check === false) return;
    // 启动 18 秒后静默检查一次，不抢首屏资源
    startupTimer = setTimeout(() => {
      if (snapshot.config?.auto_check !== false && !snapshot.last_check) {
        checkAppUpdate({ manual: false });
      }
    }, 18000);
    // 常驻托盘运行期间每 12 小时静默复查一次
    periodicTimer = setInterval(() => {
      if (snapshot.config?.auto_check !== false && snapshot.download?.status !== 'downloading') {
        checkAppUpdate({ manual: false });
      }
    }, 12 * 3600 * 1000);
  });
}

export function teardownUpdaterTimers() {
  stopProgressPoll();
  if (startupTimer) { clearTimeout(startupTimer); startupTimer = null; }
  if (periodicTimer) { clearInterval(periodicTimer); periodicTimer = null; }
}

function subscribe(cb) {
  listeners.add(cb);
  return () => listeners.delete(cb);
}

function getSnapshot() {
  return snapshot;
}

export function useUpdater() {
  return useSyncExternalStore(subscribe, getSnapshot, getSnapshot);
}
