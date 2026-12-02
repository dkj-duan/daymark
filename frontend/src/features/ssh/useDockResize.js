/* 底坞高度拖拽（SSH 工作台用）：返回 [高度, 是否拖拽中, 开始拖拽]。
   - 下限 200px（再矮连表格头都放不下）；
   - 上限 = 容器高度 × maxRatio（终端永远留得住一截，不至于被面板顶没了）；
   - 高度记 localStorage，下次打开沿用。
   抽成 hook 而不是写在页面里：SshPage 已是超长文件，拖拽这类通用交互不该再占它的行数。 */
import { useEffect, useRef, useState } from 'react';

export function useDockResize(screenRef, {
  min = 200, maxRatio = 0.52, initial = 300, storageKey = 'vigil_ssh_dock_h',
} = {}) {
  const [height, setHeight] = useState(() => {
    try {
      const n = Number(localStorage.getItem(storageKey));
      return Number.isFinite(n) && n >= min ? n : initial;
    } catch {
      return initial;
    }
  });
  const [dragging, setDragging] = useState(false);
  const dragRef = useRef(null);

  const startDrag = (e) => {
    e.preventDefault();
    dragRef.current = { y: e.clientY, h: e.currentTarget.parentElement.getBoundingClientRect().height };
    setDragging(true);
  };

  useEffect(() => {
    if (!dragging) return undefined;
    const move = (ev) => {
      const d = dragRef.current;
      if (!d) return;
      const max = Math.max(min,
        Math.round((screenRef.current?.clientHeight || 900) * maxRatio));
      setHeight(Math.max(min, Math.min(max, d.h + (d.y - ev.clientY))));
    };
    const up = () => {
      setDragging(false);
      setHeight((h) => {
        try { localStorage.setItem(storageKey, String(h)); } catch { /* 隐私模式下不记忆 */ }
        return h;
      });
    };
    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', up);
    return () => {
      window.removeEventListener('mousemove', move);
      window.removeEventListener('mouseup', up);
    };
  }, [dragging, min, maxRatio, storageKey, screenRef]);

  return [height, dragging, startDrag];
}
