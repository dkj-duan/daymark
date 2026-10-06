import React, { useEffect, useState } from 'react';
import { App as AntApp, Button, Input, InputNumber, Popconfirm, Tag } from 'antd';
import { DeleteOutlined, EditOutlined, PlusOutlined } from '@ant-design/icons';
import { api } from '../api.js';

/* 端口转发卡（坞「转发」页签）：配置挂主机（host_key），启停作用于当前会话。
   本地 127.0.0.1:listen_port → 远端 remote_host:remote_port 的 SSH 隧道。 */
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
      const d = await api('POST', '/api/ssh/forward/save', { ...form, host_key: hostKey });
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

  return (
    <div className="ssh-fwd-card">
      <div className="fwd-list">
        {rows.map((r) => {
          const on = !!running[r.id];
          const err = running[r.id]?.error;
          return (
            <div key={r.id} className={`fwd-row${err ? ' err' : ''}`}>
              <span className={`dot${on ? ' on' : ''}`} />
              <div className="t">
                <b>{r.name}</b>
                <span>127.0.0.1:{r.listen_port} → {r.remote_host}:{r.remote_port}</span>
              </div>
              {err ? <Tag color="red">{err}</Tag> : <Tag>{on ? '运行中' : '已停止'}</Tag>}
              <Button size="small" disabled={!live} onClick={() => toggle(r)}>
                {on ? '停止' : '启动'}
              </Button>
              <Button size="small" type="text" icon={<EditOutlined />}
                onClick={() => setForm({ id: r.id, name: r.name, listen_port: r.listen_port,
                  remote_host: r.remote_host, remote_port: r.remote_port })} />
              <Popconfirm title="删除该转发配置？" okText="删除" cancelText="取消"
                okButtonProps={{ danger: true }} onConfirm={() => del(r.id)}>
                <Button size="small" type="text" danger icon={<DeleteOutlined />} />
              </Popconfirm>
            </div>
          );
        })}
        {!rows.length && <div className="fwd-empty">还没有转发配置</div>}
      </div>

      {form ? (
        <div className="ssh-form">
          <div className="ssh-form-item">
            <label>名称</label>
            <Input placeholder="如：本地数据库" value={form.name}
              onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))} />
          </div>
          <div className="ssh-form-item">
            <label>转发方向（本机端口 → 远端服务）</label>
            <div className="fwd-direction">
              <InputNumber placeholder="本地" min={1} max={65535}
                value={form.listen_port}
                onChange={(v) => setForm((f) => ({ ...f, listen_port: v || 1 }))} />
              <span className="fwd-arrow">→</span>
              <Input placeholder="远端地址" value={form.remote_host}
                onChange={(e) => setForm((f) => ({ ...f, remote_host: e.target.value }))} />
              <InputNumber placeholder="端口" min={1} max={65535}
                value={form.remote_port}
                onChange={(v) => setForm((f) => ({ ...f, remote_port: v || 1 }))} />
            </div>
            <span className="fwd-hint">连接 127.0.0.1:{form.listen_port || '…'} 即等于访问远端服务</span>
          </div>
          <div className="fwd-actions">
            <Button type="primary" onClick={save}>保存</Button>
            <Button type="text" onClick={() => setForm(null)}>取消</Button>
          </div>
        </div>
      ) : (
        <Button block type="dashed" icon={<PlusOutlined />}
          disabled={!live}
          title={live ? '' : '连接服务器后可新建转发'}
          onClick={() => setForm({ name: '', listen_port: 8080, remote_host: '127.0.0.1', remote_port: 80 })}>
          新建转发
        </Button>
      )}
    </div>
  );
}
