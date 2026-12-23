/* SSH AI「安全协作操控模式」卡片组件：
   - SshAiActionList：可折叠的命令审计时间轴（终端风格命令栏、实时流式输出、复制/回滚、风险汇总）
   - SshAiApprovalCard：挂起审批卡片（变更/高危区分、命令复制、Unified Diff 预览、放行/拒绝/停止） */
import React, { useMemo, useState } from 'react';
import { App as AntApp, Button, Tag, Tooltip } from 'antd';
import {
  CheckCircleFilled, CloseCircleFilled, CodeOutlined, CopyOutlined, DownOutlined,
  ExclamationCircleOutlined, FileTextOutlined, HeartOutlined, KeyOutlined,
  LoadingOutlined, RollbackOutlined, SafetyCertificateOutlined, StopOutlined,
  WarningOutlined,
} from '@ant-design/icons';

const RISK_META = {
  readonly: { label: '只读', color: 'cyan' },
  write: { label: '变更', color: 'orange' },
  danger: { label: '高危', color: 'red' },
};

const TOOL_META = {
  read_terminal: { label: '读终端', icon: <CodeOutlined /> },
  diag_snapshot: { label: '体检快照', icon: <HeartOutlined /> },
  run_command: { label: '命令', icon: <CodeOutlined /> },
  send_keys: { label: '按键', icon: <KeyOutlined /> },
  read_remote_file: { label: '读文件', icon: <FileTextOutlined /> },
  write_remote_file: { label: '写文件', icon: <FileTextOutlined /> },
};

function fmtDuration(ms) {
  const n = Number(ms || 0);
  if (!n) return '';
  if (n < 1000) return `${n}ms`;
  return `${(n / 1000).toFixed(1)}s`;
}

export function SshAiActionList({ actions, streaming = false }) {
  const { message } = AntApp.useApp();
  const [groupOpen, setGroupOpen] = useState(null);
  const [openMap, setOpenMap] = useState({});

  const stats = useMemo(() => {
    const list = actions || [];
    let ro = 0; let wr = 0; let dg = 0; let err = 0; let running = 0; let echoed = false;
    list.forEach((a) => {
      if (a.risk === 'readonly') ro += 1;
      else if (a.risk === 'danger') dg += 1;
      else wr += 1;
      if (a.status === 'error' || a.status === 'timeout' || a.status === 'denied') err += 1;
      if (a.status === 'running') running += 1;
      if (a.echoed) echoed = true;
    });
    return { total: list.length, ro, wr, dg, err, running, echoed };
  }, [actions]);

  if (!actions?.length) return null;

  // 默认策略：运行中 / 存在异常 / 存在变更或高危 / 步数 ≤ 3 时自动展开；长纯只读会话自动折叠保持清爽
  const defaultExpanded = streaming || stats.running > 0 || stats.err > 0 || stats.dg > 0 || stats.total <= 3;
  const isGroupOpen = groupOpen === null ? defaultExpanded : groupOpen;

  const copyText = (txt, tip = '已复制') => {
    navigator.clipboard.writeText(String(txt || '')).then(
      () => message.success(tip),
      () => message.warning('复制失败'),
    );
  };

  return (
    <div className="ssh-collab-wrap" aria-label="协作操作审计记录">
      <button
        type="button"
        className="ssh-collab-summary"
        onClick={() => setGroupOpen(!isGroupOpen)}
      >
        <span className="ssh-collab-sum-left">
          {stats.running > 0
            ? <LoadingOutlined spin className="ssh-collab-sum-ico is-run" />
            : stats.err > 0
              ? <CloseCircleFilled className="ssh-collab-sum-ico is-err" />
              : <CheckCircleFilled className="ssh-collab-sum-ico is-ok" />}
          <strong>执行记录 · {stats.total} 步</strong>
          {stats.ro > 0 && <span className="ssh-sum-pill is-ro">{stats.ro} 只读</span>}
          {stats.wr > 0 && <span className="ssh-sum-pill is-wr">{stats.wr} 变更</span>}
          {stats.dg > 0 && <span className="ssh-sum-pill is-dg">{stats.dg} 高危</span>}
          {stats.echoed && <span className="ssh-sum-pill is-sync">已同步终端</span>}
        </span>
        <DownOutlined className={`ssh-collab-chev${isGroupOpen ? ' open' : ''}`} />
      </button>

      {isGroupOpen && (
        <div className="ssh-collab-actions">
          {actions.map((act, idx) => {
            const risk = RISK_META[act.risk] || RISK_META.write;
            const tool = TOOL_META[act.tool] || { label: act.tool, icon: <CodeOutlined /> };
            const isRunning = act.status === 'running';
            const isProblem = act.status === 'error' || act.status === 'timeout' || act.status === 'denied';
            const outText = String(act.output || '');
            const hasOut = Boolean(outText.trim() || act.backup_path);
            // 运行中且已有输出 / 执行出错时自动展开输出面板
            const showBody = hasOut && (isRunning || (openMap[idx] ?? isProblem));
            const isCmd = act.tool === 'run_command';
            const rollbackCmd = act.backup_path ? `cp ${act.backup_path} ${act.target}` : '';

            return (
              <div key={`${act.tool}-${idx}`} className={`ssh-collab-act is-${act.status || 'ok'} risk-${act.risk || 'write'}`}>
                <div className="ssh-collab-act-head">
                  <span className="ssh-collab-idx">{idx + 1}</span>
                  <span className="ssh-collab-act-ico">
                    {isRunning ? <LoadingOutlined spin />
                      : act.status === 'ok' ? <CheckCircleFilled />
                        : act.status === 'denied' ? <StopOutlined />
                          : <CloseCircleFilled />}
                  </span>
                  <Tag color={risk.color} className="ssh-collab-risk">{risk.label}</Tag>
                  <span className="ssh-collab-tool">{tool.icon} {tool.label}</span>
                  <span className="ssh-collab-spacer" />
                  {act.exit_code != null && (
                    <span className={`ssh-collab-rc${act.exit_code === 0 ? ' is-ok' : ' is-err'}`}>
                      rc={act.exit_code}
                    </span>
                  )}
                  {act.ms > 0 && <span className="ssh-collab-ms">{fmtDuration(act.ms)}</span>}
                  {hasOut && !isRunning && (
                    <button
                      type="button"
                      className="ssh-collab-toggle-out"
                      onClick={() => setOpenMap((m) => ({ ...m, [idx]: !(m[idx] ?? isProblem) }))}
                    >
                      {showBody ? '收起' : '输出'}
                    </button>
                  )}
                </div>

                <div className="ssh-collab-cmdbar">
                  <code title={act.target}>
                    {isCmd ? <span className="ssh-cmd-prompt">$ </span> : null}
                    {act.target}
                  </code>
                  <Tooltip title={isCmd ? '复制命令' : '复制路径'}>
                    <button
                      type="button"
                      className="ssh-collab-copy"
                      onClick={() => copyText(act.target, isCmd ? '已复制命令' : '已复制')}
                      aria-label="复制"
                    >
                      <CopyOutlined />
                    </button>
                  </Tooltip>
                </div>

                {act.reason && (
                  <div className="ssh-collab-reason">{act.reason}</div>
                )}

                {showBody && (
                  <div className="ssh-collab-act-body">
                    {act.backup_path && (
                      <div className="ssh-collab-bak">
                        <span className="ssh-collab-bak-txt">
                          <SafetyCertificateOutlined /> 备份：<code>{act.backup_path}</code>
                        </span>
                        <Button
                          size="small"
                          type="link"
                          icon={<RollbackOutlined />}
                          onClick={() => copyText(rollbackCmd, '已复制回滚命令')}
                          style={{ padding: 0, height: 'auto', fontSize: 11 }}
                        >
                          复制回滚命令
                        </Button>
                      </div>
                    )}
                    {outText.trim() && (
                      <div className="ssh-collab-termbox">
                        {isRunning && <span className="ssh-collab-live">LIVE</span>}
                        <pre>{outText}</pre>
                        {!isRunning && (
                          <button
                            type="button"
                            className="ssh-collab-out-copy"
                            onClick={() => copyText(outText, '已复制输出')}
                            title="复制输出"
                          >
                            <CopyOutlined />
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

export function SshAiApprovalCard({ pending, busy, onApprove, onStop }) {
  const { message } = AntApp.useApp();
  if (!pending) return null;
  const isDanger = pending.risk === 'danger';
  const risk = RISK_META[pending.risk] || RISK_META.write;
  const diffLines = pending.diff ? String(pending.diff).split('\n') : [];

  const copyTarget = () => {
    navigator.clipboard.writeText(String(pending.target || '')).then(
      () => message.success('已复制'),
      () => message.warning('复制失败'),
    );
  };

  return (
    <div className={`ssh-collab-approve risk-${pending.risk || 'write'}`} role="alertdialog" aria-label={pending.title}>
      <div className="ssh-collab-approve-head">
        <span className="ssh-collab-approve-ico">
          {isDanger ? <WarningOutlined /> : <ExclamationCircleOutlined />}
        </span>
        <strong>{pending.title || '需要你的确认'}</strong>
        <Tag color={risk.color} style={{ margin: 0 }}>{risk.label}</Tag>
        <span className="ssh-collab-spacer" />
        <Tooltip title="复制目标命令/路径">
          <button type="button" className="ssh-collab-copy light" onClick={copyTarget} aria-label="复制">
            <CopyOutlined />
          </button>
        </Tooltip>
      </div>
      <div className="ssh-collab-approve-target">
        <code>{pending.target}</code>
      </div>
      {pending.reasons?.length > 0 && (
        <ul className="ssh-collab-approve-reasons">
          {pending.reasons.map((r, i) => <li key={i}>{r}</li>)}
        </ul>
      )}
      {pending.backup_note && (
        <div className="ssh-collab-approve-note">
          <SafetyCertificateOutlined /> {pending.backup_note}
        </div>
      )}
      {diffLines.length > 0 && (
        <div className="ssh-collab-diff">
          {pending.stats && (
            <div className="ssh-collab-diff-stats">
              <span className="add">+{pending.stats.added}</span>
              <span className="del">-{pending.stats.removed}</span>
            </div>
          )}
          <pre>
            {diffLines.map((ln, i) => {
              const cls = ln.startsWith('+') && !ln.startsWith('+++') ? 'is-add'
                : ln.startsWith('-') && !ln.startsWith('---') ? 'is-del'
                  : ln.startsWith('@@') ? 'is-hunk' : '';
              return <span key={i} className={`diff-ln ${cls}`}>{ln || ' '}{'\n'}</span>;
            })}
          </pre>
        </div>
      )}
      <div className="ssh-collab-approve-acts">
        <Button
          size="small"
          type="primary"
          danger={isDanger}
          loading={busy}
          onClick={() => onApprove('once')}
        >
          {isDanger ? '确认高危执行' : '仅允许本次'}
        </Button>
        {pending.can_allow_session && (
          <Button
            size="small"
            disabled={busy}
            onClick={() => onApprove('session_write')}
          >
            本会话允许变更
          </Button>
        )}
        <Button size="small" disabled={busy} onClick={() => onApprove('deny')}>
          拒绝
        </Button>
        <Button size="small" type="text" danger icon={<StopOutlined />} onClick={onStop}>
          停止接管
        </Button>
      </div>
    </div>
  );
}
