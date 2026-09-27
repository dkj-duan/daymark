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
      '.ne-editor, .nf-preview, .vditor-reset, .app-content, .notes-full, .page, .app-main',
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

