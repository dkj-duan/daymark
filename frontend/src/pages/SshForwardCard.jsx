import React, { useEffect, useState } from 'react';
import { App as AntApp, Button, Popconfirm, Tag } from 'antd';
import { DeleteOutlined, EditOutlined, PlusOutlined, SyncOutlined } from '@ant-design/icons';
import { api } from '../lib/api.js';
import SshForwardFormModal from './SshForwardFormModal.jsx';

/* 端口转发卡（坞「转发」页签）：配置挂主机（host_key），启停作用于当前会话。
   两种方向，分组展示：
   - L 本地转发（蓝）：本机 listen_port → 服务器上的 remote_host:remote_port
   - R 内网穿透（紫）：把本机 remote_host:remote_port 暴露到服务器 listen_port
     （公网可访问需服务器 sshd 开 GatewayPorts clientspecified） */

export default function SshForwardCard({ hostKey, sessionId, live }) {
  const { message, modal } = AntApp.useApp();
  const [rows, setRows] = useState([]);
  const [running, setRunning] = useState({});
  const [form, setForm] = useState(null);
  const [busyId, setBusyId] = useState(null);   // 启动/停止过渡中的转发 id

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
    setBusyId(row.id);            // 启动/停止过渡态：状态点与链路给动画
    try {
      const d = await api('POST', `/api/ssh/forward/${on ? 'stop' : 'start'}`,
        { session_id: sessionId, id: row.id });
      if (d && d.warning) {
        modal.warning({ title: '公网穿透可能没生效', content: d.warning, width: 520 });
      }
      load();
    } catch (e) { message.error(e.message); }
    finally { setBusyId(null); }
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
              const warn = !err && running[r.id]?.warning;
              const starting = busyId === r.id;
              const flow = dir === 'R'
                ? `外部 → 服务器:${r.listen_port} → 本机 ${r.remote_host}:${r.remote_port}`
                : `127.0.0.1:${r.listen_port} → ${r.remote_host}:${r.remote_port}`;
              return (
                <div key={r.id}
                  className={`fwd-row${err ? ' err' : ''}${starting ? ' starting' : on ? ' live' : ''}`}>
                  <div className="fwd-head">
                    <span className={`dot${starting ? ' starting' : on ? ' on' : ''}`} />
                    <b className="nm">{r.name}</b>
                    {err ? <Tag color="red" title={err}>{err}</Tag>
                      : warn ? <Tag color="orange" title={warn}>公网未生效</Tag>
                      : starting ? (
                        <Tag color="processing" icon={<SyncOutlined spin />}>
                          {on ? '停止中…' : '启动中…'}
                        </Tag>
                      )
                      : on ? <Tag color="success">运行中</Tag>
                      : <Tag>已停止</Tag>}
                    <Button size="small" danger={on} disabled={!live} loading={starting}
                      onClick={() => toggle(r)}>
                      {on ? '停止' : '启动'}
                    </Button>
                    <Button size="small" type="text" icon={<EditOutlined />} title="编辑"
                      onClick={() => setForm({ id: r.id, name: r.name, listen_port: r.listen_port,
                        remote_host: r.remote_host, remote_port: r.remote_port,
                        direction: r.direction || 'L', public: !!r.public })} />
                    <Popconfirm title="删除该转发配置？" okText="删除" cancelText="取消"
                      okButtonProps={{ danger: true }} onConfirm={() => del(r.id)}>
                      <Button size="small" type="text" danger icon={<DeleteOutlined />} title="删除" />
                    </Popconfirm>
                  </div>
                  <div className="fwd-flowline" title={flow}>
                    <span className="flow">{flow}</span>
                  </div>
                </div>
              );
            })}
          </div>
        ))}
      </div>

      <Button block type="dashed" icon={<PlusOutlined />}
        disabled={!live}
        title={live ? '' : '连接服务器后可新建转发'}
        onClick={() => setForm({ name: '', direction: 'L', listen_port: 8080,
          remote_host: '127.0.0.1', remote_port: 80 })}>
        新建转发
      </Button>
      <SshForwardFormModal form={form} onChange={setForm}
        onSave={save} onCancel={() => setForm(null)} />
    </div>
  );
}
