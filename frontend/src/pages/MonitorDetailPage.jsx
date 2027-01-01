import React, { useCallback, useEffect, useRef, useState } from 'react';
import { usePagePending } from '../components/PagePreparation.jsx';
import {
  Alert, App as AntApp, Button, Empty, Modal, Segmented, Space, Tag, Timeline,
} from 'antd';
import {
  AlertOutlined, ArrowLeftOutlined, CheckSquareOutlined, ClockCircleOutlined, CodeOutlined,
  EditOutlined, GlobalOutlined, HistoryOutlined, InboxOutlined, PauseCircleOutlined,
  PlayCircleOutlined, RadarChartOutlined, RobotOutlined, SafetyCertificateOutlined,
  SettingOutlined, SyncOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import * as Charts from '../lib/charts.js';
import { STATE_TEXT, fmtLatency, pct, uptimeColor, fmtTime, fmtAgo, fmtDuration, fmtDay } from '../lib/util.js';
import { PageLoadingDeferred, FreshAt } from '../lib/ui.jsx';
import PageHead from '../components/PageHead.jsx';
import RenewalGuide from '../features/sites/RenewalGuide.jsx';
import { describe, expiryText } from '../features/sites/model.js';
import MonitorFormModal from '../components/MonitorFormModal.jsx';
import ProjectTagPicker from '../components/ProjectTagPicker.jsx';

const RANGES = {
  '1h': { label: '1 小时', ms: 3600e3 },
  '24h': { label: '24 小时', ms: 86400e3 },
  '7d': { label: '7 天', ms: 7 * 86400e3 },
};
const STATE_COLOR = {
  retrying: 'var(--orange)', stale: 'var(--orange)',
  up: 'var(--green)', degraded: 'var(--orange)', down: 'var(--red)',
  paused: 'var(--text3)', pending: 'var(--primary)',
};

/** 探测节奏要说人话：21600 秒没人看得出来是 6 小时。 */
const fmtInterval = (sec) => {
  const s = Number(sec) || 60;
  if (s >= 3600) return `每 ${+(s / 3600).toFixed(1)} 小时探测`;
  if (s >= 60) return `每 ${Math.round(s / 60)} 分钟探测`;
  return `每 ${s} 秒探测`;
};

function useRedraw(draw, data) {
  const ref = useRef(null);
  const prev = useRef('');
  /* 图表尺寸取自容器实测宽高：窗口/全屏切换后按最新尺寸重画（防抖），
     否则最大化窗口后曲线还是旧尺寸，右侧留一条空白 */
  const latest = useRef(draw);
  latest.current = draw;
  useEffect(() => {
    let timer = null;
    const onResize = () => {
      clearTimeout(timer);
      timer = setTimeout(() => { if (ref.current) latest.current(ref.current); }, 150);
    };
    window.addEventListener('resize', onResize);
    return () => { window.removeEventListener('resize', onResize); clearTimeout(timer); };
  }, []);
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

function Metric({ k, v, color, idx = 0, tone = '' }) {
  return (
    <div className={`md-metric${tone ? ` is-${tone}` : ''}`} style={{ '--m-i': idx }}>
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
  const [projectRev, setProjectRev] = useState(0);
  const [guideOpen, setGuideOpen] = useState(false);
  const [renewing, setRenewing] = useState(false);
  const [renewResult, setRenewResult] = useState(null);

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
    // 编辑弹窗开着时不刷新：既省掉无谓的 overview 轮询，也避免背景数据在用户
    // 输入时反复重绘（表单初始化本身已有 initKey 守卫，这里是第二道保险）
    const t = setInterval(() => { if (!document.hidden && !formOpen) load(); }, 5000);
    return () => clearInterval(t);
  }, [load, formOpen]);

  useEffect(() => {
    const onEsc = (e) => { if (e.key === 'Escape' && !guideOpen && !formOpen && !renewResult) go('#/sites'); };
    window.addEventListener('keydown', onEsc);
    return () => window.removeEventListener('keydown', onEsc);
  }, [go, guideOpen, formOpen, renewResult]);

  const chartRef = useRedraw(
    (el) => Charts.lineChart(el, hb?.points ?? [], { spanMs: RANGES[range].ms, animate: true }),
    [range, hb?.points ?? []],
  );

  const recheckTimer = useRef(null);
  useEffect(() => () => clearTimeout(recheckTimer.current), []);

  const forceCheck = useCallback(async () => {
    try {
      const { started } = await api('POST', `/api/monitors/${monitorId}/check`);
      message.info(started ? '已发起检查，结果将自动刷新' : '检查已在进行或正在加载监控');
      clearTimeout(recheckTimer.current);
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

  const doRenew = () => {
    const cmd = monitor?.config?.renew_cmd;
    if (!monitor || !cmd) return;
    modal.confirm({
      title: '执行续期命令？',
      content: (
        <div style={{ fontSize: 12, color: 'var(--text2)' }}>
          将以当前用户身份在运行日迹的机器执行以下命令。请先核对内容，远程 Linux 续签请使用自动续签指引。
          <pre style={{
            margin: '8px 0 0', padding: 8, borderRadius: 6, background: 'var(--surface-3)',
            fontSize: 12, whiteSpace: 'pre-wrap', wordBreak: 'break-all',
          }}>{cmd}</pre>
        </div>
      ),
      okText: '执行',
      cancelText: '取消',
      onOk: async () => {
        setRenewing(true);
        try {
          const r = await api('POST', `/api/monitors/${monitor.id}/renew`);
          setRenewResult(r);
          message[r.ok ? 'success' : 'error'](
            r.ok ? '续期命令执行成功，正在重新探测' : `续期命令失败（退出码 ${r.code}）`);
          load();
        } catch (e) {
          message.error(e.message);
        } finally {
          setRenewing(false);
        }
      },
    });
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

  usePagePending(!!monitorId && !monitor && !loadError);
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
    return <PageLoadingDeferred minHeight={200} />;
  }

  const cfg = monitor.config ?? {};
  const paused = !monitor.active || monitor.state === 'paused';
  const { tls, state } = describe(monitor);
  const cert = monitor.cert;
  const domain = monitor.domain;
  const warnDays = cfg.warn_days ?? 30;
  const expiry = cert || domain;
  const expiryColor = expiry?.stale ? 'var(--text3)' : !expiry || expiry.days == null ? undefined
    : expiry.days <= 7 ? 'var(--red)'
      : expiry.days <= warnDays ? 'var(--orange)' : 'var(--green)';
  /* 最近 100 次的构成：绿/黄/红各几次，比数格子更直观 */
  const beatStats = { up: 0, degraded: 0, down: 0 };
  beats.forEach((b) => {
    beatStats[b.status === 1 ? 'up' : b.status === 2 ? 'degraded' : 'down'] += 1;
  });
  const beatsExtra = [
    beatStats.up ? `正常 ${beatStats.up}` : '',
    beatStats.degraded ? `缓慢 ${beatStats.degraded}` : '',
    beatStats.down ? `异常 ${beatStats.down}` : '',
  ].filter(Boolean).join(' · ');
  /* 页头副标题：目标地址 + 检查节奏（原来的 .md-hero-url / .md-hero-meta 两行并成一行） */
  const headSub = [
    monitor.target,
    `最近检查 ${monitor.last_check ? fmtAgo(monitor.last_check) : '未检查'}`,
    fmtInterval(cfg.interval),
  ].filter(Boolean).join(' · ');

  /* 当前范围成功探测的延迟统计（avg/P95/max）：比只看曲线更容易回答"最近到底慢不慢" */
  const okLats = (hb?.points ?? [])
    .filter((p) => p.s !== 0 && p.l > 0).map((p) => p.l).sort((a, b) => a - b);
  const latStats = hb?.stats?.avg != null ? hb.stats : (okLats.length ? {
    p50: okLats[Math.min(okLats.length - 1, Math.floor(okLats.length * 0.50))],
    avg: okLats.reduce((a, b) => a + b, 0) / okLats.length,
    p95: okLats[Math.min(okLats.length - 1, Math.floor(okLats.length * 0.95))],
    p99: okLats[Math.min(okLats.length - 1, Math.floor(okLats.length * 0.99))],
    max: okLats[okLats.length - 1],
  } : null);
  const latPillItems = latStats ? [
    ['平均', fmtLatency(latStats.avg)],
    ['P50', fmtLatency(latStats.p50)],
    ['P95', fmtLatency(latStats.p95)],
    ['P99', fmtLatency(latStats.p99)],
    ['最大', fmtLatency(latStats.max)],
  ] : [];
  const expiryMaxDays = expiry?.days != null ? (expiry.days > 120 ? 365 : 90) : 90;
  const expiryPct = expiry?.days != null
    ? Math.max(4, Math.min(100, Math.round((Math.max(0, expiry.days) / expiryMaxDays) * 100)))
    : 0;
  const protoLabel = cfg.json_check ? 'JSON API' : cfg.tls ? 'TCP + TLS' : /^https:\/\//i.test(monitor.target) ? 'HTTPS' : monitor.type.toUpperCase();
  const stateLabel = state === 'retrying' ? '待确认' : state === 'stale' ? '探测延迟' : STATE_TEXT[state] || state;
  const isMuted = Number(cfg.mute_until || 0) > Date.now();
  const toggleMute = async () => {
    try {
      await api('POST', `/api/monitors/${monitor.id}/mute`, { minutes: isMuted ? 0 : 60 });
      message.success(isMuted ? '已恢复告警通知' : '已静默告警 1 小时');
      load();
    } catch (e) { message.error(e.message || '操作失败'); }
  };
  const runFaultDiag = async () => {
    try {
      await api('POST', `/api/monitors/${monitor.id}/fault-diag`, {});
      message.success('已采集只读故障快照');
      load();
    } catch (e) { message.error(e.message || '采集失败'); }
  };

  const isHttpTarget = /^https?:\/\//i.test(monitor.target || '');
  const linkedSshHostId = Number(cfg.ssl_renew?.ssh_host_id || 0);

  const openProxyDebug = () => {
    try {
      const hdrs = cfg.headers && typeof cfg.headers === 'object'
        ? Object.entries(cfg.headers).map(([k, v]) => [String(k), String(v)])
        : [];
      sessionStorage.setItem('daymark_proxy_compose', JSON.stringify({
        method: String(cfg.method || 'GET').toUpperCase(),
        url: monitor.target || '',
        headers: hdrs,
        body_text: typeof cfg.body === 'string' ? cfg.body : '',
      }));
    } catch { /* ignore */ }
    go(`#/proxy?compose_url=${encodeURIComponent(monitor.target || '')}`);
  };

  const openSshTroubleshoot = (focusInc = null) => {
    const lines = [
      `请协助排查站点监控故障，先给出 3 个最可能的根因假设及只读排查命令：`,
      `- 监控名称：${monitor.name}`,
      `- 类型 / 目标：${monitor.type.toUpperCase()} · ${monitor.target}`,
      `- 当前状态：${STATE_TEXT[state] || state}${monitor.latency ? `（延迟 ${fmtLatency(monitor.latency)}）` : ''}`,
    ];
    if (monitor.message) lines.push(`- 最近探测信息：${monitor.message}`);
    if (focusInc) {
      lines.push(`- 关注故障事件：${fmtTime(focusInc.started_at)} · ${focusInc.summary || '服务异常'}`);
    } else if (incidents.length) {
      const recent = incidents.slice(0, 3)
        .map((it) => `  · ${fmtTime(it.started_at)} ${it.resolved_at ? `（持续 ${fmtDuration(it.resolved_at - it.started_at)}）` : '（进行中）'} ${it.summary || ''}`)
        .join('\n');
      lines.push(`- 近期故障记录：\n${recent}`);
    }
    if (cfg.last_fault_diag?.text) {
      lines.push(`- 已采集只读故障快照（${fmtTime(cfg.last_fault_diag.at)}）：\n\`\`\`\n${String(cfg.last_fault_diag.text).slice(0, 2200)}\n\`\`\``);
    }
    try {
      sessionStorage.setItem('daymark_ssh_ai_prompt', JSON.stringify({
        monitorId: monitor.id,
        monitorName: monitor.name,
        hostId: linkedSshHostId || 0,
        text: lines.join('\n'),
      }));
    } catch { /* ignore */ }
    go('#/ssh');
  };

  return (
    <div className="md-detail page-enter">
      {guideOpen && <RenewalGuide monitor={monitor} onClose={() => setGuideOpen(false)} onCheck={forceCheck} go={go} />}
      <div className="md-top">
        <button type="button" className="md-back" onClick={() => go('#/sites')}>
          <ArrowLeftOutlined /> 返回列表
        </button>
        <span className="md-top-tip">Esc 返回</span>
        <span className={`md-state-pill is-${state}`} style={{ color: STATE_COLOR[state] }}>
          <span className={`dot ${state}`} />
          {stateLabel}
        </span>
        <Tag style={{ marginInlineEnd: 0 }}>{protoLabel}</Tag>
        <ProjectTagPicker key={`${monitor.id}:${projectRev}`} kind="monitor" entityId={monitor.id} go={go} />
        {isMuted && <Tag color="orange" style={{ marginInlineEnd: 0 }}>静默至 {fmtTime(cfg.mute_until)}</Tag>}
        <span style={{ flex: 1 }} />
        {(isMuted || cfg.ssl_renew?.ssh_host_id) && (
          <Space size={6} wrap>
            <Button size="small" onClick={toggleMute}>{isMuted ? '取消静默' : '静默告警 1h'}</Button>
            {cfg.ssl_renew?.ssh_host_id && (
              <Button size="small" onClick={runFaultDiag}>采集只读故障快照</Button>
            )}
          </Space>
        )}
        <FreshAt time={freshAt} />
      </div>

      <PageHead
        icon={<GlobalOutlined />}
        title={monitor.name}
        sub={headSub}
        stats={(
          <div className="md-hero-metrics">
            <Metric
              idx={0}
              tone="blue"
              k="当前延迟"
              v={paused || !['up', 'degraded'].includes(state) || monitor.type === 'domain' ? '—' : fmtLatency(monitor.latency)}
              color={monitor.state === 'down' ? 'var(--red)' : undefined}
            />
            <Metric idx={1} tone="green" k="24h 在线率" v={pct(monitor.uptime?.['24h'])} color={uptimeColor(monitor.uptime?.['24h'])} />
            <Metric idx={2} tone="green" k="7 天在线率" v={pct(monitor.uptime?.['7d'])} color={uptimeColor(monitor.uptime?.['7d'])} />
            <Metric idx={3} tone="green" k="30 天在线率" v={pct(monitor.uptime?.['30d'])} color={uptimeColor(monitor.uptime?.['30d'])} />
          </div>
        )}
        acts={(
          <>
            <Button className="md-check-btn" loading={monitor.checking} icon={<ThunderboltOutlined />} onClick={forceCheck}>立即检查</Button>
            {isHttpTarget && (
              <Button icon={<RadarChartOutlined />} onClick={openProxyDebug}>抓包调试</Button>
            )}
            <Button icon={<CodeOutlined />} onClick={() => openSshTroubleshoot()}>SSH 排障</Button>
            <Button icon={monitor.active ? <PauseCircleOutlined /> : <PlayCircleOutlined />} onClick={togglePause}>
              {monitor.active ? '暂停' : '恢复'}
            </Button>
            <Button icon={<EditOutlined />} onClick={() => setFormOpen(true)}>编辑</Button>
            <Button type="text" className="md-del-btn" onClick={del}>删除</Button>
          </>
        )}
      />

      {monitor.delayed && <Alert type="warning" showIcon style={{ marginBottom: 12 }}
        message="未按时取得检查结果" description="探测排队或执行时间过长，上一条记录仅供参考。请检查本机网络与调度状态。" />}
      {monitor.state === 'down' && (
        <Alert
          type="error"
          showIcon
          message="监控异常"
          description={monitor.message}
          style={{ marginBottom: 12 }}
          action={(
            <Space wrap size={6}>
              <Button size="small" icon={<CheckSquareOutlined />} onClick={async () => {
                try {
                  await api('POST', '/api/todos', {
                    title: `排查监控异常：${monitor.name || monitor.target}`,
                    notes: `${monitor.target}\n\n${monitor.message || ''}`,
                  });
                  message.success('已创建排查待办');
                } catch (e) {
                  message.error(e.message || '创建待办失败');
                }
              }}>建待办</Button>
              <Button size="small" icon={<InboxOutlined />} onClick={async () => {
                try {
                  await api('POST', '/api/inbox', {
                    source: 'site',
                    title: `[告警] ${monitor.name || monitor.target}`.slice(0, 100),
                    text: `目标：${monitor.target}\n状态：异常\n详情：${monitor.message || '无'}`,
                    source_ref: String(monitor.id),
                  });
                  message.success('已存入统一收件箱');
                } catch (e) {
                  message.error(e.message || '存入收件箱失败');
                }
              }}>收件箱</Button>
              <Button size="small" type="primary" icon={<RobotOutlined />} onClick={() => openSshTroubleshoot()}>
                SSH AI 排障
              </Button>
              {isHttpTarget && (
                <Button size="small" icon={<RadarChartOutlined />} onClick={openProxyDebug}>
                  去抓包
                </Button>
              )}
            </Space>
          )}
        />
      )}
      {(state === 'degraded' || state === 'retrying') && (
        <Alert
          type="warning" showIcon
          message={state === 'retrying' ? '探测失败，等待确认' : monitor.type === 'domain' ? '域名需关注' : '响应缓慢'}
          description={monitor.message}
          style={{ marginBottom: 12 }}
          action={(
            <Space wrap size={6}>
              <Button size="small" icon={<RobotOutlined />} onClick={() => openSshTroubleshoot()}>
                SSH AI 排障
              </Button>
              {isHttpTarget && (
                <Button size="small" icon={<RadarChartOutlined />} onClick={openProxyDebug}>
                  抓包调试
                </Button>
              )}
            </Space>
          )}
        />
      )}
      {cert?.days != null && cert.days <= warnDays && (
        <Alert
          type={cert.days <= 14 ? 'warning' : 'info'}
          showIcon
          message={`${cert.stale ? '上次记录 · ' : ''}TLS 证书${expiryText(cert.days)}（${fmtDay(cert.expire_at)} 到期）`}
          description="请检查服务器续签任务，正式部署后点击「立即检查」核对线上到期日。"
          style={{ marginBottom: 12 }}
        />
      )}

      {tls && !cert && <Alert type="info" showIcon style={{ marginBottom: 12 }}
        message={cfg.ignore_tls ? '证书校验已关闭，无法跟踪有效期' : monitor.tls_error_host ? monitor.tls_error_host + ' 证书校验失败' : '尚未获取已验证的证书'}
        action={<Button size="small" onClick={() => setGuideOpen(true)}>SSH 续签</Button>} />}
      {cfg.last_fault_diag?.text && (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 12 }}
          message={`最近只读故障快照 · ${fmtTime(cfg.last_fault_diag.at)}`}
          action={(
            <Button size="small" type="primary" ghost icon={<RobotOutlined />} onClick={() => openSshTroubleshoot()}>
              带快照进 SSH AI
            </Button>
          )}
          description={<pre style={{ margin: '6px 0 0', maxHeight: 160, overflow: 'auto', fontSize: 11, whiteSpace: 'pre-wrap' }}>{cfg.last_fault_diag.text}</pre>}
        />
      )}
      {/* 内容区独立滚动：顶部标题/操作固定不动，页面本身不出全局滚动条 */}
      <div className="md-scroll">
        <div className={`md-grid${expiry ? ' has-expiry' : ''}`}>
        <Panel
          className="md-chart"
          icon={<ClockCircleOutlined />}
          color="ico-blue"
          title="延迟趋势"
          extra={(
            <Segmented
              size="small"
              value={range}
              onChange={setRange}
              options={Object.entries(RANGES).map(([k, v]) => ({ label: v.label, value: k }))}
            />
          )}
        >
          {latPillItems.length > 0 && (
            <div className="md-lat-pills">
              {latPillItems.map(([label, val]) => (
                <span key={label} className="md-lat-pill">
                  <em>{label}</em><b>{val}</b>
                </span>
              ))}
            </div>
          )}
          <div className="md-chart-canvas" ref={chartRef} />
        </Panel>

        {expiry && (
          <Panel
            className="md-expiry-panel"
            icon={<SafetyCertificateOutlined />}
            color="ico-orange"
            title={domain ? '域名到期' : 'TLS 证书'}
            extra={cert && <Space>
              {cfg.renew_cmd && <Button size="small" icon={<SyncOutlined />} loading={renewing} onClick={doRenew}>
                本机命令
              </Button>}
              <Button size="small" onClick={() => setGuideOpen(true)}>
                {cfg.ssl_renew?.ssh_host_id ? 'SSH 续签' : '自动续签'}
              </Button>
            </Space>}
          >
            <div className="md-cert-hero">
              <div className="md-metric">
                <div className="md-metric-v" style={{ color: expiryColor }}>
                  {expiryText(expiry.days)}
                </div>
                <div className="md-metric-k">{expiry.stale ? '上次记录，待核实' : '当前有效期'}</div>
              </div>
              <div className="md-metric">
                <div className="md-metric-v">{fmtDay(expiry.expire_at)}</div>
                <div className="md-metric-k">到期日期</div>
              </div>
            </div>
            {expiry.days != null && (
              <div className="md-cert-bar" title={`有效期进度（剩余 ${Math.max(0, Math.floor(expiry.days))} 天）`}>
                <i
                  style={{
                    width: `${expiryPct}%`,
                    background: expiryColor || 'var(--green)',
                  }}
                />
              </div>
            )}
            <div className="md-kv">
              {cert?.issuer && <div><span>颁发者</span><b>{cert.issuer}</b></div>}
              {cert?.subject && <div><span>证书主体</span><b>{cert.subject}</b></div>}
              {cert?.sans?.length > 0 && (
                <div>
                  <span>覆盖域名</span>
                  <b>
                    {cert.sans.slice(0, 4).join(', ')}
                    {cert.sans.length > 4 ? ` 等 ${cert.sans.length} 个` : ''}
                  </b>
                </div>
              )}
              {domain?.registrar && <div><span>注册商</span><b>{domain.registrar}</b></div>}
              {cert?.host && <div><span>验证入口</span><b>{cert.host}</b></div>}
              <div><span>最近取得</span><b>{fmtTime(expiry.observed_at)}</b></div>
              {expiry.changed_at && <div><span>{expiry.expire_at > expiry.previous_expire_at ? '到期日延后' : '到期日提前'}</span>
                <b>{fmtDay(expiry.previous_expire_at)} → {fmtDay(expiry.expire_at)}</b></div>}
              <div><span>提前提醒</span><b>{monitor.notify ? `剩余 ${warnDays} 天起` : '已关闭'}</b></div>
            </div>
          </Panel>
        )}

        <Panel
          className="md-span2"
          icon={<ThunderboltOutlined />}
          color="ico-green"
          title={`最近检查 · ${beats.length} 次`}
          extra={
            <span className="md-panel-extra">
              {beatsExtra ? `${beatsExtra} · ` : ''}
              最近一次 {monitor.last_check ? fmtAgo(monitor.last_check) : '未检查'}
            </span>
          }
        >
          {beats.length === 0
            ? <Empty imageStyle={{ height: 56 }} description="暂无检查记录" />
            : (
              <>
                <BeatStrip beats={beats} />
                <div className="md-beat-foot">
                  <span>{beats[0]?.time ? fmtTime(beats[0].time) : '较早'}</span>
                  <span>每格代表一次探测 · 悬停查看延迟与详情</span>
                  <span>最新 · {beats[beats.length - 1]?.time ? fmtAgo(beats[beats.length - 1].time) : '刚刚'}</span>
                </div>
              </>
            )}
        </Panel>

        <Panel icon={<SettingOutlined />} color="ico-purple" title="监控配置">
          <div className="md-kv">
            <div><span>监控频率</span><b>{fmtInterval(cfg.interval)}一次</b></div>
            <div><span>下次检查</span><b>{paused ? '已暂停' : monitor.checking ? '正在检查' : fmtTime(monitor.next_check)}</b></div>
            <div><span>故障判定</span><b>连续失败 {cfg.retries ?? 2} 次</b></div>
            {cfg.retry_interval > 0 && <div><span>失败复查</span><b>{cfg.retry_interval} 秒后</b></div>}
            {cfg.degraded_ms > 0 && <div><span>缓慢阈值</span><b>{fmtLatency(cfg.degraded_ms)}</b></div>}
            {monitor.type === 'tcp' && <div><span>检查方式</span><b>{cfg.tls ? 'TCP 连接、TLS 握手与证书校验' : 'TCP 连接'}</b></div>}
            {cfg.json_check && <div><span>接口校验</span><b>{cfg.json_path ? `${cfg.json_path} = ${cfg.json_expected}` : '有效 JSON'}</b></div>}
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
      </div>

      <div className="md-foot">
        <HistoryOutlined /> 数据每 5 秒自动刷新
      </div>

      <Modal
        open={!!renewResult}
        title={renewResult?.ok ? '续期命令执行成功' : '续期命令执行失败'}
        onCancel={() => setRenewResult(null)}
        footer={<Button type="primary" onClick={() => setRenewResult(null)}>关闭</Button>}
        width={720}
      >
        <pre style={{
          margin: 0, maxHeight: 420, overflow: 'auto', padding: 12, borderRadius: 8,
          background: 'var(--surface-3)', fontSize: 12, whiteSpace: 'pre-wrap',
          wordBreak: 'break-all',
        }}>{renewResult?.output || '(命令没有任何输出)'}</pre>
        <div style={{ fontSize: 12, color: 'var(--text3)', marginTop: 8 }}>
          退出码 {renewResult?.code} · 用时 {((renewResult?.duration_ms ?? 0) / 1000).toFixed(1)} 秒
          {renewResult?.ok ? ' · 执行成功不代表已续签，请核对线上到期日' : ''}
        </div>
      </Modal>

      <MonitorFormModal
        open={formOpen}
        editing={monitor}
        onClose={() => setFormOpen(false)}
        onSaved={() => { setFormOpen(false); setProjectRev((n) => n + 1); load(); }}
      />
    </div>
  );
}
