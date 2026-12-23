import React, { useEffect, useState } from 'react';
import { App as AntApp, Button, Input, Select, Switch } from 'antd';
import { BellOutlined, DeleteOutlined, SendOutlined } from '@ant-design/icons';
import { WEBHOOK_TYPES } from '../settingsMeta.js';
import { FieldSwitch, PanelHead, SettingTile, SettingsSection } from '../fields.jsx';
import { api } from '../../../lib/api.js';

const CHANNEL_LABELS = { popup: '桌面弹窗', toast: '系统通知', email: '邮件' };

function channelLabel(name) {
  const raw = String(name || '');
  const m = /^webhook\((.+)\)$/.exec(raw);
  if (m) {
    const type = WEBHOOK_TYPES.find((t) => t.value === m[1])?.label || m[1];
    return `Webhook · ${type}`;
  }
  return CHANNEL_LABELS[raw] || raw;
}

export default function NotifyPanel({ notify, setNotify, mailPass, passClear }) {
  const { message } = AntApp.useApp();
  const [testing, setTesting] = useState(false);
  const [testResults, setTestResults] = useState(null);
  const [editingWebhook, setEditingWebhook] = useState(null);
  const webhooks = notify.webhooks ?? [];

  // 渠道一改动，旧结果就不再代表当前配置——直接收起，别留着误导
  useEffect(() => { setTestResults(null); }, [notify]);

  const patchWebhook = (index, patch) => setNotify({
    webhooks: webhooks.map((item, itemIndex) => itemIndex === index
      ? { ...item, ...patch } : item),
  });

  const removeWebhook = (index) => {
    setNotify({ webhooks: webhooks.filter((_, itemIndex) => itemIndex !== index) });
    setEditingWebhook((active) => active === index ? null : active > index ? active - 1 : active);
  };

  /** 测试用页面草稿，而不是已存配置：用户填完 SMTP 往往先点测试，
      走旧配置会得到「明明配了却发不出去」的假故障。 */
  const buildTestDraft = () => {
    const email = { ...(notify.email || {}) };
    delete email.has_password;
    if (mailPass) email.password = mailPass;
    else if (passClear) email.password = null;   // null = 草稿里已清除，不沿用旧密码
    return {
      desktop_popup: notify.desktop_popup !== false,
      toast: notify.toast !== false,
      webhooks: (notify.webhooks || []).map(({ type, url, enabled }) => ({ type, url, enabled })),
      email,
    };
  };

  const runTest = async () => {
    setTesting(true);
    setTestResults(null);
    try {
      const r = await api('POST', '/api/notify/test', { notify: buildTestDraft() });
      const list = Array.isArray(r.results)
        ? r.results.map(([name, res]) => ({ name, res: String(res ?? '') }))
        : [];
      setTestResults(list);
      if (!list.length) {
        message.warning('没有已启用的通知渠道：请开启桌面提醒弹窗，或配置 Webhook / 邮件');
      } else if (list.every((x) => x.res === 'ok')) {
        message.success(`测试通知已发送：${list.map((x) => channelLabel(x.name)).join('、')}`);
      } else {
        message.warning('部分渠道发送失败，结果见下方');
      }
    } catch (e) {
      setTestResults(null);
      message.error(e.message);
    }
    setTesting(false);
  };

  return (
    <div className="set-panel card">
      <PanelHead icon={<BellOutlined />} color="ico-orange" title="通知渠道" desc="桌面提醒弹窗与 Webhook 推送" />
      <SettingsSection title="桌面提醒" description="待办、开发日志和监控异常会显示桌面提醒卡片">
        <SettingTile label="桌面弹窗" description="提醒约 10 秒后自动消失，点击可跳转到对应页面">
          <FieldSwitch
            checked={notify.desktop_popup !== false}
            onChange={(v) => setNotify({ desktop_popup: v })}
          />
        </SettingTile>
      </SettingsSection>

      <SettingsSection title="Webhook 渠道" description="支持钉钉、飞书、企业微信、Discord、Slack 与自定义地址">
        <div className="settings-tile wide">
        <div className="webhook-list">
          {webhooks.map((w, idx) => (
            editingWebhook === idx ? (
              <div key={idx} className="webhook-row">
                <Select value={w.type} options={WEBHOOK_TYPES}
                  onChange={(value) => patchWebhook(idx, { type: value })} />
                <Input placeholder="请输入 Webhook 地址" value={w.url}
                  onChange={(event) => patchWebhook(idx, { url: event.target.value })} />
                <Switch size="small" checked={w.enabled !== false}
                  onChange={(value) => patchWebhook(idx, { enabled: value })} />
                <div className="webhook-row-acts">
                  <Button onClick={() => setEditingWebhook(null)}>完成</Button>
                  <Button type="text" danger icon={<DeleteOutlined />}
                    title="删除" aria-label="删除 Webhook" onClick={() => removeWebhook(idx)} />
                </div>
              </div>
            ) : (
              <div key={idx} className="webhook-row-summary">
                <div className="webhook-summary-info">
                  <b>{channelLabel(`webhook(${w.type})`)}</b>
                  <span title={w.url}>{w.url || '尚未填写地址'}</span>
                </div>
                <Switch size="small" checked={w.enabled !== false}
                  onChange={(value) => patchWebhook(idx, { enabled: value })} />
                <Button onClick={() => setEditingWebhook(idx)}>编辑</Button>
                <Button type="text" danger icon={<DeleteOutlined />}
                  title="删除" aria-label="删除 Webhook" onClick={() => removeWebhook(idx)} />
              </div>
            )
          ))}
          <Button className="webhook-add-btn" onClick={() => {
            setNotify({ webhooks: [...webhooks, { type: 'generic', url: '', enabled: true }] });
            setEditingWebhook(webhooks.length);
          }}>
            ＋ 添加 Webhook
          </Button>
        </div>
        </div>
      </SettingsSection>

      <SettingsSection title="发送测试" description="使用当前页面草稿立即发送，无需先保存">
      <div className="notify-test settings-tile wide">
        <div className="notify-test-main">
          <div className="nt-title">发送一条测试通知</div>
          <div className="nt-desc">
            会发往已启用的桌面弹窗、Webhook 与邮件；邮件使用「邮件」页的 SMTP 配置。
            桌面弹窗会直接出现在屏幕右上角。
          </div>
          {testResults && testResults.length === 0 && (
            <div className="nt-empty">没有已启用的渠道：请开启桌面提醒弹窗，或配置 Webhook / 邮件</div>
          )}
          {testResults && testResults.length > 0 && (
            <ul className="nt-results">
              {testResults.map((r, i) => {
                const ok = r.res === 'ok';
                return (
                  <li key={`${r.name}-${i}`} className={ok ? '' : 'bad'}>
                    <span className="nt-dot" aria-hidden />
                    <b>{channelLabel(r.name)}</b>
                    <span className="nt-res">{ok ? '已送达' : r.res}</span>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
        <Button icon={<SendOutlined />} loading={testing} onClick={runTest}>
          发送测试通知
        </Button>
      </div>
      </SettingsSection>
    </div>
  );
}
