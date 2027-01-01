import React from 'react';

/* 复用录制页的页头、预览区和参数区布局，路由和页内等待共用。 */
export function RecSkeleton() {
  return (
    <div className="rec-skel" aria-hidden="true">
      <header className="rec-skel-head">
        <span className="skl rec-skel-ico" />
        <span className="rec-skel-headmain">
          <span className="skl rec-skel-title" />
          <span className="skl rec-skel-sub" />
        </span>
        <span className="skl rec-skel-tabs" />
      </header>
      <div className="rec-split">
        <section className="rec-preview card">
          <div className="rec-card-head"><span className="skl rec-skel-cardtitle" /></div>
          <div className="rec-mon-list">
            <div className="rec-mon">
              <div className="rec-mon-shot"><span className="skl rec-skel-shot" /></div>
              <div className="rec-mon-cap">
                <span className="skl rec-skel-cap1" />
                <span className="skl rec-skel-cap2" />
              </div>
            </div>
          </div>
        </section>
        <section className="rec-config card">
          <div className="rec-card-head"><span className="skl rec-skel-cardtitle" /></div>
          <div className="rec-fields">
            {[52, 40, 58, 44].map((w, i) => (
              <div className="rec-field" key={i}>
                <span className="skl rec-skel-label" />
                <span className="skl rec-skel-row" style={{ width: `${w}%` }} />
              </div>
            ))}
          </div>
          <div className="rec-actions">
            <span className="skl rec-skel-btn" />
            <span className="skl rec-skel-hint" />
          </div>
        </section>
      </div>
    </div>
  );
}
