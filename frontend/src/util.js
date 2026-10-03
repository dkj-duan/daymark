/* 格式化与颜色工具 */

/** 用户通过原生对话框/拖放主动选择的本地路径 → 注册进本会话媒体白名单
 *  （/api/videos/file 等按路径回显的接口才允许读）。失败静默：预览大不了 404。 */
export async function allowUserPath(path) {
  if (!path || typeof path !== 'string') return;
  try { await fetch('/api/paths/allow', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ path }),
  }); } catch { /* 静默 */ }
}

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

/* 在线率健康色（CSS 变量，深浅色自动切换）：≥99 绿 / ≥95 橙 / 其余红 / 无数据灰 */
export function uptimeColor(v) {
  if (v == null) return 'var(--text3)';
  if (v >= 99) return 'var(--green)';
  if (v >= 95) return 'var(--orange)';
  return 'var(--red)';
}

export const STATE_TEXT = {
  up: '正常',
  degraded: '缓慢',
  down: '故障',
  paused: '已暂停',
  pending: '待检查',
};
/* 状态 → 语义令牌色（与 SitesPage / MonitorDetailPage 的同名映射保持一套） */
export const STATE_COLOR = {
  up: 'var(--green)',
  degraded: 'var(--orange)',
  down: 'var(--red)',
  paused: 'var(--text3)',
  pending: 'var(--primary)',
};

/* antd ConfigProvider 主题 token（各入口统一从这里取，别再复制粘贴）：
   colorPrimary 跟随主题在 #2563eb / #3b82f6 之间切换，与 CSS 令牌 --primary 同步。 */
export const BRAND_FONT = 'system-ui, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif';

export function antdTheme(mode, { algorithm } = {}) {
  const isDark = mode === 'dark';
  return {
    ...(algorithm ? { algorithm } : {}),
    token: {
      colorPrimary: isDark ? '#3b82f6' : '#2563eb',
      borderRadius: 10,
      colorBgLayout: isDark ? '#0f1115' : '#ffffff',
      colorBgContainer: isDark ? '#171a21' : '#ffffff',
      fontFamily: BRAND_FONT,
    },
    components: {
      Button: {
        // 质感层：主操作按钮带品牌色投影（按压时 antd 自动撤掉，配合全局
        // scale 按压是完整的 iOS 手感）；次/危险按钮去掉默认灰底影更干净；
        // 字重 500 对齐 iOS 的 semibold
        fontWeight: 500,
        primaryShadow: isDark
          ? '0 2px 10px rgba(59, 130, 246, .35)'
          : '0 2px 6px rgba(37, 99, 235, .28)',
        defaultShadow: 'none',
        dangerShadow: 'none',
      },
    },
  };
}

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
