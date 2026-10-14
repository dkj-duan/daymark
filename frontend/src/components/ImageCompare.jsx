import React, { useCallback, useRef } from 'react';

/* 图片左右滑动对比：分割线直接在图上拖动（按住任意位置左右推）。
   left 显示在分割线左侧，right 为底图。 */
export default function ImageCompare({
  leftUrl,
  rightUrl,
  pos,
  onPosChange,
  leftAlt = '左',
  rightAlt = '右',
  className = '',
  style,
}) {
  const boxRef = useRef(null);
  const dragging = useRef(false);

  const setFromEvent = useCallback((clientX) => {
    const el = boxRef.current;
    if (!el || !onPosChange) return;
    const r = el.getBoundingClientRect();
    if (!r.width) return;
    const p = ((clientX - r.left) / r.width) * 100;
    onPosChange(Math.min(100, Math.max(0, Math.round(p * 10) / 10)));
  }, [onPosChange]);

  const onPointerDown = (e) => {
    if (e.button != null && e.button !== 0) return;
    e.preventDefault();
    dragging.current = true;
    try { e.currentTarget.setPointerCapture(e.pointerId); } catch { /* ignore */ }
    setFromEvent(e.clientX);
  };
  const onPointerMove = (e) => {
    if (!dragging.current) return;
    setFromEvent(e.clientX);
  };
  const endDrag = (e) => {
    if (!dragging.current) return;
    dragging.current = false;
    try { e.currentTarget.releasePointerCapture(e.pointerId); } catch { /* ignore */ }
  };

  return (
    <div
      ref={boxRef}
      className={`img-compare${className ? ` ${className}` : ''}`}
      style={style}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={endDrag}
      onPointerCancel={endDrag}
      onPointerLeave={endDrag}
    >
      <img className="img-compare-base" src={rightUrl} alt={rightAlt} draggable={false} />
      <img
        className="img-compare-top"
        src={leftUrl}
        alt={leftAlt}
        draggable={false}
        style={{ clipPath: `inset(0 ${100 - pos}% 0 0)` }}
      />
      <div className="img-compare-line" style={{ left: `${pos}%` }}>
        <span className="img-compare-knob" />
      </div>
    </div>
  );
}
