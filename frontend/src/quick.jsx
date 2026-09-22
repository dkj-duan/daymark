import React from 'react';
import { createRoot } from 'react-dom/client';
import { ConfigProvider, App as AntApp, theme as antdTheme } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import 'antd/dist/reset.css';
import './quick.css';
import QuickNote from './QuickNote.jsx';
import { getStoredTheme, applyTheme } from './util.js';

document.title = '日迹 · 速记';

// 不设 html[data-theme] 的话 quick.css 里那套变量永远停在浅色，
// 暗色下就成了"antd 组件黑底 + 小窗白底"的花脸
const mode = getStoredTheme();
applyTheme(mode);
const isDark = mode === 'dark';

createRoot(document.getElementById('root')).render(
  <ConfigProvider
    locale={zhCN}
    theme={{
      algorithm: isDark ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
      token: {
        colorPrimary: '#2563eb',
        borderRadius: 10,
        colorBgLayout: isDark ? '#0f1115' : '#ffffff',
        colorBgContainer: isDark ? '#171a21' : '#ffffff',
        fontFamily: 'system-ui, "Segoe UI", "Microsoft YaHei", sans-serif',
      },
    }}
  >
    <AntApp>
      <QuickNote />
    </AntApp>
  </ConfigProvider>,
);
