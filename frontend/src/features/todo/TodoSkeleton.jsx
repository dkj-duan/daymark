import React from 'react';

export function TodoListSkeleton() {
  return (
    <div className="td-skel-list" aria-label="正在加载待办列表">
      <div className="td-skel-head">
        <span className="td-skel-bar w-20" />
        <span className="td-skel-pill" />
      </div>
      {[0, 1, 2, 3, 4].map((i) => (
        <div key={i} className="td-skel-row">
          <span className="td-skel-check" />
          <div className="td-skel-body">
            <span className={`td-skel-bar ${i % 2 === 0 ? 'w-64' : 'w-48'}`} />
            <div className="td-skel-meta">
              <span className="td-skel-bar thin w-24" />
              <span className="td-skel-bar thin w-16" />
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
