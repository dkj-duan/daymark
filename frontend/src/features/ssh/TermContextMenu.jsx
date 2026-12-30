import React, { useEffect, useRef } from 'react';
import { createPortal } from 'react-dom';
import { detectSelectionTarget } from './sshEnv.js';

/**
 * 主窗终端右键菜单：复制 / 粘贴 / 智能识别（URL/IP/路径/端口）/ 问 AI / 解释这段。
 */
const MENU_W = 188;
const MENU_H = 228;

export default function TermContextMenu({
  menu, onClose, onCopy, onPaste, onAsk, onExplain, onSmartAction,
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
  const target = hasSel ? detectSelectionTarget(menu.selection) : null;
  const x = Math.max(8, Math.min(menu.x, window.innerWidth - MENU_W - 8));
  const y = Math.max(8, Math.min(menu.y, window.innerHeight - MENU_H - 8));
  const smartLabel = target?.kind === 'url' ? '打开链接'
    : target?.kind === 'path' ? '在 SFTP 定位路径'
      : target?.kind === 'ip' ? '查站点监控'
        : target?.kind === 'port' ? `新建端口转发 (${target.value})` : '';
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
      {target && onSmartAction && (
        <>
          <div className="ssh-ctx-sep" />
          <button
            type="button"
            role="menuitem"
            className="is-smart"
            onClick={() => onSmartAction(target)}
          >
            {smartLabel}
          </button>
        </>
      )}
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
