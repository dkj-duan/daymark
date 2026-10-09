/* 小说工作台 AI 悬浮球 + 浮层会话（对齐 SSH：右下角 FAB → 拖拽聊天窗）。
   会话本体是 NovelSessionChat（流式），这里只负责开合与定位。 */
import React, { useEffect, useRef, useState } from 'react';
import { CloseOutlined } from '@ant-design/icons';
import { EyeTracker } from '../EyeTracker.jsx';
import NovelSessionChat from './NovelSessionChat.jsx';

export default function NovelAiDock({
  uid, open, onOpenChange, onChanged, screenRef,
}) {
  const panelRef = useRef(null);
  const dragRef = useRef(null);
  const [pos, setPos] = useState(null);       // {left, top} 拖出后记忆
  const [dragging, setDragging] = useState(false);
  const [fabPos, setFabPos] = useState(null);
  const [fabDrag, setFabDrag] = useState(false);
  const fabDragRef = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape' && !e.defaultPrevented) {
        e.preventDefault();
        e.stopPropagation();
        onOpenChange(false);
      }
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [open, onOpenChange]);

  /* 面板拖拽 */
  const onHeadDown = (e) => {
    if (e.target.closest('button, select, input')) return;
    const panel = panelRef.current;
    const host = screenRef?.current;
    if (!panel || !host) return;
    const hr = host.getBoundingClientRect();
    const r = panel.getBoundingClientRect();
    dragRef.current = { dx: e.clientX - r.left, dy: e.clientY - r.top };
    setPos({ left: r.left - hr.left, top: r.top - hr.top });
    setDragging(true);
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const onHeadMove = (e) => {
    const d = dragRef.current;
    if (!d || !dragging || !panelRef.current || !screenRef?.current) return;
    const hr = screenRef.current.getBoundingClientRect();
    const pw = panelRef.current.offsetWidth;
    const ph = panelRef.current.offsetHeight;
    setPos({
      left: Math.min(Math.max(8, e.clientX - d.dx - hr.left),
                     Math.max(8, hr.width - pw - 8)),
      top: Math.min(Math.max(8, e.clientY - d.dy - hr.top),
                    Math.max(8, hr.height - ph - 8)),
    });
  };
  const onHeadUp = () => { dragRef.current = null; setDragging(false); };

  /* FAB 拖拽（轻推挪位） */
  const onFabDown = (e) => {
    const host = screenRef?.current;
    if (!host) return;
    const r = e.currentTarget.getBoundingClientRect();
    const hr = host.getBoundingClientRect();
    fabDragRef.current = { dx: e.clientX - r.left, dy: e.clientY - r.top, moved: false };
    setFabPos({ left: r.left - hr.left, top: r.top - hr.top });
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const onFabMove = (e) => {
    const d = fabDragRef.current;
    if (!d || !screenRef?.current) return;
    const hr = screenRef.current.getBoundingClientRect();
    if (Math.abs(e.movementX) + Math.abs(e.movementY) > 2) {
      d.moved = true;
      setFabDrag(true);
    }
    if (!d.moved) return;
    setFabPos({
      left: Math.min(Math.max(8, e.clientX - d.dx - hr.left),
                     Math.max(8, hr.width - 52 - 8)),
      top: Math.min(Math.max(8, e.clientY - d.dy - hr.top),
                    Math.max(8, hr.height - 52 - 8)),
    });
  };
  const onFabUp = () => {
    const d = fabDragRef.current;
    fabDragRef.current = null;
    setFabDrag(false);
    if (d?.moved) return;   // 拖过就不当点击
    onOpenChange(true);
  };

  return (
    <>
      <button type="button"
              className={`nw-ai-fab${open ? ' hide' : ''}${fabDrag ? ' dragging' : ''}`}
              style={fabPos ? { left: fabPos.left, top: fabPos.top,
                                right: 'auto', bottom: 'auto' } : undefined}
              onPointerDown={onFabDown} onPointerMove={onFabMove}
              onPointerUp={onFabUp} onPointerCancel={onFabUp}
              aria-label="AI 写作搭档" aria-hidden={open}
              tabIndex={open ? -1 : 0}>
        <EyeTracker size={44} shape="Cube" eyes="Slant" idle />
      </button>

      <div ref={panelRef}
           className={`nw-ai-panel${open ? ' open' : ''}${dragging ? ' dragging' : ''}`}
           style={pos ? { left: pos.left, top: pos.top,
                          right: 'auto', bottom: 'auto' } : undefined}
           onPointerMove={onHeadMove} onPointerUp={onHeadUp}
           onPointerCancel={onHeadUp}
           aria-hidden={!open}>
        <div className="nw-ai-head" onPointerDown={onHeadDown}>
          <span className="nw-ai-avatar">
            <EyeTracker size={30} shape="Cube" eyes="Slant" follow={70} />
          </span>
          <div className="nw-ai-title">
            <b>AI 写作搭档</b>
            <span>说想写什么、改哪里</span>
          </div>
          <button type="button" className="nw-ai-x"
                  onClick={() => onOpenChange(false)} title="关闭 (Esc)">
            <CloseOutlined />
          </button>
        </div>
        <NovelSessionChat uid={uid} mode="dock"
                          onChanged={onChanged}
                          onClose={() => onOpenChange(false)} />
      </div>
    </>
  );
}
