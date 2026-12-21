import React, { useMemo, useState } from 'react';
import { ArrowRightOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';

const WEEKDAY_CN = ['日', '一', '二', '三', '四', '五', '六'];

function dayLabel(day) {
  const d = dayjs(day);
  return `${d.format('M/D')} 周${WEEKDAY_CN[d.day()]}`;
}

function niceMax(v) {
  const steps = [4, 6, 8, 10, 12, 16, 20, 30, 40, 60, 80, 120, 160, 240, 400];
  const n = Math.max(4, Math.ceil(v));
  return steps.find((s) => s >= n) || Math.ceil(n / 100) * 100;
}

export default function WeekTrackCard({
  stats,
  mondayKey,
  weekOfDay,
  selectedDay,
  onToggleDay,
  go,
}) {
  const [hoverDay, setHoverDay] = useState(null);
  const series = stats?.series || [];

  const weekSeries = useMemo(() => {
    const byDay = new Map(series.map((d) => [d.day, d]));
    const base = dayjs(mondayKey);
    return Array.from({ length: 7 }, (_, i) => {
      const day = base.add(i, 'day').format('YYYY-MM-DD');
      const hit = byDay.get(day) || {};
      const manual = hit.manual || 0;
      const git = hit.git || 0;
      const done = hit.todos_done || 0;
      return { day, manual, git, done, total: manual + git + done };
    });
  }, [series, mondayKey]);

  const scaleMax = useMemo(
    () => niceMax(weekSeries.reduce((mx, x) => Math.max(mx, x.total), 0)),
    [weekSeries],
  );
  const weekTotal = useMemo(() => weekSeries.reduce((s, x) => s + x.total, 0), [weekSeries]);

  const hint = useMemo(() => {
    const target = hoverDay || selectedDay;
    const hit = target ? weekSeries.find((x) => x.day === target) : null;
    if (hit && (hoverDay || selectedDay)) {
      const prefix = hoverDay ? '' : '已选中 ';
      return `${prefix}${dayLabel(hit.day)} · 随手记 ${hit.manual} · 提交 ${hit.git} · 待办 ${hit.done} · 共 ${hit.total}`;
    }
    if (!weekTotal) return '本周还没有记录 · 在上方捕捉条写一笔';
    const peak = weekSeries.reduce((a, b) => (b.total > a.total ? b : a));
    const avg = Math.round((weekTotal / Math.max(1, weekOfDay)) * 10) / 10;
    return `本周 ${weekTotal} 项 · 日均 ${avg} · 峰值 ${dayLabel(peak.day)} ${peak.total} · 点击柱子筛选当天`;
  }, [hoverDay, selectedDay, weekSeries, weekTotal, weekOfDay]);

  return (
    <section className="hm-panel hm-track hm-enter" style={{ '--d': '85ms' }}>
      <div className="hm-panel-head">
        <div className="hm-panel-title-wrap">
          <h2>本周轨迹</h2>
          <span className="hm-range">
            {(stats?.start_day || mondayKey).slice(5)} ~ {(stats?.end_day || dayjs().format('YYYY-MM-DD')).slice(5)}
          </span>
        </div>
        <div className="hm-track-right">
          <span className="hm-legend">
            <i className="hm-lg manual" />随手记
            <i className="hm-lg git" />提交
            <i className="hm-lg todo" />待办
          </span>
          <button type="button" className="hm-link" onClick={() => go('#/reports?kind=weekly&current=1')}>
            周报 <ArrowRightOutlined />
          </button>
        </div>
      </div>

      <div className="hm-chart" aria-label="本周活跃度（点击柱子切换下方动态日期）">
        {weekSeries.map((d, i) => {
          const isToday = i + 1 === weekOfDay;
          const future = i + 1 > weekOfDay;
          const selected = selectedDay === d.day;
          const h = d.total ? Math.max(10, (d.total / scaleMax) * 100) : 0;
          return (
            <button
              key={d.day}
              type="button"
              disabled={future}
              className={`hm-bar${future ? ' future' : ''}${isToday ? ' today' : ''}${selected ? ' selected' : ''}`}
              onMouseEnter={() => setHoverDay(d.day)}
              onMouseLeave={() => setHoverDay((v) => (v === d.day ? null : v))}
              onFocus={() => setHoverDay(d.day)}
              onBlur={() => setHoverDay((v) => (v === d.day ? null : v))}
              onClick={() => onToggleDay(d.day)}
              title={future
                ? dayLabel(d.day)
                : `${dayLabel(d.day)} · 共 ${d.total} 项｜点击${selected ? '返回近期动态' : '筛选当天动态'}`}
            >
              <span className={`hm-bar-val${isToday ? ' today' : ''}${selected ? ' selected' : ''}`}>
                {d.total || ''}
              </span>
              <span className="hm-bar-well">
                {d.total ? (
                  <span
                    className="hm-bar-stack"
                    style={{ height: `${h}%`, transitionDelay: `${90 + i * 32}ms` }}
                  >
                    {d.done > 0 && <i className="hm-seg todo" style={{ flex: d.done }} />}
                    {d.git > 0 && <i className="hm-seg git" style={{ flex: d.git }} />}
                    {d.manual > 0 && <i className="hm-seg manual" style={{ flex: d.manual }} />}
                  </span>
                ) : (!future && <i className="hm-bar-stub" />)}
              </span>
              <span className={`hm-bar-label${isToday ? ' today' : ''}${selected ? ' selected' : ''}`}>
                {d.day.slice(8)}
              </span>
            </button>
          );
        })}
      </div>
      <div className={`hm-chart-hint${hoverDay || selectedDay ? ' on' : ''}`}>{hint}</div>
    </section>
  );
}
