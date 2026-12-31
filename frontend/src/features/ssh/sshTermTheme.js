import {
  DARK_PALETTES, LIGHT_PALETTES,
  getStoredDarkPalette, getStoredPalette, getStoredTheme,
  normalizeDarkPalette, normalizePalette,
  watchDarkPalette, watchPalette, watchTheme,
} from '../../lib/util.js';

/* 终端配色：跟随项目主题与当前浅/深配色方案，与 ssh.css / ssh-quick.css
 * 的 `--term-bg` 令牌保持一致。两份消费方（主窗口 SshTermView、快捷终端 SshQuick）
 * 共用这一份，别各自抄。 */
function hexToRgba(hex, alpha) {
  const clean = String(hex || '').replace('#', '');
  if (!/^[0-9a-fA-F]{6}$/.test(clean)) return `rgba(59, 130, 246, ${alpha})`;
  const r = parseInt(clean.slice(0, 2), 16);
  const g = parseInt(clean.slice(2, 4), 16);
  const b = parseInt(clean.slice(4, 6), 16);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

export function termTheme(mode, palette, darkPalette) {
  const isDark = mode === 'dark';
  if (isDark) {
    const dp = DARK_PALETTES.find((x) => x.id === normalizeDarkPalette(darkPalette || getStoredDarkPalette())) || DARK_PALETTES[0];
    return {
      background: dp.bg,
      foreground: dp.text,
      cursor: dp.primary,
      selectionBackground: hexToRgba(dp.primary, 0.38),
    };
  }
  const lp = LIGHT_PALETTES.find((x) => x.id === normalizePalette(palette || getStoredPalette())) || LIGHT_PALETTES[0];
  return {
    background: lp.card,
    foreground: lp.text,
    cursor: lp.primary,
    selectionBackground: hexToRgba(lp.primary, 0.22),
  };
}

/** 把新配色写回实例；`items` 支持裸 term 或 {term, fit} 两种形状。 */
export function applyTermTheme(items, mode, palette, darkPalette) {
  const theme = termTheme(mode, palette, darkPalette);
  for (const it of items || []) {
    const term = it?.term || it;
    if (!term) continue;
    try {
      if (term.options) term.options.theme = theme;
      else term.setOption?.('theme', theme);
    } catch { /* 已销毁的实例：忽略 */ }
  }
}

/**
 * 订阅主题与配色变化，跟着刷新一组终端。
 * `getItems` 传函数（每次取值，避免拿到旧数组）或直接传数组。
 * 返回取消订阅函数。
 */
export function watchTermTheme(getItems) {
  const pick = () => (typeof getItems === 'function' ? getItems() : getItems) || [];
  const sync = () => applyTermTheme(pick(), getStoredTheme(), getStoredPalette(), getStoredDarkPalette());
  sync();
  const stopTheme = watchTheme(sync);
  const stopPalette = watchPalette(sync);
  const stopDark = watchDarkPalette(sync);
  return () => {
    stopTheme();
    stopPalette();
    stopDark();
  };
}
