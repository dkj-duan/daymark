import React, { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Empty, Spin } from 'antd';
import { ArrowUpOutlined } from '@ant-design/icons';

/* 统一的加载 / 空态 / 错误提示，避免各页硬编码颜色与文案 */
export function PageLoading({ text = '加载中…', minHeight = 120 }) {
  return (
    <div className="page-status" style={{ minHeight }}>
      <Spin size="small" />
      <span>{text}</span>
    </div>
  );
}

/** 路由级占位（Suspense fallback）：代码块在本地通常几十毫秒就到位，
 *  立刻显示转圈只会「闪一下」，紧接着页面自己的骨架又出现一次（双占位）。
 *  所以先留一段空窗，真的慢了才显示转圈。 */
export function PageLoadingDeferred({ text = '加载中…', minHeight = 160,
                                      delay = 220 }) {
  const show = useSkeleton(true, { delay, minShow: 260 });
  if (!show) return null;
  return <PageLoading text={text} minHeight={minHeight} />;
}

export function PageEmpty({ description, minHeight }) {
  return (
    <Empty
      style={{ padding: `${minHeight || 48}px 0` }}
      imageStyle={{ height: 72 }}
      description={description}
    />
  );
}

export function PageError({ description = '加载失败，请稍后重试', onRetry }) {
  return (
    <div className="page-status page-status-error" style={{ minHeight: 120 }}>
      <span>{description}</span>
      {onRetry && (
        <button type="button" className="link-btn" onClick={onRetry}>重试</button>
      )}
    </div>
  );
}

/* 返回顶部：fixed 时 Portal 到 body，避免祖先 transform/overflow 裁剪；
   非 fixed 仍绑容器。滚过阈值后浮出。 */
export function BackToTop({ containerRef, threshold = 280, label = '返回顶部', fixed = false }) {
  const [visible, setVisible] = useState(false);
  const lastScrollerRef = useRef(null);

  const collectTargets = useCallback(() => {
    const list = [];
    if (containerRef?.current) list.push(containerRef.current);
    const app = document.querySelector('.app-content');
    if (app && !list.includes(app)) list.push(app);
    if (document.scrollingElement && !list.includes(document.scrollingElement)) {
      list.push(document.scrollingElement);
    }
    return list;
  }, [containerRef]);

  const resetScroll = useCallback((el) => {
    if (!el) return;
    if (el.scrollTo) el.scrollTo({ top: 0, left: 0, behavior: 'smooth' });
    else { el.scrollTop = 0; el.scrollLeft = 0; }
  }, []);

  const toTop = useCallback(() => {
    // 1) 最近一次真正在滚的元素（预览/编辑可能不同）
    resetScroll(lastScrollerRef.current);
    // 2) 常见滚动层
    collectTargets().forEach(resetScroll);
    document.querySelectorAll(
      '.ne-editor, .nf-preview, .ntt-prose, .app-content, .notes-full, .page, .app-main',
    ).forEach(resetScroll);
    if (window.scrollTo) window.scrollTo({ top: 0, left: 0, behavior: 'smooth' });
    if (document.scrollingElement) document.scrollingElement.scrollTop = 0;
  }, [collectTargets, resetScroll]);

  useEffect(() => {
    /* 预览与编辑滚动元素不同（scroll 不冒泡）——document 捕获阶段能收到任意容器滚动 */
    const onScroll = (e) => {
      let max = 0;
      let topScroller = null;
      const src = e.target && e.target.nodeType === 1 ? e.target : null;
      if (src) {
        let el = src;
        let guard = 0;
        while (el && guard++ < 10) {
          if (el.scrollTop > 0) {
            if (el.scrollTop > max) {
              max = el.scrollTop;
              topScroller = el;
            }
          }
          el = el.parentElement;
        }
        if (src.scrollTop > 0 && src.scrollTop >= max) topScroller = src;
      }
      if (topScroller) lastScrollerRef.current = topScroller;
      collectTargets().forEach((el) => {
        max = Math.max(max, el.scrollTop || 0);
        if (el.scrollTop > 0) lastScrollerRef.current = el;
      });
      max = Math.max(max, window.scrollY || document.documentElement.scrollTop || 0);
      setVisible(max > threshold);
    };
    document.addEventListener('scroll', onScroll, true);
    window.addEventListener('scroll', onScroll, { passive: true });
    onScroll({ target: document.scrollingElement });
    return () => {
      document.removeEventListener('scroll', onScroll, true);
      window.removeEventListener('scroll', onScroll);
    };
  }, [collectTargets, threshold]);

  if (!visible) return null;

  const node = (
    <button
      type="button"
      className={`back-to-top${fixed || !containerRef ? ' fixed' : ''}`}
      onClick={toTop}
      aria-label={label}
      title={label}
    >
      <ArrowUpOutlined />
    </button>
  );

  if (fixed && typeof document !== 'undefined') {
    return createPortal(node, document.body);
  }
  return node;
}

/* 数据新鲜度：轮询页展示「更新于 …」 */
export function FreshAt({ time, className = '' }) {
  if (!time) return null;
  const d = new Date(time);
  const p = (n) => String(n).padStart(2, '0');
  return (
    <span
      className={`fresh-at${className ? ` ${className}` : ''}`}
      title="最近一次数据刷新时间"
    >
      更新于 {p(d.getHours())}:{p(d.getMinutes())}:{p(d.getSeconds())}
    </span>
  );
}

/** 加载占位「防闪」，给骨架屏/转圈用。
 *
 * 本地 SQLite 几十毫秒就返回，骨架屏会出现一帧就走 —— 那一下比白屏更像故障
 * （用户原话：加载太快，页面还在闪）。两个旋钮：
 *  - delay：多久还没好才显示。加载比它快就**干脆不显示**，一点不闪。
 *  - minShow：一旦显示了至少停这么久，避免「刚出来就消失」的眨眼感。
 * 骨架屏这类「整页切换」用 minShow（delay=0：立刻铺结构，别留白），
 * 列表里的转圈可以用 delay（快就什么都不显示）。
 * 返回：现在该不该渲染占位。 */
export function useSkeleton(loading, { delay = 0, minShow = 420 } = {}) {
  const [show, setShow] = useState(delay <= 0 && !!loading);
  const shownAtRef = useRef(0);
  const delayRef = useRef(null);
  const holdRef = useRef(null);

  useEffect(() => {
    clearTimeout(delayRef.current);
    clearTimeout(holdRef.current);
    if (loading) {
      if (delay <= 0) {
        if (!shownAtRef.current) shownAtRef.current = Date.now();
        setShow(true);
        return undefined;
      }
      if (show) return undefined;              // 已经在显示了：保持
      delayRef.current = setTimeout(() => {
        shownAtRef.current = Date.now();
        setShow(true);
      }, delay);
      return () => clearTimeout(delayRef.current);
    }
    if (!show) return undefined;               // 没显示过就直接结束（不闪）
    const left = minShow - (Date.now() - shownAtRef.current);
    if (left <= 0) {
      setShow(false);
      return undefined;
    }
    holdRef.current = setTimeout(() => setShow(false), left);
    return () => clearTimeout(holdRef.current);
  }, [loading, delay, minShow, show]);

  return show;
}


