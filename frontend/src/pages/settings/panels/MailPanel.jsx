import React, { useEffect, useState } from 'react';
import { App as AntApp, AutoComplete, Button, Input, Segmented, Switch } from 'antd';
import { MailOutlined, SendOutlined } from '@ant-design/icons';
import { api } from '../../../lib/api.js';
import { PanelHead, PresetNumber, SettingTile, SettingsSection } from '../fields.jsx';

const SMTP_PRESETS = [
  { value: 'smtp.qq.com', label: 'QQ 邮箱 · SSL 465', port: 465, ssl: true },
  { value: 'smtp.163.com', label: '网易 163 · SSL 465', port: 465, ssl: true },
  { value: 'smtp.126.com', label: '网易 126 · SSL 465', port: 465, ssl: true },
  { value: 'smtp.gmail.com', label: 'Gmail · STARTTLS 587', port: 587, ssl: false },
  { value: 'smtp.office365.com', label: 'Microsoft 365 · STARTTLS 587', port: 587, ssl: false },
];

export default function MailPanel({ mail, setMail, mailPass, passClear, onPassChange, onPassClear }) {
  const { message } = AntApp.useApp();
  const [testing, setTesting] = useState(false);
  const [testState, setTestState] = useState(null); // { ok: boolean, text: string }

  useEffect(() => {
    setTestState(null);
  }, [mail.host, mail.port, mail.ssl, mail.user, mail.to, mailPass, passClear]);

  const sendTestMail = async () => {
    if (!mail.host?.trim() || !mail.user?.trim() || !mail.to?.trim()) {
      message.warning('请先填写 SMTP 服务器、账号与收件人');
      return;
    }
    setTesting(true);
    setTestState(null);
    try {
      const email = { ...mail, enabled: true };
      delete email.has_password;
      if (mailPass) email.password = mailPass;
      else if (passClear) email.password = null;
      const r = await api('POST', '/api/notify/test', {
        notify: {
          desktop_popup: false,
          toast: false,
          webhooks: [],
          email,
        },
      });
      const hit = Array.isArray(r.results)
        ? r.results.find(([name]) => name === 'email')
        : null;
      const resText = hit ? String(hit[1] ?? '') : '';
      if (resText === 'ok') {
        setTestState({ ok: true, text: '测试邮件已发送，请查收收件箱' });
        message.success('测试邮件已发送');
      } else {
        const err = resText || '未触发邮件发送，请检查 SMTP 配置';
        setTestState({ ok: false, text: err });
        message.warning(err);
      }
    } catch (e) {
      const err = e.message || '发送测试邮件失败';
      setTestState({ ok: false, text: err });
      message.error(err);
    } finally {
      setTesting(false);
    }
  };

  return (
    <div className="set-panel card">
      <PanelHead icon={<MailOutlined />} color="ico-orange" title="邮件（SMTP）" desc="异常告警与日报/周报推送共用这一套配置" />
      <SettingsSection title="发送开关" description="异常告警与日报、周期报告共用此邮件通道">
        <SettingTile label="邮件发送" description={mail.enabled ? '邮件通道已启用' : '邮件通道已关闭'}>
          <Switch checked={!!mail.enabled} onChange={(v) => setMail({ enabled: v })} />
        </SettingTile>
      </SettingsSection>
      <SettingsSection title="SMTP 连接" description="选择常用服务商会填入服务器预设，密码通常需填写邮箱授权码">
        <SettingTile label="SMTP 服务器" description="可选预设服务商，也可直接输入自定义地址">
          <AutoComplete
            options={SMTP_PRESETS.map(({ value, label }) => ({ value, label }))}
            placeholder="选择服务商或输入服务器地址"
            value={mail.host ?? ''}
            onChange={(value) => setMail({ host: value })}
            onSelect={(value) => {
              const preset = SMTP_PRESETS.find((item) => item.value === value);
              if (preset) setMail({ host: preset.value, port: preset.port, ssl: preset.ssl });
            }}
          />
        </SettingTile>
        <SettingTile label="端口">
          <PresetNumber value={mail.port ?? 465} min={1} max={65535}
            options={[25, 465, 587, 2525].map((port) => ({ value: port, label: String(port) }))}
            onChange={(value) => setMail({ port: value })} />
        </SettingTile>
        <SettingTile label="连接加密" description="切换加密方式时会同步更新常用端口">
          <Segmented
            value={(mail.ssl ?? Number(mail.port ?? 465) === 465) ? 'ssl' : 'starttls'}
            options={[{ label: 'SSL · 465', value: 'ssl' }, { label: 'STARTTLS · 587', value: 'starttls' }]}
            onChange={(value) => setMail({ ssl: value === 'ssl', port: value === 'ssl' ? 465 : 587 })}
          />
        </SettingTile>
        <SettingTile label="账号">
          <Input placeholder="例如 user@example.com" value={mail.user}
            onChange={(e) => setMail({ user: e.target.value })} />
        </SettingTile>
        <SettingTile
          label="密码 / 授权码"
          description={passClear ? '保存后清除已存密码；输入新值即撤销'
            : mail.has_password ? '已保存，留空不修改'
            : '仅保存在本机'}
        >
          <div className="llm-inline">
            <Input.Password
              className="llm-inline-main"
              placeholder={mail.has_password ? '留空则保持已存密码' : '请输入密码或授权码'}
              value={mailPass}
              onChange={(e) => onPassChange(e.target.value)}
            />
            {(mail.has_password || passClear) && (
              <Button danger disabled={passClear} onClick={onPassClear}>
                {passClear ? '已标记清除' : '清除'}
              </Button>
            )}
          </div>
        </SettingTile>
        <SettingTile label="收件人" description="多个地址用逗号分隔">
          <Input placeholder="例如 a@x.com, b@x.com" value={mail.to}
            onChange={(e) => setMail({ to: e.target.value })} />
        </SettingTile>
      </SettingsSection>
      <SettingsSection title="连接测试" description="使用当前表单草稿直接发送测试邮件，无需先保存">
        <SettingTile label="发送测试邮件" description="仅测试邮件通道，不触发弹窗或 Webhook">
          <div className="mail-test-row">
            <Button icon={<SendOutlined />} loading={testing} onClick={sendTestMail}>
              发送测试邮件
            </Button>
            {testState && (
              <span className={`mail-test-status${testState.ok ? ' is-ok' : ' is-err'}`}>
                {testState.text}
              </span>
            )}
          </div>
        </SettingTile>
      </SettingsSection>
    </div>
  );
}
