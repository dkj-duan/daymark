import React, { useEffect, useRef } from 'react';
import { Terminal } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';
import '@xterm/xterm/css/xterm.css';
import { getStoredTheme } from '../util.js';

/* 终端配色跟随项目主题（浅色=白底深字，深色=现款），
   与 ssh.css 的 --term-bg/--term-fg 令牌保持一致。 */
const TERM_THEMES = {
  light: {
    background: '#ffffff', foreground: '#1d2129',
    cursor: '#2563eb', selectionBackground: 'rgba(37, 99, 235, 0.25)',
  },
  dark: {
    background: '#171a21', foreground: '#e8eaed',
    cursor: '#3b82f6', selectionBackground: 'rgba(59, 130, 246, 0.4)',
  },
};

/* 单个终端：只在挂载时创建一次（放在内联 ref 里会被每次重渲染销毁重建，
   表现为终端空白、打字无效）；send/resize 经父级 ref 转发，避免依赖变更重建 */
export default function SshTermView({ sid, active, onReady, onDispose, sendRef, resizeRef }) {
  const boxRef = useRef(null);
  const fitRef = useRef(null);

  useEffect(() => {
    const term = new Terminal({
      fontFamily: 'ui-monospace, Consolas, "Courier New", monospace',
      fontSize: 13, cursorBlink: true,
      theme: TERM_THEMES[getStoredTheme()] ?? TERM_THEMES.dark,
      scrollback: 5000,
    });
    const fit = new FitAddon();
    term.loadAddon(fit);
    fitRef.current = fit;
    term.open(boxRef.current);
    // 尺寸同步必须无条件上报：xterm 6 在未指定 cols/rows 时会自适应容器
    // 但不触发 onResize，只靠 onResize 转发会让 pty 停在服务端默认尺寸
    //（vim/htop 按错误行列渲染）。fit 后主动把当前行列发给后端。
    const sync = () => {
      try { fit.fit(); } catch { /* 隐藏容器时跳过 */ }
      resizeRef.current?.(sid, term.cols, term.rows);
    };
    sync();
    term.onData((data) => sendRef.current?.(sid, data));
    // 非 UTF8 鼠标上报等二进制数据（v6 没有 onResponse，终端对 DA/DSR
    // 的应答也走 onData，已覆盖；onBinary 单独转发防丢）
    term.onBinary?.((data) => sendRef.current?.(sid, data));
    term.onResize(({ cols, rows }) => resizeRef.current?.(sid, cols, rows));
    onReady(sid, term, fit);
    const ro = new ResizeObserver(sync);
    ro.observe(boxRef.current);
    return () => {
      ro.disconnect();
      try { term.dispose(); } catch { /* ignore */ }
      onDispose(sid);
    };
  }, []);   // 仅挂载一次

  useEffect(() => {
    if (!active) return;
    const t = setTimeout(() => { try { fitRef.current?.fit(); } catch { /* ignore */ } }, 60);
    return () => clearTimeout(t);
  }, [active]);

  return <div ref={boxRef} className={`ssh-term${active ? ' active' : ''}`} />;
}
