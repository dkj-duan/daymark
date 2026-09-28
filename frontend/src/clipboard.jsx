import React from 'react';
import { createRoot } from 'react-dom/client';
import { ConfigProvider, App as AntApp, theme as antdTheme } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import 'antd/dist/reset.css';
import './clipboard-popup.css';
import ClipboardPopup from './ClipboardPopup.jsx';
import { antdTheme as brandTheme, getStoredTheme, applyTheme } from './util.js';

document.title = '日迹 · 剪贴板历史';
applyTheme(getStoredTheme());

const mode = getStoredTheme();
const isDark = mode === 'dark';

createRoot(document.getElementById('root')).render(
  <ConfigProvider
    locale={zhCN}
        theme={brandTheme(mode, {
      algorithm: isDark ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
    })}
  >
    <AntApp>
      <ClipboardPopup />
    </AntApp>
  </ConfigProvider>,
);
