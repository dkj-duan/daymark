import React from 'react';
import { createRoot } from 'react-dom/client';
import { ConfigProvider, App as AntApp, theme as antdTheme } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import 'antd/dist/reset.css';
import '../styles/base.css';
import '../styles/ocr-panel.css';
import OcrResultPanel from '../components/OcrResultPanel.jsx';
import { antdTheme as brandTheme, applyTheme } from '../lib/util.js';

document.title = '日迹 · 识别文字';
// 面板悬浮在压暗截图上，固定黑夜令牌（与 Tk 兜底 _PN_* 同一套设计语言）
applyTheme('dark');

createRoot(document.getElementById('root')).render(
  <ConfigProvider
    locale={zhCN}
    theme={brandTheme('dark', { algorithm: antdTheme.darkAlgorithm })}
  >
    <AntApp>
      <OcrResultPanel />
    </AntApp>
  </ConfigProvider>,
);
