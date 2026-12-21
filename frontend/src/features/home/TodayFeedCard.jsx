import React, { useMemo, useState } from 'react';
import {
  ArrowRightOutlined, CheckCircleOutlined, FileTextOutlined, GithubOutlined, PlusOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { fmtAgo } from '../../lib/util.js';

const FILTERS = [
  { key: 'all', label: '全部' },
  { key: 'manual', label: '随手记' },
  { key: 'git', label: '提交' },
  { key: 'todo', label: '待办' },
];

const WEEKDAY_CN = ['日', '一', '二', '三', '四', '五', '六'];

function sourceMeta(source) {
  if (source === 'git') return { icon: GithubOutlined, label: '提交', cls: 'git' };
  if (source === 'todo') return { icon: CheckCircleOutlined, label: '待办', cls: 'todo' };
  return { icon: FileTextOutlined, label: '随手记', cls: 'manual' };
}

export default function TodayFeedCard({
  selectedDay,
  todayStr,
  entries,
  loading,
  onClearDay,
  onFocusCapture,
  go,
}) {
  const [filter, setFilter] = useState('all');

  const counts = useMemo(() => {
    const c = { all: entries.length, manual: 0, git: 0, todo: 0 };
    for (const e of entries) {
      if (e.source === 'git') c.git += 1;
      else if (e.source === 'todo') c.todo += 1;
      else c.manual += 1;
    }
    return c;
  }, [entries]);

  const visible = useMemo(() => {
    if (filter === 'all') return entries;
    return entries.filter((e) => (e.source || 'manual') === filter);
  }, [entries, filter]);

  const d = selectedDay ? dayjs(selectedDay) : null;
  const isTodaySelected = selectedDay === todayStr;
  const titleText = !selectedDay
    ? '近期动态'
    : isTodaySelected
      ? '今日轨迹'
      : `${d.format('M月D日')} 周${WEEKDAY_CN[d.day()]}`;

  const detailHash = selectedDay
    ? `#/records?tab=daily&day=${selectedDay}`
    : '#/records?tab=daily';

  return (
    <section className="hm-panel hm-feed hm-enter" style={{ '--d': '135ms' }}>
      <div className="hm-panel-head">
        <div className="hm-panel-title-wrap">
          <h2>{titleText}</h2>
          {selectedDay && (
            <button type="button" className="hm-chip-btn" onClick={onClearDay}>
              查看近期
            </button>
          )}
        </div>
        <div className="hm-feed-head-right">
          <div className="hm-pills" role="tablist" aria-label="轨迹筛选">
            {FILTERS.map((f) => (
              <button
                key={f.key}
                type="button"
                role="tab"
                aria-selected={filter === f.key}
                className={`hm-pill${filter === f.key ? ' active' : ''}`}
                onClick={() => setFilter(f.key)}
              >
                {f.label}
                {counts[f.key] > 0 && <em>{counts[f.key]}</em>}
              </button>
            ))}
          </div>
          <button
            type="button"
            className="hm-link"
            onClick={() => go(detailHash)}
          >
            明细 <ArrowRightOutlined />
          </button>
        </div>
      </div>

      <div className="hm-feed-list">
        {loading && !entries.length ? (
          <div className="hm-feed-empty">加载中…</div>
        ) : visible.length === 0 ? (
          <div className="hm-feed-empty-box">
            <span>
              {selectedDay
                ? (isTodaySelected ? '今天还没有匹配的轨迹记录' : '当天没有匹配的轨迹记录')
                : '还没有记录或提交'}
            </span>
            <div className="hm-empty-acts">
              <button type="button" className="hm-empty-btn" onClick={onFocusCapture}>
                <PlusOutlined /> 记一笔
              </button>
              {selectedDay && (
                <button type="button" className="hm-empty-btn ghost" onClick={onClearDay}>
                  查看近期动态
                </button>
              )}
            </div>
          </div>
        ) : visible.map((e) => {
          const meta = sourceMeta(e.source);
          const Icon = meta.icon;
          const timeSrc = e.committed_at || e.created_at;
          const entryDay = e.day || (timeSrc ? dayjs(timeSrc).format('YYYY-MM-DD') : '');
          const targetHash = e.source === 'git'
            ? '#/git'
            : e.source === 'todo'
              ? '#/todo'
              : `#/records?tab=daily${entryDay ? `&day=${entryDay}` : ''}`;
          const timeLabel = timeSrc
            ? (selectedDay && !isTodaySelected
              ? dayjs(timeSrc).format('HH:mm')
              : fmtAgo(timeSrc))
            : '';
          const primaryText = e.source === 'git'
            ? (e.content || e.title || '（无提交说明）')
            : (e.title || e.content || '');
          const sourceLabel = e.source === 'git'
            ? (e.project_name || e.title || 'Git')
            : meta.label;
          return (
            <button
              key={`${e.source || 'manual'}-${e.id}`}
              type="button"
              className="hm-feed-row"
              title={primaryText}
              onClick={() => go(targetHash)}
            >
              <span className={`hm-feed-dot ${meta.cls}`}>
                <Icon />
              </span>
              <span className="hm-feed-text">{primaryText}</span>
              <span className="hm-feed-meta">
                <em className={`hm-src ${meta.cls}`}>
                  {sourceLabel}
                </em>
                {e.source === 'git' && e.ref && (
                  <code className="hm-ref">{String(e.ref).slice(0, 7)}</code>
                )}
              </span>
              <span className="hm-feed-time">{timeLabel}</span>
            </button>
          );
        })}
      </div>
    </section>
  );
}
