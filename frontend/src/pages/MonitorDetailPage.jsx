import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Alert, App as AntApp, Button, Empty, Segmented, Space, Tag, Timeline,
} from 'antd';
import {
  AlertOutlined, ArrowLeftOutlined, ClockCircleOutlined, EditOutlined,
  HistoryOutlined, PauseCircleOutlined, PlayCircleOutlined, SettingOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import * as Charts from '../charts.js';
import { STATE_TEXT, fmtLatency, pct, uptimeColor, fmtTime, fmtAgo, fmtDuration } from '../util.js';
import { PageLoading, FreshAt } from '../ui.jsx';
import MonitorFormModal from '../MonitorFormModal.jsx';

const RANGES = {
  '1h': { label: '1 小时', ms: 3600e3 },
  '24h': { label: '24 小时', ms: 86400e3 },
  '7d': { label: '7 天', ms: 7 * 86400e3 },
};
const SITE_HUES = [230, 20, 160, 260, 190, 320, 45, 110];
const STATE_COLOR = {
  up: 'var(--green)', degraded: 'var(--orange)', down: 'var(--red)',
  paused: 'var(--text3)', pending: 'var(--primary)',
};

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

function Panel({ icon, color, title, extra, children, className = '' }) {
  return (
    <div className={`card md-panel ${className}`}>
      <div className="card-head md-panel-head">
        <span className="card-title">
          <span className={`ico ${color}`}>{icon}</span>
          {title}
        </span>
        <span style={{ flex: 1 }} />
        {extra}
      </div>
      <div className="md-panel-body">{children}</div>
    </div>
  );
}

function Metric({ k, v, color }) {
  return (
    <div className="md-metric">
      <div className="md-metric-v" style={color ? { color } : undefined}>{v}</div>
      <div className="md-metric-k">{k}</div>
    </div>
  );
}

/** 整页监控详情：#/m/:id —— 替代原 Drawer */
export default function MonitorDetailPage({ monitorId, go }) {
  const { message, modal } = AntApp.useApp();
  const [monitor, setMonitor] = useState(null);
  const [loadError, setLoadError] = useState(false);
  const [range, setRange] = useState('24h');
  const [hb, setHb] = useState(null);
  const [beats, setBeats] = useState([]);
  const [incidents, setIncidents] = useState([]);
  const [freshAt, setFreshAt] = useState(null);
  const [formOpen, setFormOpen] = useState(false);

  const load = useCallback(async () => {
    if (!monitorId) return;
    try {
      const [ov, h, b, i] = await Promise.all([
        api('GET', '/api/overview'),
        api('GET', `/api/monitors/${monitorId}/heartbeats?range=${range}`),
        api('GET', `/api/monitors/${monitorId}/beats?limit=100`),
        api('GET', `/api/incidents?monitor_id=${monitorId}&limit=30`),
      ]);
      const m = (ov.monitors || []).find((x) => x.id === monitorId) || null;
      setMonitor(m);
      setHb(h);
      setBeats(b.beats || []);
      setIncidents(i.incidents || []);
      setFreshAt(Date.now());
      setLoadError(!m);
    } catch {
      setLoadError(true);
    }
  }, [monitorId, range]);

  useEffect(() => {
    load();
    const t = setInterval(() => { if (!document.hidden) load(); }, 5000);
    return () => clearInterval(t);
  }, [load]);

  useEffect(() => {
    const onEsc = (e) => { if (e.key === 'Escape') go('#/sites'); };
    window.addEventListener('keydown', onEsc);
    return () => window.removeEventListener('keydown', onEsc);
  }, [go]);

  const chartRef = useRedraw(
    (el) => Charts.lineChart(el, hb?.points ?? [], { spanMs: RANGES[range].ms }),
    hb?.points ?? [],
  );

  const recheckTimer = useRef(null);
  useEffect(() => () => clearTimeout(recheckTimer.current), []);

  const forceCheck = useCallback(async () => {
    try {
      await api('POST', `/api/monitors/${monitorId}/check`);
      message.success('已发起检查，稍候看结果');
      // 不记句柄的话：1.2s 内切到别的监控页，这个旧 load 会把上一个监控的数据盖进来
      recheckTimer.current = setTimeout(load, 1200);
    } catch (e) { message.error(e.message); }
  }, [monitorId, message, load]);

  const togglePause = async () => {
    if (!monitor) return;
    try {
      await api('POST', `/api/monitors/${monitor.id}/${monitor.active ? 'pause' : 'resume'}`);
      message.success(monitor.active ? '已暂停' : '已恢复');
      load();
    } catch (e) { message.error(e.message); }
  };

  const del = () => {
    if (!monitor) return;
    modal.confirm({
      title: `删除「${monitor.name}」？`,
      content: '将删除该监控及历史心跳与故障记录，不可恢复。',
      okText: '删除',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: async () => {
        try {
          await api('DELETE', `/api/monitors/${monitor.id}`);
          message.success('已删除');
          go('#/sites');
        } catch (e) { message.error(e.message); }
      },
    });
  };

  if (!monitorId) return null;

  if (!monitor) {
    if (loadError) {
      return (
        <div className="md-detail">
          <div className="card" style={{ padding: 40 }}>
            <Empty description="监控不存在或已删除">
              <Button type="primary" onClick={() => go('#/sites')}>返回列表</Button>
            </Empty>
          </div>
        </div>
      );
    }
    return <PageLoading minHeight={200} />;
  }

  const cfg = monitor.config ?? {};
  const paused = !monitor.active || monitor.state === 'paused';
  const hue = SITE_HUES[monitor.id % SITE_HUES.length];
  const certDays = (monitor.message || '').match(/证书剩余 (\d+) 天/);

  return (
    <div className="md-detail page-enter">
      <div className="md-top">
        <button type="button" className="md-back" onClick={() => go('#/sites')}>
          <ArrowLeftOutlined /> 返回列表
        </button>
        <span className="md-top-tip">Esc 也可返回</span>
        <span style={{ flex: 1 }} />
        <FreshAt time={freshAt} />
        <Space size={8} wrap>
          <Button icon={<ThunderboltOutlined />} onClick={forceCheck}>立即检查</Button>
          <Button icon={monitor.active ? <PauseCircleOutlined /> : <PlayCircleOutlined />} onClick={togglePause}>
            {monitor.active ? '暂停' : '恢复'}
          </Button>
          <Button icon={<EditOutlined />} onClick={() => setFormOpen(true)}>编辑</Button>
          <Button danger onClick={del}>删除</Button>
        </Space>
      </div>

      <div className="md-hero card">
        <span className="s-logo md-hero-logo" style={{ background: `hsl(${hue} 70% 52%)` }}>
          {(monitor.name || '?')[0].toUpperCase()}
        </span>
        <div className="md-hero-main">
          <div className="md-hero-title">
            <h1>{monitor.name}</h1>
            <Tag style={{ marginInlineEnd: 0 }}>{monitor.type.toUpperCase()}</Tag>
            <span
              className="md-state"
              style={{ color: STATE_COLOR[paused ? 'paused' : monitor.state] }}
            >
              <span className={`dot ${paused ? 'paused' : monitor.state}`} />
              {STATE_TEXT[paused ? 'paused' : monitor.state] || monitor.state}
            </span>
          </div>
          <div className="md-hero-url" title={monitor.target}>{monitor.target}</div>
          <div className="md-hero-meta">
            <span>最近检查 {monitor.last_check ? fmtAgo(monitor.last_check) : '未检查'}</span>
            <span>·</span>
            <span>每 {cfg.interval ?? 60} 秒探测</span>
          </div>
        </div>
        <div className="md-hero-metrics">
          <Metric
            k="当前延迟"
            v={paused || monitor.state === 'down' ? '—' : fmtLatency(monitor.latency)}
            color={monitor.state === 'down' ? 'var(--red)' : undefined}
          />
          <Metric k="24h 在线率" v={pct(monitor.uptime?.['24h'])} color={uptimeColor(monitor.uptime?.['24h'])} />
          <Metric k="7 天在线率" v={pct(monitor.uptime?.['7d'])} color={uptimeColor(monitor.uptime?.['7d'])} />
          <Metric k="30 天在线率" v={pct(monitor.uptime?.['30d'])} color={uptimeColor(monitor.uptime?.['30d'])} />
        </div>
      </div>

      {monitor.state === 'down' && (
        <Alert type="error" showIcon message="网站异常中" description={monitor.message} style={{ marginBottom: 12 }} />
      )}
      {monitor.state === 'degraded' && (
        <Alert type="warning" showIcon message="响应缓慢（超过缓慢阈值）" description={monitor.message} style={{ marginBottom: 12 }} />
      )}
      {certDays && (
        <Alert
          type={+certDays[1] < 14 ? 'error' : 'info'}
          showIcon
          message={`TLS 证书剩余 ${certDays[1]} 天${+certDays[1] < 14 ? '，即将过期' : ''}`}
          style={{ marginBottom: 12 }}
        />
      )}

      <div className="md-grid">
        <Panel
          className="md-chart"
          icon={<ClockCircleOutlined />}
          color="ico-blue"
          title="延迟趋势"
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
        </Panel>

        <Panel
          icon={<ThunderboltOutlined />}
          color="ico-green"
          title={`最近检查 · ${beats.length} 次`}
          extra={
            <span className="md-panel-extra">
              最近一次 {monitor.last_check ? fmtAgo(monitor.last_check) : '未检查'}
            </span>
          }
        >
          {beats.length === 0
            ? <Empty imageStyle={{ height: 56 }} description="暂无检查记录" />
            : <BeatStrip beats={beats} />}
        </Panel>

        <Panel icon={<SettingOutlined />} color="ico-purple" title="监控配置">
          <div className="md-kv">
            <div><span>监控频率</span><b>每 {cfg.interval ?? 60} 秒一次</b></div>
            <div><span>故障判定</span><b>连续失败 {cfg.retries ?? 2} 次</b></div>
            <div><span>超时时间</span><b>{cfg.timeout ?? 10} 秒</b></div>
            {monitor.type === 'http' && (
              <div><span>请求方式</span><b>{cfg.method ?? 'GET'} · 期望 {cfg.expected ?? '200-299'}</b></div>
            )}
            {cfg.keyword && (
              <div><span>响应关键词</span><b>{cfg.keyword}{cfg.invert_keyword ? '（出现即故障）' : ''}</b></div>
            )}
            <div><span>异常提醒</span><b>{monitor.notify ? '已开启' : '已关闭'}</b></div>
            <div><span>创建时间</span><b>{fmtTime(monitor.created_at)}</b></div>
          </div>
        </Panel>

        <Panel icon={<AlertOutlined />} color="ico-red" title="故障历史">
          {incidents.length === 0 ? (
            <div className="md-ok">没有故障记录，一切安好</div>
          ) : (
            <Timeline
              style={{ marginTop: 4 }}
              items={incidents.map((i) => ({
                color: i.end_time ? 'green' : 'red',
                children: (
                  <div style={{ fontSize: 13 }}>
                    <Space size={10} wrap>
                      <span>{fmtTime(i.start_time)}</span>
                      <span style={{ color: 'var(--text3)', fontSize: 12 }}>
                        {i.end_time
                          ? <>持续 {fmtDuration(i.end_time - i.start_time)}</>
                          : <span style={{ color: 'var(--red)' }}>
                              进行中 · 已持续 {fmtDuration(Date.now() - i.start_time)}
                            </span>}
                      </span>
                    </Space>
                    <div style={{ color: 'var(--text2)', marginTop: 2 }}>{i.message}</div>
                  </div>
                ),
              }))}
            />
          )}
        </Panel>
      </div>

      <div className="md-foot">
        <HistoryOutlined /> 数据每 5 秒自动刷新
      </div>

      <MonitorFormModal
        open={formOpen}
        editing={monitor}
        onClose={() => setFormOpen(false)}
        onSaved={() => { setFormOpen(false); load(); }}
      />
    </div>
  );
}
