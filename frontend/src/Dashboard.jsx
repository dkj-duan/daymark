import React, { useRef, useEffect } from 'react';
import { Card, Tag, Tooltip, Typography, Dropdown, Timeline, Space } from 'antd';
import { AppstoreOutlined, CheckCircleOutlined, WarningOutlined, ThunderboltOutlined } from '@ant-design/icons';
import * as Charts from './charts.js';
import { STATE_TEXT, fmtLatency, pct, uptimeColor, fmtTime, fmtAgo, fmtDuration } from './util.js';

/* 数据变化时才重绘（轮询 5s 一次，避免打断图表悬浮） */
function useRedraw(draw, data) {
  const ref = useRef(null);
  const prev = useRef('');
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const key = JSON.stringify(data);
    if (prev.current === key) return;
    prev.current = key;
    draw(el);
  });
  return ref;
}

function Spark({ points }) {
  const ref = useRedraw((el) => Charts.sparkline(el, points, { height: 34 }), points);
  return <div className="spark" ref={ref} />;
}

function StatTile({ icon, cls, value, unit, label }) {
  return (
    <div className={`tile ${cls}`}>
      <span className="tile-ico">{icon}</span>
      <div>
        <b>{value}{unit && <span className="unit">{unit}</span>}</b>
        <span>{label}</span>
      </div>
    </div>
  );
}

function MonitorCard({ m, onOpen, onEdit, onDelete, onPause }) {
  const down = m.state === 'down';
  const degraded = m.state === 'degraded';
  const paused = m.state === 'paused';
  return (
    <div className={`m-card${down ? ' is-down' : ''}`} onClick={() => onOpen(m.id)}>
      <div className="m-head">
        <span className={`v-dot ${m.state}`} />
        <span className="m-name" title={m.name}>{m.name}</span>
        <span className="m-type">{m.type.toUpperCase()}</span>
        <Dropdown
          trigger={['click']}
          menu={{
            items: [
              { key: 'edit', label: '编辑' },
              { key: 'check', label: '立即检查' },
              { key: 'pause', label: paused ? '恢复' : '暂停' },
              { type: 'divider' },
              { key: 'delete', label: '删除', danger: true },
            ],
            onClick: ({ key, domEvent }) => {
              domEvent.stopPropagation();
              if (key === 'edit') onEdit(m);
              if (key === 'pause') onPause(m);
              if (key === 'delete') onDelete(m);
            },
          }}
        >
          <span className="m-more" onClick={(e) => e.stopPropagation()}>⋯</span>
        </Dropdown>
      </div>
      <div className="m-target" title={m.target}>{m.target}</div>

      {down && <div className="m-alert" title={m.message}>故障中：{m.message || '检查失败'}</div>}
      {degraded && <div className="m-warn" title={m.message}>响应缓慢：{m.message}</div>}

      <div className="m-stats">
        <div>
          <b style={{ color: down ? '#dc2626' : paused ? undefined : '#17212b' }}>{fmtLatency(m.latency)}</b>
          <span>当前延迟</span>
        </div>
        <div>
          <b style={{ color: uptimeColor(m.uptime['24h']) }}>{pct(m.uptime['24h'])}</b>
          <span>24h 在线率</span>
        </div>
        <div>
          <b style={{ color: uptimeColor(m.uptime['7d']) }}>{pct(m.uptime['7d'])}</b>
          <span>7 天在线率</span>
        </div>
      </div>

      <Spark points={m.spark} />

      <div className="m-foot">
        <span className={`st-text ${m.state}`}>
          <span className={`v-dot ${m.state}`} style={{ width: 7, height: 7, boxShadow: 'none' }} />
          {STATE_TEXT[m.state]}
        </span>
        <Tooltip title={fmtTime(m.last_check)}>
          <span className="ago">{m.last_check ? fmtAgo(m.last_check) : '未检查'}</span>
        </Tooltip>
      </div>
    </div>
  );
}

export default function Dashboard({ overview, onOpenDetail, onEdit, onDelete, onPause }) {
  const monitors = overview.monitors;
  const active = monitors.filter((m) => m.active);
  const upCnt = active.filter((m) => m.state === 'up').length;
  const degCnt = active.filter((m) => m.state === 'degraded').length;
  const downCnt = active.filter((m) => m.state === 'down').length;
  const lats = active.filter((m) => m.state !== 'down' && m.latency != null).map((m) => m.latency);
  const avgLat = lats.length ? Math.round(lats.reduce((a, b) => a + b, 0) / lats.length) : null;

  return (
    <div className="dash-grid">
      <div>
        <div className="stat-tiles">
          <StatTile icon={<AppstoreOutlined />} cls="tile-total" value={active.length} label="监控中" />
          <StatTile icon={<CheckCircleOutlined />} cls="tile-up" value={upCnt} label="正常运行" />
          <StatTile
            icon={<WarningOutlined />}
            cls={downCnt ? 'tile-bad' : degCnt ? 'tile-warn' : 'tile-up'}
            value={downCnt + degCnt} label={`故障 ${downCnt} · 缓慢 ${degCnt}`}
          />
          <StatTile icon={<ThunderboltOutlined />} cls="tile-lat" value={avgLat ?? '—'} unit={avgLat != null ? 'ms' : ''} label="平均延迟" />
        </div>

        <div className="cards-grid">
          {monitors.map((m) => (
            <MonitorCard key={m.id} m={m} onOpen={onOpenDetail} onEdit={onEdit} onDelete={onDelete} onPause={onPause} />
          ))}
        </div>
      </div>

      <Card size="small" title="最近事件" className="events-card" styles={{ body: { padding: '16px 20px' } }}>
        {overview.incidents.length === 0 ? (
          <Typography.Text type="secondary">暂无事件，一切安好</Typography.Text>
        ) : (
          <Timeline
            style={{ margin: 0 }}
            items={overview.incidents.slice(0, 10).map((i) => ({
              color: i.end_time ? 'green' : 'red',
              children: (
                <div style={{ fontSize: 13 }}>
                  <Space style={{ justifyContent: 'space-between', width: '100%' }}>
                    <Typography.Text strong>{i.monitor_name || `#${i.monitor_id}`}</Typography.Text>
                    <Typography.Text type="secondary" style={{ fontSize: 11 }}>{fmtTime(i.start_time)}</Typography.Text>
                  </Space>
                  <div className="cell-target" style={{ maxWidth: 'unset' }} title={i.message}>{i.message}</div>
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    {i.end_time
                      ? <>持续 {fmtDuration(i.end_time - i.start_time)}</>
                      : <span style={{ color: '#dc2626' }}>进行中 · 已持续 {fmtDuration(Date.now() - i.start_time)}</span>}
                  </Typography.Text>
                </div>
              ),
            }))}
          />
        )}
      </Card>
    </div>
  );
}
