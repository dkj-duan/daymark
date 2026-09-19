import React from 'react';
import { createRoot } from 'react-dom/client';
import { ConfigProvider, App as AntApp, theme as antdTheme } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import 'antd/dist/reset.css';
import './clipboard-popup.css';
import ClipboardPopup from './ClipboardPopup.jsx';
import { getStoredTheme, applyTheme } from './util.js';

document.title = '日报助手 · 剪贴板历史';
applyTheme(getStoredTheme());

const mode = getStoredTheme();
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
      <ClipboardPopup />
    </AntApp>
  </ConfigProvider>,
);
