import { useCallback, useEffect, useRef } from 'react';
import { prefersReducedMotion } from './roll.js';

// 页面只在启动和落定时更新。切到后台直接结算，避免回来后补播一串碰撞声。
export default function useMotion(onStart) {
  const active = useRef(null);
  const finish = useCallback(() => {
    if (!active.current) return;
    const { raf, frame, done } = active.current;
    active.current = null;
    cancelAnimationFrame(raf);
    frame(1, true);
    done();
  }, []);

  useEffect(() => {
    const hide = () => { if (document.hidden) finish(); };
    document.addEventListener('visibilitychange', hide);
    return () => {
      document.removeEventListener('visibilitychange', hide);
      if (active.current) cancelAnimationFrame(active.current.raf);
      active.current = null;
    };
  }, [finish]);

  const start = ({ duration, frame, done, launch }) => {
    if (active.current) return;
    active.current = { frame, done };
    onStart();
    const instant = prefersReducedMotion() || document.hidden;
    launch(instant);
    if (instant) { finish(); return; }
    const startTime = performance.now();
    const step = (now) => {
      const u = Math.max(0, (now - startTime) / duration);
      if (u >= 1) { finish(); return; }
      frame(u, false);
      active.current.raf = requestAnimationFrame(step);
    };
    active.current.raf = requestAnimationFrame(step);
  };
  return { start, active };
}
