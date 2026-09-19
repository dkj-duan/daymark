import React from 'react';
import { createRoot } from 'react-dom/client';
import { ConfigProvider, App as AntApp } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import dayjs from 'dayjs';
import 'dayjs/locale/zh-cn';
dayjs.locale('zh-cn');
import 'antd/dist/reset.css';
import './app.css';
import App from './App.jsx';

/* 致命错误兜底：React 挂载失败时把错误显示出来而不是白屏 */
function showFatal(text) {
  const r = document.getElementById('root');
  if (r && !r.childElementCount) {
    r.innerHTML = `<pre style="color:#f87171;padding:40px;white-space:pre-wrap;font-size:12px">${text}</pre>`;
  }
}
window.addEventListener('error', (e) => showFatal(String(e.error?.stack || e.message)));
window.addEventListener('unhandledrejection', (e) => showFatal(String(e.reason?.stack || e.reason)));

createRoot(document.getElementById('root')).render(
  <ConfigProvider
    locale={zhCN}
    theme={{
      token: {
        colorPrimary: '#2563eb',
        borderRadius: 10,
        colorBgLayout: '#f4f6f9',
        colorBgContainer: '#ffffff',
        fontFamily: 'system-ui, "Segoe UI", "Microsoft YaHei", sans-serif',
      },
    }}
  >
    <AntApp>
      <App />
    </AntApp>
  </ConfigProvider>
);
