import React, { useCallback, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { ConfigProvider, App as AntApp, theme as antdTheme } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import dayjs from 'dayjs';
import 'dayjs/locale/zh-cn';
dayjs.locale('zh-cn');
import 'antd/dist/reset.css';
import './styles/index.css';
import App from './App.jsx';
import ErrorBoundary from './ErrorBoundary.jsx';
import { antdTheme as brandTheme, applyTheme, getStoredTheme } from './util.js';

/* 致命错误兜底：React 挂载失败时把错误显示出来而不是白屏 */
function showFatal(text) {
  const r = document.getElementById('root');
  if (r && !r.childElementCount) {
    r.innerHTML = `<pre style="color:var(--red);padding:40px;white-space:pre-wrap;font-size:12px">${text}</pre>`;
  }
}
window.addEventListener('error', (e) => showFatal(String(e.error?.stack || e.message)));
window.addEventListener('unhandledrejection', (e) => showFatal(String(e.reason?.stack || e.reason)));

applyTheme(getStoredTheme());

/* 开屏「落痕」：墨线画完、蓝点落章、字标就位后交还 */
function dismissBootSplash(delay = 1950) {
  const el = document.getElementById('boot-splash');
  if (!el) return;
  const hide = () => {
    el.classList.add('is-leave');
    window.setTimeout(() => { el.remove(); }, 560);
  };
  window.setTimeout(hide, delay);
}

function Root() {
  const [mode, setMode] = useState(() => getStoredTheme());
  const toggle = useCallback(() => {
    setMode((prev) => applyTheme(prev === 'dark' ? 'light' : 'dark'));
  }, []);

  useEffect(() => { applyTheme(mode); }, [mode]);

  const isDark = mode === 'dark';
  return (
    <ConfigProvider
      locale={zhCN}
              theme={brandTheme(mode, {
          algorithm: isDark ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
        })}
    >
      <AntApp>
        <ErrorBoundary>
          <App themeMode={mode} onToggleTheme={toggle} />
        </ErrorBoundary>
      </AntApp>
    </ConfigProvider>
  );
}

createRoot(document.getElementById('root')).render(<Root />);
dismissBootSplash(1750);

