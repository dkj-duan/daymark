import React from 'react';
import { ArrowRightOutlined, CalendarOutlined, HourglassOutlined, PlusOutlined } from '@ant-design/icons';
import { fmtDays, fmtPct } from '../life/format.js';
import LifeBar from '../life/LifeBar.jsx';

export default function TimeScaleCard({ nearestDays = [], lifeData, go }) {
  const topDays = nearestDays.slice(0, 3);
  const lifeOk = !!lifeData?.life?.ok;

  return (
    <section className="hm-panel hm-timescale hm-enter" style={{ '--d': '165ms' }}>
      <div className="hm-panel-head">
        <h2><CalendarOutlined /> 时间刻度</h2>
        <button type="button" className="hm-link" onClick={() => go('#/countdown')}>
          {topDays.length ? '管理' : '新增'} <ArrowRightOutlined />
        </button>
      </div>

      {topDays.length > 0 ? (
        <div className="hm6-cd-list">
          {topDays.map((d) => (
            <button
              key={d.uid}
              type="button"
              className={`hm6-cd-row${d.today ? ' is-today' : ''}`}
              onClick={() => go('#/countdown')}
            >
              <span className="hm6-cd-title">{d.title}</span>
              <span className="hm6-cd-val">
                <b>{d.big}</b>
                <em>{d.unit}</em>
              </span>
            </button>
          ))}
        </div>
      ) : (
        <button
          type="button"
          className="hm6-cd-empty"
          onClick={() => go('#/countdown')}
        >
          <PlusOutlined />
          <span>添加倒数日（生日 / 发薪 / 里程碑）</span>
        </button>
      )}

      <div className="hm6-life-block">
        {lifeOk ? (
          <button type="button" className="hm6-life-btn" onClick={() => go('#/life')}>
            <div className="hm6-life-top">
              <span className="hm6-life-lbl"><HourglassOutlined /> 人生进度</span>
              <strong>{fmtPct(lifeData.life.pct)}</strong>
            </div>
            <LifeBar pct={lifeData.life.pct} tone="primary" thin showPct={false} />
            <div className="hm6-life-foot">
              <span>{lifeData.life.age} 岁 · 已过 {fmtDays(lifeData.life.lived_days)} 天</span>
              <span>余 {fmtDays(lifeData.life.left_days)} 天</span>
            </div>
          </button>
        ) : (
          <button type="button" className="hm6-life-empty" onClick={() => go('#/life')}>
            <HourglassOutlined />
            <span>设置出生日期，查看人生进度</span>
          </button>
        )}
      </div>
    </section>
  );
}
