import React, { useEffect, useRef } from 'react';
import { createPortal } from 'react-dom';

/**
 * 主窗终端右键菜单：复制 / 粘贴 / 问 AI / 解释这段。
 *
 * 坐标来自 contextmenu 的 clientX/clientY，菜单用 position: fixed；
 * 贴右边/底边时往回收，避免被视口裁掉。点击菜单外、Esc、滚轮、窗口
 * 失焦都关闭（终端滚动时菜单跟着旧位置悬空最让人迷惑）。
 */
const MENU_W = 148;
const MENU_H = 166;

export default function TermContextMenu({
  menu, onClose, onCopy, onPaste, onAsk, onExplain,
}) {
  const boxRef = useRef(null);

  useEffect(() => {
    if (!menu) return undefined;
    const onDown = (ev) => {
      if (!boxRef.current?.contains(ev.target)) onClose();
    };
    const onKey = (ev) => {
      if (ev.key === 'Escape') onClose();
    };
    const close = () => onClose();
    window.addEventListener('mousedown', onDown, true);
    window.addEventListener('keydown', onKey, true);
    window.addEventListener('wheel', close, true);
    window.addEventListener('resize', close);
    window.addEventListener('blur', close);
    return () => {
      window.removeEventListener('mousedown', onDown, true);
      window.removeEventListener('keydown', onKey, true);
      window.removeEventListener('wheel', close, true);
      window.removeEventListener('resize', close);
      window.removeEventListener('blur', close);
    };
  }, [menu, onClose]);

  if (!menu) return null;
  const hasSel = !!menu.selection;
  const x = Math.max(8, Math.min(menu.x, window.innerWidth - MENU_W - 8));
  const y = Math.max(8, Math.min(menu.y, window.innerHeight - MENU_H - 8));
  return createPortal(
    <div ref={boxRef} className="ssh-ctx-menu" role="menu"
      style={{ left: x, top: y }}
      onContextMenu={(ev) => ev.preventDefault()}>
      <button type="button" role="menuitem" disabled={!hasSel} onClick={onCopy}>
        复制
      </button>
      <button type="button" role="menuitem" onClick={onPaste}>
        粘贴
      </button>
      <div className="ssh-ctx-sep" />
      <button type="button" role="menuitem" disabled={!hasSel} onClick={onAsk}>
        问 AI
      </button>
      <button type="button" role="menuitem" disabled={!hasSel} onClick={onExplain}>
        解释这段
      </button>
    </div>,
    document.body,
  );
}
