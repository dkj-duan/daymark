import { getStoredTheme, watchTheme } from '../../lib/util.js';

/* 终端配色：跟随项目主题（浅色 = 白底深字，深色 = 现款），与 ssh.css / ssh-quick.css
 * 的 `--term-bg` 令牌保持一致。两份消费方（主窗口 SshTermView、快捷终端 SshQuick）
 * 共用这一份，别各自抄。
 *
 * 为什么需要 watchTermTheme：xterm 的颜色是**创建时**写进实例的，切主题不会自己重绘——
 * 页面 CSS 变量翻了，终端画布还是老配色（真实反馈："连接服务器后切换深浅都不变色"）。
 * 所以切主题后必须显式把新 theme 写回每个实例。 */
export const TERM_THEMES = {
  light: {
    background: '#ffffff', foreground: '#1d2129',
    cursor: '#2563eb', selectionBackground: 'rgba(37, 99, 235, 0.25)',
  },
  dark: {
    background: '#1f1f1f', foreground: '#e8e8e8',
    cursor: '#3b82f6', selectionBackground: 'rgba(59, 130, 246, 0.4)',
  },
};

export function termTheme(mode) {
  return TERM_THEMES[mode === 'dark' ? 'dark' : 'light'];
}

/** 把新配色写回实例；`items` 支持裸 term 或 {term, fit} 两种形状。 */
export function applyTermTheme(items, mode) {
  const theme = termTheme(mode);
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
 * 订阅主题变化，跟着刷新一组终端。
 * `getItems` 传函数（每次取值，避免拿到旧数组）或直接传数组。
 * 返回取消订阅函数。
 */
export function watchTermTheme(getItems) {
  const pick = () => (typeof getItems === 'function' ? getItems() : getItems) || [];
  applyTermTheme(pick(), getStoredTheme());
  return watchTheme((mode) => applyTermTheme(pick(), mode));
}
