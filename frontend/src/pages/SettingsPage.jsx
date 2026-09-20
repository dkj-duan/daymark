import React, { useEffect, useMemo, useState } from 'react';
import {
  App as AntApp, Button, Input, InputNumber, Modal, Select,
  Space, Switch, Tooltip,
} from 'antd';
import {
  BellOutlined, CheckSquareOutlined, DatabaseOutlined, DeleteOutlined, EditOutlined,
  FolderOpenOutlined, LockOutlined, RobotOutlined, SaveOutlined, SnippetsOutlined,
  UserOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import { PageLoading } from '../ui.jsx';
import HotkeyInput from '../HotkeyInput.jsx';

const WEBHOOK_TYPES = [
  { value: 'generic', label: '通用 JSON' },
  { value: 'dingtalk', label: '钉钉' },
  { value: 'feishu', label: '飞书' },
  { value: 'wecom', label: '企业微信' },
  { value: 'discord', label: 'Discord' },
  { value: 'slack', label: 'Slack' },
];

const WEEKDAY_OPTIONS = [
  { value: 0, label: '周一' }, { value: 1, label: '周二' }, { value: 2, label: '周三' },
  { value: 3, label: '周四' }, { value: 4, label: '周五' }, { value: 5, label: '周六' },
  { value: 6, label: '周日' },
];

const SECTIONS = [
  { key: 'basic', label: '基础设置', icon: <UserOutlined />, desc: '身份、保留策略与启动' },
  { key: 'data', label: '数据存储', icon: <DatabaseOutlined />, desc: '本地数据库位置' },
  { key: 'report', label: '日报 / 周报', icon: <EditOutlined />, desc: '热键、定时与模板' },
  { key: 'clipboard', label: '剪贴板', icon: <SnippetsOutlined />, desc: '历史监听与热键' },
  { key: 'todo', label: '待办', icon: <CheckSquareOutlined />, desc: '热键与速览小窗' },
  { key: 'llm', label: 'LLM 润色', icon: <RobotOutlined />, desc: '大模型生成与润色' },
  { key: 'notify', label: '通知', icon: <BellOutlined />, desc: '系统、Webhook 与邮件' },
  { key: 'security', label: '安全', icon: <LockOutlined />, desc: '访问密码与会话' },
];

/* 标签在上、控件在下 —— 比左标签更适合复杂表单 */
function Field({ label, hint, children, wide }) {
  return (
    <div className={`set-field${wide ? ' wide' : ''}`}>
      <div className="sf-label">{label}</div>
      {hint && <div className="sf-hint">{hint}</div>}
      <div className="sf-control">{children}</div>
    </div>
  );
}

function FieldSwitch({ checked, onChange, disabled, note }) {
  return (
    <div className="sf-switch-row">
      <Switch checked={checked} onChange={onChange} disabled={disabled} />
      {note && <span className="sf-switch-note">{note}</span>}
    </div>
  );
}

function PanelHead({ icon, color, title, desc }) {
  return (
    <div className="set-panel-head">
      <span className={`ico ${color}`}>{icon}</span>
      <div>
        <div className="set-panel-title">{title}</div>
        <div className="set-panel-desc">{desc}</div>
      </div>
    </div>
  );
}

export default function SettingsPage({ profile, onSaved, themeMode = 'light', onToggleTheme }) {
  const { message, modal } = AntApp.useApp();
  const [s, setS] = useState(null);
  const [baseline, setBaseline] = useState(null);
  const [section, setSection] = useState('basic');
  const [mailPass, setMailPass] = useState('');
  const [uiPass, setUiPass] = useState('');
  const [llmKey, setLlmKey] = useState('');
  const [llmKeyDirty, setLlmKeyDirty] = useState(false);
  const [name, setName] = useState('');
  const [tpl, setTpl] = useState('');
  const [providers, setProviders] = useState([]);
  const [testing, setTesting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [dataDir, setDataDir] = useState(null);
  const [pickTarget, setPickTarget] = useState(null);
  const [moving, setMoving] = useState(false);
  const hasPicker = typeof window !== 'undefined' && !!window.pywebview?.api?.pick_folder;

  useEffect(() => {
    api('GET', '/api/settings').then((d) => {
      setS(d);
      setName(d.profile?.name || '');
      setTpl(d.report?.weekly_template || '');
      setBaseline({
        data: JSON.stringify(d),
        name: d.profile?.name || '',
        tpl: d.report?.weekly_template || '',
      });
    }).catch((e) => message.error(e.message));
    api('GET', '/api/data-dir').then(setDataDir).catch(() => {});
    api('GET', '/api/report/llm/providers').then((d) => setProviders(d.providers)).catch(() => {});
  }, [message]);

  const dirty = useMemo(() => {
    if (!s || !baseline) return false;
    return JSON.stringify(s) !== baseline.data
      || name !== baseline.name
      || tpl !== baseline.tpl
      || !!mailPass || !!uiPass || llmKeyDirty;
  }, [s, baseline, name, tpl, mailPass, uiPass, llmKey, llmKeyDirty]);

  useEffect(() => {
    if (!dirty) return;
    const onBefore = (e) => { e.preventDefault(); e.returnValue = ''; };
    window.addEventListener('beforeunload', onBefore);
    return () => window.removeEventListener('beforeunload', onBefore);
  }, [dirty]);

  if (!s) return <PageLoading minHeight={200} />;

  const set = (patch) => setS((old) => ({ ...old, ...patch }));
  const setMail = (patch) => setS((old) => ({ ...old, notify: { ...old.notify, email: { ...old.notify.email, ...patch } } }));
  const setReport = (patch) => setS((old) => ({ ...old, report: { ...old.report, ...patch } }));
  const setLlm = (patch) => setS((old) => ({ ...old, report: { ...old.report, llm: { ...(old.report.llm ?? {}), ...patch } } }));
  const setClip = (patch) => setS((old) => ({ ...old, clipboard: { ...old.clipboard, ...patch } }));
  const setTodoCfg = (patch) => setS((old) => ({ ...old, todo: { ...old.todo, ...patch } }));
  const mail = s.notify.email ?? {};
  const report = s.report ?? {};
  const llm = report.llm ?? {};
  const clip = s.clipboard ?? {};
  const todoCfg = s.todo ?? {};

  const applyPreset = (id) => {
    const p = providers.find((x) => x.id === id);
    if (!p) { setLlm({ provider: id }); return; }
    setLlm({ provider: p.id, base_url: p.base_url, model: p.model });
    setLlmKey('');
    setLlmKeyDirty(true);
    if (p.base_url) message.info(`已填入${p.label}接口信息，请填写该厂商的 API Key`);
  };

  const testLlm = async () => {
    setTesting(true);
    try {
      const body = { base_url: llm.base_url, model: llm.model };
      if (llmKey) body.api_key = llmKey;
      const r = await api('POST', '/api/report/llm/test', body);
      if (r.ok) message.success(`连接成功 · 模型回复：${r.reply}`);
      else message.error(`连接失败：${r.error}`);
    } catch (e) { message.error(e.message); }
    setTesting(false);
  };

  const doSave = async () => {
    setSaving(true);
    try {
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
        autostart: !!s.autostart?.enabled,
        clipboard: {
          enabled: clip.enabled !== false,
          hotkey_enabled: clip.hotkey_enabled !== false,
          hotkey: clip.hotkey || 'ctrl+alt+v',
          keep_days: clip.keep_days ?? 7,
        },
        todo: {
          hotkey_enabled: todoCfg.hotkey_enabled !== false,
          hotkey: todoCfg.hotkey || 'ctrl+alt+t',
        },
        report: {
          hotkey_enabled: !!report.hotkey_enabled,
          hotkey: report.hotkey || 'ctrl+alt+d',
          daily_time: report.daily_time || '22:00',
          weekly_day: report.weekly_day ?? 5,
          weekly_time: report.weekly_time || '18:00',
          email_enabled: !!report.email_enabled,
          weekly_template: tpl,
          llm: {
            enabled: !!llm.enabled,
            provider: llm.provider || 'custom',
            base_url: llm.base_url || '', model: llm.model || '',
            ...(llmKey ? { api_key: llmKey }
              : llmKeyDirty ? { api_key: null } : {}),
          },
        },
        ...(uiPass ? { ui_password: uiPass } : {}),
      });
      message.success('设置已保存');
      setMailPass(''); setUiPass(''); setLlmKey(''); setLlmKeyDirty(false);
      const d = await api('GET', '/api/settings');
      setS(d);
      setName(d.profile?.name || '');
      setTpl(d.report?.weekly_template || '');
      setBaseline({
        data: JSON.stringify(d),
        name: d.profile?.name || '',
        tpl: d.report?.weekly_template || '',
      });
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
          content: `数据已完整保存到：${r.target}。请手动重启服务后生效（旧目录数据保留作备份）。`,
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

  const renderBasic = () => (
    <div className="set-panel card">
      <PanelHead icon={<UserOutlined />} color="ico-blue" title="基础设置" desc="身份、数据保留与开机行为" />
      <div className="set-grid">
        <Field label="用户名" hint="显示在首页问候语与侧边栏">
          <Input placeholder="怎么称呼你？" value={name} onChange={(e) => setName(e.target.value)} maxLength={30} allowClear />
        </Field>
        <Field label="心跳保留" hint="超期的监控历史会自动清理">
          <Space size={8}>
            <InputNumber min={1} max={3650} value={s.retention_days} onChange={(v) => set({ retention_days: v })} />
            <span className="sf-unit">天</span>
          </Space>
        </Field>
        <Field label="开机自启动" hint="登录 Windows 后在后台启动并隐藏到托盘" wide>
          <FieldSwitch
            checked={!!s.autostart?.enabled}
            disabled={s.autostart?.supported === false}
            onChange={(v) => set({ autostart: { ...(s.autostart ?? {}), enabled: v } })}
            note={s.autostart?.supported === false ? '仅 Windows 支持' : '推荐开启，便于持续监控与定时日报'}
          />
        </Field>
        <Field label="黑夜模式" hint="深色界面；也可在顶栏灯泡按钮一键切换" wide>
          <FieldSwitch
            checked={themeMode === 'dark'}
            onChange={(v) => onToggleTheme?.(v ? 'dark' : 'light')}
            note={themeMode === 'dark' ? '当前：黑夜' : '当前：纯白浅色'}
          />
        </Field>
      </div>
    </div>
  );

  const renderData = () => (
    <div className="set-panel card">
      <PanelHead icon={<DatabaseOutlined />} color="ico-cyan" title="数据存储" desc="日报、Git 记录与监控数据的本地位置" />
      <div className="set-grid">
        <Field label="数据文件夹" hint="SQLite 单文件，可整目录备份或迁移到其他磁盘" wide>
          <div className="path-row">
            <code className="path-code">{dataDir?.data_dir || '…'}</code>
            <Button icon={<FolderOpenOutlined />} onClick={changeFolder} loading={moving}>更换文件夹</Button>
          </div>
          <div className="sf-note">
            迁移会把全部数据完整复制到新文件夹并校验；旧目录保留作备份。桌面端校验通过后会自动重启生效。
          </div>
        </Field>
      </div>
    </div>
  );

  const renderReport = () => (
    <div className="set-panel card">
      <PanelHead icon={<EditOutlined />} color="ico-purple" title="日报 / 周报" desc="热键速记、定时生成与模板" />
      <div className="set-grid">
        <Field label="全局热键" hint="任意界面召唤速记小窗；支持组合键（Ctrl+Alt+D）、单键（F9）或双击修饰键（录制时快速按两下 Ctrl）">
          <div style={{ display: 'flex', alignItems: 'flex-start', gap: 12, flexWrap: 'wrap' }}>
            <Switch
              size="small"
              checked={report.hotkey_enabled !== false}
              onChange={(v) => setReport({ hotkey_enabled: v })}
            />
            <HotkeyInput
              value={report.hotkey ?? 'ctrl+alt+d'}
              onChange={(v) => setReport({ hotkey: v || 'ctrl+alt+d' })}
              disabled={report.hotkey_enabled === false}
              width={260}
            />
          </div>
        </Field>
        <Field label="生成日报" hint="每天到点自动汇总当日记录">
          <Space size={8} wrap>
            <span className="sf-unit">每天</span>
            <Input style={{ width: 90 }} placeholder="22:00" value={report.daily_time ?? '22:00'} onChange={(e) => setReport({ daily_time: e.target.value })} />
            <span className="sf-unit">生成</span>
          </Space>
        </Field>
        <Field label="生成周报" hint="按所选星期汇总本周记录">
          <Space size={8} wrap>
            <span className="sf-unit">每</span>
            <Select
              style={{ width: 100 }} value={report.weekly_day ?? 5}
              options={WEEKDAY_OPTIONS}
              onChange={(v) => setReport({ weekly_day: v })}
            />
            <Input style={{ width: 90 }} placeholder="18:00" value={report.weekly_time ?? '18:00'} onChange={(e) => setReport({ weekly_time: e.target.value })} />
          </Space>
        </Field>
        <Field label="邮件推送" hint="生成后自动发送（使用「通知」中的邮件配置）">
          <FieldSwitch checked={!!report.email_enabled} onChange={(v) => setReport({ email_enabled: v })} />
        </Field>
        <Field
          label="周报模板"
          hint="占位符：{{range}} 周期 · {{overview}} 概览 · {{days}} 每日明细 · {{monitor}} 监控概况；留空用默认结构"
          wide
        >
          <Input.TextArea
            rows={7}
            className="tpl-textarea"
            value={tpl}
            onChange={(e) => setTpl(e.target.value)}
            placeholder={'# 工作周报 · {{range}}\n\n**概览**：{{overview}}\n\n{{days}}\n\n{{monitor}}'}
          />
        </Field>
      </div>
    </div>
  );

  const renderClipboard = () => (
    <div className="set-panel card">
      <PanelHead icon={<SnippetsOutlined />} color="ico-blue" title="剪贴板历史" desc="自动记录复制过的内容，热键随时呼出" />
      <div className="set-grid">
        <Field label="监听剪贴板" hint="桌面模式下自动记录复制过的文字 / 图片 / 文件（仅本机存储）" wide>
          <FieldSwitch
            checked={clip.enabled !== false}
            onChange={(v) => setClip({ enabled: v })}
            note="文件与视频只记录路径，不复制内容；复制的内容（含密码）保留 7 天，注意隐私"
          />
        </Field>
        <Field label="全局热键" hint="任意界面呼出剪贴板历史小窗，点击条目复制后自动关闭；支持组合键 / 单键 / 双击修饰键（如快速按两下 Ctrl）">
          <div style={{ display: 'flex', alignItems: 'flex-start', gap: 12, flexWrap: 'wrap' }}>
            <Switch
              size="small"
              checked={clip.hotkey_enabled !== false}
              onChange={(v) => setClip({ hotkey_enabled: v })}
            />
            <HotkeyInput
              value={clip.hotkey ?? 'ctrl+alt+v'}
              onChange={(v) => setClip({ hotkey: v || 'ctrl+alt+v' })}
              disabled={clip.hotkey_enabled === false}
              width={260}
            />
          </div>
        </Field>
        <Field label="历史保留" hint="超过天数的非置顶记录连同图片副本自动清理">
          <Space size={8} wrap>
            <span className="sf-unit">保留</span>
            <InputNumber
              min={1} max={90} style={{ width: 90 }}
              value={clip.keep_days ?? 7}
              onChange={(v) => setClip({ keep_days: v })}
            />
            <span className="sf-unit">天</span>
          </Space>
        </Field>
        <Field label="提示" hint="浏览器模式不监听；历史页面仍可查看与复制" wide>
          <div className="sf-note">
            置顶的条目不会被自动清理；清空历史请在「剪贴板」页面右上角操作。
          </div>
        </Field>
      </div>
    </div>
  );

  const renderLlm = () => (
    <div className="set-panel card">
      <PanelHead icon={<RobotOutlined />} color="ico-blue" title="LLM 智能润色" desc="OpenAI 兼容协议；失败自动回落模板" />
      <div className="set-grid">
        <Field label="启用润色" hint="生成日报/周报时用大模型改写措辞">
          <Space size={12} wrap>
            <Switch checked={!!llm.enabled} onChange={(v) => setLlm({ enabled: v })} />
            <Button onClick={testLlm} loading={testing} disabled={!llm.enabled}>测试连接</Button>
          </Space>
        </Field>
        <Field label="模型厂商" hint="切换厂商会自动填入接口地址与模型名，请再填 API Key" wide>
          <Select
            style={{ width: 280, maxWidth: '100%' }} value={llm.provider || 'custom'}
            options={providers.map((p) => ({ value: p.id, label: p.label }))}
            onChange={applyPreset}
          />
        </Field>
        <Field label="接口地址" wide>
          <Input placeholder="https://api.example.com/v1" value={llm.base_url ?? ''} onChange={(e) => setLlm({ base_url: e.target.value })} />
        </Field>
        <Field label="模型名">
          <Input placeholder="模型 ID" value={llm.model ?? ''} onChange={(e) => setLlm({ model: e.target.value })} />
        </Field>
        <Field label="API Key" hint={llm.has_key ? '已保存密钥，留空表示不修改' : '密钥仅保存在本机 SQLite'} wide>
          <Input.Password
            placeholder={llm.has_key ? '已设置，留空不改' : 'sk-...'}
            value={llmKey}
            onChange={(e) => { setLlmKey(e.target.value); setLlmKeyDirty(!!e.target.value); }}
          />
        </Field>
      </div>
    </div>
  );

  const renderNotify = () => (
    <div className="set-panel card">
      <PanelHead icon={<BellOutlined />} color="ico-orange" title="通知" desc="系统通知、Webhook 与 SMTP 邮件" />
      <div className="set-grid">
        <Field label="系统通知" hint="网站异常与待办到点时弹出 Windows 系统通知（默认开启）" wide>
          <FieldSwitch checked={!!s.notify.toast} onChange={(v) => set({ notify: { ...s.notify, toast: v } })} />
        </Field>

        <Field label="Webhook" hint="支持钉钉 / 飞书 / 企业微信 / Discord / Slack" wide>
          <div className="webhook-list">
            {(s.notify.webhooks ?? []).map((w, idx) => (
              <div key={idx} className="webhook-row">
                <Select
                  value={w.type}
                  style={{ width: 120, flex: 'none' }}
                  options={WEBHOOK_TYPES}
                  onChange={(v) => set({ notify: { ...s.notify, webhooks: s.notify.webhooks.map((x, i) => i === idx ? { ...x, type: v } : x) } })}
                />
                <Input
                  style={{ flex: 1, minWidth: 180 }}
                  placeholder="Webhook 地址"
                  value={w.url}
                  onChange={(e) => set({ notify: { ...s.notify, webhooks: s.notify.webhooks.map((x, i) => i === idx ? { ...x, url: e.target.value } : x) } })}
                />
                <Switch size="small" checked={w.enabled !== false}
                  onChange={(v) => set({ notify: { ...s.notify, webhooks: s.notify.webhooks.map((x, i) => i === idx ? { ...x, enabled: v } : x) } })} />
                <Tooltip title="删除">
                  <Button type="text" size="small" danger icon={<DeleteOutlined />}
                    aria-label="删除 Webhook"
                    onClick={() => set({ notify: { ...s.notify, webhooks: s.notify.webhooks.filter((_, i) => i !== idx) } })} />
                </Tooltip>
              </div>
            ))}
            <Button size="small" onClick={() => set({ notify: { ...s.notify, webhooks: [...(s.notify.webhooks ?? []), { type: 'generic', url: '', enabled: true }] } })}>
              ＋ 添加 Webhook
            </Button>
          </div>
        </Field>

        <Field label="启用邮件" hint="告警与报告推送共用下方 SMTP 配置" wide>
          <FieldSwitch checked={!!mail.enabled} onChange={(v) => setMail({ enabled: v })} />
        </Field>
        <Field label="SMTP 服务器">
          <Input placeholder="smtp.example.com" value={mail.host} onChange={(e) => setMail({ host: e.target.value })} />
        </Field>
        <Field label="端口">
          <InputNumber min={1} max={65535} placeholder="465" value={mail.port ?? 465} onChange={(v) => setMail({ port: v })} />
        </Field>
        <Field label="账号">
          <Input placeholder="user@example.com" value={mail.user} onChange={(e) => setMail({ user: e.target.value })} />
        </Field>
        <Field label="密码 / 授权码" hint={mail.has_password ? '已保存，留空不修改' : '仅保存在本机'}>
          <Input.Password placeholder={mail.has_password ? '已设置，留空不改' : '授权码'} value={mailPass} onChange={(e) => setMailPass(e.target.value)} />
        </Field>
        <Field label="收件人" hint="多个地址用逗号分隔" wide>
          <Input placeholder="a@x.com, b@x.com" value={mail.to} onChange={(e) => setMail({ to: e.target.value })} />
        </Field>
      </div>
    </div>
  );

  const renderSecurity = () => (
    <div className="set-panel card">
      <PanelHead icon={<LockOutlined />} color="ico-red" title="安全" desc="打开面板时的访问密码" />
      <div className="set-grid">
        <Field
          label="访问密码"
          hint="PBKDF2 校验 + Cookie 会话；会话在重启服务后需要重新登录"
          wide
        >
          <Space wrap>
            <Input.Password
              style={{ width: 260, maxWidth: '100%' }}
              placeholder={s.ui_password_set ? '已设置，输入新密码修改' : '未设置'}
              value={uiPass}
              onChange={(e) => setUiPass(e.target.value)}
            />
            {s.ui_password_set && <Button danger onClick={clearPassword}>清除密码</Button>}
          </Space>
        </Field>
        <Field label="本地数据" hint="所有设置与日报均保存在本机，不会上传云端" wide>
          <div className="sf-note">邮箱授权码与 API Key 以明文存在本地 SQLite，请勿提交数据目录到公开仓库。</div>
        </Field>
      </div>
    </div>
  );

  const renderTodo = () => (
    <div className="set-panel card">
      <PanelHead icon={<CheckSquareOutlined />} color="ico-purple" title="待办事项" desc="热键呼出速览小窗，随手记录与勾选" />
      <div className="set-grid">
        <Field label="全局热键" hint="任意界面呼出待办小窗：输入回车快速记录，勾选即完成；支持组合键 / 单键 / 双击修饰键（如快速按两下 Ctrl）">
          <div style={{ display: 'flex', alignItems: 'flex-start', gap: 12, flexWrap: 'wrap' }}>
            <Switch
              size="small"
              checked={todoCfg.hotkey_enabled !== false}
              onChange={(v) => setTodoCfg({ hotkey_enabled: v })}
            />
            <HotkeyInput
              value={todoCfg.hotkey ?? 'ctrl+alt+t'}
              onChange={(v) => setTodoCfg({ hotkey: v || 'ctrl+alt+t' })}
              disabled={todoCfg.hotkey_enabled === false}
              width={260}
            />
          </div>
        </Field>
        <Field label="提示" hint="待办的完整管理在主界面「待办」页" wide>
          <div className="sf-note">
            重复任务（每天 / 每周 / 工作日 / 每月）完成时自动滚动到下一次；到提醒时间后走「通知」分区的 Windows 系统通知 / Webhook / 邮件，并出现在顶栏系统通知面板。
          </div>
        </Field>
      </div>
    </div>
  );

  const panels = {
    basic: renderBasic,
    data: renderData,
    report: renderReport,
    clipboard: renderClipboard,
    todo: renderTodo,
    llm: renderLlm,
    notify: renderNotify,
    security: renderSecurity,
  };

  return (
    <div className="settings-page">
      <div className="settings-top">
        <div>
          <div className="page-title" style={{ margin: 0 }}>设置</div>
          <div className="settings-top-sub">所有数据保存在本机，不会上传</div>
        </div>
        <div className="settings-top-actions">
          {dirty && <span className="settings-dirty">● 有未保存修改</span>}
          <Button
            type="primary"
            icon={<SaveOutlined />}
            onClick={doSave}
            loading={saving}
            disabled={!dirty && !saving}
          >
            保存设置
          </Button>
        </div>
      </div>

      <div className="settings-layout">
        <nav className="settings-nav" aria-label="设置分类">
          {SECTIONS.map((sec) => (
            <button
              key={sec.key}
              type="button"
              className={`settings-nav-item${section === sec.key ? ' active' : ''}`}
              onClick={() => setSection(sec.key)}
              aria-current={section === sec.key ? 'page' : undefined}
            >
              <span className="sni-ico">{sec.icon}</span>
              <span className="sni-text">
                <span className="sni-label">{sec.label}</span>
                <span className="sni-desc">{sec.desc}</span>
              </span>
            </button>
          ))}
        </nav>

        <div className="settings-main page-enter" key={section}>
          {panels[section]()}
        </div>
      </div>

      {dirty && (
        <div className="settings-savebar" role="region" aria-label="保存栏">
          <span className="settings-dirty">● 有未保存修改</span>
          <Button type="primary" icon={<SaveOutlined />} onClick={doSave} loading={saving}>保存设置</Button>
        </div>
      )}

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
