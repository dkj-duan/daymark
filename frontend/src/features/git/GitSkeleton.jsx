import React from 'react';

export function CommitListSkeleton() {
  const groups = [[68, 52, 78], [62, 74, 48], [66, 56]];
  return (
    <div className="gt-commit-skel" aria-label="正在加载提交记录">
      {groups.map((widths, g) => (
        <div className="gt-skel-day" key={g}>
          <div className="gt-skel-day-head">
            <span className="gt-skel-bar" style={{ width: 112, height: 13 }} />
            <span className="gt-skel-pill" style={{ width: 38, height: 18 }} />
          </div>
          {widths.map((w, idx) => (
            <div className="gt-skel-commit" key={idx}>
              <span className="gt-skel-dot" />
              <div className="gt-skel-commit-main">
                <span className="gt-skel-bar" style={{ width: `${w}%`, height: 14 }} />
                <div className="gt-skel-commit-sub">
                  <span className="gt-skel-pill" style={{ width: 72, height: 16 }} />
                  <span className="gt-skel-bar" style={{ width: 52, height: 12 }} />
                  <span className="gt-skel-pill" style={{ width: 54, height: 16 }} />
                </div>
              </div>
            </div>
          ))}
        </div>
      ))}
    </div>
  );
}

export function GitPageSkeleton() {
  return (
    <div className="page-screen git-screen gt-full-skel" aria-label="正在加载 Git 项目">
      <div className="gt-skel-pagehead">
        <div className="gt-skel-ph-top">
          <div className="gt-skel-ph-title">
            <span className="gt-skel-bar" style={{ width: 36, height: 36, borderRadius: 10 }} />
            <div className="gt-skel-ph-txt">
              <span className="gt-skel-bar" style={{ width: 118, height: 22 }} />
              <span className="gt-skel-bar" style={{ width: 224, height: 12 }} />
            </div>
          </div>
          <div className="gt-skel-ph-acts">
            <span className="gt-skel-bar" style={{ width: 92, height: 32, borderRadius: 10 }} />
            <span className="gt-skel-bar" style={{ width: 116, height: 32, borderRadius: 10 }} />
            <span className="gt-skel-bar" style={{ width: 88, height: 32, borderRadius: 10 }} />
            <span className="gt-skel-bar" style={{ width: 96, height: 32, borderRadius: 10 }} />
          </div>
        </div>
        <div className="gt-skel-ph-stats">
          <span className="gt-skel-bar" style={{ width: 268, height: 13 }} />
        </div>
      </div>

      <div className="gt-body">
        <aside className="gt-rail">
          <div className="gt-rail-head">
            <div className="gt-rail-btns">
              <span className="gt-skel-bar" style={{ height: 31, borderRadius: 10 }} />
              <span className="gt-skel-bar" style={{ width: 82, height: 31, borderRadius: 10 }} />
              <span className="gt-skel-bar" style={{ width: 31, height: 31, borderRadius: 10 }} />
            </div>
            <span className="gt-skel-bar" style={{ width: '100%', height: 32, borderRadius: 10 }} />
          </div>
          <div className="gt-skel-rail">
            <div className="gt-skel-proj all">
              <span className="gt-skel-bar" style={{ width: 84, height: 14 }} />
              <span className="gt-skel-pill" style={{ width: 42, height: 17, marginLeft: 'auto' }} />
            </div>
            {[74, 58, 82, 64, 70, 56, 76, 62].map((w, idx) => (
              <div className="gt-skel-proj" key={idx}>
                <div className="gt-skel-proj-top">
                  <span className="gt-skel-dot" />
                  <span className="gt-skel-bar" style={{ width: `${w}%`, height: 13 }} />
                  <span className="gt-skel-pill" style={{ width: 26, height: 14, marginLeft: 'auto' }} />
                </div>
                <div className="gt-skel-proj-sub">
                  <span className="gt-skel-pill" style={{ width: 64, height: 16 }} />
                  <span className="gt-skel-pill" style={{ width: 34, height: 16 }} />
                </div>
              </div>
            ))}
          </div>
        </aside>

        <div className="gt-main-col">
          <section className="gt-heat-card">
            <div className="gt-heat-head">
              <div className="gt-heat-summary">
                <span className="gt-skel-bar" style={{ width: 102, height: 15 }} />
                <span className="gt-skel-bar" style={{ width: 152, height: 14 }} />
              </div>
              <div className="gt-type-dist">
                <span className="gt-skel-bar" style={{ flex: 1, minWidth: 84, maxWidth: 240, height: 7, borderRadius: 999 }} />
                <div className="gt-type-legend">
                  {[52, 46, 44, 44, 48].map((w, i) => (
                    <span key={i} className="gt-skel-pill" style={{ width: w, height: 18 }} />
                  ))}
                </div>
              </div>
              <span className="gt-skel-pill" style={{ width: 52, height: 22, marginLeft: 'auto' }} />
            </div>
            <div className="gt-heat-collapse">
              <div className="gt-heat-inner">
                <div className="gt-heat-grid-wrap">
                  <div className="gt-heat-weekdays" aria-hidden="true">
                    <span>一</span><span /><span>三</span><span /><span>五</span><span /><span>日</span>
                  </div>
                  <div className="gt-heat-scroll">
                    <div className="gt-heat-months" aria-hidden="true" />
                    <div className="gt-heat-grid">
                      {Array.from({ length: 53 }, (_, ci) => (
                        <div key={ci} className="gt-heat-col">
                          {Array.from({ length: 7 }, (__, ri) => (
                            <span key={ri} className="gt-heat-cell gt-skel-cell" />
                          ))}
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </section>

          <div className="gt-panel commits-card">
            <div className="gt-toolbar-stack">
              <div className="gt-toolbar-row">
                <span className="gt-skel-bar" style={{ width: 226, height: 28, borderRadius: 8 }} />
                <span className="gt-skel-bar" style={{ width: 210, height: 26, borderRadius: 8 }} />
                <span className="gt-skel-bar" style={{ width: 132, height: 26, borderRadius: 8 }} />
                <span className="gt-skel-bar" style={{ width: 176, height: 26, borderRadius: 8 }} />
                <span className="gt-skel-bar" style={{ width: 82, height: 26, borderRadius: 8 }} />
              </div>
              <div className="gt-toolbar-row sub">
                <div className="gt-type-pills">
                  {[48, 52, 48, 52, 52, 52].map((w, i) => (
                    <span key={i} className="gt-skel-pill" style={{ width: w, height: 22 }} />
                  ))}
                </div>
                <span className="gt-skel-bar" style={{ width: 92, height: 13 }} />
              </div>
            </div>
            <div className="commit-list">
              <CommitListSkeleton />
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
