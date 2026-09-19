/* 格式化与颜色工具 */

export function getStoredTheme() {
  try {
    return localStorage.getItem('vigil_theme') === 'dark' ? 'dark' : 'light';
  } catch {
    return 'light';
  }
}

export function applyTheme(theme) {
  const t = theme === 'dark' ? 'dark' : 'light';
  document.documentElement.dataset.theme = t;
  try { localStorage.setItem('vigil_theme', t); } catch { /* ignore */ }
  return t;
}

export function fmtLatency(l) {
  if (l == null) return '—';
  return l >= 10000 ? (l / 1000).toFixed(1) + ' s' : Math.round(l) + ' ms';
}

export function pct(v) {
  return v == null ? '—' : (Math.round(v * 100) / 100).toFixed(2) + '%';
}

export function fmtTime(ms) {
  if (!ms) return '—';
  const d = new Date(ms);
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getMonth() + 1}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

export function fmtAgo(ms) {
  if (!ms) return '—';
  const diff = Math.round((Date.now() - ms) / 1000);
  if (diff < 10) return '刚刚';
  if (diff < 60) return diff + ' 秒前';
  if (diff < 3600) return Math.floor(diff / 60) + ' 分钟前';
  if (diff < 86400) return Math.floor(diff / 3600) + ' 小时前';
  return fmtTime(ms);
}

export function fmtDuration(ms) {
  if (ms == null) return '—';
  let s = Math.max(1, Math.round(ms / 1000));
  if (s < 60) return s + ' 秒';
  const m = Math.floor(s / 60); s %= 60;
  if (m < 60) return m + ' 分' + (s ? ` ${s} 秒` : '');
  const h = Math.floor(m / 60); const mm = m % 60;
  if (h < 24) return h + ' 小时' + (mm ? ` ${mm} 分` : '');
  const d = Math.floor(h / 24); const hh = h % 24;
  return d + ' 天' + (hh ? ` ${hh} 小时` : '');
}

/* 在线率健康色（浅色底）：≥99 绿 / ≥95 黄 / 其余红 / 无数据灰 */
export function uptimeColor(v) {
  if (v == null) return '#98a2b3';
  if (v >= 99) return '#16a34a';
  if (v >= 95) return '#d97706';
  return '#dc2626';
}

export const STATE_TEXT = {
  up: '正常',
  degraded: '缓慢',
  down: '故障',
  paused: '已暂停',
  pending: '待检查',
};
export const STATE_COLOR = {
  up: '#16a34a',
  degraded: '#d97706',
  down: '#dc2626',
  paused: '#64748b',
  pending: '#2563eb',
};

export function headersText(h) {
  h = h || {};
  return Object.entries(h).map(([k, v]) => k + ': ' + v).join('\n');
}

export function parseHeadersText(s) {
  const o = {};
  for (const line of (s || '').split('\n')) {
    const i = line.indexOf(':');
    if (i > 0) {
      const k = line.slice(0, i).trim();
      if (k) o[k] = line.slice(i + 1).trim();
    }
  }
  return o;
}
