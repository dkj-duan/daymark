import React, { useEffect, useState, useCallback, useRef } from 'react';
import { Drawer, Tag, Tooltip, Segmented, Timeline, Space, Button, Alert, App as AntApp, Empty } from 'antd';
import {
  GlobalOutlined, ThunderboltOutlined, ClockCircleOutlined, AlertOutlined,
  SettingOutlined, HistoryOutlined,
} from '@ant-design/icons';
import { api } from './api.js';
import * as Charts from './charts.js';
import { STATE_TEXT, fmtLatency, pct, uptimeColor, fmtTime, fmtAgo, fmtDuration } from './util.js';

const RANGES = { '1h': { label: '1 小时', ms: 3600e3 }, '24h': { label: '24 小时', ms: 86400e3 }, '7d': { label: '7 天', ms: 604800e3 } };
const SITE_HUES = [230, 20, 160, 260, 190, 320, 45, 110];
const STATE_COLOR = { up: 'var(--green)', degraded: 'var(--orange)', down: 'var(--red)', paused: 'var(--text3)', pending: 'var(--primary)' };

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

function BeatStrip({ beats }) {
  const ref = useRedraw((el) => Charts.beatStrip(el, beats, { limit: 100 }), beats);
  return <div ref={ref} />;
}

function Card({ icon, color, title, extra, children }) {
  return (
    <div className="card">
      <div className="card-head" style={{ paddingBottom: 10 }}>
        <span className="card-title"><span className={`ico ${color}`}>{icon}</span>{title}</span>
        <span style={{ flex: 1 }} />
        {extra}
      </div>
      <div style={{ padding: '0 20px 16px' }}>{children}</div>
    </div>
  );
}

function StatTile({ label, value, color }) {
  return (
    <div className="card stat-cell" style={{ padding: '12px 15px' }}>
      <div style={{ minWidth: 0 }}>
        <b style={{ fontSize: 18, color }}>{value}</b>
        <span>{label}</span>
      </div>
    </div>
  );
}

export default function MonitorDrawer({ monitorId, monitor, onClose, onEdit, onDelete, onPause }) {
  const { message } = AntApp.useApp();
  const [range, setRange] = useState('24h');
  const [hb, setHb] = useState(null);
  const [beats, setBeats] = useState([]);
  const [incidents, setIncidents] = useState([]);

  const load = useCallback(async () => {
    if (!monitorId) return;
    try {
      const [h, b, i] = await Promise.all([
        api('GET', `/api/monitors/${monitorId}/heartbeats?range=${range}`),
        api('GET', `/api/monitors/${monitorId}/beats?limit=100`),
        api('GET', `/api/incidents?monitor_id=${monitorId}&limit=30`),
      ]);
      setHb(h);
      setBeats(b.beats);
      setIncidents(i.incidents);
    } catch { /* 静默重试 */ }
  }, [monitorId, range]);

  useEffect(() => {
    if (!monitorId) return;
    setHb(null);
    setRange('24h');
    load();
    const t = setInterval(() => { if (!document.hidden) load(); }, 5000);
    return () => clearInterval(t);
  }, [monitorId, range, load]);

  const chartRef = useRedraw(
    (el) => Charts.lineChart(el, hb?.points ?? [], { spanMs: RANGES[range].ms }),
    hb?.points ?? [],
  );

  const forceCheck = useCallback(async () => {
    try {
      await api('POST', `/api/monitors/${monitorId}/check`);
      message.success('已发起检查，稍候看结果');
      setTimeout(load, 1200);
    } catch (e) { message.error(e.message); }
  }, [monitorId, message, load]);

  if (!monitorId) return null;

  const m = monitor;
  const cfg = m?.config ?? {};
  const stText = m ? (STATE_TEXT[m.state] || m.state) : '';
  const certDays = m ? (m.message || '').match(/证书剩余 (\d+) 天/) : null;
  const hue = SITE_HUES[(m?.id ?? 0) % SITE_HUES.length];

  const header = m ? (
    <div className="drawer-head">
      <span className="s-logo" style={{ background: `hsl(${hue} 70% 52%)` }}>
        {(m.name || '?')[0].toUpperCase()}
      </span>
      <div style={{ minWidth: 0 }}>
        <Space size={8} align="center">
          <span style={{ fontSize: 16, fontWeight: 700 }}>{m.name}</span>
          <Tag style={{ marginInlineEnd: 0 }}>{m.type.toUpperCase()}</Tag>
        </Space>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, color: 'var(--text3)' }}>
          <span className={`dot ${m.state}`} style={{ width: 7, height: 7 }} />
          <span style={{ color: STATE_COLOR[m.state], fontWeight: 600 }}>{stText}</span>
          <span>·</span>
          <span style={{ wordBreak: 'break-all' }}>{m.target}</span>
        </div>
      </div>
    </div>
  ) : '详情';

  return (
    <Drawer
      open={!!monitorId}
      onClose={onClose}
      width={760}
      title={header}
      extra={
        m && (
          <Space size={8}>
            <Button size="small" icon={<ThunderboltOutlined />} onClick={forceCheck}>立即检查</Button>
            <Button size="small" onClick={() => onPause(m)}>{m.active ? '暂停' : '恢复'}</Button>
            <Button size="small" onClick={() => onEdit(m)}>编辑</Button>
            <Button size="small" danger onClick={() => onDelete(m)}>删除</Button>
          </Space>
        )
      }
    >
      {!m ? null : (
        <div className="drawer-cards" style={{ paddingBottom: 10 }}>
          {m.state === 'down' && (
            <Alert type="error" showIcon message="网站异常中" description={m.message} />
          )}
          {m.state === 'degraded' && (
            <Alert type="warning" showIcon message="响应缓慢（超过缓慢阈值）" description={m.message} />
          )}

          {/* 指标瓷片 */}
          <div className="stat-row" style={{ marginBottom: 0 }}>
            <StatTile label="当前延迟" value={m.state === 'down' ? '—' : fmtLatency(m.latency)}
              color={m.state === 'down' ? 'var(--red)' : 'var(--text)'} />
            <StatTile label="24h 在线率" value={pct(m.uptime['24h'])} color={uptimeColor(m.uptime['24h'])} />
            <StatTile label="7 天在线率" value={pct(m.uptime['7d'])} color={uptimeColor(m.uptime['7d'])} />
            <StatTile label="30 天在线率" value={pct(m.uptime['30d'])} color={uptimeColor(m.uptime['30d'])} />
          </div>
          {certDays && (
            <Alert
              type={+certDays[1] < 14 ? 'error' : 'info'} showIcon
              message={`TLS 证书剩余 ${certDays[1]} 天${+certDays[1] < 14 ? '，即将过期' : ''}`}
            />
          )}

          {/* 延迟趋势 */}
          <Card
            icon={<ClockCircleOutlined />} color="ico-blue" title="延迟趋势"
            extra={
              <Segmented
                size="small"
                value={range}
                onChange={setRange}
                options={Object.entries(RANGES).map(([k, v]) => ({ label: v.label, value: k }))}
              />
            }
          >
            <div ref={chartRef} />
          </Card>

          {/* 最近检查 */}
          <Card
            icon={<ThunderboltOutlined />} color="ico-green"
            title={`最近检查 · ${beats.length} 次`}
            extra={<span style={{ fontSize: 12, color: 'var(--text3)' }}>最近一次 {m.last_check ? fmtAgo(m.last_check) : '未检查'}</span>}
          >
            {beats.length === 0
              ? <Empty imageStyle={{ height: 60 }} description="暂无检查记录" />
              : <BeatStrip beats={beats} />}
          </Card>

          {/* 监控配置 */}
          <Card icon={<SettingOutlined />} color="ico-purple" title="监控配置">
            <div className="kv-rows" style={{ margin: '0 -20px' }}>
              <div className="kv-row2"><span className="k">监控频率</span><span className="v">每 {cfg.interval ?? 60} 秒一次</span></div>
              <div className="kv-row2"><span className="k">故障判定</span><span className="v">连续失败 {cfg.retries ?? 2} 次</span></div>
              <div className="kv-row2"><span className="k">超时时间</span><span className="v">{cfg.timeout ?? 10} 秒</span></div>
              {m.type === 'http' && (
                <div className="kv-row2"><span className="k">请求方式</span><span className="v">{cfg.method ?? 'GET'} · 期望状态码 {cfg.expected ?? '200-299'}</span></div>
              )}
              {cfg.keyword && (
                <div className="kv-row2"><span className="k">响应关键词</span><span className="v">{cfg.keyword}{cfg.invert_keyword ? '（出现即故障）' : ''}</span></div>
              )}
              <div className="kv-row2"><span className="k">异常提醒</span><span className="v">{m.notify ? '已开启' : '已关闭'}</span></div>
              <div className="kv-row2"><span className="k">创建时间</span><span className="v">{fmtTime(m.created_at)}</span></div>
            </div>
          </Card>

          {/* 故障历史 */}
          <Card icon={<AlertOutlined />} color="ico-red" title="故障历史">
            {incidents.length === 0 ? (
              <span style={{ color: 'var(--text3)', fontSize: 12.5 }}>没有故障记录，一切安好</span>
            ) : (
              <Timeline
                style={{ margin: '4px 0 0' }}
                items={incidents.map((i) => ({
                  color: i.end_time ? 'green' : 'red',
                  children: (
                    <div style={{ fontSize: 13 }}>
                      <Space size={10}>
                        <span>{fmtTime(i.start_time)}</span>
                        <span style={{ color: 'var(--text3)', fontSize: 12 }}>
                          {i.end_time
                            ? <>持续 {fmtDuration(i.end_time - i.start_time)}</>
                            : <span style={{ color: 'var(--red)' }}>进行中 · 已持续 {fmtDuration(Date.now() - i.start_time)}</span>}
                        </span>
                      </Space>
                      <div className="cell-target" style={{ maxWidth: 'unset' }}>{i.message}</div>
                    </div>
                  ),
                }))}
              />
            )}
          </Card>

          <div style={{ textAlign: 'center', color: 'var(--text3)', fontSize: 11.5, padding: '2px 0 8px' }}>
            <HistoryOutlined /> 数据每 5 秒自动刷新
          </div>
        </div>
      )}
    </Drawer>
  );
}
