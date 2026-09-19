import React, { useEffect, useState } from 'react';
import {
  App as AntApp, Button, Input, InputNumber, Modal, Select,
  Space, Switch, Typography,
} from 'antd';
import {
  BellOutlined, DatabaseOutlined, EditOutlined, FolderOpenOutlined,
  LockOutlined, UserOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';

const WEBHOOK_TYPES = [
  { value: 'generic', label: '通用 JSON' },
  { value: 'dingtalk', label: '钉钉' },
  { value: 'feishu', label: '飞书' },
  { value: 'wecom', label: '企业微信' },
  { value: 'discord', label: 'Discord' },
  { value: 'slack', label: 'Slack' },
];

function Section({ icon, color, title, children }) {
  return (
    <div className="card set-section">
      <div className="card-head" style={{ paddingBottom: 8 }}>
        <span className="card-title"><span className={`ico ${color}`}>{icon}</span>{title}</span>
      </div>
      <div style={{ paddingTop: 6 }}>{children}</div>
    </div>
  );
}

function Row({ label, sub, children }) {
  return (
    <div className="set-row">
      <div className="sr-label">{label}{sub && <span className="sub">{sub}</span>}</div>
      <div className="sr-body">{children}</div>
    </div>
  );
}

export default function SettingsPage({ profile, onSaved }) {
  const { message, modal } = AntApp.useApp();
  const [s, setS] = useState(null);
  const [mailPass, setMailPass] = useState('');
  const [uiPass, setUiPass] = useState('');
  const [llmKey, setLlmKey] = useState('');
  const [name, setName] = useState('');
  const [saving, setSaving] = useState(false);
  const [dataDir, setDataDir] = useState(null);        // {data_dir, custom, can_restart}
  const [targetDir, setTargetDir] = useState('');      // 手动输入的目标路径（浏览器模式）
  const [moving, setMoving] = useState(false);
  const [pickTarget, setPickTarget] = useState(null);  // 浏览器模式的路径输入弹窗
  const hasPicker = typeof window !== 'undefined' && !!window.pywebview?.api?.pick_folder;

  useEffect(() => {
    api('GET', '/api/settings').then((d) => {
      setS(d);
      setName(d.profile?.name || '');
    }).catch((e) => message.error(e.message));
    api('GET', '/api/data-dir').then(setDataDir).catch(() => {});
  }, [message]);

  if (!s) return <div style={{ padding: 100, textAlign: 'center', color: '#8fa0b8' }}>加载中…</div>;

  const set = (patch) => setS((old) => ({ ...old, ...patch }));
  const setMail = (patch) => setS((old) => ({ ...old, notify: { ...old.notify, email: { ...old.notify.email, ...patch } } }));
  const setReport = (patch) => setS((old) => ({ ...old, report: { ...old.report, ...patch } }));
  const setLlm = (patch) => setS((old) => ({ ...old, report: { ...old.report, llm: { ...(old.report.llm ?? {}), ...patch } } }));
  const mail = s.notify.email ?? {};
  const report = s.report ?? {};

  const doSave = async () => {
    setSaving(true);
    try {
      const llm = report.llm ?? {};
      await api('POST', '/api/settings', {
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
        profile: { name: name.trim() },
        report: {
          hotkey_enabled: !!report.hotkey_enabled,
          hotkey: report.hotkey || 'ctrl+alt+d',
          daily_time: report.daily_time || '22:00',
          weekly_day: report.weekly_day ?? 5,
          weekly_time: report.weekly_time || '18:00',
          email_enabled: !!report.email_enabled,
          llm: {
            enabled: !!llm.enabled, base_url: llm.base_url || '', model: llm.model || '',
            ...(llmKey ? { api_key: llmKey } : {}),
          },
        },
        ...(uiPass ? { ui_password: uiPass } : {}),
      });
      message.success('设置已保存');
      setMailPass(''); setUiPass(''); setLlmKey('');
      onSaved?.();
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

  /* ---------- 数据文件夹迁移 ---------- */

  const doMove = async (target) => {
    if (!target) { message.warning('请先选择新的数据文件夹'); return; }
    setMoving(true);
    try {
      const r = await api('POST', '/api/data-dir/move', { target });
      setDataDir((d) => ({ ...d, data_dir: r.target, custom: r.target }));
      if (r.can_restart) {
        modal.success({
          title: '迁移完成',
          content: `数据已完整保存到：${r.target}（共 ${r.monitors} 个监控）。应用即将自动重启以启用新位置，请稍候…`,
          okText: '立即重启',
          onOk: () => { api('POST', '/api/app/restart', {}).catch(() => {}); },
        });
        setTimeout(() => { api('POST', '/api/app/restart', {}).catch(() => {}); }, 2500);
      } else {
        modal.success({
          title: '迁移完成',
          content: `数据已完整保存到：${r.target}。请手动重启 Vigil 服务后生效（旧目录数据保留作备份）。`,
        });
      }
    } catch (e) { message.error(e.message); }
    setMoving(false);
  };

  const pickFolder = async () => {
    try {
      const p = await window.pywebview.api.pick_folder();
      if (p) doMove(p);
    } catch { message.error('打开文件夹选择器失败'); }
  };

  const changeFolder = () => {
    if (!hasPicker) { setPickTarget(''); return; }
    pickFolder();
  };

  return (
    <div className="settings-page" style={{ margin: '0 auto' }}>
      <div className="page-title" style={{ display: 'flex', alignItems: 'center' }}>
        设置
        <span style={{ flex: 1 }} />
        <Button type="primary" onClick={doSave} loading={saving}>保存设置</Button>
      </div>

      <Section icon={<UserOutlined />} color="ico-blue" title="基础设置">
        <Row label="用户名" sub="用于首页问候语与侧边栏">
          <Input style={{ width: 240 }} placeholder="怎么称呼你？" value={name} onChange={(e) => setName(e.target.value)} maxLength={30} />
        </Row>
        <Row label="心跳保留" sub="超期的监控历史自动清理">
          <InputNumber min={1} max={3650} value={s.retention_days} onChange={(v) => set({ retention_days: v })} />
          <span style={{ color: 'var(--text3)', fontSize: 12.5 }}>天</span>
        </Row>
      </Section>

      <Section icon={<DatabaseOutlined />} color="ico-cyan" title="数据存储">
        <Row label="数据文件夹" sub="日报、Git 记录、监控数据都保存在这里">
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, width: '100%', flexWrap: 'wrap' }}>
            <code style={{
              flex: 1, minWidth: 260, background: '#f7f9fc', border: '1px solid var(--border)',
              borderRadius: 8, padding: '7px 12px', fontSize: 12, wordBreak: 'break-all',
            }}>{dataDir?.data_dir || '…'}</code>
            <Button icon={<FolderOpenOutlined />} onClick={changeFolder} loading={moving}>更换文件夹</Button>
          </div>
        </Row>
        <Row label="更换说明" sub="">
          <span style={{ fontSize: 12, color: 'var(--text3)', lineHeight: 1.7 }}>
            更换后会把全部数据<b>完整复制到新文件夹</b>并校验，不会丢失任何记录；
            旧文件夹数据保留作备份。桌面端校验通过后会自动重启生效。
          </span>
        </Row>
      </Section>

      <Section icon={<EditOutlined />} color="ico-purple" title="日报设置">
        <Row label="全局热键" sub="任意界面速记一条工作记录">
          <Switch size="small" checked={report.hotkey_enabled !== false} onChange={(v) => setReport({ hotkey_enabled: v })} />
          <Input style={{ width: 150 }} placeholder="ctrl+alt+d" value={report.hotkey ?? 'ctrl+alt+d'} onChange={(e) => setReport({ hotkey: e.target.value })} />
        </Row>
        <Row label="自动生成" sub="到点自动生成日报/周报，可自动发邮件">
          <span style={{ fontSize: 12.5, color: 'var(--text3)' }}>每天</span>
          <Input style={{ width: 90 }} placeholder="22:00" value={report.daily_time ?? '22:00'} onChange={(e) => setReport({ daily_time: e.target.value })} />
          <span style={{ fontSize: 12.5, color: 'var(--text3)' }}>生成日报；每</span>
          <Select
            style={{ width: 100 }} value={report.weekly_day ?? 5}
            options={[{ value: 0, label: '周一' }, { value: 1, label: '周二' }, { value: 2, label: '周三' },
              { value: 3, label: '周四' }, { value: 4, label: '周五' }, { value: 5, label: '周六' }, { value: 6, label: '周日' }]}
            onChange={(v) => setReport({ weekly_day: v })}
          />
          <Input style={{ width: 90 }} placeholder="18:00" value={report.weekly_time ?? '18:00'} onChange={(e) => setReport({ weekly_time: e.target.value })} />
          <span style={{ fontSize: 12.5, color: 'var(--text3)' }}>生成周报</span>
        </Row>
        <Row label="邮件推送" sub="生成后自动发送到邮箱（使用下方邮件配置）">
          <Switch checked={!!report.email_enabled} onChange={(v) => setReport({ email_enabled: v })} />
        </Row>
        <Row label="LLM 智能润色" sub="可选；OpenAI 兼容接口，失败自动回落模板">
          <Switch checked={!!(report.llm ?? {}).enabled} onChange={(v) => setLlm({ enabled: v })} />
          <Input style={{ width: 210 }} placeholder="API 地址" value={(report.llm ?? {}).base_url ?? ''} onChange={(e) => setLlm({ base_url: e.target.value })} />
          <Input style={{ width: 140 }} placeholder="模型" value={(report.llm ?? {}).model ?? ''} onChange={(e) => setLlm({ model: e.target.value })} />
          <Input.Password style={{ width: 170 }} placeholder={(report.llm ?? {}).has_key ? '已设置，留空不改' : 'API Key'} value={llmKey} onChange={(e) => setLlmKey(e.target.value)} />
        </Row>
      </Section>

      <Section icon={<BellOutlined />} color="ico-orange" title="通知">
        <Row label="系统通知">
          <Switch checked={!!s.notify.toast} onChange={(v) => set({ notify: { ...s.notify, toast: v } })} />
          <span style={{ color: 'var(--text3)', fontSize: 12.5 }}>网站异常时弹 Windows 通知</span>
        </Row>
        <Row label="Webhook" sub="钉钉 / 飞书 / 企业微信 / Discord / Slack">
          <div style={{ width: '100%' }}>
            {(s.notify.webhooks ?? []).map((w, idx) => (
              <Space key={idx} size={8} style={{ display: 'flex', marginBottom: 8 }}>
                <Select value={w.type} style={{ width: 120 }} options={WEBHOOK_TYPES}
                  onChange={(v) => set({ notify: { ...s.notify, webhooks: s.notify.webhooks.map((x, i) => i === idx ? { ...x, type: v } : x) } })} />
                <Input style={{ width: 300 }} placeholder="Webhook 地址" value={w.url}
                  onChange={(e) => set({ notify: { ...s.notify, webhooks: s.notify.webhooks.map((x, i) => i === idx ? { ...x, url: e.target.value } : x) } })} />
                <Switch size="small" checked={w.enabled !== false}
                  onChange={(v) => set({ notify: { ...s.notify, webhooks: s.notify.webhooks.map((x, i) => i === idx ? { ...x, enabled: v } : x) } })} />
                <Button type="text" size="small" icon={<LockOutlined rotate={135} />}
                  onClick={() => set({ notify: { ...s.notify, webhooks: s.notify.webhooks.filter((_, i) => i !== idx) } })} />
              </Space>
            ))}
            <Button size="small" onClick={() => set({ notify: { ...s.notify, webhooks: [...(s.notify.webhooks ?? []), { type: 'generic', url: '', enabled: true }] } })}>
              ＋ 添加 Webhook
            </Button>
          </div>
        </Row>
        <Row label="邮件通知">
          <Switch checked={!!mail.enabled} onChange={(v) => setMail({ enabled: v })} />
          <Input style={{ width: 150 }} placeholder="SMTP 服务器" value={mail.host} onChange={(e) => setMail({ host: e.target.value })} />
          <InputNumber style={{ width: 80 }} placeholder="端口" value={mail.port ?? 465} onChange={(v) => setMail({ port: v })} />
          <Input style={{ width: 150 }} placeholder="账号" value={mail.user} onChange={(e) => setMail({ user: e.target.value })} />
          <Input.Password style={{ width: 150 }} placeholder={mail.has_password ? '已设置，留空不改' : '密码/授权码'} value={mailPass} onChange={(e) => setMailPass(e.target.value)} />
          <Input style={{ width: 190 }} placeholder="收件人（逗号分隔）" value={mail.to} onChange={(e) => setMail({ to: e.target.value })} />
        </Row>
      </Section>

      <Section icon={<LockOutlined />} color="ico-red" title="安全">
        <Row label="访问密码" sub="保护本页面（PBKDF2 + Cookie 会话）">
          <Input.Password style={{ width: 240 }} placeholder={s.ui_password_set ? '已设置，输入新密码修改' : '未设置'} value={uiPass} onChange={(e) => setUiPass(e.target.value)} />
          {s.ui_password_set && <Button onClick={clearPassword}>清除密码</Button>}
        </Row>
      </Section>

      <div style={{ display: 'flex', justifyContent: 'flex-end', paddingBottom: 8 }}>
        <Space>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>所有数据保存在本机，不会上传</Typography.Text>
          <Button type="primary" onClick={doSave} loading={saving}>保存设置</Button>
        </Space>
      </div>

      {/* 浏览器模式：手动输入目标文件夹 */}
      <Modal
        open={!!pickTarget} onCancel={() => setPickTarget(null)} width={520}
        title="更换数据文件夹"
        footer={
          <Space>
            <Button onClick={() => setPickTarget(null)}>取消</Button>
            <Button type="primary" loading={moving} onClick={() => doMove(pickTarget)}>迁移并保存</Button>
          </Space>
        }
      >
        <div style={{ fontSize: 12.5, color: 'var(--text3)', marginBottom: 10 }}>
          当前运行在浏览器模式，无法打开系统文件夹选择器；请粘贴目标文件夹的完整路径。
          使用桌面端可直接选择文件夹。
        </div>
        <Input placeholder="如 D:\\VigilData" value={pickTarget} onChange={(e) => setPickTarget(e.target.value)} />
      </Modal>
    </div>
  );
}
