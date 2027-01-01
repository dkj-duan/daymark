import React from 'react';

export function MemListSkeleton({ rows = 4 }) {
  return (
    <div className="mem-skel" aria-hidden="true">
      {Array.from({ length: rows }, (_, i) => (
        <div className="mem-skel-item" key={i}>
          <span className="mem-skel-thumb" />
          <span className="mem-skel-lines">
            <span className="mem-skel-bar" style={{ width: '34%' }} />
            <span className="mem-skel-bar" style={{ width: '68%' }} />
            <span className="mem-skel-bar" style={{ width: '52%' }} />
          </span>
        </div>
      ))}
    </div>
  );
}

export function MemActivitySkeleton() {
  return (
    <div className="mem-skel" aria-hidden="true">
      <div className="mem-skel-cards">
        {[0, 1, 2].map((i) => (
          <div className="mem-skel-card" key={i}>
            <span className="mem-skel-bar" style={{ width: '56%' }} />
            <span className="mem-skel-bar sm" style={{ width: '34%' }} />
          </div>
        ))}
      </div>
      <div className="mem-skel-panel">
        <span className="mem-skel-bar" style={{ width: '22%' }} />
        <div className="mem-skel-hours">
          {Array.from({ length: 24 }, (_, i) => <span key={i} />)}
        </div>
      </div>
      <div className="mem-skel-panel">
        <span className="mem-skel-bar" style={{ width: '18%' }} />
        {[0, 1, 2, 3].map((i) => <span key={i} className="mem-skel-bar wide" />)}
      </div>
    </div>
  );
}
