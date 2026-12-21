import React, { useCallback, useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { ConfigProvider, App as AntApp, theme as antdTheme } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import dayjs from 'dayjs';
import 'dayjs/locale/zh-cn';
dayjs.locale('zh-cn');
import 'antd/dist/reset.css';
import './styles/index.css';
import App from './App.jsx';
import ErrorBoundary from './components/ErrorBoundary.jsx';
import { antdTheme as brandTheme, applyTheme, getStoredTheme, reportTheme, watchTheme } from './lib/util.js';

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

/* ── 开屏退场 ──────────────────────────────────────────
   开屏动画（小鸟弹落 + 晨光打卡）已在 index.html 中用纯 HTML/CSS/SVG 实现，
   首帧零 JS 延迟即亮；这里仅在合适时机给 #boot-splash 加 is-leave 并卸载节点。 */

const SPLASH_LEAVE_AT = 1780;   // 揭幕：24 刻度光环收圈后淡出
const SPLASH_REMOVE_AT = 2280;  // 淡出完成后摘节点

function Root() {
  const [mode, setMode] = useState(() => getStoredTheme());
  // 本次启动里用户是否手动切过主题（切过就不再被服务端那份覆盖）
  const userToggled = useRef(false);
  const toggle = useCallback(() => {
    userToggled.current = true;
    setMode((prev) => applyTheme(prev === 'dark' ? 'light' : 'dark'));
  }, []);

  useEffect(() => { applyTheme(mode); reportTheme(mode); }, [mode]);

  // 主题可能在别的窗口被改（例如小窗启动时报的主题）——跟上，免得多窗配色打架
  useEffect(() => watchTheme(setMode), []);

  // 主题以**服务端设置**为准：localStorage 只是快取（WebView 在 InPrivate 下不保留它），
  // 真正的持久化那份在 app.theme 里。用户在本次启动里手动切过就别再覆盖他。
  useEffect(() => {
    let alive = true;
    fetch('/api/settings')
      .then((r) => r.json())
      .then((d) => {
        const t = d?.app?.theme;
        if (alive && !userToggled.current && (t === 'dark' || t === 'light')) setMode(t);
      })
      .catch(() => { /* 浏览器模式/未登录：用本地那份 */ });
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    const el = document.getElementById('boot-splash');
    if (!el) return undefined;
    const leave = window.setTimeout(() => {
      el.classList.add('is-leave');
    }, SPLASH_LEAVE_AT);
    const remove = window.setTimeout(() => {
      el.remove();
    }, SPLASH_REMOVE_AT);
    return () => { window.clearTimeout(leave); window.clearTimeout(remove); };
  }, []);

  const isDark = mode === 'dark';
  // 全站弹窗垂直居中：ConfigProvider 组件级配置，声明式 Modal 与 modal.confirm 都继承
  return (
    <ConfigProvider
      locale={zhCN}
      modal={{ centered: true }}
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
