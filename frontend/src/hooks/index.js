/* 轻量防抖 + 滚动加载 */
import { useCallback, useEffect, useRef } from 'react';

export function debounce(fn, wait = 300) {
  let timer = null;
  const wrapped = (...args) => {
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => {
      timer = null;
      fn(...args);
    }, wait);
  };
  wrapped.cancel = () => {
    if (timer) clearTimeout(timer);
    timer = null;
  };
  return wrapped;
}

export function fmtClock(ms) {
  const d = new Date(ms || Date.now());
  const p = (n) => String(n).padStart(2, '0');
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

/** 列表容器接近底部时触发 loadMore（无限滚动） */
export function useInfiniteScroll(containerRef, { onLoadMore, hasMore, loading }) {
  const busy = useRef(false);

  const onScroll = useCallback(() => {
    const el = containerRef?.current;
    if (!el || !hasMore || loading || busy.current) return;
    const remaining = el.scrollHeight - el.scrollTop - el.clientHeight;
    if (remaining > 180) return;
    busy.current = true;
    Promise.resolve(onLoadMore?.()).finally(() => {
      setTimeout(() => { busy.current = false; }, 250);
    });
  }, [containerRef, hasMore, loading, onLoadMore]);

  useEffect(() => {
    const el = containerRef?.current;
    if (!el) return undefined;
    el.addEventListener('scroll', onScroll, { passive: true });
    return () => el.removeEventListener('scroll', onScroll);
  }, [containerRef, onScroll]);
}
