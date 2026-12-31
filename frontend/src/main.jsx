import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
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
import { transitionTheme } from './lib/themeTransition.js';
import {
  antdTheme as brandTheme,
  applyDarkPalette, applyPalette, applyTheme,
  getStoredDarkPalette, getStoredPalette, getStoredTheme,
  normalizeDarkPalette, normalizePalette, reportTheme,
  watchDarkPalette, watchPalette, watchTheme,
} from './lib/util.js';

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
applyPalette(getStoredPalette());
applyDarkPalette(getStoredDarkPalette());

/* ── 开屏退场 ──────────────────────────────────────────
   开屏动画（小鸟弹落 + 晨光打卡）已在 index.html 中用纯 HTML/CSS/SVG 实现，
   首帧零 JS 延迟即亮；这里仅在合适时机给 #boot-splash 加 is-leave 并卸载节点。 */

const SPLASH_LEAVE_AT = 1780;   // 揭幕：24 刻度光环收圈后淡出
const SPLASH_REMOVE_AT = 2280;  // 淡出完成后摘节点

function Root() {
  const [mode, setMode] = useState(() => getStoredTheme());
  const [palette, setPalette] = useState(() => getStoredPalette());
  const [darkPalette, setDarkPalette] = useState(() => getStoredDarkPalette());
  // 本次启动里用户是否手动切过主题/配色（切过就不再被服务端那份覆盖）
  const userToggled = useRef(false);
  const toggle = useCallback((event) => {
    userToggled.current = true;
    transitionTheme(event, () => setMode((prev) => prev === 'dark' ? 'light' : 'dark'));
  }, []);
  const changePalette = useCallback((next, event) => {
    userToggled.current = true;
    const apply = () => {
      setPalette(normalizePalette(next));
      setMode('light');
    };
    if (mode === 'light') apply();
    else transitionTheme(event, apply);
  }, [mode]);
  const changeDarkPalette = useCallback((next, event) => {
    userToggled.current = true;
    const apply = () => {
      setDarkPalette(normalizeDarkPalette(next));
      setMode('dark');
    };
    if (mode === 'dark') apply();
    else transitionTheme(event, apply);
  }, [mode]);

  useLayoutEffect(() => {
    applyTheme(mode);
    applyPalette(palette);
    applyDarkPalette(darkPalette);
  }, [mode, palette, darkPalette]);

  useEffect(() => {
    reportTheme(mode, palette, darkPalette);
  }, [mode, palette, darkPalette]);

  // 主题/配色可能在别的窗口被改（例如小窗启动时报的主题）——跟上，免得多窗配色打架
  useEffect(() => watchTheme(setMode), []);
  useEffect(() => watchPalette(setPalette), []);
  useEffect(() => watchDarkPalette(setDarkPalette), []);

  // 主题以**服务端设置**为准：localStorage 只是快取（WebView 在 InPrivate 下不保留它），
  // 真正的持久化那份在 app.theme / app.light_palette / app.dark_palette 里。
  useEffect(() => {
    let alive = true;
    fetch('/api/settings')
      .then((r) => r.json())
      .then((d) => {
        if (!alive || userToggled.current) return;
        const t = d?.app?.theme;
        if (t === 'dark' || t === 'light') setMode(t);
        const p = d?.app?.light_palette;
        if (p) setPalette(applyPalette(p));
        const dp = d?.app?.dark_palette;
        if (dp) setDarkPalette(applyDarkPalette(dp));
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
        palette,
        darkPalette,
        algorithm: isDark ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
      })}
    >
      <AntApp>
        <ErrorBoundary>
          <App
            themeMode={mode}
            onToggleTheme={toggle}
            lightPalette={palette}
            onChangePalette={changePalette}
            darkPalette={darkPalette}
            onChangeDarkPalette={changeDarkPalette}
          />
        </ErrorBoundary>
      </AntApp>
    </ConfigProvider>
  );
}

createRoot(document.getElementById('root')).render(<Root />);
