import React from 'react';

export function TrendSkeleton({ compact = false }) {
  if (compact) {
    return (
      <div className="trend-body" aria-hidden="true">
        <div className="trend-list is-compact card trend-skel is-compact">
          {[0, 1, 2, 3, 4, 5, 6, 7].map((i) => (
            <div key={i} className="trend-crow trend-skel-crow">
              <span className="trend-crow-rank"><span className="skl trend-skel-rank-sm" /></span>
              <div className="trend-crow-main">
                <span className="skl trend-skel-name" />
                <span className="skl trend-skel-desc-sm" />
              </div>
              <span className="skl trend-skel-lang" />
              <span className="trend-crow-spark"><span className="skl trend-skel-spark" /></span>
              <span className="skl trend-skel-stars" />
              <span className="skl trend-skel-gain" />
              <span className="trend-crow-acts"><span className="skl trend-skel-btn" /></span>
            </div>
          ))}
        </div>
      </div>
    );
  }
  return (
    <div className="trend-body" aria-hidden="true">
      <div className="trend-skel">
        {[0, 1, 2, 3, 4, 5].map((i) => (
          <div key={i} className="trend-skel-card card">
            <div className="trend-skel-rank-col">
              <span className="trend-skel-rank skl" />
              <span className="trend-skel-delta-tag skl" />
            </div>
            <span className="trend-skel-main">
              <span className="trend-skel-name skl" />
              <span className="trend-skel-desc skl" />
              <span className="trend-skel-desc is-short skl" />
              <span className="trend-skel-chips">
                <span className="skl" /><span className="skl" /><span className="skl" />
              </span>
            </span>
            <span className="trend-skel-side">
              <span className="trend-skel-stats">
                <span className="trend-skel-spark skl" />
                <span className="trend-skel-stars skl" />
              </span>
              <span className="trend-skel-btn skl" />
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
