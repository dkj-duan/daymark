/** 决策器 · 单一 rAF 时钟。
 *
 *  一次动作 = 一个 start({duration, frame, done})：frame(u) 每帧拿到归一化进度，
 *  组件在里面**直接写 DOM style**——逐帧 setState 会带着整棵子树重渲染，
 *  3D 变换掉帧是最容易毁掉「物理感」的方式。
 *  instant（减少动态效果 / 页面隐藏）时一帧到位，回调照常触发，逻辑不分叉。
 */
import { useCallback, useEffect, useRef } from 'react';

export default function useMotion() {
  const rafRef = useRef(0);
  const running = useRef(false);

  useEffect(() => () => {
    cancelAnimationFrame(rafRef.current);
    running.current = false;
  }, []);

  const start = useCallback(({ duration, frame, done, instant }) => {
    cancelAnimationFrame(rafRef.current);
    if (instant || !(duration > 0)) {
      frame(1);
      if (done) done();
      return;
    }
    const t0 = performance.now();
    running.current = true;
    const step = (now) => {
      const u = Math.min(1, (now - t0) / duration);
      frame(u);
      if (u >= 1) {
        running.current = false;
        if (done) done();
        return;
      }
      rafRef.current = requestAnimationFrame(step);
    };
    rafRef.current = requestAnimationFrame(step);
  }, []);

  return { start, running };
}
