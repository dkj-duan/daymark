import React, { useCallback, useEffect, useState } from 'react';
import { Button, DatePicker, Drawer, Empty, Spin, Tag, message } from 'antd';
import {
  AlertOutlined, BookOutlined, CheckCircleOutlined, ClockCircleOutlined,
  EditOutlined, FileTextOutlined, GithubOutlined, LeftOutlined,
  RightOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../lib/api.js';

function fmtDur(sec) {
  const s = Math.max(0, Number(sec) || 0);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m} 分钟`;
  return `${s} 秒`;
}

export default function TimelineDrawer({ open, onClose, initialDay, go }) {
  const [day, setDay] = useState(() => (initialDay ? dayjs(initialDay) : dayjs()));
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState(null);

  useEffect(() => {
    if (open && initialDay) setDay(dayjs(initialDay));
  }, [open, initialDay]);

  const load = useCallback(async (d) => {
    const key = d.format('YYYY-MM-DD');
    setLoading(true);
    try {
      const res = await api('GET', `/api/timeline?day=${encodeURIComponent(key)}`);
      setData(res);
    } catch (e) {
      message.error(e.message || '读取时间线失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (open) load(day);
  }, [open, day, load]);

  const shift = (delta) => setDay((d) => d.add(delta, 'day'));
  const maxAppSec = Math.max(1, ...(data?.activity?.top_apps || []).map((a) => a.seconds || 0));
  const emptyAll = data
    && !(data.entries?.length)
    && !(data.devlogs?.length)
    && !(data.todos?.length)
    && !(data.notes?.length)
    && !(data.incidents?.length)
    && !(data.activity?.total_seconds);

  const jump = (href) => {
    onClose?.();
    go?.(href);
  };

  return (
    <Drawer
      open={open}
      onClose={onClose}
      width={Math.min(540, typeof window !== 'undefined' ? window.innerWidth - 24 : 540)}
      title={(
        <div className="tl-head">
          <span>当日时间线</span>
          <div className="tl-date-nav">
            <Button size="small" type="text" icon={<LeftOutlined />} onClick={() => shift(-1)} aria-label="前一天" />
            <DatePicker
              size="small"
              allowClear={false}
              value={day}
              onChange={(v) => v && setDay(v)}
            />
            <Button
              size="small"
              type="text"
              icon={<RightOutlined />}
              disabled={day.isSame(dayjs(), 'day')}
              onClick={() => shift(1)}
              aria-label="后一天"
            />
          </div>
        </div>
      )}
    >
      {loading && !data ? (
        <div className="tl-spin"><Spin /></div>
      ) : emptyAll ? (
        <Empty description={`${day.format('YYYY-MM-DD')} 暂无活动记录`} />
      ) : data && (
        <div className="tl-wrap">
          <div className="tl-stats">
            <div className="tl-stat">
              <b>{data.entries?.length || 0}</b>
              <span>记录 / 提交</span>
            </div>
            <div className="tl-stat">
              <b>{data.todos?.filter((t) => t.done).length || 0}</b>
              <span>完成待办</span>
            </div>
            <div className="tl-stat">
              <b>{data.notes?.length || 0}</b>
              <span>更新笔记</span>
            </div>
            <div className="tl-stat">
              <b>{data.activity?.total_seconds ? fmtDur(data.activity.total_seconds) : '—'}</b>
              <span>屏幕活跃</span>
            </div>
          </div>

          {!!data.activity?.top_apps?.length && (
            <section className="tl-sec">
              <h4><ClockCircleOutlined /> 屏幕使用分布</h4>
              <div className="tl-apps">
                {data.activity.top_apps.map((app) => (
                  <div className="tl-app-row" key={app.app}>
                    <span className="tl-app-name" title={app.app}>{app.app}</span>
                    <div className="tl-app-bar">
                      <i style={{ width: `${Math.max(4, Math.round((app.seconds / maxAppSec) * 100))}%` }} />
                    </div>
                    <span className="tl-app-dur">{fmtDur(app.seconds)}</span>
                  </div>
                ))}
              </div>
            </section>
          )}

          {!!data.incidents?.length && (
            <section className="tl-sec">
              <h4><AlertOutlined /> 监控告警（{data.incidents.length}）</h4>
              <div className="tl-list">
                {data.incidents.map((inc, idx) => (
                  <button
                    type="button"
                    key={inc.id || idx}
                    className="tl-item is-warn"
                    onClick={() => inc.monitor_id && jump(`#/m/${inc.monitor_id}`)}
                  >
                    <b>{inc.monitor_name || `监控 #${inc.monitor_id}`}</b>
                    <span>{inc.detail || inc.state}</span>
                  </button>
                ))}
              </div>
            </section>
          )}

          {!!data.entries?.length && (
            <section className="tl-sec">
              <h4><FileTextOutlined /> 日报与 Git 提交（{data.entries.length}）</h4>
              <div className="tl-list">
                {data.entries.map((e) => (
                  <button
                    type="button"
                    key={e.id}
                    className="tl-item"
                    onClick={() => jump(`#/records?tab=daily&day=${data.day}&focus=entry-${e.id}`)}
                  >
                    <div className="tl-item-top">
                      <Tag color={e.source === 'git' ? 'blue' : 'default'} style={{ marginInlineEnd: 0 }}>
                        {e.source === 'git' ? <><GithubOutlined /> Git</> : '随手记'}
                      </Tag>
                      <b>{e.title || String(e.content || '').split('\n')[0].slice(0, 48)}</b>
                    </div>
                    {e.title && e.content && (
                      <span>{String(e.content).replace(/\s+/g, ' ').slice(0, 90)}</span>
                    )}
                  </button>
                ))}
              </div>
            </section>
          )}

          {!!data.todos?.length && (
            <section className="tl-sec">
              <h4><CheckCircleOutlined /> 待办动态（{data.todos.length}）</h4>
              <div className="tl-list">
                {data.todos.map((t) => (
                  <button
                    type="button"
                    key={t.id}
                    className="tl-item"
                    onClick={() => jump(`#/todo?q=${encodeURIComponent(t.title || '')}`)}
                  >
                    <div className="tl-item-top">
                      <Tag color={t.done ? 'green' : 'gold'} style={{ marginInlineEnd: 0 }}>
                        {t.done ? '已完成' : '到期'}
                      </Tag>
                      <b>{t.title}</b>
                    </div>
                  </button>
                ))}
              </div>
            </section>
          )}

          {!!data.notes?.length && (
            <section className="tl-sec">
              <h4><EditOutlined /> 笔记改动（{data.notes.length}）</h4>
              <div className="tl-list">
                {data.notes.map((n) => (
                  <button
                    type="button"
                    key={n.uid}
                    className="tl-item"
                    onClick={() => jump(`#/notes/${encodeURIComponent(n.uid)}`)}
                  >
                    <b>{n.title}</b>
                    <span>{n.word_count || 0} 字</span>
                  </button>
                ))}
              </div>
            </section>
          )}

          {!!data.devlogs?.length && (
            <section className="tl-sec">
              <h4><BookOutlined /> 开发日志（{data.devlogs.length}）</h4>
              <div className="tl-list">
                {data.devlogs.map((d) => (
                  <button
                    type="button"
                    key={d.id}
                    className="tl-item"
                    onClick={() => jump(`#/records?tab=devlog&day=${data.day}&focus=devlog-${d.id}`)}
                  >
                    <b>{d.title || `${data.day} 开发日志`}</b>
                    <span>{d.word_count || 0} 字</span>
                  </button>
                ))}
              </div>
            </section>
          )}
        </div>
      )}
    </Drawer>
  );
}
