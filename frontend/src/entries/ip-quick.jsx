import React, { useCallback, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import 'antd/dist/reset.css';
import '../styles/base.css';      // 设计令牌（--bg/--text/--card…），与 notify/ocr 小窗同模式
import '../styles/ip.css';
import '../styles/ip-quick.css';
import IpPanel from '../components/IpPanel.jsx';
import ThemeRoot from '../components/ThemeRoot.jsx';
import { startPopupWindowDrag } from '../lib/popupWindow.js';

document.title = '日迹 · IP 工具';

/** ctrl+alt+i → Ctrl+Alt+I（设置里改了热键要跟着显示，别写死默认值） */
const fmtCombo = (c) => String(c || '')
  .split('+')
  .filter(Boolean)
  .map((p) => {
    const k = p.toLowerCase();
    if (k === 'ctrl') return 'Ctrl';
    if (k === 'alt') return 'Alt';
    if (k === 'shift') return 'Shift';
    if (k === 'meta' || k === 'win') return 'Win';
    return p.length === 1 ? p.toUpperCase() : p[0].toUpperCase() + p.slice(1);
  })
  .join('+');

/** 当前生效的 IP 小窗热键：挂载与每次呼出（vigil-reshow）时读设置。 */
function useHotkeyLabel() {
  const [label, setLabel] = useState('Ctrl+Alt+I');
  const load = useCallback(async () => {
    try {
      const res = await fetch('/api/settings');
      if (!res.ok) return;
      const d = await res.json();
      const combo = d?.ip?.hotkey;
      if (combo) setLabel(fmtCombo(combo));
    } catch { /* 读不到保持默认显示 */ }
  }, []);
  useEffect(() => {
    load();
    window.addEventListener('vigil-reshow', load);
    return () => window.removeEventListener('vigil-reshow', load);
  }, [load]);
  return label;
}

function IpQuickShell() {
  const hotkey = useHotkeyLabel();
  useEffect(() => {
    const onKey = (event) => {
      if (event.key === 'Escape') window.pywebview?.api?.close_ip?.();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);
  return (
    <div className="ipq-shell">
      <header className="ipq-head" onMouseDown={(event) => startPopupWindowDrag('ip', event)}>
        <span>点击 IP 一键复制</span>
        <span className="ipq-hint">{hotkey} 切换</span>
      </header>
      <div className="ipq-body">
        <IpPanel />
      </div>
    </div>
  );
}

createRoot(document.getElementById('root')).render(
  <ThemeRoot>
    <IpQuickShell />
  </ThemeRoot>,
);
