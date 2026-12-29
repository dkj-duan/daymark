import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { App as AntApp, Button, Empty, Input, InputNumber, Modal, Segmented, Select, Spin, Switch, Tag, Tooltip } from 'antd';
import {
  CheckCircleOutlined, ClockCircleOutlined, CloseCircleOutlined, CodeOutlined, CopyOutlined,
  ExclamationCircleOutlined, HistoryOutlined, PlayCircleOutlined, ReloadOutlined, RobotOutlined,
  SafetyCertificateOutlined, SaveOutlined, SearchOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../../lib/api.js';
import { belongsToHost } from './session.js';

const CUSTOM_EXAMPLES = [
  { label: '负载 + 磁盘', cmd: 'uptime && df -h /' },
  { label: '内存使用', cmd: 'free -h' },
  { label: 'Nginx 配置检验', cmd: 'nginx -t' },
  { label: 'Docker 列表', cmd: 'docker ps --format "table {{.Names}}\\t{{.Status}}"' },
  { label: '端口统计', cmd: 'ss -s' },
];

const LEVEL_META = {
  ok: { label: '正常', color: 'success', icon: <CheckCircleOutlined /> },
  warn: { label: '预警', color: 'warning', icon: <ExclamationCircleOutlined /> },
  crit: { label: '告警', color: 'error', icon: <CloseCircleOutlined /> },
  error: { label: '失败', color: 'default', icon: <CloseCircleOutlined /> },
};

function fmtMem(m) {
  if (!m || m.mem_used_mb == null || m.mem_total_mb == null) return '—';
  const used = m.mem_used_mb >= 1024 ? `${(m.mem_used_mb / 1024).toFixed(1)}G` : `${m.mem_used_mb}M`;
  const total = m.mem_total_mb >= 1024 ? `${(m.mem_total_mb / 1024).toFixed(1)}G` : `${m.mem_total_mb}M`;
  return `${used}/${total} (${m.mem_pct}%)`;
}

function fmtNginx(st) {
  if (st === 'active') return <Tag color="success">运行中</Tag>;
  if (st === 'failed') return <Tag color="error">异常</Tag>;
  if (st === 'inactive' || st === 'dead') return <Tag color="default">未启动</Tag>;
  if (st === 'none' || !st) return <span className="muted">未安装</span>;
  return <Tag>{st}</Tag>;
}

function fmtDocker(dk) {
  if (!dk || !dk.installed) return <span className="muted">未安装</span>;
  if (dk.error) return <Tooltip title={dk.error}><Tag color="warning">受限</Tag></Tooltip>;
  const ok = dk.running === dk.total;
  return <Tag color={ok ? 'success' : 'warning'}>{dk.running}/{dk.total}</Tag>;
}

function buildMarkdownReport(report) {
  if (!report || !report.results?.length) return '';
  const head = `### SSH 批量巡检报告（${report.preset_label} · ${report.total} 台 · 耗时 ${report.elapsed_ms}ms）\n`;
  if (report.structured) {
    const lines = [
      head,
      '| 主机 | 状态 | 负载 | 内存 | 磁盘 | Nginx | Docker | 失败服务 | 摘要 |',
      '| --- | --- | --- | --- | --- | --- | --- | --- | --- |',
    ];
    for (const r of report.results) {
      const m = r.metrics;
      const st = (LEVEL_META[r.level] || LEVEL_META.error).label;
      const load = m?.load ? `${m.load}${m.cores ? ` (${m.cores}核)` : ''}` : '—';
      const mem = m ? fmtMem(m) : '—';
      const disk = m?.max_disk ? `${m.max_disk.mount} ${m.max_disk.pct}%` : '—';
      const nginx = m ? (m.nginx === 'none' ? '未装' : m.nginx) : '—';
      const docker = m?.docker?.installed
        ? (m.docker.error ? '受限' : `${m.docker.running}/${m.docker.total}`) : '未装';
      const failed = m ? String(m.failed_count || 0) : '—';
      const note = (r.error || r.summary || '—').replace(/\|/g, '/').replace(/\n/g, ' ');
      lines.push(`| ${r.name} (${r.host}) | ${st} | ${load} | ${mem} | ${disk} | ${nginx} | ${docker} | ${failed} | ${note} |`);
    }
    return lines.join('\n');
  }
  const lines = [head, report.command ? `> 命令：\`${report.command}\`\n` : ''];
  for (const r of report.results) {
    const st = r.ok ? '成功' : `失败 (${r.error || `code=${r.exit_code}`})`;
    lines.push(`#### ${r.name} (${r.host}) · ${st} · ${r.elapsed_ms}ms`);
    lines.push('```text');
    lines.push(r.output || r.error || '（无输出）');
    lines.push('```\n');
  }
  return lines.join('\n');
}

/**
 * 批量多机只读巡检弹窗：
 * - 多选主机（按分组 / 已连接 / 全选）并发执行只读巡检；
 * - 内置 7 套高频运维预设（默认综合体检汇总成结构化状态表）+ 自定义只读命令（服务端严格只读白名单校验）；
 * - 优先复用已活跃 SSH 会话，未连接主机按需短连并走 TOFU 校验后立即释放；
 * - 支持展开单机详情、复制 Markdown 巡检报告、一键连终端排障或带入 AI 分析。
 */
export default function SshBatchInspectModal({
  open, onClose, hosts = [], sessions = [], onConnectHost, onAskAi,
}) {
  const { message } = AntApp.useApp();
  const [pane, setPane] = useState('run'); // run | schedule | history
  const [presets, setPresets] = useState([]);
  const [selectedIds, setSelectedIds] = useState([]);
  const [hostQuery, setHostQuery] = useState('');
  const [mode, setMode] = useState('preset'); // preset | custom
  const [preset, setPreset] = useState('health');
  const [customCmd, setCustomCmd] = useState('uptime && df -h /');
  const [timeoutSec, setTimeoutSec] = useState(12);
  const [running, setRunning] = useState(false);
  const [report, setReport] = useState(null);
  const [expandedIds, setExpandedIds] = useState(() => new Set());
  // 定时自动巡检与历史
  const [schedCfg, setSchedCfg] = useState(null);
  const [schedLastTs, setSchedLastTs] = useState(0);
  const [schedSaving, setSchedSaving] = useState(false);
  const [schedTesting, setSchedTesting] = useState(false);
  const [history, setHistory] = useState([]);
  const [histLoading, setHistLoading] = useState(false);

  const loadSchedule = useCallback(async () => {
    setHistLoading(true);
    try {
      const d = await api('GET', '/api/ssh/inspect/schedule');
      if (d?.config) setSchedCfg(d.config);
      setSchedLastTs(Number(d?.last_ts || 0));
      setHistory(Array.isArray(d?.history) ? d.history : []);
    } catch {
      /* ignore */
    } finally {
      setHistLoading(false);
    }
  }, []);

  const saveSchedule = async () => {
    if (!schedCfg) return;
    setSchedSaving(true);
    try {
      const d = await api('POST', '/api/ssh/inspect/schedule', schedCfg);
      if (d?.config) setSchedCfg(d.config);
      message.success(d?.config?.enabled ? '定时巡检已开启并保存' : '定时巡检策略已保存');
    } catch (err) {
      message.error(err.message || '保存定时策略失败');
    } finally {
      setSchedSaving(false);
    }
  };

  const runScheduleNow = async () => {
    setSchedTesting(true);
    try {
      const res = await api('POST', '/api/ssh/inspect/schedule/run-now', { config: schedCfg || undefined });
      if (res?.skipped) {
        message.info(res.reason || '没有可巡检的主机');
        return;
      }
      if (res?.report) {
        setReport(res.report);
        setPane('run');
      }
      const n = (res?.alerts || []).length;
      if (n > 0) message.warning(`巡检完成，发现 ${n} 台主机触发告警阈值`);
      else message.success(res?.summary || '巡检完成，全部主机正常');
      loadSchedule();
    } catch (err) {
      message.error(err.message || '试跑巡检失败');
    } finally {
      setSchedTesting(false);
    }
  };

  const openHistoryRun = async (runId) => {
    try {
      const res = await api('GET', `/api/ssh/inspect/history/${runId}`);
      if (res?.item?.report) {
        setReport(res.item.report);
        setExpandedIds(new Set());
        setPane('run');
      }
    } catch (err) {
      message.error(err.message || '读取巡检历史失败');
    }
  };

  const connectedHostIds = useMemo(() => {
    const s = new Set();
    for (const h of hosts) {
      if (sessions.some((sess) => !sess.closed && belongsToHost(sess, h))) s.add(h.id);
    }
    return s;
  }, [hosts, sessions]);

  const groups = useMemo(() => {
    const map = new Map();
    for (const h of hosts) {
      const g = (h.group_name || '').trim() || '未分组';
      if (!map.has(g)) map.set(g, []);
      map.get(g).push(h.id);
    }
    return [...map.entries()].sort(([a], [b]) => a.localeCompare(b, 'zh'));
  }, [hosts]);

  // 首次打开时拉取预设、定时策略与历史，并默认选中已连接主机（或前 5 台）
  useEffect(() => {
    if (!open) return;
    if (!presets.length) {
      api('GET', '/api/ssh/inspect/presets')
        .then((d) => setPresets(d.presets || []))
        .catch(() => {});
    }
    loadSchedule();
    setSelectedIds((prev) => {
      const valid = prev.filter((id) => hosts.some((h) => h.id === id));
      if (valid.length) return valid;
      if (connectedHostIds.size) return [...connectedHostIds];
      return hosts.slice(0, 5).map((h) => h.id);
    });
  }, [open, hosts, connectedHostIds, presets.length, loadSchedule]);

  const filteredHosts = useMemo(() => {
    const kw = hostQuery.trim().toLowerCase();
    if (!kw) return hosts;
    return hosts.filter((h) =>
      `${h.name} ${h.host} ${h.username} ${h.group_name || ''}`.toLowerCase().includes(kw));
  }, [hosts, hostQuery]);

  const toggleHost = (id) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const selectGroup = (ids) => {
    const allIn = ids.every((id) => selectedIds.includes(id));
    if (allIn) setSelectedIds((prev) => prev.filter((id) => !ids.includes(id)));
    else setSelectedIds((prev) => [...new Set([...prev, ...ids])]);
  };

  const toggleExpand = (hid) => {
    setExpandedIds((prev) => {
      const next = new Set(prev);
      if (next.has(hid)) next.delete(hid); else next.add(hid);
      return next;
    });
  };

  const runInspect = async () => {
    if (!selectedIds.length) {
      message.warning('请至少选择一台主机');
      return;
    }
    if (mode === 'custom' && !customCmd.trim()) {
      message.warning('请输入要执行的只读巡检命令');
      return;
    }
    setRunning(true);
    try {
      const payload = {
        host_ids: selectedIds,
        timeout: timeoutSec,
        ...(mode === 'custom' ? { command: customCmd.trim() } : { preset }),
      };
      const res = await api('POST', '/api/ssh/inspect/run', payload);
      setReport(res);
      // 非结构化模式自动展开前 2 台，结构化模式自动展开告警/失败行
      const autoOpen = new Set();
      if (res.structured) {
        for (const r of res.results || []) {
          if (r.level === 'crit' || r.level === 'error') autoOpen.add(r.host_id);
        }
      } else {
        for (const r of (res.results || []).slice(0, 3)) autoOpen.add(r.host_id);
      }
      setExpandedIds(autoOpen);
    } catch (err) {
      message.error(err.message || '批量巡检失败');
    } finally {
      setRunning(false);
    }
  };

  const copyMarkdown = async () => {
    const md = buildMarkdownReport(report);
    if (!md) return;
    try {
      await navigator.clipboard.writeText(md);
      message.success('已复制 Markdown 巡检汇总表');
    } catch {
      message.warning('复制失败');
    }
  };

  const sendReportToAi = () => {
    const md = buildMarkdownReport(report);
    if (!md || !onAskAi) return;
    onAskAi(`以下是多机批量巡检结果，请帮我汇总分析异常风险并按优先级给出处理建议：\n\n${md}`);
    onClose?.();
  };

  const curPreset = presets.find((p) => p.id === preset);
  const allExpanded = !!(report?.results?.length && report.results.every((r) => expandedIds.has(r.host_id)));

  return (
    <Modal
      open={open}
      onCancel={onClose}
      centered
      width="min(1080px, 92vw)"
      className="ssh-inspect-modal"
      title={(
        <div className="ssh-inspect-title">
          <ThunderboltOutlined />
          <span>批量多机只读巡检</span>
          <Tag color="blue" icon={<SafetyCertificateOutlined />}>仅放行只读命令</Tag>
          {schedCfg?.enabled && (
            <Tag color="green" icon={<ClockCircleOutlined />}>
              定时巡检：{schedCfg.mode === 'daily' ? `每日 ${schedCfg.time}` : `每 ${schedCfg.interval_hours}h`}
            </Tag>
          )}
          <div className="ssh-inspect-pane-seg">
            <Segmented
              size="small"
              value={pane}
              onChange={(v) => { setPane(v); if (v !== 'run') loadSchedule(); }}
              options={[
                { value: 'run', label: '立即巡检' },
                { value: 'schedule', label: '定时自动巡检' },
                { value: 'history', label: `巡检历史 (${history.length})` },
              ]}
            />
          </div>
        </div>
      )}
      footer={null}
      destroyOnClose={false}
    >
      <div className="ssh-inspect-body">
        {pane === 'schedule' ? (
          <div className="ssh-sched-wrap">
            {!schedCfg ? (
              <div className="ssh-inspect-placeholder"><Spin /></div>
            ) : (
              <>
                <div className="ssh-sched-card">
                  <div className="ssh-sched-row">
                    <div>
                      <strong>开启后台定时自动巡检</strong>
                      <small>接入系统定时调度器，无需手动打开 SSH 页；触发阈值时自动弹桌面告警、写入收件箱并触发 ssh.inspect.alert 自动化事件</small>
                    </div>
                    <Switch checked={!!schedCfg.enabled} onChange={(v) => setSchedCfg({ ...schedCfg, enabled: v })} />
                  </div>

                  <div className="ssh-sched-grid">
                    <div className="ssh-sched-field">
                      <label>巡检频率</label>
                      <div className="ssh-sched-inline">
                        <Segmented
                          size="small"
                          value={schedCfg.mode || 'daily'}
                          onChange={(v) => setSchedCfg({ ...schedCfg, mode: v })}
                          options={[
                            { value: 'daily', label: '每天固定时刻' },
                            { value: 'interval', label: '固定间隔' },
                          ]}
                        />
                        {schedCfg.mode === 'daily' ? (
                          <Input
                            size="small"
                            style={{ width: 96 }}
                            value={schedCfg.time}
                            placeholder="09:00"
                            onChange={(e) => setSchedCfg({ ...schedCfg, time: e.target.value })}
                          />
                        ) : (
                          <span className="ssh-sched-unit">
                            每 <InputNumber size="small" min={1} max={72} style={{ width: 64 }}
                              value={schedCfg.interval_hours}
                              onChange={(v) => setSchedCfg({ ...schedCfg, interval_hours: v || 12 })} /> 小时
                          </span>
                        )}
                      </div>
                    </div>

                    <div className="ssh-sched-field">
                      <label>巡检预设</label>
                      <Select
                        size="small"
                        value={schedCfg.preset || 'health'}
                        onChange={(v) => setSchedCfg({ ...schedCfg, preset: v })}
                        options={(presets.length ? presets : [{ id: 'health', label: '综合体检' }]).map((p) => ({
                          value: p.id, label: p.label,
                        }))}
                      />
                    </div>

                    <div className="ssh-sched-field ssh-sched-full">
                      <label>目标主机（留空默认巡检全部已保存主机）</label>
                      <Select
                        size="small"
                        mode="multiple"
                        allowClear
                        placeholder={`全部已保存主机（当前共 ${hosts.length} 台）`}
                        value={schedCfg.host_ids || []}
                        onChange={(v) => setSchedCfg({ ...schedCfg, host_ids: v })}
                        options={hosts.map((h) => ({ value: h.id, label: `${h.name} (${h.host})` }))}
                      />
                    </div>
                  </div>
                </div>

                <div className="ssh-sched-card">
                  <div className="ssh-sched-subhead">告警触发阈值与开关</div>
                  <div className="ssh-sched-grid">
                    <div className="ssh-sched-field">
                      <label>磁盘占用告警阈值</label>
                      <span className="ssh-sched-unit">
                        ≥ <InputNumber size="small" min={50} max={99} style={{ width: 72 }}
                          value={schedCfg.disk_warn_pct}
                          onChange={(v) => setSchedCfg({ ...schedCfg, disk_warn_pct: v || 85 })} /> %
                      </span>
                    </div>
                    <div className="ssh-sched-field">
                      <label>内存占用告警阈值</label>
                      <span className="ssh-sched-unit">
                        ≥ <InputNumber size="small" min={50} max={99} style={{ width: 72 }}
                          value={schedCfg.mem_warn_pct}
                          onChange={(v) => setSchedCfg({ ...schedCfg, mem_warn_pct: v || 90 })} /> %
                      </span>
                    </div>
                  </div>
                  <div className="ssh-sched-toggles">
                    <label><Switch size="small" checked={schedCfg.alert_docker_exited !== false}
                      onChange={(v) => setSchedCfg({ ...schedCfg, alert_docker_exited: v })} /> Docker 容器退出时告警</label>
                    <label><Switch size="small" checked={schedCfg.alert_failed_svc !== false}
                      onChange={(v) => setSchedCfg({ ...schedCfg, alert_failed_svc: v })} /> Systemd / Nginx 异常时告警</label>
                    <label><Switch size="small" checked={schedCfg.alert_unreachable !== false}
                      onChange={(v) => setSchedCfg({ ...schedCfg, alert_unreachable: v })} /> 主机不可达 / 超时告警</label>
                    <label><Switch size="small" checked={!!schedCfg.notify_ok}
                      onChange={(v) => setSchedCfg({ ...schedCfg, notify_ok: v })} /> 全部正常时也发静默提醒</label>
                  </div>
                </div>

                <div className="ssh-sched-foot">
                  <span className="muted">
                    {schedLastTs > 0 ? `上次自动巡检：${dayjs(schedLastTs * 1000).format('YYYY-MM-DD HH:mm')}` : '尚未触发过定时巡检'}
                  </span>
                  <div className="ssh-inspect-sum-acts">
                    <Button icon={<PlayCircleOutlined />} loading={schedTesting} onClick={runScheduleNow}>
                      立即试跑并检测告警
                    </Button>
                    <Button type="primary" icon={<SaveOutlined />} loading={schedSaving} onClick={saveSchedule}>
                      保存定时策略
                    </Button>
                  </div>
                </div>
              </>
            )}
          </div>
        ) : pane === 'history' ? (
          <div className="ssh-hist-wrap">
            <div className="ssh-inspect-summary">
              <div className="ssh-inspect-stats">
                <HistoryOutlined />
                <b>最近巡检记录（保留最新 30 条）</b>
              </div>
              <Button size="small" icon={<ReloadOutlined spin={histLoading} />} onClick={loadSchedule}>刷新</Button>
            </div>
            <div className="ssh-inspect-table-wrap">
              {histLoading && !history.length ? (
                <div className="ssh-inspect-placeholder"><Spin /></div>
              ) : !history.length ? (
                <div className="ssh-inspect-placeholder">
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无巡检历史记录" />
                </div>
              ) : (
                <table className="ssh-inspect-table">
                  <thead>
                    <tr>
                      <th style={{ width: 145 }}>时间</th>
                      <th style={{ width: 84 }}>触发方式</th>
                      <th style={{ width: 110 }}>预设</th>
                      <th style={{ width: 150 }}>统计</th>
                      <th>摘要</th>
                      <th style={{ width: 74 }}>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {history.map((item) => (
                      <tr key={item.id} onClick={() => openHistoryRun(item.id)}>
                        <td className="num">{dayjs(item.created_at).format('MM-DD HH:mm:ss')}</td>
                        <td>
                          <Tag color={item.source === 'scheduled' ? 'blue' : item.source === 'manual_test' ? 'purple' : 'default'}>
                            {item.source === 'scheduled' ? '定时' : item.source === 'manual_test' ? '策略试跑' : '手动'}
                          </Tag>
                        </td>
                        <td>{item.preset_label || item.preset}</td>
                        <td>
                          {item.ok_count > 0 && <Tag color="success">正常 {item.ok_count}</Tag>}
                          {item.warn_count > 0 && <Tag color="warning">预警 {item.warn_count}</Tag>}
                          {item.crit_count > 0 && <Tag color="error">告警 {item.crit_count}</Tag>}
                          {item.err_count > 0 && <Tag>失败 {item.err_count}</Tag>}
                        </td>
                        <td className="mono-clip">{item.summary || '—'}</td>
                        <td>
                          <Button size="small" type="link" onClick={(e) => { e.stopPropagation(); openHistoryRun(item.id); }}>
                            查看
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        ) : (
        <>
        {/* 1. 主机多选区（固定最大高度，不撑跳弹窗） */}
        <section className="ssh-inspect-section ssh-inspect-host-sec">
          <div className="ssh-inspect-sec-head">
            <b>选择主机（已选 {selectedIds.length} / {hosts.length}）</b>
            <div className="ssh-inspect-quick">
              <Button size="small" type="link" onClick={() => setSelectedIds(hosts.map((h) => h.id))}>全选</Button>
              {connectedHostIds.size > 0 && (
                <Button size="small" type="link" onClick={() => setSelectedIds([...connectedHostIds])}>
                  仅已连接 ({connectedHostIds.size})
                </Button>
              )}
              <Button size="small" type="link" onClick={() => setSelectedIds([])}>清空</Button>
              {groups.length > 1 && groups.map(([g, ids]) => {
                const active = ids.every((id) => selectedIds.includes(id));
                return (
                  <button key={g} type="button"
                    className={`ssh-inspect-gchip${active ? ' on' : ''}`}
                    onClick={() => selectGroup(ids)}>
                    {g} ({ids.length})
                  </button>
                );
              })}
              <Input size="small" allowClear value={hostQuery}
                onChange={(e) => setHostQuery(e.target.value)}
                prefix={<SearchOutlined />} placeholder="筛选主机…"
                style={{ width: 150, marginLeft: 'auto' }} />
            </div>
          </div>
          {!hosts.length ? (
            <div className="ssh-svc-empty">请先在主机库中添加服务器</div>
          ) : (
            <div className="ssh-inspect-hosts ssh-scroll">
              {filteredHosts.map((h) => {
                const checked = selectedIds.includes(h.id);
                const live = connectedHostIds.has(h.id);
                const dupAddr = String(h.name || '').trim() === String(h.host || '').trim();
                return (
                  <button key={h.id} type="button"
                    className={`ssh-inspect-host${checked ? ' on' : ''}`}
                    onClick={() => toggleHost(h.id)}
                    title={`${h.username}@${h.host}:${h.port}${h.group_name ? ` · ${h.group_name}` : ''}`}>
                    <i className={`dot${live ? ' live' : ''}`} />
                    <span className="name">{h.name}</span>
                    {!dupAddr && <span className="addr">{h.host}</span>}
                  </button>
                );
              })}
            </div>
          )}
        </section>

        {/* 2. 巡检模式与执行控制（固定高度槽位，切换预设/自定义零抖动） */}
        <section className="ssh-inspect-section ssh-inspect-mode-sec">
          <div className="ssh-inspect-controls">
            <Segmented size="small" value={mode} onChange={setMode} options={[
              { value: 'preset', label: '内置巡检预设' },
              { value: 'custom', label: '自定义只读命令' },
            ]} />
            <div className="ssh-inspect-ctrl-right">
              <span className="muted">单机超时</span>
              <Select size="small" value={timeoutSec} onChange={setTimeoutSec} style={{ width: 82 }}
                options={[
                  { value: 8, label: '8 秒' },
                  { value: 12, label: '12 秒' },
                  { value: 20, label: '20 秒' },
                  { value: 30, label: '30 秒' },
                ]} />
              <Button type="primary" size="small" icon={<PlayCircleOutlined />} loading={running}
                disabled={!selectedIds.length} onClick={runInspect}>
                {running ? `巡检中 (${selectedIds.length} 台)…` : `一键巡检 (${selectedIds.length} 台)`}
              </Button>
            </div>
          </div>

          <div className="ssh-inspect-mode-slot">
            {mode === 'preset' ? (
              <div className="ssh-inspect-preset-pane">
                <div className="ssh-inspect-presets">
                  {(presets.length ? presets : [{ id: 'health', label: '综合体检', desc: '一次采集负载 / 内存 / 磁盘 / Nginx / Docker / 失败服务，自动汇总状态表' }]).map((p) => (
                    <Tooltip key={p.id} title={p.desc} mouseEnterDelay={0.35}>
                      <button type="button"
                        className={`ssh-inspect-preset${preset === p.id ? ' on' : ''}`}
                        onClick={() => setPreset(p.id)}>
                        {p.label}
                      </button>
                    </Tooltip>
                  ))}
                </div>
                <div className="ssh-inspect-cmd-preview">
                  {curPreset?.command_preview ? (
                    <>
                      <span>执行命令：</span>
                      <code title={curPreset.command_preview}>{curPreset.command_preview}</code>
                    </>
                  ) : (
                    <span>说明：{curPreset?.desc || '一次采集负载 / 内存 / 磁盘 / Nginx / Docker / 失败服务，自动汇总状态表'}</span>
                  )}
                </div>
              </div>
            ) : (
              <div className="ssh-inspect-custom">
                <Input size="small" value={customCmd} onChange={(e) => setCustomCmd(e.target.value)}
                  onPressEnter={runInspect}
                  placeholder="输入只读命令，例如：uptime && df -h / && free -m"
                  prefix={<CodeOutlined />} />
                <div className="ssh-inspect-examples">
                  <span>快捷示例：</span>
                  {CUSTOM_EXAMPLES.map((ex) => (
                    <button key={ex.label} type="button" onClick={() => setCustomCmd(ex.cmd)}>
                      {ex.label}
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        </section>

        {/* 3. 汇总结果区（始终占满剩余固定高度，内部滚动，不撑大弹窗） */}
        <section className="ssh-inspect-results">
          {!report ? (
            <div className="ssh-inspect-placeholder">
              <ThunderboltOutlined />
              <b>选择主机并点击「一键巡检」</b>
              <span>优先复用已活跃 SSH 会话，未连接主机按需短连并走 TOFU 校验后自动释放</span>
            </div>
          ) : (
            <>
              <div className="ssh-inspect-summary">
                <div className="ssh-inspect-stats">
                  <b>{report.preset_label}</b>
                  <Tag color="success">正常 {report.ok_count}</Tag>
                  {report.warn_count > 0 && <Tag color="warning">预警 {report.warn_count}</Tag>}
                  {report.crit_count > 0 && <Tag color="error">告警 {report.crit_count}</Tag>}
                  {report.err_count > 0 && <Tag color="default">失败 {report.err_count}</Tag>}
                  <span className="muted">共 {report.total} 台 · 总耗时 {report.elapsed_ms} ms</span>
                </div>
                <div className="ssh-inspect-sum-acts">
                  <Button size="small" onClick={() => {
                    if (allExpanded) setExpandedIds(new Set());
                    else setExpandedIds(new Set(report.results.map((r) => r.host_id)));
                  }}>
                    {allExpanded ? '全部收起' : '全部展开'}
                  </Button>
                  <Button size="small" icon={<CopyOutlined />} onClick={copyMarkdown}>复制 Markdown</Button>
                  {onAskAi && (
                    <Button size="small" icon={<RobotOutlined />} onClick={sendReportToAi}>发给 AI 分析</Button>
                  )}
                </div>
              </div>

              <div className="ssh-inspect-table-wrap ssh-scroll">
                {report.structured ? (
                  <table className="ssh-inspect-table">
                    <thead>
                      <tr>
                        <th>主机</th>
                        <th>状态</th>
                        <th>负载 / 核心</th>
                        <th>内存</th>
                        <th>磁盘（根 / 最满）</th>
                        <th>Nginx</th>
                        <th>Docker</th>
                        <th>失败服务</th>
                        <th>耗时</th>
                        <th>操作</th>
                      </tr>
                    </thead>
                    <tbody>
                      {report.results.map((r) => {
                        const m = r.metrics;
                        const meta = LEVEL_META[r.level] || LEVEL_META.error;
                        const isOpen = expandedIds.has(r.host_id);
                        const hostObj = hosts.find((h) => h.id === r.host_id);
                        const dupAddr = String(r.name || '').trim() === String(r.host || '').trim();
                        const diskShow = m?.max_disk || m?.root_disk;
                        const diskBad = diskShow && diskShow.pct >= 90 ? 'bad' : diskShow && diskShow.pct >= 80 ? 'warn' : '';
                        const memBad = m?.mem_pct >= 92 ? 'bad' : m?.mem_pct >= 80 ? 'warn' : '';
                        const loadBad = (m?.load1 != null && m?.cores > 0 && m.load1 / m.cores >= 1.5) ? 'bad'
                          : (m?.load1 != null && m?.cores > 0 && m.load1 / m.cores >= 1.0) ? 'warn' : '';
                        return (
                          <React.Fragment key={r.host_id}>
                            <tr className={`lvl-${r.level}`} onClick={() => toggleExpand(r.host_id)}>
                              <td>
                                <div className="cell-host">
                                  <b>{r.name}</b>
                                  {(!dupAddr || r.reused_session) && (
                                    <span>
                                      {!dupAddr && r.host}
                                      {r.reused_session && <em>复用会话</em>}
                                    </span>
                                  )}
                                </div>
                              </td>
                              <td>
                                <Tag color={meta.color} icon={meta.icon}>{meta.label}</Tag>
                              </td>
                              <td className={loadBad}>
                                {m?.load ? `${m.load}${m.cores ? ` / ${m.cores}C` : ''}` : '—'}
                              </td>
                              <td className={memBad}>{m ? fmtMem(m) : '—'}</td>
                              <td className={diskBad}>
                                {diskShow ? (
                                  <span title={(m.disks || []).map((d) => `${d.mount}: ${d.usage} (${d.pct}%)`).join('\n')}>
                                    {diskShow.mount} <b>{diskShow.pct}%</b>
                                    {diskShow.usage ? ` (${diskShow.usage})` : ''}
                                  </span>
                                ) : '—'}
                              </td>
                              <td>{m ? fmtNginx(m.nginx) : '—'}</td>
                              <td>{m ? fmtDocker(m.docker) : '—'}</td>
                              <td className={m?.failed_count ? 'bad' : ''}>
                                {m ? (m.failed_count > 0 ? `${m.failed_count} 项` : '0') : '—'}
                              </td>
                              <td className="num">{r.elapsed_ms}ms</td>
                              <td onClick={(e) => e.stopPropagation()}>
                                <div className="cell-acts">
                                  <Button size="small" type="link" onClick={() => toggleExpand(r.host_id)}>
                                    {isOpen ? '收起' : '详情'}
                                  </Button>
                                  {hostObj && onConnectHost && (
                                    <Button size="small" type="link" onClick={() => { onConnectHost(hostObj); onClose?.(); }}>
                                      终端
                                    </Button>
                                  )}
                                </div>
                              </td>
                            </tr>
                            {isOpen && (
                              <tr className="detail-row">
                                <td colSpan={10}>
                                  {r.error ? (
                                    <div className="detail-err">连接/执行失败：{r.error}</div>
                                  ) : (
                                    <div className="detail-grid">
                                      <div><b>主机名：</b>{m?.hostname || '—'}</div>
                                      <div><b>运行时长：</b>{m?.uptime || '—'}</div>
                                      <div><b>告警摘要：</b>{r.summary || '全部正常'}</div>
                                      {!!m?.disks?.length && (
                                        <div className="detail-full">
                                          <b>全部挂载点：</b>
                                          {m.disks.map((d) => (
                                            <Tag key={d.mount} color={d.pct >= 90 ? 'error' : d.pct >= 80 ? 'warning' : 'default'}>
                                              {d.mount} {d.pct}% ({d.usage})
                                            </Tag>
                                          ))}
                                        </div>
                                      )}
                                      {!!m?.failed_units?.length && (
                                        <div className="detail-full">
                                          <b>失败服务：</b>
                                          {m.failed_units.map((u) => <Tag key={u} color="error">{u}</Tag>)}
                                        </div>
                                      )}
                                    </div>
                                  )}
                                </td>
                              </tr>
                            )}
                          </React.Fragment>
                        );
                      })}
                    </tbody>
                  </table>
                ) : (
                  <table className="ssh-inspect-table">
                    <thead>
                      <tr>
                        <th style={{ width: 180 }}>主机</th>
                        <th style={{ width: 88 }}>状态</th>
                        <th>输出摘要</th>
                        <th style={{ width: 74 }}>耗时</th>
                        <th style={{ width: 108 }}>操作</th>
                      </tr>
                    </thead>
                    <tbody>
                      {report.results.map((r) => {
                        const meta = LEVEL_META[r.level] || LEVEL_META.error;
                        const isOpen = expandedIds.has(r.host_id);
                        const hostObj = hosts.find((h) => h.id === r.host_id);
                        const dupAddr = String(r.name || '').trim() === String(r.host || '').trim();
                        return (
                          <React.Fragment key={r.host_id}>
                            <tr className={`lvl-${r.level}`} onClick={() => toggleExpand(r.host_id)}>
                              <td>
                                <div className="cell-host">
                                  <b>{r.name}</b>
                                  {(!dupAddr || r.reused_session) && (
                                    <span>
                                      {!dupAddr && r.host}
                                      {r.reused_session && <em>复用会话</em>}
                                    </span>
                                  )}
                                </div>
                              </td>
                              <td>
                                <Tag color={meta.color} icon={meta.icon}>
                                  {r.error ? '失败' : (r.exit_code != null && r.exit_code !== 0 ? `码 ${r.exit_code}` : '完成')}
                                </Tag>
                              </td>
                              <td className="mono-clip">{r.error || r.summary || '（无输出）'}</td>
                              <td className="num">{r.elapsed_ms}ms</td>
                              <td onClick={(e) => e.stopPropagation()}>
                                <div className="cell-acts">
                                  <Button size="small" type="link" onClick={() => toggleExpand(r.host_id)}>
                                    {isOpen ? '收起' : '输出'}
                                  </Button>
                                  {hostObj && onConnectHost && (
                                    <Button size="small" type="link" onClick={() => { onConnectHost(hostObj); onClose?.(); }}>
                                      终端
                                    </Button>
                                  )}
                                </div>
                              </td>
                            </tr>
                            {isOpen && (
                              <tr className="detail-row">
                                <td colSpan={5}>
                                  <pre className="ssh-inspect-pre">{r.error ? `错误：${r.error}` : (r.output || '（无输出）')}</pre>
                                </td>
                              </tr>
                            )}
                          </React.Fragment>
                        );
                      })}
                    </tbody>
                  </table>
                )}
              </div>
            </>
          )}
        </section>
        </>
        )}
      </div>
    </Modal>
  );
}
