import React from 'react';

export function DevlogSkeleton() {
  return (
    <div className="dl-skel" aria-label="正在加载开发日志">
      <span className="daily-skel-bar w-32" />
      <span className="daily-skel-bar thin w-85" />
      <span className="daily-skel-bar thin w-72" />
      <span className="daily-skel-bar thin w-64" />
      <div style={{ height: 10 }} />
      <span className="daily-skel-bar w-24" />
      <span className="daily-skel-bar thin w-80" />
      <span className="daily-skel-bar thin w-50" />
    </div>
  );
}
