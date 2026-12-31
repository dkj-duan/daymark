import React from 'react';
import { CalendarOutlined, ClockCircleOutlined, FileTextOutlined, FundProjectionScreenOutlined, CheckSquareOutlined } from '@ant-design/icons';
import FlipClock from '../../components/FlipClock.jsx';

const WEEKDAY_CN = ['日', '一', '二', '三', '四', '五', '六'];

function greetingOf() {
  const h = new Date().getHours();
  if (h < 6) return '夜深了';
  if (h < 12) return '早上好';
  if (h < 14) return '中午好';
  if (h < 18) return '下午好';
  return '晚上好';
}

export default function HomeHeader({
  now,
  weekOfDay,
  name,
  status,
  hasAlert,
  alertCount = 0,
  autoFailed = 0,
  overdue,
  yest,
  yestCount,
  week,
  onOpenCalendar,
  onOpenTimeline,
  onOpenCloseout,
  go,
}) {
  return (
    <header className="hm-head hm-enter" style={{ '--d': '0ms' }}>
      <div
        className="hm-date"
        role="button"
        tabIndex={0}
        title="打开日历"
        onClick={onOpenCalendar}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            onOpenCalendar();
          }
        }}
      >
        <FlipClock />
        <div className="hm-date-side">
          <div className="hm-date-top">
            <span>{now.month() + 1}月{now.date()}日</span>
            <span className="hm-dot" />
            <span>周{WEEKDAY_CN[now.day()]}</span>
            <CalendarOutlined className="hm-cal-ico" />
          </div>
          <div className="hm-weekpips" aria-label={`本周第 ${weekOfDay} 天，共 7 天`}>
            {Array.from({ length: 7 }, (_, i) => (
              <i
                key={i}
                style={{ '--i': i }}
                className={i + 1 < weekOfDay ? 'on' : (i + 1 === weekOfDay ? 'on today' : '')}
              />
            ))}
          </div>
        </div>
      </div>

      <div className="hm-greet">
        <h1>{greetingOf()}{name ? `，${name}` : ''}</h1>
        <p className="hm6-status-line">
          {hasAlert ? (
            <button type="button" className="hm-tag warn is-btn" onClick={() => go('#/sites')}>
              {alertCount} 站点告警
            </button>
          ) : null}
          {autoFailed > 0 ? (
            <button type="button" className="hm-tag warn is-btn" onClick={() => go('#/auto')}>
              {autoFailed} 自动化异常
            </button>
          ) : null}
          {!hasAlert && autoFailed === 0 && (
            <span className={overdue ? 'hm-tag warn' : 'hm-tag ok'}>{status}</span>
          )}
          {yestCount > 0 && (
            <span
              className="hm-delta"
              title={`昨日全天 ${yestCount} 条（随手记 ${yest.manual || 0} / 提交 ${yest.git || 0}）`}
            >
              昨日 {yestCount}
            </span>
          )}
          <span className="hm-sep">·</span>
          <span className="hm6-week-stat">
            本周 {week.entries ?? 0} 记录 / {week.git ?? 0} 提交 / {week.todos_done ?? 0} 完成
          </span>
        </p>
      </div>

      <div className="hm-head-acts">
        {onOpenTimeline && (
          <button type="button" className="hm-btn ghost" onClick={onOpenTimeline}>
            <ClockCircleOutlined />
            <span>时间线</span>
          </button>
        )}
        <button type="button" className="hm-btn ghost hm6-hide-sm" onClick={() => go('#/reports')}>
          <FundProjectionScreenOutlined />
          <span>报告</span>
        </button>
        <button type="button" className="hm-btn ghost hm6-hide-sm" onClick={() => go('#/records?tab=daily')}>
          <FileTextOutlined />
          <span>日报</span>
        </button>
        <button type="button" className="hm-btn primary" onClick={onOpenCloseout}>
          <CheckSquareOutlined />
          <span>今日收尾</span>
        </button>
      </div>
    </header>
  );
}
