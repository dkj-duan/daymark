import React from 'react';

export function DailySkeleton({ layout }) {
  const items = Array.from({ length: layout === 'list' ? 8 : 12 }, (_, i) => i);
  if (layout === 'list') {
    return (
      <div className="daily-skel-list" aria-label="正在加载日报记录">
        {items.map((i) => (
          <div key={i} className="daily-skel-row">
            <span className="daily-skel-bar w-32" />
            <span className="daily-skel-bar thin w-72" />
          </div>
        ))}
      </div>
    );
  }
  return (
    <div className="daily-skel-grid" aria-label="正在加载日报记录">
      {items.map((i) => (
        <div key={i} className="daily-skel-card">
          <span className="daily-skel-bar w-50" />
          <span className="daily-skel-bar thin w-85" />
          <span className="daily-skel-bar thin w-64" />
        </div>
      ))}
    </div>
  );
}
