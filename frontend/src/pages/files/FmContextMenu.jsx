import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';

/** 单一共享受控右键菜单（替代在 5000 行每行挂一个 AntD Dropdown 实例的性能瓶颈）。 */
export default function FmContextMenu({ state, onClose }) {
  const ref = useRef(null);
  const [pos, setPos] = useState({ x: 0, y: 0 });

  useLayoutEffect(() => {
    if (!state) return;
    const el = ref.current;
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const w = el ? el.offsetWidth : 210;
    const h = el ? el.offsetHeight : 320;
    setPos({
      x: Math.max(8, Math.min(state.x, vw - w - 8)),
      y: Math.max(8, Math.min(state.y, vh - h - 8)),
    });
  }, [state]);

  useEffect(() => {
    if (!state) return undefined;
    const onDown = (e) => {
      if (ref.current && !ref.current.contains(e.target)) onClose();
    };
    const onKey = (e) => {
      if (e.key === 'Escape') { e.preventDefault(); onClose(); }
    };
    const onScroll = () => onClose();
    window.addEventListener('mousedown', onDown, true);
    window.addEventListener('keydown', onKey, true);
    window.addEventListener('resize', onScroll);
    return () => {
      window.removeEventListener('mousedown', onDown, true);
      window.removeEventListener('keydown', onKey, true);
      window.removeEventListener('resize', onScroll);
    };
  }, [state, onClose]);

  if (!state || !state.menu?.items?.length) return null;

  return createPortal(
    <div
      ref={ref}
      className="fm-ctx-menu"
      style={{ left: pos.x, top: pos.y }}
      role="menu"
      onContextMenu={(e) => e.preventDefault()}
    >
      {state.menu.items.map((item, idx) => {
        if (item.type === 'divider') {
          return <div key={`d-${idx}`} className="fm-ctx-div" />;
        }
        return (
          <button
            key={item.key}
            type="button"
            role="menuitem"
            disabled={!!item.disabled}
            className={`fm-ctx-item${item.danger ? ' danger' : ''}`}
            onClick={() => {
              if (item.disabled) return;
              onClose();
              state.menu.onClick?.({ key: item.key });
            }}
          >
            <span className="fm-ctx-label">{item.label}</span>
            {item.extra ? <span className="fm-ctx-extra">{item.extra}</span> : null}
          </button>
        );
      })}
    </div>,
    document.body,
  );
}
