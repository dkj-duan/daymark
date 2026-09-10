import React, { useEffect, useState } from 'react';
import { Modal, Switch, Input, InputNumber, Select, Button, Space, Divider, Typography, App as AntApp } from 'antd';
import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import { api } from './api.js';

const WEBHOOK_TYPES = [
  { value: 'generic', label: '通用 JSON' },
  { value: 'dingtalk', label: '钉钉' },
  { value: 'feishu', label: '飞书' },
  { value: 'wecom', label: '企业微信' },
  { value: 'discord', label: 'Discord' },
  { value: 'slack', label: 'Slack' },
];

export default function SettingsModal({ open, onClose }) {
  const { message } = AntApp.useApp();
  const [s, setS] = useState(null);
  const [mailPass, setMailPass] = useState('');
  const [uiPass, setUiPass] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!open) return;
    setMailPass('');
    setUiPass('');
    api('GET', '/api/settings').then(setS).catch((e) => message.error(e.message));
  }, [open, message]);

  if (!s) return <Modal open={open} onCancel={onClose} footer={null} title="设置"><div style={{ padding: 40, textAlign: 'center', color: '#8fa0b8' }}>加载中…</div></Modal>;

  const set = (patch) => setS((old) => ({ ...old, ...patch }));
  const setMail = (patch) => setS((old) => ({ ...old, notify: { ...old.notify, email: { ...old.notify.email, ...patch } } }));
  const mail = s.notify.email ?? {};

  const doSave = async () => {
    setSaving(true);
    try {
      const body = {
        notify: {
          toast: s.notify.toast,
          webhooks: s.notify.webhooks,
          email: {
            enabled: mail.enabled, host: mail.host, port: mail.port, ssl: mail.ssl,
            user: mail.user, from: mail.from, to: mail.to,
            ...(mailPass ? { password: mailPass } : {}),
          },
        },
        retention_days: s.retention_days,
        ...(uiPass ? { ui_password: uiPass } : {}),
      };
      await api('POST', '/api/settings', body);
      message.success('设置已保存' + (uiPass ? '，下次访问需要输入新密码' : ''));
      onClose();
    } catch (e) { message.error(e.message); }
    setSaving(false);
  };

  const clearPassword = async () => {
    try {
      await api('POST', '/api/settings', { ui_password: null });
      message.success('已清除访问密码');
      setS((old) => ({ ...old, ui_password_set: false }));
    } catch (e) { message.error(e.message); }
  };

  const testNotify = async () => {
    try {
      const r = await api('POST', '/api/notify/test', {});
      const parts = (r.results || []).map(([name, res]) => `${name}: ${res}`);
      if (!parts.length) { message.warning('没有启用任何通知渠道'); return; }
      const allOk = r.results.every(([, res]) => res === 'ok');
      (allOk ? message.success : message.error)(parts.join('；'));
    } catch (e) { message.error(e.message); }
  };

  return (
    <Modal
      open={open}
      title="设置"
      onCancel={onClose}
      width={620}
      footer={
        <Space>
          <Button onClick={onClose}>取消</Button>
          <Button type="primary" onClick={doSave} loading={saving}>保存</Button>
        </Space>
      }
    >
      <Space direction="vertical" size={4} style={{ width: '100%' }}>
        <Typography.Title level={5} style={{ marginTop: 8 }}>通知渠道</Typography.Title>
        <Space size={12}>
          <Space size={8}>
            <Switch checked={!!s.notify.toast} onChange={(v) => set({ notify: { ...s.notify, toast: v } })} />
            <span>Windows 系统通知（Toast）</span>
          </Space>
          <Button size="small" onClick={testNotify}>发送测试通知</Button>
        </Space>

        <Divider plain orientation="left" style={{ margin: '14px 0 8px' }}>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>Webhook</Typography.Text>
        </Divider>
        {(s.notify.webhooks ?? []).map((w, idx) => (
          <Space key={idx} size={8} style={{ display: 'flex', marginBottom: 8 }}>
            <Select
              value={w.type}
              style={{ width: 120 }}
              options={WEBHOOK_TYPES}
              onChange={(v) => set({ notify: { ...s.notify, webhooks: s.notify.webhooks.map((x, i) => i === idx ? { ...x, type: v } : x) } })}
            />
            <Input
              style={{ flex: 1 }}
              placeholder="Webhook 地址"
              value={w.url}
              onChange={(e) => set({ notify: { ...s.notify, webhooks: s.notify.webhooks.map((x, i) => i === idx ? { ...x, url: e.target.value } : x) } })}
            />
            <Switch
              size="small"
              checked={w.enabled !== false}
              onChange={(v) => set({ notify: { ...s.notify, webhooks: s.notify.webhooks.map((x, i) => i === idx ? { ...x, enabled: v } : x) } })}
            />
            <Button
              type="text" size="small" icon={<DeleteOutlined />}
              onClick={() => set({ notify: { ...s.notify, webhooks: s.notify.webhooks.filter((_, i) => i !== idx) } })}
            />
          </Space>
        ))}
        <Button
          size="small" icon={<PlusOutlined />}
          onClick={() => set({ notify: { ...s.notify, webhooks: [...(s.notify.webhooks ?? []), { type: 'generic', url: '', enabled: true }] } })}
        >
          添加 Webhook
        </Button>

        <Divider plain orientation="left" style={{ margin: '14px 0 8px' }}>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>邮件</Typography.Text>
        </Divider>
        <Space size={8} style={{ marginBottom: 8 }}>
          <Switch checked={!!mail.enabled} onChange={(v) => setMail({ enabled: v })} />
          <span>启用邮件通知</span>
        </Space>
        <Space wrap size={8}>
          <Input style={{ width: 180 }} placeholder="SMTP 服务器" value={mail.host} onChange={(e) => setMail({ host: e.target.value })} />
          <InputNumber style={{ width: 90 }} placeholder="端口" value={mail.port ?? 465} onChange={(v) => setMail({ port: v })} />
          <Input style={{ width: 160 }} placeholder="账号" value={mail.user} onChange={(e) => setMail({ user: e.target.value })} />
          <Input.Password
            style={{ width: 160 }} placeholder={mail.has_password ? '已设置，留空不改' : '密码/授权码'}
            value={mailPass} onChange={(e) => setMailPass(e.target.value)}
          />
          <Input style={{ width: 180 }} placeholder="发件人" value={mail.from} onChange={(e) => setMail({ from: e.target.value })} />
          <Input style={{ width: 220 }} placeholder="收件人（逗号分隔）" value={mail.to} onChange={(e) => setMail({ to: e.target.value })} />
        </Space>

        <Divider plain orientation="left" style={{ margin: '14px 0 8px' }}>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>数据</Typography.Text>
        </Divider>
        <Space size={8}>
          <span>心跳保留</span>
          <InputNumber min={1} max={3650} value={s.retention_days} onChange={(v) => set({ retention_days: v })} />
          <span>天</span>
        </Space>

        <Divider plain orientation="left" style={{ margin: '14px 0 8px' }}>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>访问密码（保护本页面，状态页不受影响）</Typography.Text>
        </Divider>
        <Space size={8}>
          <Input.Password
            style={{ width: 240 }}
            placeholder={s.ui_password_set ? '已设置，输入新密码修改' : '未设置'}
            value={uiPass} onChange={(e) => setUiPass(e.target.value)}
          />
          {s.ui_password_set && <Button onClick={clearPassword}>清除密码</Button>}
        </Space>
      </Space>
    </Modal>
  );
}
