import React, { useEffect, useState } from 'react';
import { App as AntApp, Button, Input, InputNumber, Modal, Popconfirm, Space, Tag } from 'antd';
import { DeleteOutlined, EditOutlined, PlusOutlined } from '@ant-design/icons';
import { api } from '../api.js';

/* 端口转发管理：配置挂主机（host_key），启停作用于当前会话。 */
export default function SshForwardModal({ open, onClose, hostKey, sessionId, live }) {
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

  useEffect(() => { if (open) load(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [open, hostKey]);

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
    <Modal title="端口转发" open={open} onCancel={onClose} footer={null} width={560}>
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
        <Space direction="vertical" style={{ width: '100%' }} size={8}>
          <Input placeholder="名称（如：本地库）" value={form.name}
            onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))} />
          <Space.Compact style={{ width: '100%' }}>
            <InputNumber placeholder="本地端口" min={1} max={65535} style={{ width: '30%' }}
              value={form.listen_port}
              onChange={(v) => setForm((f) => ({ ...f, listen_port: v || 1 }))} />
            <Input placeholder="远端地址（如 127.0.0.1）" value={form.remote_host}
              onChange={(e) => setForm((f) => ({ ...f, remote_host: e.target.value }))} />
            <InputNumber placeholder="远端端口" min={1} max={65535} style={{ width: '30%' }}
              value={form.remote_port}
              onChange={(v) => setForm((f) => ({ ...f, remote_port: v || 1 }))} />
          </Space.Compact>
          <Space>
            <Button size="small" type="primary" onClick={save}>保存</Button>
            <Button size="small" onClick={() => setForm(null)}>取消</Button>
          </Space>
        </Space>
      ) : (
        <Button block type="dashed" icon={<PlusOutlined />}
          onClick={() => setForm({ name: '', listen_port: 8080, remote_host: '127.0.0.1', remote_port: 80 })}>
          新建转发
        </Button>
      )}
    </Modal>
  );
}
