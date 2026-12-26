import React, { useEffect, useRef } from 'react';
import { Button, Spin } from 'antd';

export default function ProjectListTail({ rootRef, list, paused = false }) {
  const sentinel = useRef(null);
  const { pages, items, loading, hasMore, error, loadMore } = list;
  const canObserve = typeof IntersectionObserver !== 'undefined';
  const observing = canObserve && hasMore && !loading && !error && !paused;

  useEffect(() => {
    if (!observing || !sentinel.current || !rootRef.current) return undefined;
    const observer = new IntersectionObserver(([entry]) => {
      if (entry?.isIntersecting) loadMore();
    }, { root: rootRef.current, rootMargin: '0px 0px 140px 0px' });
    observer.observe(sentinel.current);
    return () => observer.disconnect();
  }, [observing, rootRef, loadMore, pages]);

  if (error) return <div className="pw-list-tail" role="status">
    <span>{error}</span><Button size="small" disabled={paused} onClick={loadMore}>重试</Button>
  </div>;
  if (!list.loaded || !items.length) return null;
  return <div ref={sentinel} className="pw-list-tail" role="status">
    {loading ? <><Spin size="small" /> {list.refreshing ? '更新列表…' : '加载更多…'}</> : hasMore ? (
      canObserve ? <span>向下滚动加载更多</span> : <Button size="small" disabled={paused} onClick={loadMore}>加载更多</Button>
    ) : <span>已显示全部 {items.length} 条</span>}
  </div>;
}
