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

export const LIGHT_PALETTES = [
  {
    id: 'pure',
    name: '纯白清朗',
    desc: '以白色为主，零蓝雾，清爽通透（默认）',
    bg: '#fbfbfb',
    side: '#ffffff',
    card: '#ffffff',
    s2: '#f4f4f5',
    hover: '#f3f3f5',
    border: 'rgba(0, 0, 0, .08)',
    borderSoft: 'rgba(0, 0, 0, .05)',
    text: '#18181b',
    text2: '#52525b',
    text3: '#71717a',
    primary: '#2563eb',
    primaryWeak: '#f1f5fe',
    shadow: '0 1px 2px rgba(37, 99, 235, .16), 0 3px 8px -2px rgba(37, 99, 235, .14)',
  },
  {
    id: 'paper',
    name: '暖纸静墨',
    desc: '微暖纸面搭配纯白卡片，护眼耐看',
    bg: '#f6f5f1',
    side: '#f1efe9',
    card: '#ffffff',
    s2: '#f0eee8',
    hover: '#eceae3',
    border: 'rgba(28, 25, 23, .10)',
    borderSoft: 'rgba(28, 25, 23, .06)',
    text: '#1c1917',
    text2: '#57534e',
    text3: '#78716c',
    primary: '#2355c9',
    primaryWeak: '#ebeef3',
    shadow: '0 1px 2px rgba(35, 85, 201, .16), 0 3px 8px -2px rgba(35, 85, 201, .14)',
  },
  {
    id: 'neutral',
    name: '零偏铅灰',
    desc: 'Linear 风格纯中性灰白，现代利落',
    bg: '#f4f4f5',
    side: '#fafafa',
    card: '#ffffff',
    s2: '#efeff1',
    hover: '#ececef',
    border: 'rgba(0, 0, 0, .085)',
    borderSoft: 'rgba(0, 0, 0, .05)',
    text: '#18181b',
    text2: '#52525b',
    text3: '#71717a',
    primary: '#3b5bdb',
    primaryWeak: '#eff2ff',
    shadow: '0 1px 2px rgba(59, 91, 219, .16), 0 3px 8px -2px rgba(59, 91, 219, .14)',
  },
  {
    id: 'slate',
    name: '青石松烟',
    desc: '白底配深青蓝主色，冷静克制有辨识度',
    bg: '#f8f9f9',
    side: '#ffffff',
    card: '#ffffff',
    s2: '#f0f2f2',
    hover: '#eef1f1',
    border: 'rgba(17, 24, 28, .09)',
    borderSoft: 'rgba(17, 24, 28, .055)',
    text: '#11181c',
    text2: '#4b555c',
    text3: '#687076',
    primary: '#0f766e',
    primaryWeak: '#e8f5f3',
    shadow: '0 1px 2px rgba(15, 118, 110, .18), 0 3px 8px -2px rgba(15, 118, 110, .14)',
  },
];

const PALETTE_IDS = new Set(LIGHT_PALETTES.map((p) => p.id));
export const normalizePalette = (p) => {
  const k = String(p || '').trim().toLowerCase();
  return PALETTE_IDS.has(k) ? k : 'pure';
};

export function getStoredPalette() {
  try {
    return normalizePalette(localStorage.getItem('vigil_palette'));
  } catch {
    return 'pure';
  }
}

export function applyPalette(palette, { persist = true } = {}) {
  const p = normalizePalette(palette);
  document.documentElement.dataset.palette = p;
  if (!persist) return p;
  try { localStorage.setItem('vigil_palette', p); } catch { /* ignore */ }
  return p;
}

export function watchPalette(onChange) {
  let cur = getStoredPalette();
  const check = () => {
    const next = getStoredPalette();
    if (next === cur) return;
    cur = next;
    onChange(next);
  };
  const onStorage = (e) => { if (!e.key || e.key === 'vigil_palette') check(); };
  window.addEventListener('storage', onStorage);
  window.addEventListener('focus', check);
  window.addEventListener('vigil-reshow', check);
  document.addEventListener('visibilitychange', check);
  const timer = setInterval(check, 2500);
  return () => {
    window.removeEventListener('storage', onStorage);
    window.removeEventListener('focus', check);
    window.removeEventListener('vigil-reshow', check);
    document.removeEventListener('visibilitychange', check);
    clearInterval(timer);
  };
}

export const DARK_PALETTES = [
  {
    id: 'charcoal',
    name: '炭黑静谧',
    desc: '经典炭黑阶梯，层次柔和不刺眼（默认）',
    bg: '#151619',
    side: '#151619',
    card: '#1c1e24',
    s2: '#22252d',
    elevated: '#232730',
    hover: '#252933',
    border: 'rgba(255, 255, 255, .085)',
    borderSoft: 'rgba(255, 255, 255, .055)',
    text: '#eff2f6',
    text2: '#b8c0cd',
    text3: '#8e97a6',
    primary: '#3b82f6',
    primaryWeak: '#1b2a44',
  },
  {
    id: 'midnight',
    name: '深海曜石',
    desc: 'Linear 风格冷邃夜蓝 + 靛蓝点缀',
    bg: '#0f1117',
    side: '#0c0e14',
    card: '#161922',
    s2: '#1d212d',
    elevated: '#1e2330',
    hover: '#202533',
    border: 'rgba(255, 255, 255, .08)',
    borderSoft: 'rgba(255, 255, 255, .05)',
    text: '#f1f3f8',
    text2: '#b4bcd0',
    text3: '#838da4',
    primary: '#6366f1',
    primaryWeak: '#1f2242',
  },
  {
    id: 'oled',
    name: '曜黑纯墨',
    desc: '高对比真黑底色，OLED 屏省电护眼',
    bg: '#000000',
    side: '#070708',
    card: '#111113',
    s2: '#19191c',
    elevated: '#18181b',
    hover: '#1d1d21',
    border: 'rgba(255, 255, 255, .10)',
    borderSoft: 'rgba(255, 255, 255, .06)',
    text: '#f4f4f5',
    text2: '#a1a1aa',
    text3: '#7c7c86',
    primary: '#3b82f6',
    primaryWeak: '#13223b',
  },
  {
    id: 'warm',
    name: '暖夜胡桃',
    desc: '暖灰棕夜色，搭配「暖纸静墨」无缝日夜切换',
    bg: '#171513',
    side: '#131110',
    card: '#1f1c19',
    s2: '#272320',
    elevated: '#282420',
    hover: '#2c2824',
    border: 'rgba(255, 245, 235, .09)',
    borderSoft: 'rgba(255, 245, 235, .055)',
    text: '#f2eee9',
    text2: '#bfb7ae',
    text3: '#938a80',
    primary: '#60a5fa',
    primaryWeak: '#1e2a3a',
  },
];

const DARK_PALETTE_IDS = new Set(DARK_PALETTES.map((p) => p.id));
export const normalizeDarkPalette = (p) => {
  const k = String(p || '').trim().toLowerCase();
  return DARK_PALETTE_IDS.has(k) ? k : 'charcoal';
};

export function getStoredDarkPalette() {
  try {
    return normalizeDarkPalette(localStorage.getItem('vigil_dark_palette'));
  } catch {
    return 'charcoal';
  }
}

export function applyDarkPalette(palette, { persist = true } = {}) {
  const p = normalizeDarkPalette(palette);
  document.documentElement.dataset.darkPalette = p;
  if (!persist) return p;
  try { localStorage.setItem('vigil_dark_palette', p); } catch { /* ignore */ }
  return p;
}

export function watchDarkPalette(onChange) {
  let cur = getStoredDarkPalette();
  const check = () => {
    const next = getStoredDarkPalette();
    if (next === cur) return;
    cur = next;
    onChange(next);
  };
  const onStorage = (e) => { if (!e.key || e.key === 'vigil_dark_palette') check(); };
  window.addEventListener('storage', onStorage);
  window.addEventListener('focus', check);
  window.addEventListener('vigil-reshow', check);
  document.addEventListener('visibilitychange', check);
  const timer = setInterval(check, 2500);
  return () => {
    window.removeEventListener('storage', onStorage);
    window.removeEventListener('focus', check);
    window.removeEventListener('vigil-reshow', check);
    document.removeEventListener('visibilitychange', check);
    clearInterval(timer);
  };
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
export function reportTheme(theme, palette, darkPalette) {
  const t = theme === 'dark' ? 'dark' : 'light';
  const p = normalizePalette(palette || getStoredPalette());
  const dp = normalizeDarkPalette(darkPalette || getStoredDarkPalette());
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
      body: JSON.stringify({ theme: t, palette: p, dark_palette: dp, ...colors }),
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
  window.addEventListener('vigil-reshow', check);
  document.addEventListener('visibilitychange', check);
  const timer = setInterval(check, 2500);
  return () => {
    window.removeEventListener('storage', onStorage);
    window.removeEventListener('focus', check);
    window.removeEventListener('vigil-reshow', check);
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

export function antdTheme(mode, { algorithm, palette, darkPalette } = {}) {
  const isDark = mode === 'dark';
  const lp = LIGHT_PALETTES.find((x) => x.id === normalizePalette(palette)) || LIGHT_PALETTES[0];
  const dp = DARK_PALETTES.find((x) => x.id === normalizeDarkPalette(darkPalette)) || DARK_PALETTES[0];
  return {
    ...(algorithm ? { algorithm } : {}),
    token: {
      colorPrimary: isDark ? dp.primary : lp.primary,
      colorLink: isDark ? dp.primary : lp.primary,
      borderRadius: 12,
      colorBgLayout: isDark ? dp.bg : lp.bg,
      colorBgContainer: isDark ? dp.card : lp.card,
      colorBgElevated: isDark ? dp.elevated : lp.card,
      colorBorder: isDark ? dp.border : lp.border,
      colorBorderSecondary: isDark ? dp.borderSoft : lp.borderSoft,
      colorText: isDark ? dp.text : lp.text,
      colorTextSecondary: isDark ? dp.text2 : lp.text2,
      colorTextTertiary: isDark ? dp.text3 : lp.text3,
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
          : lp.shadow,
        defaultShadow: 'none',
        dangerShadow: 'none',
      },
      Table: {
        headerBg: isDark ? dp.card : lp.card,
        headerColor: isDark ? dp.text3 : lp.text3,
        rowHoverBg: isDark ? dp.hover : lp.hover,
      },
      Modal: {
        contentBg: isDark ? dp.elevated : lp.card,
        headerBg: isDark ? dp.elevated : lp.card,
      },
      Card: {
        colorBgContainer: isDark ? dp.card : lp.card,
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
