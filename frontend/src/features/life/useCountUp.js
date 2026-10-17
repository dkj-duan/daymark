/** 数字滚动进场：从上一次的值数到新值（首帧从 0 起）。
 *
 *  只给「人生统计」那一排大数字用——119 万这种数字直接砸出来没有重量，
 *  数出来才有「这么多天是真的过完了」的感觉。
 *  prefers-reduced-motion 下直接落位（base.css 的全局兜底管不到 JS 驱动的动画）。
 */
import { useEffect, useRef, useState } from 'react';

export function useCountUp(target, duration = 900) {
  const [shown, setShown] = useState(0);
  const fromRef = useRef(0);
  useEffect(() => {
    const to = Number(target) || 0;
    const reduce = typeof matchMedia === 'function'
      && matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reduce || fromRef.current === to) {
      fromRef.current = to;
      setShown(to);
      return undefined;
    }
    const from = fromRef.current;
    const t0 = performance.now();
    let raf = 0;
    const step = (t) => {
      const k = Math.min(1, (t - t0) / duration);
      setShown(Math.round(from + (to - from) * (1 - (1 - k) ** 3)));
      if (k < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => { cancelAnimationFrame(raf); fromRef.current = to; };
  }, [target, duration]);
  return shown;
}
