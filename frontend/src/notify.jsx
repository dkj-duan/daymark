import React from 'react';
import { createRoot } from 'react-dom/client';
import './styles/base.css';   // 设计语言变量（--bg/--red/... 与暗色模式），卡片配色全靠它
import './styles/notify.css';
import DesktopNotify from './DesktopNotify.jsx';
import { getStoredTheme, applyTheme } from './util.js';

document.title = '日迹 · 提醒';

// 主题优先取 Python 传来的 URL 参数（主窗口 localStorage 实时值），
// 取不到再读本入口的 localStorage（同一 WebView2 配置，通常一致）
const themeParam = new URLSearchParams(window.location.search).get('theme');
const mode = themeParam === 'dark' || themeParam === 'light'
  ? themeParam
  : getStoredTheme();
applyTheme(mode);

createRoot(document.getElementById('root')).render(<DesktopNotify />);
