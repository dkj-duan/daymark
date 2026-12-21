import React from 'react';
import { ArrowRightOutlined, HourglassOutlined } from '@ant-design/icons';
import { fmtDays, fmtPct } from '../life/format.js';
import LifeBar from '../life/LifeBar.jsx';

export default function LifeProgressCard({ lifeData, go }) {
  return (
    <section className="hm-panel hm-life hm-enter" style={{ '--d': '165ms' }}>
      <div className="hm-panel-head">
        <h2><HourglassOutlined /> 人生进度</h2>
        <button type="button" className="hm-link" onClick={() => go('#/life')}>
          细看 <ArrowRightOutlined />
        </button>
      </div>

      {lifeData?.life?.ok ? (
        <>
          <div className="hm-life-num">
            <b>{fmtPct(lifeData.life.pct)}</b>
            <span>{lifeData.life.age} 岁 · 走过 {fmtDays(lifeData.life.lived_days)} 天</span>
          </div>
          <LifeBar pct={lifeData.life.pct} tone="primary" thin showPct={false} />
          <div className="hm-life-foot">
            <span>还剩 {fmtDays(lifeData.life.left_days)} 天</span>
            <span>距 {lifeData.life.milestone.label} 还有 {lifeData.life.milestone.text}</span>
          </div>
        </>
      ) : (
        <button type="button" className="hm-life-set" onClick={() => go('#/life')}>
          填一个出生日期，看看这一生走到了哪儿
        </button>
      )}
    </section>
  );
}
