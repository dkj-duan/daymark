import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, Button, Dropdown, Input, Modal, Select, Tag, Tooltip } from 'antd';
import {
  ContainerOutlined, CopyOutlined, ExpandOutlined, FileTextOutlined,
  MoreOutlined, PauseCircleOutlined, PlayCircleOutlined, ReloadOutlined,
  RobotOutlined, SearchOutlined, SettingOutlined, SyncOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';

const ACTION_LABELS = {
  restart: '重启',
  start: '启动',
  stop: '停止',
  reload: '重载配置',
};

const COMPACT_LIMIT = 8;

function dockerDotClass(state) {
  if (state === 'running') return 'ok';
  if (state === 'restarting' || state === 'paused') return 'warn';
  if (state === 'dead') return 'bad';
  return 'off';
}

function systemdDotClass(active, sub) {
  if (active === 'failed' || sub === 'failed') return 'bad';
  if (active === 'active' && sub === 'running') return 'ok';
  if (active === 'activating' || active === 'reloading' || active === 'deactivating') return 'warn';
  if (active === 'active') return 'ok';
  return 'off';
}

/**
 * Docker 容器 / Systemd 服务可视化状态卡：
 * - compact=true：嵌在底坞「信息」页签中作为轻量状态卡；
 * - compact=false：在底坞「服务」页签中全宽展开，浏览全部容器与服务。
 * 写操作（重启/启动/停止/重载）均先向服务端拉取风险分级并弹确认框，
 * 高危操作标红提醒，用户显式确认后才带 confirm=true 发送执行。
 */
export default function SshServicesCard({
  live, sessionId, compact = false, onOpenFull, onAskAi,
}) {
  const { message, modal } = AntApp.useApp();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [tab, setTab] = useState('docker');
  const tabPickedRef = useRef(false);
  const [query, setQuery] = useState('');
  const [onlyIssue, setOnlyIssue] = useState(false);
  const [actingKey, setActingKey] = useState('');

  // 日志查看弹窗状态
  const [logModal, setLogModal] = useState(null); // { kind, name, tail, loading, logs, command, error, truncated }
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);

  const load = useCallback(async (force = false) => {
    if (!live || !sessionId) return;
    setLoading(true);
    setError('');
    try {
      const d = await api(
        'GET',
        `/api/ssh/services?session_id=${encodeURIComponent(sessionId)}${force ? '&force=1' : ''}`,
      );
      if (!mountedRef.current) return;
      setData(d);
      if (!tabPickedRef.current) {
        const hasDocker = d?.docker?.available && (d.docker.total > 0 || d.docker.error);
        const hasSys = d?.systemd?.available;
        if (!hasDocker && hasSys) setTab('systemd');
        else if (hasDocker) setTab('docker');
      }
    } catch (err) {
      if (!mountedRef.current) return;
      setError(err.message || '采集服务状态失败');
    } finally {
      if (mountedRef.current) setLoading(false);
    }
  }, [live, sessionId]);

  useEffect(() => {
    setData(null);
    setError('');
    tabPickedRef.current = false;
    setTab('docker');
    setQuery('');
    setOnlyIssue(false);
    if (live && sessionId) load(false);
  }, [live, sessionId, load]);

  const switchTab = useCallback((next) => {
    tabPickedRef.current = true;
    setTab(next);
    setOnlyIssue(false);
  }, []);

  const fetchLogs = useCallback(async (kind, name, tail = 120) => {
    if (!live || !sessionId) return;
    setLogModal({ kind, name, tail, loading: true, logs: '', command: '', error: '', truncated: false });
    try {
      const q = new URLSearchParams({
        session_id: sessionId,
        kind,
        name,
        tail: String(tail),
      });
      const d = await api('GET', `/api/ssh/services/logs?${q.toString()}`);
      if (!mountedRef.current) return;
      setLogModal({
        kind, name, tail: d.tail || tail, loading: false,
        logs: d.logs || '', command: d.command || '', error: '', truncated: !!d.truncated,
      });
    } catch (err) {
      if (!mountedRef.current) return;
      setLogModal((prev) => (prev ? { ...prev, loading: false, error: err.message || '读取日志失败' } : null));
    }
  }, [live, sessionId]);

  const runAction = useCallback(async (kind, name, action) => {
    if (!live || !sessionId) return;
    const key = `${kind}:${name}:${action}`;
    let check;
    try {
      check = await api('POST', '/api/ssh/services/action/check', { kind, name, action });
    } catch (err) {
      message.error(err.message || '操作校验失败');
      return;
    }
    const label = ACTION_LABELS[action] || action;
    const danger = !!check.danger;
    modal.confirm({
      title: danger ? `高危操作：确认${label} ${name}？` : `确认${label} ${name}？`,
      content: (
        <div className="ssh-svc-confirm">
          <p>{(check.reasons || []).join('；')}</p>
          <code>{check.command}</code>
        </div>
      ),
      okText: danger ? `仍要${label}` : `确认${label}`,
      okButtonProps: { danger: danger || action === 'stop' },
      cancelText: '取消',
      onOk: async () => {
        setActingKey(key);
        try {
          const res = await api('POST', '/api/ssh/services/action', {
            session_id: sessionId,
            kind,
            name,
            action,
            confirm: true,
            allow_danger: danger,
          });
          if (res.ok) {
            message.success(`已${label} ${name}`);
          } else {
            message.warning(res.output || `${label} ${name} 返回退出码 ${res.exit_code}`);
          }
          await load(true);
        } catch (err) {
          message.error(err.message || `${label}失败`);
        } finally {
          if (mountedRef.current) setActingKey('');
        }
      },
    });
  }, [live, sessionId, message, modal, load]);

  const docker = data?.docker;
  const systemd = data?.systemd;

  const dockerItems = useMemo(() => {
    const raw = docker?.items || [];
    const kw = query.trim().toLowerCase();
    return raw.filter((it) => {
      if (onlyIssue && it.state === 'running') return false;
      if (!kw) return true;
      return `${it.name} ${it.image} ${it.status} ${it.ports} ${it.id}`.toLowerCase().includes(kw);
    });
  }, [docker, query, onlyIssue]);

  const sysItems = useMemo(() => {
    const raw = systemd?.items || [];
    const kw = query.trim().toLowerCase();
    return raw.filter((it) => {
      if (onlyIssue && it.active === 'active' && it.sub === 'running') return false;
      if (!kw) return true;
      return `${it.short} ${it.name} ${it.desc} ${it.active} ${it.sub}`.toLowerCase().includes(kw);
    });
  }, [systemd, query, onlyIssue]);

  const activeList = tab === 'docker' ? dockerItems : sysItems;
  const visibleList = compact ? activeList.slice(0, COMPACT_LIMIT) : activeList;
  const hiddenCount = Math.max(0, activeList.length - visibleList.length);

  const issueCount = tab === 'docker'
    ? (docker?.items || []).filter((it) => it.state !== 'running').length
    : (systemd?.items || []).filter((it) => !(it.active === 'active' && it.sub === 'running')).length;

  const copyLogs = async () => {
    if (!logModal?.logs) return;
    try {
      await navigator.clipboard.writeText(logModal.logs);
      message.success('日志已复制');
    } catch {
      message.warning('复制失败，请手动选中复制');
    }
  };

  const askAiWithLogs = () => {
    if (!logModal?.logs || !onAskAi) return;
    const tailText = logModal.logs.slice(-6000);
    const kindLabel = logModal.kind === 'docker' ? 'Docker 容器' : 'Systemd 服务';
    onAskAi(
      `请帮我分析 ${kindLabel}「${logModal.name}」的最近日志，定位异常原因并给出排查/修复建议：\n`
      + `\`\`\`log\n${tailText}\n\`\`\``,
    );
    setLogModal(null);
  };

  const renderDockerRow = (it) => {
    const running = it.state === 'running';
    const busy = actingKey.startsWith(`docker:${it.name}:`);
    const moreItems = [
      running
        ? { key: 'stop', label: '停止容器', danger: true, icon: <PauseCircleOutlined />, onClick: () => runAction('docker', it.name, 'stop') }
        : { key: 'start', label: '启动容器', icon: <PlayCircleOutlined />, onClick: () => runAction('docker', it.name, 'start') },
    ];
    return (
      <div key={it.id || it.name} className={`ssh-svc-row${running ? '' : ' is-issue'}`}>
        <span className={`ssh-svc-dot ${dockerDotClass(it.state)}`} title={it.state} />
        <div className="ssh-svc-main">
          <div className="ssh-svc-name">
            <b title={it.name}>{it.name}</b>
            <span className="ssh-svc-sub" title={it.image}>{it.image}</span>
          </div>
          <div className="ssh-svc-meta">
            <span>{it.status}</span>
            {!compact && it.ports && <span className="ssh-svc-ports" title={it.ports}>{it.ports}</span>}
          </div>
        </div>
        <div className="ssh-svc-acts">
          <Tooltip title="查看最近日志">
            <Button size="small" type="text" icon={<FileTextOutlined />}
              onClick={() => fetchLogs('docker', it.name)} />
          </Tooltip>
          <Tooltip title={running ? '重启容器（需确认）' : '启动容器（需确认）'}>
            <Button size="small" type="text"
              icon={running ? <ReloadOutlined /> : <PlayCircleOutlined />}
              loading={busy}
              onClick={() => runAction('docker', it.name, running ? 'restart' : 'start')} />
          </Tooltip>
          <Dropdown trigger={['click']} menu={{ items: moreItems }}>
            <Button size="small" type="text" icon={<MoreOutlined />} aria-label="更多操作" />
          </Dropdown>
        </div>
      </div>
    );
  };

  const renderSystemdRow = (it) => {
    const failed = it.active === 'failed' || it.sub === 'failed';
    const active = it.active === 'active';
    const busy = actingKey.startsWith(`systemd:${it.name}:`);
    const moreItems = [
      active
        ? { key: 'reload', label: '重载配置 (reload)', icon: <SyncOutlined />, onClick: () => runAction('systemd', it.name, 'reload') }
        : { key: 'start', label: '启动服务', icon: <PlayCircleOutlined />, onClick: () => runAction('systemd', it.name, 'start') },
      ...(active ? [{ key: 'stop', label: '停止服务', danger: true, icon: <PauseCircleOutlined />, onClick: () => runAction('systemd', it.name, 'stop') }] : []),
    ];
    return (
      <div key={it.name} className={`ssh-svc-row${failed ? ' is-failed' : active ? '' : ' is-issue'}`}>
        <span className={`ssh-svc-dot ${systemdDotClass(it.active, it.sub)}`} title={`${it.active} (${it.sub})`} />
        <div className="ssh-svc-main">
          <div className="ssh-svc-name">
            <b title={it.name}>{it.short}</b>
            <span className={`ssh-svc-badge ${systemdDotClass(it.active, it.sub)}`}>{it.sub || it.active}</span>
          </div>
          {it.desc && <div className="ssh-svc-meta" title={it.desc}>{it.desc}</div>}
        </div>
        <div className="ssh-svc-acts">
          <Tooltip title="查看 journalctl 日志">
            <Button size="small" type="text" icon={<FileTextOutlined />}
              onClick={() => fetchLogs('systemd', it.name)} />
          </Tooltip>
          <Tooltip title={active ? '重启服务（需确认）' : '启动服务（需确认）'}>
            <Button size="small" type="text"
              icon={active ? <ReloadOutlined /> : <PlayCircleOutlined />}
              loading={busy}
              onClick={() => runAction('systemd', it.name, active ? 'restart' : 'start')} />
          </Tooltip>
          <Dropdown trigger={['click']} menu={{ items: moreItems }}>
            <Button size="small" type="text" icon={<MoreOutlined />} aria-label="更多操作" />
          </Dropdown>
        </div>
      </div>
    );
  };

  const renderBody = () => {
    if (!live) {
      return <div className="sys-loading">连接服务器后展示 Docker 容器与 Systemd 服务状态</div>;
    }
    if (loading && !data) {
      return <div className="sys-loading">正在探测容器与服务状态…</div>;
    }
    if (error && !data) {
      return (
        <div className="ssh-svc-empty">
          <span>{error}</span>
          <Button size="small" onClick={() => load(true)}>重试</Button>
        </div>
      );
    }
    if (tab === 'docker') {
      if (!docker?.available) {
        return <div className="ssh-svc-empty">当前服务器未安装 Docker（可切换到 Systemd 服务）</div>;
      }
      if (docker.error) {
        return <div className="ssh-svc-empty">{docker.error}</div>;
      }
      if (!docker.items.length) {
        return <div className="ssh-svc-empty">当前没有 Docker 容器</div>;
      }
      if (!visibleList.length) {
        return <div className="ssh-svc-empty">没有匹配的容器</div>;
      }
      return <div className="ssh-svc-list">{visibleList.map(renderDockerRow)}</div>;
    }
    if (!systemd?.available) {
      return <div className="ssh-svc-empty">{systemd?.error || '当前服务器不支持 Systemd'}</div>;
    }
    if (!systemd.items.length) {
      return <div className="ssh-svc-empty">未检测到常驻服务单元</div>;
    }
    if (!visibleList.length) {
      return <div className="ssh-svc-empty">没有匹配的服务</div>;
    }
    return <div className="ssh-svc-list">{visibleList.map(renderSystemdRow)}</div>;
  };

  return (
    <div className={`ssh-pcard ssh-svc-card${compact ? ' is-compact' : ' is-full'}`}>
      <div className="card-head ssh-svc-head">
        <b>容器与服务</b>
        <div className="ssh-svc-tabs" role="tablist">
          <button type="button" role="tab" aria-selected={tab === 'docker'}
            className={tab === 'docker' ? 'on' : ''}
            onClick={() => switchTab('docker')}>
            <ContainerOutlined /> Docker
            {docker?.available && !docker.error && (
              <em>{docker.running}/{docker.total}</em>
            )}
          </button>
          <button type="button" role="tab" aria-selected={tab === 'systemd'}
            className={tab === 'systemd' ? 'on' : ''}
            onClick={() => switchTab('systemd')}>
            <SettingOutlined /> Systemd
            {systemd?.available && (
              systemd.failed > 0
                ? <em className="bad">{systemd.failed} 异常</em>
                : <em>{systemd.active}</em>
            )}
          </button>
        </div>
        <div className="ssh-svc-head-tools">
          {!compact && (
            <Input size="small" allowClear value={query}
              onChange={(e) => setQuery(e.target.value)}
              prefix={<SearchOutlined />}
              placeholder={tab === 'docker' ? '筛选容器名 / 镜像 / 端口…' : '筛选服务名 / 描述…'}
              className="ssh-svc-search" />
          )}
          {(issueCount > 0 || onlyIssue) && (
            <button type="button" className={`ssh-svc-chip${onlyIssue ? ' on' : ''}`}
              onClick={() => setOnlyIssue((v) => !v)}>
              仅看异常 ({issueCount})
            </button>
          )}
          {compact && onOpenFull && (
            <Tooltip title="在「服务」页签全宽查看">
              <Button size="small" type="text" icon={<ExpandOutlined />} onClick={onOpenFull} />
            </Tooltip>
          )}
          <Tooltip title="刷新容器与服务状态">
            <Button size="small" type="text" icon={<ReloadOutlined />}
              loading={loading} disabled={!live || loading}
              onClick={() => load(true)} />
          </Tooltip>
        </div>
      </div>

      {compact && live && data && (
        <div className="ssh-svc-filter-mini">
          <Input size="small" allowClear value={query}
            onChange={(e) => setQuery(e.target.value)}
            prefix={<SearchOutlined />}
            placeholder={tab === 'docker' ? '快速筛容器…' : '快速筛服务…'} />
        </div>
      )}

      {renderBody()}

      {compact && hiddenCount > 0 && onOpenFull && (
        <div className="ssh-svc-more">
          <Button size="small" type="link" onClick={onOpenFull}>
            还有 {hiddenCount} 项，前往「服务」页签查看全部 →
          </Button>
        </div>
      )}

      <Modal
        open={!!logModal}
        onCancel={() => setLogModal(null)}
        title={logModal ? (
          <div className="ssh-svc-log-title">
            <FileTextOutlined />
            <span>{logModal.kind === 'docker' ? '容器日志' : '服务日志'} · {logModal.name}</span>
            <Tag>{logModal.kind === 'docker' ? 'Docker' : 'Systemd'}</Tag>
          </div>
        ) : null}
        width={820}
        footer={logModal ? (
          <div className="ssh-svc-log-foot">
            <code className="ssh-svc-log-cmd" title={logModal.command}>{logModal.command}</code>
            <div className="ssh-svc-log-btns">
              {onAskAi && (
                <Button size="small" icon={<RobotOutlined />} disabled={!logModal.logs || logModal.loading}
                  onClick={askAiWithLogs}>
                  发给 AI 诊断
                </Button>
              )}
              <Button size="small" icon={<CopyOutlined />} disabled={!logModal.logs || logModal.loading}
                onClick={copyLogs}>
                复制日志
              </Button>
              <Button size="small" type="primary" onClick={() => setLogModal(null)}>关闭</Button>
            </div>
          </div>
        ) : null}
      >
        {logModal && (
          <div className="ssh-svc-log-wrap">
            <div className="ssh-svc-log-bar">
              <span>显示尾部行数：</span>
              <Select size="small" value={logModal.tail} style={{ width: 96 }}
                options={[
                  { value: 80, label: '80 行' },
                  { value: 120, label: '120 行' },
                  { value: 300, label: '300 行' },
                  { value: 500, label: '500 行' },
                ]}
                onChange={(v) => fetchLogs(logModal.kind, logModal.name, v)} />
              <Button size="small" icon={<ReloadOutlined />} loading={logModal.loading}
                onClick={() => fetchLogs(logModal.kind, logModal.name, logModal.tail)}>
                刷新
              </Button>
              {logModal.truncated && <Tag color="orange">已截断</Tag>}
              <span className="ssh-svc-log-tip">已自动去除 ANSI 颜色并脱敏敏感凭据</span>
            </div>
            {logModal.error ? (
              <div className="ssh-svc-empty">{logModal.error}</div>
            ) : (
              <pre className="ssh-svc-log-pre">
                {logModal.loading ? '正在拉取日志…' : (logModal.logs || '（暂无日志输出）')}
              </pre>
            )}
          </div>
        )}
      </Modal>
    </div>
  );
}
