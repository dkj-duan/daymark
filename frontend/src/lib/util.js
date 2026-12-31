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

/** 把主题落到 `<html data-theme>`（CSS 令牌的真源），默认顺手写一份 localStorage 快取。
 *  `persist:false` **只改本窗口、不写快取**：桌面端所有窗口共用同一份 WebView2 存储
 *  （private_mode=False + storage_path），同源小窗写进去会被主窗的 `watchTheme` 当成
 *  「用户换了主题」，接着 `reportTheme` 把 `app.theme` 落库——截图识字面板曾因为
 *  固定深色并写快取，把用户界面悄悄切成深色（2026-10 真实反馈："截图关闭之后变成深色"）。
 *  现在它跟随 `app.theme`，但仍只用 `persist:false` 应用，绝不回写快取。 */
export function applyTheme(theme, { persist = true } = {}) {
  const t = theme === 'dark' ? 'dark' : 'light';
  document.documentElement.dataset.theme = t;
  if (!persist) return t;
  try { localStorage.setItem('vigil_theme', t); } catch { /* ignore */ }
  return t;
}

/** 把当前主题报给后端：桌面模式顺便让**原生标题栏**跟着切深浅、并染成项目自己的颜色。
 *  标题栏是 Windows 画的，CSS 令牌管不到：只设 immersive dark 的话系统给的是近黑色，
 *  比项目深色底（--bg）更黑（真实反馈："窗口更黑"）。所以把 --bg/--text/--border
 *  的实际值一起报上去，由 DWM 的 caption/text/border color 对齐（Win11 支持，Win10 退化成系统深色）。
 *  只在「跟随用户设置」的窗口里调；OCR 面板是无边框小窗、没有原生标题栏，
 *  也不需要调（但它仍要用 `watchTheme` 跟随深浅色）。 */
export function reportTheme(theme) {
  const t = theme === 'dark' ? 'dark' : 'light';
  let colors = {};
  try {
    const cs = getComputedStyle(document.documentElement);
    const hex = (name) => {
      const v = cs.getPropertyValue(name).trim();
      // 令牌必须是 #RRGGBB 才能交给 DWM（有 rgba/颜色函数的令牌不下发）
      return /^#[0-9a-fA-F]{6}$/.test(v) ? v : '';
    };
    // 不再传 DWM border 实色：Win11 原生标题栏与 WinForms WebView2 客户区交界处
    // 对自定义实色 BORDER_COLOR 会出现 2px → 1px 阶梯错位，交由后端使用系统默认自适应边框。
    colors = { caption: hex('--bg'), text: hex('--text') };
  } catch { /* 拿不到就算，后端会退化成系统深浅 */ }
  try {
    fetch('/api/app/theme', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ theme: t, ...colors }),
    }).catch(() => { /* 浏览器模式/未登录：忽略 */ });
  } catch { /* ignore */ }
  return t;
}

/** 监听主题变化（**跨窗口**生效）：小窗是隐藏复用的，只在启动时读一次
 *  localStorage 的话，用户在主窗切回浅色后小窗会一直停在深色。
 *  `storage` 事件在同源多 WebView2 实例之间不保证送达，所以再挂
 *  focus / visibilitychange 与 2.5s 轮询兜底（读 localStorage 极廉价）。 */
export function watchTheme(onChange) {
  let cur = getStoredTheme();
  const check = () => {
    const next = getStoredTheme();
    if (next === cur) return;
    cur = next;
    onChange(next);
  };
  const onStorage = (e) => { if (!e.key || e.key === 'vigil_theme') check(); };
  window.addEventListener('storage', onStorage);
  window.addEventListener('focus', check);
  document.addEventListener('visibilitychange', check);
  const timer = setInterval(check, 2500);
  return () => {
    window.removeEventListener('storage', onStorage);
    window.removeEventListener('focus', check);
    document.removeEventListener('visibilitychange', check);
    clearInterval(timer);
  };
}

export function fmtBytes(n, { fallback = '—' } = {}) {
  if (n == null || Number.isNaN(Number(n))) return fallback;
  const v = Number(n);
  if (v < 0) return fallback;
  if (v < 1024) return `${Math.round(v)} B`;
  if (v < 1024 * 1024) return `${(v / 1024).toFixed(1)} KB`;
  if (v < 1024 * 1024 * 1024) return `${(v / 1024 / 1024).toFixed(1)} MB`;
  return `${(v / 1024 / 1024 / 1024).toFixed(2)} GB`;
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

/** 带年份的日期。证书/域名到期动辄一两年后，只显示月日会看错年。 */
export function fmtDay(ms) {
  if (!ms) return '—';
  const d = new Date(ms);
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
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
export const BRAND_FONT = '"Segoe UI Variable Text", system-ui, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif';

export function antdTheme(mode, { algorithm } = {}) {
  const isDark = mode === 'dark';
  return {
    ...(algorithm ? { algorithm } : {}),
    token: {
      colorPrimary: isDark ? '#3b82f6' : '#2563eb',
      borderRadius: 12,
      colorBgLayout: isDark ? '#151619' : '#f6f7f9',
      colorBgContainer: isDark ? '#1c1e24' : '#ffffff',
      colorBgElevated: isDark ? '#232730' : '#ffffff',
      colorBorder: isDark ? 'rgba(255, 255, 255, .085)' : 'rgba(15, 23, 42, .09)',
      colorBorderSecondary: isDark ? 'rgba(255, 255, 255, .055)' : 'rgba(15, 23, 42, .055)',
      colorText: isDark ? '#eff2f6' : '#181c23',
      colorTextSecondary: isDark ? '#b8c0cd' : '#4a5568',
      colorTextTertiary: isDark ? '#8e97a6' : '#647084',
      fontFamily: BRAND_FONT,
    },
    components: {
      Button: {
        // 不同尺寸按按钮高度分配圆角，其他表单控件沿用全局圆角。
        borderRadius: 10,
        borderRadiusSM: 8,
        borderRadiusLG: 12,
        fontWeight: 500,
        primaryShadow: isDark
          ? '0 2px 6px rgba(0, 0, 0, .28)'
          : '0 1px 2px rgba(37, 99, 235, .18), 0 3px 8px -2px rgba(37, 99, 235, .16)',
        defaultShadow: 'none',
        dangerShadow: 'none',
      },
      Table: {
        headerBg: isDark ? '#22252d' : '#f2f4f8',
        headerColor: isDark ? '#b8c0cd' : '#4a5568',
        rowHoverBg: isDark ? '#252933' : '#edf1f6',
      },
      Modal: {
        contentBg: isDark ? '#232730' : '#ffffff',
        headerBg: isDark ? '#232730' : '#ffffff',
      },
      Card: {
        colorBgContainer: isDark ? '#1c1e24' : '#ffffff',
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
