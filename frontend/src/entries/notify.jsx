import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import '../styles/base.css';   // 设计语言变量（--bg/--red/... 与暗色模式），卡片配色全靠它
import '../styles/notify.css';
import DesktopNotify from '../components/DesktopNotify.jsx';
import {
  getStoredTheme, applyTheme, reportTheme, watchTheme,
  getStoredPalette, applyPalette, watchPalette,
  getStoredDarkPalette, applyDarkPalette, watchDarkPalette,
} from '../lib/util.js';

document.title = '日迹 · 提醒';

// 主题优先取 Python 传来的 URL 参数（主窗口 localStorage 实时值），
// 取不到再读本入口的 localStorage（同一 WebView2 配置，通常一致）
const themeParam = new URLSearchParams(window.location.search).get('theme');
const startTheme = themeParam === 'dark' || themeParam === 'light' ? themeParam : getStoredTheme();

// 通知窗没有 antd ConfigProvider，配色全走 CSS 的 html[data-theme]/[data-palette]/[data-dark-palette]，
// 所以不套 ThemeRoot：直接监听主题与配色变化，顺带同步原生标题栏。
function NotifyHost() {
  const [mode, setMode] = useState(startTheme);
  const [palette, setPalette] = useState(getStoredPalette);
  const [darkPalette, setDarkPalette] = useState(getStoredDarkPalette);

  useEffect(() => {
    applyTheme(mode, { persist: false });
    applyPalette(palette, { persist: false });
    applyDarkPalette(darkPalette, { persist: false });
    reportTheme(mode, palette, darkPalette);
  }, [mode, palette, darkPalette]);
  useEffect(() => watchTheme(setMode), []);
  useEffect(() => watchPalette(setPalette), []);
  useEffect(() => watchDarkPalette(setDarkPalette), []);

  return <DesktopNotify />;
}

createRoot(document.getElementById('root')).render(<NotifyHost />);
