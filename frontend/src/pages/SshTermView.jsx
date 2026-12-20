import React, { useEffect, useRef } from 'react';
import { Terminal } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';
import '@xterm/xterm/css/xterm.css';
import { getStoredTheme } from '../lib/util.js';
import { termTheme, watchTermTheme } from '../features/ssh/sshTermTheme.js';
import { bindTermContextMenu } from '../features/ssh/termCopy.js';

/* 单个终端：只在挂载时创建一次（放在内联 ref 里会被每次重渲染销毁重建，
   表现为终端空白、打字无效）；send/resize 经父级 ref 转发，避免依赖变更重建。
   配色来自共用的 sshTermTheme（创建时取一次，之后由 watchTermTheme 跟随主题刷新）。 */
export default function SshTermView({
  sid, active, fontSize = 13, onReady, onDispose, sendRef, resizeRef, onContextMenu,
}) {
  const boxRef = useRef(null);
  const scheduleFitRef = useRef(null);
  const termRef = useRef(null);
  /* 右键菜单回调放进 ref：终端实例只在挂载时创建一次，直接用 props 会
     永远拿着首次渲染的闭包（activeId 等状态会过期）。 */
  const ctxRef = useRef(onContextMenu);
  ctxRef.current = onContextMenu;

  useEffect(() => {
    const term = new Terminal({
      fontFamily: 'ui-monospace, Consolas, "Courier New", monospace',
      fontSize, cursorBlink: true,
      theme: termTheme(getStoredTheme()),
      scrollback: 5000,
      allowProposedApi: true, // xterm 6 的官方搜索扩展用它注册匹配标记。
    });
    termRef.current = term;
    const fit = new FitAddon();
    term.loadAddon(fit);
    term.open(boxRef.current);
    // 尺寸同步必须无条件上报：xterm 6 在未指定 cols/rows 时会自适应容器
    // 但不触发 onResize，只靠 onResize 转发会让 pty 停在服务端默认尺寸
    //（vim/htop 按错误行列渲染）。fit 后主动把当前行列发给后端。
    let frame = 0;
    let lastSize = '';
    let latest = null;
    let resizing = false;
    let disposed = false;
    // 快速拖动分隔条时每个 PTY 只允许一个请求在途，下一次只发送最新尺寸。
    const resize = async () => {
      if (resizing) return;
      resizing = true;
      try {
        while (!disposed && latest) {
          const { cols, rows } = latest;
          latest = null;
          await resizeRef.current?.(sid, cols, rows);
        }
      } finally {
        resizing = false;
      }
    };
    const sync = () => {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        const box = boxRef.current;
        if (!box?.clientWidth || !box.clientHeight) return;
        fit.fit();
        const size = `${term.cols}x${term.rows}`;
        if (size === lastSize) return;
        lastSize = size;
        latest = { cols: term.cols, rows: term.rows };
        void resize();
      });
    };
    scheduleFitRef.current = sync;
    sync();
    term.onData((data) => sendRef.current?.(sid, data));
    // 非 UTF8 鼠标上报等二进制数据（v6 没有 onResponse，终端对 DA/DSR
    // 的应答也走 onData，已覆盖；onBinary 单独转发防丢）
    term.onBinary?.((data) => sendRef.current?.(sid, data));
    onReady(sid, term, fit);
    // 切主题后把新配色写回这个实例（xterm 不会自己重绘）
    const unwatchTheme = watchTermTheme(() => [term]);
    const ro = new ResizeObserver(sync);
    ro.observe(boxRef.current);
    // 右键菜单（复制 / 粘贴 / 问 AI / 解释这段），与快捷终端共用 termCopy
    const unbindCtx = bindTermContextMenu(
      boxRef.current, () => termRef.current,
      (payload) => ctxRef.current?.({ ...payload, sid }));
    return () => {
      disposed = true;
      unbindCtx();
      unwatchTheme();
      ro.disconnect();
      cancelAnimationFrame(frame);
      scheduleFitRef.current = null;
      termRef.current = null;
      try { term.dispose(); } catch { /* ignore */ }
      onDispose(sid);
    };
  }, []);   // 仅挂载一次

  useEffect(() => {
    if (termRef.current) termRef.current.options.fontSize = fontSize;
    if (active) scheduleFitRef.current?.();
  }, [active, fontSize]);

  return <div ref={boxRef} className={`ssh-term${active ? ' active' : ''}`} />;
}
