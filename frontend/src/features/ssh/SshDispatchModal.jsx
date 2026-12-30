import React, { useEffect, useState } from 'react';
import { App as AntApp, Button, Checkbox, Input, Modal, Tag } from 'antd';
import { CheckCircleFilled, CloseCircleFilled, ThunderboltOutlined } from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { envMeta, isProdEnv } from './sshEnv.js';

/**
 * 多机快捷命令派发弹窗：勾选多个已连接会话并发执行并汇总脱敏输出。
 */
export default function SshDispatchModal({ open, initialCommand = '', sessions, onClose }) {
  const { message } = AntApp.useApp();
  const liveSessions = (sessions || []).filter((s) => !s.closed);
  const [command, setCommand] = useState(initialCommand);
  const [selected, setSelected] = useState([]);
  const [running, setRunning] = useState(false);
  const [results, setResults] = useState([]);

  useEffect(() => {
    if (!open) return;
    setCommand(initialCommand || '');
    setSelected(liveSessions.map((s) => s.id));
    setResults([]);
  }, [open, initialCommand]); // eslint-disable-line react-hooks/exhaustive-deps

  const hasProd = liveSessions.some((s) => selected.includes(s.id) && isProdEnv(s.env_tag));

  const runDispatch = async () => {
    const cmd = command.trim();
    if (!selected.length) { message.warning('请先勾选至少一个会话'); return; }
    if (!cmd) { message.warning('请输入要派发的命令'); return; }
    setRunning(true);
    try {
      const d = await api('POST', '/api/ssh/dispatch', {
        session_ids: selected,
        command: cmd,
        confirm_danger: false,
      });
      setResults(d?.results || []);
    } catch (e) {
      const msg = e.message || '派发失败';
      if (msg.includes('高危命令')) {
        Modal.confirm({
          title: '检测到高危命令',
          content: `${msg}${hasProd ? '（所选主机包含【生产环境】！）' : ''}，确认仍要向 ${selected.length} 台主机派发吗？`,
          okText: '确认执行',
          okButtonProps: { danger: true },
          cancelText: '取消',
          onOk: async () => {
            try {
              const d = await api('POST', '/api/ssh/dispatch', {
                session_ids: selected,
                command: cmd,
                confirm_danger: true,
              });
              setResults(d?.results || []);
            } catch (err) {
              message.error(err.message || '派发失败');
            }
          },
        });
      } else {
        message.error(msg);
      }
    } finally {
      setRunning(false);
    }
  };

  return (
    <Modal
      title={(
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <ThunderboltOutlined style={{ color: 'var(--primary)' }} />
          多机命令派发
        </span>
      )}
      open={open}
      onCancel={onClose}
      width={720}
      destroyOnClose
      footer={[
        <Button key="close" onClick={onClose}>关闭</Button>,
        <Button
          key="run"
          type="primary"
          danger={hasProd}
          loading={running}
          disabled={!selected.length || !command.trim()}
          onClick={runDispatch}
        >
          {hasProd ? `派发到 ${selected.length} 台（含生产）` : `派发到 ${selected.length} 台`}
        </Button>,
      ]}
    >
      <div className="ssh-dispatch-body">
        <div className="ssh-dispatch-hosts">
          {liveSessions.map((s) => {
            const meta = envMeta(s.env_tag);
            const checked = selected.includes(s.id);
            return (
              <Checkbox
                key={s.id}
                checked={checked}
                onChange={() => setSelected((prev) => (
                  prev.includes(s.id) ? prev.filter((x) => x !== s.id) : [...prev, s.id]
                ))}
              >
                <span>{s.alias || s.label}</span>
                {meta.short && <Tag className={`ssh-env-tag is-${meta.tone}`} style={{ marginLeft: 4 }}>{meta.short}</Tag>}
              </Checkbox>
            );
          })}
          {!liveSessions.length && <span className="ssh-dispatch-empty">当前没有已连接的活跃会话</span>}
        </div>
        <Input.TextArea
          rows={2}
          value={command}
          placeholder="输入要向勾选主机并发执行的命令，例如：uptime; free -h"
          onChange={(e) => setCommand(e.target.value)}
        />
        {results.length > 0 && (
          <div className="ssh-dispatch-results">
            {results.map((r) => (
              <div key={r.session_id} className={`ssh-dispatch-card${r.ok ? '' : ' is-err'}`}>
                <div className="ssh-dispatch-card-head">
                  {r.ok
                    ? <CheckCircleFilled style={{ color: 'var(--green)' }} />
                    : <CloseCircleFilled style={{ color: 'var(--red)' }} />}
                  <b>{r.label}</b>
                  <span className="ssh-dispatch-meta">
                    {r.error ? r.error : `exit ${r.exit_code} · ${r.elapsed_ms}ms`}
                  </span>
                </div>
                {r.output && <pre className="ssh-dispatch-out">{r.output}</pre>}
              </div>
            ))}
          </div>
        )}
      </div>
    </Modal>
  );
}
