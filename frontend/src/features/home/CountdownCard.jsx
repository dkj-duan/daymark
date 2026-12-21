import React from 'react';
import { ArrowRightOutlined, CalendarOutlined, PlusOutlined } from '@ant-design/icons';

export default function CountdownCard({ nearestDays, go }) {
  return (
    <section className="hm-panel hm-cd hm-enter" style={{ '--d': '115ms' }}>
      <div className="hm-panel-head">
        <h2><CalendarOutlined /> 倒数日</h2>
        <button type="button" className="hm-link" onClick={() => go('#/countdown')}>
          {nearestDays.length ? '全部' : '新增'} <ArrowRightOutlined />
        </button>
      </div>

      {nearestDays.length ? (
        <div className="hm-cd-list">
          {nearestDays.map((d) => (
            <button
              key={d.uid}
              type="button"
              className={`hm-cd-row${d.today ? ' today' : ''}`}
              onClick={() => go('#/countdown')}
            >
              <span className="hm-cd-num">
                <b>{d.big}</b>
                <em>{d.unit}</em>
              </span>
              <span className="hm-cd-main">
                <span className="hm-cd-title">{d.title}</span>
                <span className="hm-cd-date">{d.dateStr}</span>
              </span>
            </button>
          ))}
        </div>
      ) : (
        <button
          type="button"
          className="hm-cd-empty"
          onClick={() => go('#/countdown')}
          title="去倒数日页新增"
        >
          <span className="hm-cd-empty-ico"><PlusOutlined /></span>
          <b>还没有倒数日</b>
          <span>生日、纪念日、发薪日，记下一个</span>
        </button>
      )}
    </section>
  );
}
