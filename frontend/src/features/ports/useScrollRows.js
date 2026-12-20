import { useLayoutEffect, useRef, useState } from 'react';

const BATCH = 64;
const BUFFER = 8;

// 两张表都用固定行高。滚动接近底部才追加下一批，离开视口的行由等高空白替代。
export default function useScrollRows(rows, { height, resetKey, target, active }) {
  const ref = useRef(null);
  const position = useRef({ top: 0, limit: BATCH });
  const [range, setRange] = useState({ start: 0, end: 32, limit: BATCH });

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || !active) return undefined;
    const prev = position.current;
    const reset = resetKey !== prev.resetKey;
    let top = reset ? 0 : prev.top;
    let limit = reset ? BATCH : prev.limit;
    const reveal = target && (reset || target !== prev.target);
    const index = reveal ? rows.findIndex((r) => r.key === target) : -1;
    if (index >= 0 && (index * height < top || (index + 1) * height > top + el.clientHeight - 36)) {
      top = Math.max(0, (index + 0.5) * height - el.clientHeight / 2);
      limit = Math.max(limit, index + BATCH);
    } else if (!reset && prev.anchor != null && top >= height) {
      // 刷新、展开或折叠时，尽量保持首个可见元素及其行内偏移。
      const anchor = rows.findIndex((r) => r.key === prev.anchor);
      if (anchor >= 0) top = anchor * height + top % height;
    }

    function update(scrollTop) {
      const size = Math.ceil(el.clientHeight / height) + 1;
      const first = Math.floor(scrollTop / height);
      if (first + size + BUFFER >= limit) limit = Math.max(limit + BATCH, first + size + BATCH);
      const start = Math.max(0, first - BUFFER);
      const end = first + size + BUFFER;
      position.current = { resetKey, target, top: scrollTop, limit, anchor: rows[first]?.key };
      setRange((old) => old.start === start && old.end === end && old.limit === limit
        ? old : { start, end, limit });
    }

    top = Math.min(top, Math.max(0, rows.length * height - el.clientHeight + (el.querySelector('thead')?.offsetHeight || 0)));
    update(top);
    const sync = () => update(el.scrollTop);
    const observer = new ResizeObserver(sync);
    observer.observe(el);
    el.addEventListener('scroll', sync, { passive: true });
    return () => {
      el.removeEventListener('scroll', sync);
      observer.disconnect();
    };
  }, [rows, resetKey, target, height, active]);

  // 等占位行进入 DOM 后再恢复位置，避免加载较后面的目标时被旧的 scrollHeight 截断。
  useLayoutEffect(() => {
    const el = ref.current;
    if (active && el && el.scrollTop !== position.current.top) el.scrollTop = position.current.top;
  });

  const loaded = Math.min(range.limit, rows.length);
  const first = Math.min(range.start, loaded);
  const end = Math.min(range.end, loaded);
  return {
    ref, loaded, first, visible: rows.slice(first, end),
    before: first * height, after: (loaded - end) * height,
  };
}
