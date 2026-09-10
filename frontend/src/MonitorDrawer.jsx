import React, { useEffect, useState, useCallback, useRef } from 'react';
import { Drawer, Tag, Tooltip, Typography, Statistic, Card, Segmented, Descriptions, Timeline, Space, Button, Alert, App as AntApp, Dropdown } from 'antd';
import { api } from './api.js';
import * as Charts from './charts.js';
import { STATE_TEXT, fmtLatency, pct, uptimeColor, fmtTime, fmtAgo, fmtDuration } from './util.js';

const RANGES = { '1h': { label: '1 小时', ms: 3600e3 }, '24h': { label: '24 小时', ms: 86400e3 }, '7d': { label: '7 天', ms: 604800e3 } };

function useRedraw(draw, data, deps = []) {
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
  const stText = m ? STATE_TEXT[m.state] : '';
  const stColor = m?.state === 'up' ? 'success' : m?.state === 'degraded' ? 'warning'
    : m?.state === 'down' ? 'error' : 'default';
  const certDays = m ? (m.message || '').match(/证书剩余 (\d+) 天/) : null;

  return (
    <Drawer
      open={!!monitorId}
      onClose={onClose}
      width={760}
      title={
        m ? (
          <Space size={10}>
            <Typography.Text strong style={{ fontSize: 16 }}>{m.name}</Typography.Text>
            <Tag bordered={false}>{m.type.toUpperCase()}</Tag>
            <Tag color={stColor} bordered={false}>{stText}</Tag>
          </Space>
        ) : '详情'
      }
      extra={
        m && (
          <Space size={8}>
            <Button size="small" onClick={forceCheck}>立即检查</Button>
            <Button size="small" onClick={() => onPause(m)}>{m.active ? '暂停' : '恢复'}</Button>
            <Button size="small" onClick={() => onEdit(m)}>编辑</Button>
            <Button size="small" danger onClick={() => onDelete(m)}>删除</Button>
          </Space>
        )
      }
    >
      {!m ? null : (
        <Space direction="vertical" size={16} style={{ width: '100%' }}>
          {m.state === 'down' && (
            <Alert type="error" showIcon message="监控故障中" description={m.message} />
          )}
          {m.state === 'degraded' && (
            <Alert type="warning" showIcon message="响应缓慢（超过降级阈值）" description={m.message} />
          )}

          <Typography.Text type="secondary" copyable={{ text: m.target }} style={{ fontSize: 13, wordBreak: 'break-all' }}>
            {m.target}
          </Typography.Text>

          <Card size="small" styles={{ body: { padding: '14px 22px' } }}>
            <Space size="large" split={<DividerD />} wrap>
              <Statistic title="当前延迟" value={fmtLatency(m.latency)} valueStyle={{ color: m.state === 'down' ? '#dc2626' : '#2563eb', fontSize: 20 }} />
              <Statistic title="24h 在线率" value={pct(m.uptime['24h'])} valueStyle={{ color: uptimeColor(m.uptime['24h']), fontSize: 20 }} />
              <Statistic title="7 天" value={pct(m.uptime['7d'])} valueStyle={{ color: uptimeColor(m.uptime['7d']), fontSize: 20 }} />
              <Statistic title="30 天" value={pct(m.uptime['30d'])} valueStyle={{ color: uptimeColor(m.uptime['30d']), fontSize: 20 }} />
              {certDays && (
                <Statistic
                  title="TLS 证书剩余"
                  value={certDays[1]}
                  suffix="天"
                  valueStyle={{ color: +certDays[1] < 14 ? '#ef4444' : undefined, fontSize: 20 }}
                />
              )}
            </Space>
          </Card>

          <div>
            <Space style={{ marginBottom: 10, justifyContent: 'space-between', width: '100%' }}>
              <Typography.Text strong>延迟曲线</Typography.Text>
              <Segmented
                size="small"
                value={range}
                onChange={setRange}
                options={Object.entries(RANGES).map(([k, v]) => ({ label: v.label, value: k }))}
              />
            </Space>
            <div ref={chartRef} />
          </div>

          <div>
            <Typography.Text strong>最近 {beats.length} 次检查</Typography.Text>
            <div style={{ marginTop: 8 }}><BeatStrip beats={beats} /></div>
          </div>

          <Card size="small" styles={{ body: { padding: '12px 20px' } }}>
            <Descriptions size="small" column={3}>
              <Descriptions.Item label="类型">{m.type.toUpperCase()}</Descriptions.Item>
              <Descriptions.Item label="检查间隔">{cfg.interval ?? 60} 秒</Descriptions.Item>
              <Descriptions.Item label="故障判定">连续失败 {cfg.retries ?? 2} 次</Descriptions.Item>
              <Descriptions.Item label="超时">{cfg.timeout ?? 10} 秒</Descriptions.Item>
              <Descriptions.Item label="通知">{m.notify ? '开启' : '关闭'}</Descriptions.Item>
              <Descriptions.Item label="创建时间">{fmtTime(m.created_at)}</Descriptions.Item>
              {cfg.keyword && (
                <Descriptions.Item label="关键词" span={2}>
                  {cfg.keyword}{cfg.invert_keyword ? '（反转）' : ''}
                </Descriptions.Item>
              )}
            </Descriptions>
          </Card>

          <div>
            <Typography.Text strong>故障历史</Typography.Text>
            <div style={{ marginTop: 10 }}>
              {incidents.length === 0 ? (
                <Typography.Text type="secondary">没有故障记录</Typography.Text>
              ) : (
                <Timeline
                  items={incidents.map((i) => ({
                    color: i.end_time ? 'green' : 'red',
                    children: (
                      <div style={{ fontSize: 13 }}>
                        <Space size={10}>
                          <span>{fmtTime(i.start_time)}</span>
                          <Typography.Text type="secondary">
                            {i.end_time
                              ? <>持续 {fmtDuration(i.end_time - i.start_time)}</>
                              : <span style={{ color: '#ef4444' }}>进行中</span>}
                          </Typography.Text>
                        </Space>
                        <div className="cell-target" style={{ maxWidth: 'unset' }}>{i.message}</div>
                      </div>
                    ),
                  }))}
                />
              )}
            </div>
          </div>
        </Space>
      )}
    </Drawer>
  );
}

function DividerD() {
  return <span style={{ width: 1, background: 'rgba(148,163,184,.2)', alignSelf: 'stretch' }} />;
}
