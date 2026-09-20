import React, { useCallback, useEffect, useState } from 'react';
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

/* 返回顶部：绑定可滚动容器（缺省 .app-content），滚过阈值后浮出 */
export function BackToTop({ containerRef, threshold = 280, label = '返回顶部' }) {
  const [visible, setVisible] = useState(false);

  const getTarget = useCallback(() => {
    if (containerRef?.current) return containerRef.current;
    return document.querySelector('.app-content') || document.scrollingElement || null;
  }, [containerRef]);

  const toTop = useCallback(() => {
    const el = getTarget();
    if (!el) return;
    if (el.scrollTo) el.scrollTo({ top: 0, behavior: 'smooth' });
    else el.scrollTop = 0;
  }, [getTarget]);

  useEffect(() => {
    let bound = null;
    const onScroll = () => {
      if (bound) setVisible((bound.scrollTop || 0) > threshold);
    };
    const tryBind = () => {
      const next = getTarget();
      if (next === bound) return !!next;
      if (bound) bound.removeEventListener('scroll', onScroll);
      bound = next;
      if (!bound) return false;
      bound.addEventListener('scroll', onScroll, { passive: true });
      onScroll();
      return true;
    };

    if (tryBind()) {
      return () => {
        if (bound) bound.removeEventListener('scroll', onScroll);
      };
    }

    // 列表可能晚于挂载渲染
    const poll = setInterval(() => {
      if (tryBind()) clearInterval(poll);
    }, 200);
    const stop = setTimeout(() => clearInterval(poll), 8000);
    return () => {
      clearInterval(poll);
      clearTimeout(stop);
      if (bound) bound.removeEventListener('scroll', onScroll);
    };
  }, [getTarget, threshold]);

  if (!visible) return null;

  return (
    <button
      type="button"
      className={`back-to-top${containerRef ? '' : ' fixed'}`}
      onClick={toTop}
      aria-label={label}
      title={label}
    >
      <ArrowUpOutlined />
    </button>
  );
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

