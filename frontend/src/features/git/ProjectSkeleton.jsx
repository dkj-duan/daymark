import React from 'react';

export function PickerSkeleton() {
  return (
    <div className="pw-skel-picker" aria-label="正在加载项目列表">
      {Array.from({ length: 6 }).map((_, i) => (
        <div className="pw-skel-picker-item" key={i}>
          <span className="pw-skel-dot" />
          <div className="pw-skel-list-main">
            <span className="pw-skel-bar" style={{ width: `${48 + ((i * 17) % 38)}%`, height: 13 }} />
            <span className="pw-skel-bar" style={{ width: 46, height: 10 }} />
          </div>
        </div>
      ))}
    </div>
  );
}

export function OverviewSkeleton() {
  return (
    <div className="pw-overview-wrap pw-skel-wrap" aria-label="正在加载项目概览">
      <div className="pw-kpi-strip">
        <div className="pw-kpi pw-kpi-hours">
          <div className="pw-kpi-main">
            <span className="pw-skel-bar" style={{ width: 72, height: 11 }} />
            <span className="pw-skel-bar" style={{ width: 88, height: 22 }} />
          </div>
          <div className="pw-week-bars">
            {[16, 22, 12, 26, 8, 8, 10].map((h, i) => (
              <span className="pw-wbar" key={i}><span className="pw-skel-bar" style={{ width: 7, height: h, borderRadius: 3 }} /></span>
            ))}
          </div>
        </div>
        {[0, 1, 2, 3].map((i) => (
          <div className="pw-kpi" key={i}>
            <span className="pw-skel-bar" style={{ width: 54, height: 11 }} />
            <span className="pw-skel-bar" style={{ width: 46, height: 20 }} />
          </div>
        ))}
      </div>
      <div className="pw-overview">
        <div className="pw-overview-main">
          <div className="pw-sec">
            <div className="pw-sec-head"><span className="pw-skel-bar" style={{ width: 64, height: 13 }} /></div>
            <div className="pw-skel-rows">
              {Array.from({ length: 5 }).map((_, i) => (
                <div className="pw-skel-list-row" key={i}>
                  <span className="pw-skel-dot" />
                  <div className="pw-skel-list-main">
                    <span className="pw-skel-bar" style={{ width: `${52 + ((i * 19) % 34)}%`, height: 13 }} />
                    <div className="pw-skel-sub">
                      <span className="pw-skel-bar" style={{ width: 38, height: 10 }} />
                      <span className="pw-skel-bar" style={{ width: 52, height: 14, borderRadius: 6 }} />
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
        <div className="pw-overview-side">
          {[0, 1, 2, 3].map((s) => (
            <div className="pw-sec" key={s}>
              <div className="pw-sec-head">
                <span className="pw-skel-bar" style={{ width: 76, height: 13 }} />
                <span className="pw-skel-bar" style={{ width: 40, height: 11 }} />
              </div>
              <div className="pw-skel-row">
                <span className="pw-skel-dot" />
                <span className="pw-skel-bar" style={{ width: `${46 + s * 9}%`, height: 12 }} />
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
