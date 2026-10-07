import React, { useEffect, useState } from 'react';
import { App as AntApp, Button, Input, InputNumber, Popconfirm, Switch, Tag, Tooltip } from 'antd';
import { DeleteOutlined, EditOutlined, PlusOutlined } from '@ant-design/icons';
import { api } from '../api.js';

/* 端口转发卡（坞「转发」页签）：配置挂主机（host_key），启停作用于当前会话。
   两种方向，分组展示：
   - L 本地转发（蓝）：本机 listen_port → 服务器上的 remote_host:remote_port
   - R 内网穿透（紫）：把本机 remote_host:remote_port 暴露到服务器 listen_port
     （公网可访问需服务器 sshd 开 GatewayPorts clientspecified） */

export default function SshForwardCard({ hostKey, sessionId, live }) {
  const { message } = AntApp.useApp();
  const [rows, setRows] = useState([]);
  const [running, setRunning] = useState({});
  const [form, setForm] = useState(null);

  const load = async () => {
    try {
      const d = await api('GET', `/api/ssh/forwards?host_key=${encodeURIComponent(hostKey || '')}`);
      setRows(d.forwards || []);
      if (live && sessionId) {
        const s = await api('GET', `/api/ssh/forward/status?session_id=${encodeURIComponent(sessionId)}`);
        setRunning(s.running || {});
      } else setRunning({});
    } catch (e) { message.warning(e.message || '加载失败'); }
  };

  useEffect(() => { load(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [hostKey, live, sessionId]);

  const save = async () => {
    if (!form?.name?.trim() || !form?.remote_host?.trim()) return;
    try {
      const d = await api('POST', '/api/ssh/forward/save',
        { ...form, host_key: hostKey, direction: form.direction || 'L',
          public: form.direction === 'R' && form.public ? 1 : 0 });
      setRows(d.forwards || []);
      setForm(null);
      message.success('已保存');
    } catch (e) { message.error(e.message); }
  };

  const del = async (id) => {
    try {
      const d = await api('POST', '/api/ssh/forward/delete', { id });
      setRows(d.forwards || []);
      load();
    } catch (e) { message.error(e.message); }
  };

  const toggle = async (row) => {
    const on = !!running[row.id];
    try {
      await api('POST', `/api/ssh/forward/${on ? 'stop' : 'start'}`,
        { session_id: sessionId, id: row.id });
      load();
    } catch (e) { message.error(e.message); }
  };

  /* 按方向分组：内网穿透（紫，对外暴露）/ 本地转发（蓝，访问远端） */
  const groups = [
    { dir: 'L', title: '本地转发', sub: '从本机访问服务器侧的服务', tag: '本地',
      rows: rows.filter((r) => (r.direction || 'L') !== 'R') },
    { dir: 'R', title: '内网穿透', sub: '把本机服务暴露给外部访问', tag: '穿透',
      rows: rows.filter((r) => (r.direction || 'L') === 'R') },
  ];

  return (
    <div className="ssh-fwd-card">
      <div className="fwd-list">
        {groups.map(({ dir, title, sub, tag, rows: gRows }) => (
          <div key={dir} className={`fwd-group dir-${dir}`}>
            <div className="fwd-group-head">
              <span className="fwd-dir-tag">{tag}</span>
              <b>{title}</b>
              <span className="sub">{sub}</span>
              <em className="cnt">{gRows.length}</em>
            </div>
            {gRows.length === 0 && <div className="fwd-group-empty">暂无</div>}
            {gRows.map((r) => {
              const on = !!running[r.id];
              const err = running[r.id]?.error;
              const flow = dir === 'R'
                ? `外部 → 服务器:${r.listen_port} → 本机 ${r.remote_host}:${r.remote_port}`
                : `127.0.0.1:${r.listen_port} → ${r.remote_host}:${r.remote_port}`;
              return (
                <div key={r.id} className={`fwd-row${err ? ' err' : ''}`}>
                  <span className={`dot${on ? ' on' : ''}`} />
                  <div className="t">
                    <b>{r.name}</b>
                    <span className="flow">{flow}</span>
                  </div>
                  {err ? <Tag color="red">{err}</Tag> : <Tag>{on ? '运行中' : '已停止'}</Tag>}
                  <Button size="small" disabled={!live} onClick={() => toggle(r)}>
                    {on ? '停止' : '启动'}
                  </Button>
                  <Button size="small" type="text" icon={<EditOutlined />}
                    onClick={() => setForm({ id: r.id, name: r.name, listen_port: r.listen_port,
                      remote_host: r.remote_host, remote_port: r.remote_port,
                      direction: r.direction || 'L', public: !!r.public })} />
                  <Popconfirm title="删除该转发配置？" okText="删除" cancelText="取消"
                    okButtonProps={{ danger: true }} onConfirm={() => del(r.id)}>
                    <Button size="small" type="text" danger icon={<DeleteOutlined />} />
                  </Popconfirm>
                </div>
              );
            })}
          </div>
        ))}
      </div>

      {form ? (
        <div className="ssh-form">
          <div className="ssh-form-item">
            <label>名称</label>
            <Input placeholder="如：给同事看我的开发页" value={form.name}
              onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))} />
          </div>
          <div className="ssh-form-item">
            <label>方向</label>
            <div className="fwd-direction-pick">
              <Button type={form.direction !== 'R' ? 'primary' : 'default'}
                onClick={() => setForm((f) => ({ ...f, direction: 'L' }))}>
                本地转发
              </Button>
              <Button type={form.direction === 'R' ? 'primary' : 'default'}
                onClick={() => setForm((f) => ({ ...f, direction: 'R' }))}>
                内网穿透
              </Button>
            </div>
            <span className="fwd-hint">
              {form.direction !== 'R'
                ? '本机开一个端口，连它等于连服务器上的服务'
                : '把本机的服务暴露到服务器端口上，外部可访问（需服务器配合，见下方提示）'}
            </span>
          </div>
          <div className="ssh-form-item">
            <label>{form.direction === 'R' ? '服务器端口（对外）' : '本地端口'}</label>
            <InputNumber min={1} max={65535} style={{ width: '100%' }}
              value={form.listen_port}
              onChange={(v) => setForm((f) => ({ ...f, listen_port: v || 1 }))} />
          </div>
          <div className="ssh-form-item">
            <label>{form.direction === 'R' ? '本机服务地址' : '远端地址'}</label>
            <Input placeholder="127.0.0.1" value={form.remote_host}
              onChange={(e) => setForm((f) => ({ ...f, remote_host: e.target.value }))} />
          </div>
          <div className="ssh-form-item">
            <label>{form.direction === 'R' ? '本机服务端口' : '远端端口'}</label>
            <InputNumber min={1} max={65535} style={{ width: '100%' }}
              value={form.remote_port}
              onChange={(v) => setForm((f) => ({ ...f, remote_port: v || 1 }))} />
          </div>
          {form.direction === 'R' && (
            <div className="ssh-form-item">
              <label>公网可访问（需服务器 sshd 开 GatewayPorts）</label>
              <Switch size="small" checked={!!form.public}
                onChange={(v) => setForm((f) => ({ ...f, public: v }))} />
            </div>
          )}
          {form.direction === 'R' && (
            <div className="fwd-hint">
              内网穿透模式：外部访问 服务器IP:{form.listen_port} → 本机 {form.remote_host}:{form.remote_port}。
              公网直接访问需服务器 sshd 开启 GatewayPorts（/etc/ssh/sshd_config 加
              GatewayPorts clientspecified 后重启 sshd），否则仅服务器本机可访问。
            </div>
          )}
          <div className="fwd-actions">
            <Button type="primary" onClick={save}>保存</Button>
            <Button type="text" onClick={() => setForm(null)}>取消</Button>
          </div>
        </div>
      ) : (
        <Button block type="dashed" icon={<PlusOutlined />}
          disabled={!live}
          title={live ? '' : '连接服务器后可新建转发'}
          onClick={() => setForm({ name: '', direction: 'L', listen_port: 8080,
            remote_host: '127.0.0.1', remote_port: 80 })}>
          新建转发
        </Button>
      )}
    </div>
  );
}
