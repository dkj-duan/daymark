import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { ConfigProvider, App as AntApp, theme as antdTheme } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import 'antd/dist/reset.css';
import '../styles/base.css';
import '../styles/ocr-panel.css';
import OcrResultPanel from '../components/OcrResultPanel.jsx';
import {
  antdTheme as brandTheme, applyTheme, getStoredTheme, watchTheme,
} from '../lib/util.js';

document.title = '日迹 · 识别文字';
// 打开时优先用后端带过来的 app.theme（?theme=）；缺省读主窗写的快取。
// persist:false 是硬要求：本窗与主窗共享 WebView2 的 localStorage，写进来会让
// 主窗以为用户切了主题并把 app.theme 落库——截图一次，界面就被改成另一种主题。
const queryTheme = new URLSearchParams(window.location.search).get('theme');
const initialTheme = (queryTheme === 'dark' || queryTheme === 'light')
  ? queryTheme
  : getStoredTheme();
applyTheme(initialTheme, { persist: false });

function OcrPanelRoot() {
  const [mode, setMode] = useState(initialTheme);

  useEffect(() => {
    applyTheme(mode, { persist: false });
  }, [mode]);

  // 主窗切主题时跟着变；本窗绝不用 persist=true 回写共享快取
  useEffect(() => watchTheme(setMode), []);

  return (
    <ConfigProvider
      locale={zhCN}
      theme={brandTheme(mode, {
        algorithm: mode === 'dark'
          ? antdTheme.darkAlgorithm
          : antdTheme.defaultAlgorithm,
      })}
    >
      <AntApp>
        <OcrResultPanel />
      </AntApp>
    </ConfigProvider>
  );
}

createRoot(document.getElementById('root')).render(<OcrPanelRoot />);
