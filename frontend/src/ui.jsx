import React from 'react';
import { Empty, Spin } from 'antd';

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

/* 数据新鲜度：轮询页展示「更新于 …」 */
export function FreshAt({ time }) {
  if (!time) return null;
  const d = new Date(time);
  const p = (n) => String(n).padStart(2, '0');
  return (
    <span className="fresh-at" title="最近一次数据刷新时间">
      更新于 {p(d.getHours())}:{p(d.getMinutes())}:{p(d.getSeconds())}
    </span>
  );
}
