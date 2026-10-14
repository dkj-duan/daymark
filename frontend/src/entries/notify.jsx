import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import '../styles/base.css';   // 设计语言变量（--bg/--red/... 与暗色模式），卡片配色全靠它
import '../styles/notify.css';
import DesktopNotify from '../components/DesktopNotify.jsx';
import { getStoredTheme, applyTheme, reportTheme, watchTheme } from '../lib/util.js';

document.title = '日迹 · 提醒';

// 主题优先取 Python 传来的 URL 参数（主窗口 localStorage 实时值），
// 取不到再读本入口的 localStorage（同一 WebView2 配置，通常一致）
const themeParam = new URLSearchParams(window.location.search).get('theme');
const startTheme = themeParam === 'dark' || themeParam === 'light' ? themeParam : getStoredTheme();

// 通知窗没有 antd ConfigProvider，配色全走 CSS 的 html[data-theme]，
// 所以不套 ThemeRoot：只把「启动时读一次」换成跟随主题变化，顺带同步原生标题栏。
// 卡片挂在屏幕上时主窗可能切主题，旧写法只在启动时 applyTheme 一次，
// 那张卡会一直停在旧配色。
function NotifyHost() {
  const [mode, setMode] = useState(startTheme);

  useEffect(() => { applyTheme(mode); reportTheme(mode); }, [mode]);
  useEffect(() => watchTheme(setMode), []);

  return <DesktopNotify />;
}

createRoot(document.getElementById('root')).render(<NotifyHost />);
