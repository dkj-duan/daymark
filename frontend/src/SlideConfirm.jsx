import React, { useRef, useState } from 'react';
import { CheckOutlined, DoubleRightOutlined, LoadingOutlined } from '@ant-design/icons';

/* 滑动确认（交互改自 Bencho「Slide to confirm」）：
   危险操作的第二道闸——手柄拖到轨道末端才触发 onConfirm，
   比弹窗确认更防误触，也比「输入确认词」轻。
   纯指针事件实现（Pointer Capture），触屏可用；
   onConfirm 抛错 / 返回 false 时弹回轨道允许重试；
   完成后停留 done 态片刻自动复位。 */

const HANDLE = 44;   // 手柄直径（与 css 保持一致）

export default function SlideConfirm({
  /* 轨道上的提示文字 */
  label = '滑动以确认',
  /* 完成后短暂显示的文字 */
  doneLabel = '已完成',
  /* 危险操作配色（红） */
  danger = false,
  disabled = false,
  busy = false,
  onConfirm,
  style,
}) {
  const [x, setX] = useState(0);
  const [drag, setDrag] = useState(false);
  const [done, setDone] = useState(false);
  const [run, setRun] = useState(false);
  const trackRef = useRef(null);
  const grabX = useRef(0);

  const max = () => {
    const el = trackRef.current;
    return el ? Math.max(el.clientWidth - HANDLE - 8, 40) : 160;
  };
  const progress = Math.min(1, x / max());

  const onHandleDown = (e) => {
    if (disabled || run || done) return;
    e.preventDefault();
    /* 合成事件 / 指针已抬起时 setPointerCapture 会抛 NotFoundError：
       捕获失败不影响拖拽（move 监听在 handle 自身） */
    try { e.currentTarget.setPointerCapture?.(e.pointerId); } catch { /* ignore */ }
    grabX.current = e.clientX - x;
    setDrag(true);
  };
  const onHandleMove = (e) => {
    if (!drag) return;
    setX(Math.min(max(), Math.max(0, e.clientX - grabX.current)));
  };
  const onHandleUp = async () => {
    if (!drag) return;
    setDrag(false);
    if (x < max() - 6) { setX(0); return; }   // 没拉到位：弹回
    setRun(true);
    try {
      const r = await onConfirm?.();
      if (r === false) { setX(0); setRun(false); return; }   // 调用方报失败：复位重试
      setDone(true);
      setX(max());
      window.setTimeout(() => { setDone(false); setX(0); setRun(false); }, 1500);
    } catch {
      setX(0);
      setRun(false);
    }
  };

  const cls = [
    'slide-confirm',
    danger ? ' danger' : '',
    done ? ' done' : '',
    disabled || run ? ' disabled' : '',
  ].join('');

  return (
    <div className={cls} ref={trackRef} role="group" aria-label={label} style={style}>
      <span className="sc-hint" style={{ opacity: done ? 0 : Math.max(0, 1 - progress * 1.6) }}>
        {done ? doneLabel : label}
      </span>
      <span className="sc-fill" style={{ width: `calc(${(progress * 100).toFixed(1)}% + ${HANDLE}px)` }} aria-hidden="true" />
      <button
        type="button"
        className="sc-handle"
        style={{ transform: `translateX(${x}px)` }}
        disabled={disabled || run || done}
        aria-label={label}
        onPointerDown={onHandleDown}
        onPointerMove={onHandleMove}
        onPointerUp={onHandleUp}
        onPointerCancel={onHandleUp}
      >
        {run ? <LoadingOutlined /> : done ? <CheckOutlined /> : <DoubleRightOutlined />}
      </button>
    </div>
  );
}
