import React, { useCallback, useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { createPortal } from 'react-dom';
import { ConfigProvider, App as AntApp, theme as antdTheme } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import dayjs from 'dayjs';
import 'dayjs/locale/zh-cn';
dayjs.locale('zh-cn');
import 'antd/dist/reset.css';
import './styles/index.css';
import Particles from './Particles.jsx';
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

/* ── 开屏「点阵聚形」 ──────────────────────────────────
   粒子从画布外聚成圆形，随后两次变形（花→方），期间鼠标掠过
   会推开点阵、按下会炸开——然后把开屏揭掉交还主界面。
   退场由 React 接管：到点给 #boot-splash 加 is-leave（CSS 淡出），
   淡出完摘掉节点并停掉 portal；index.html 里的 6s 兜底仍在。 */

const SPLASH_LEAVE_AT = 3300;   // 揭幕：开屏开始淡出
const SPLASH_REMOVE_AT = 3900;  // 淡出完成后摘节点、卸载粒子

function SplashParticles() {
  const [shape, setShape] = useState('Circle');
  const still = useRef(
    typeof window !== 'undefined'
    && !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches,
  ).current;

  useEffect(() => {
    if (still) return undefined;   // 减少动效：点阵静止成圆，不轮换
    /* 节奏：给每个形状 ~1.2s 的安定时间再变形——点阵到位后先"活"
       一下（指针可推开），变形才不显得赶 */
    const t1 = window.setTimeout(() => setShape('Flower'), 1250);
    const t2 = window.setTimeout(() => setShape('Square'), 2450);
    return () => { window.clearTimeout(t1); window.clearTimeout(t2); };
  }, [still]);

  return <Particles shape={shape} scatterIn reach={90} force={55} />;
}

function Root() {
  const [mode, setMode] = useState(() => getStoredTheme());
  const [splashHost] = useState(() => document.getElementById('boot-particles'));
  const [splashGone, setSplashGone] = useState(false);
  const toggle = useCallback(() => {
    setMode((prev) => applyTheme(prev === 'dark' ? 'light' : 'dark'));
  }, []);

  useEffect(() => { applyTheme(mode); }, [mode]);

  useEffect(() => {
    const el = document.getElementById('boot-splash');
    const leave = window.setTimeout(() => {
      if (el) el.classList.add('is-leave');
    }, SPLASH_LEAVE_AT);
    const remove = window.setTimeout(() => {
      setSplashGone(true);
      if (el) el.remove();
    }, SPLASH_REMOVE_AT);
    return () => { window.clearTimeout(leave); window.clearTimeout(remove); };
  }, []);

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
      {!splashGone && splashHost && createPortal(<SplashParticles />, splashHost)}
    </ConfigProvider>
  );
}

createRoot(document.getElementById('root')).render(<Root />);
