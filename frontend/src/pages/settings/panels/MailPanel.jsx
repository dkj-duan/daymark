import React, { useState } from 'react';
import { AutoComplete, Button, Input, Segmented, Switch } from 'antd';
import { MailOutlined } from '@ant-design/icons';
import { PanelHead, PresetNumber, SettingRow, SettingRows } from '../fields.jsx';

const SMTP_PRESETS = [
  { value: 'smtp.qq.com', label: 'QQ 邮箱 · SSL 465', port: 465, ssl: true },
  { value: 'smtp.163.com', label: '网易 163 · SSL 465', port: 465, ssl: true },
  { value: 'smtp.126.com', label: '网易 126 · SSL 465', port: 465, ssl: true },
  { value: 'smtp.gmail.com', label: 'Gmail · STARTTLS 587', port: 587, ssl: false },
  { value: 'smtp.office365.com', label: 'Microsoft 365 · STARTTLS 587', port: 587, ssl: false },
];

export default function MailPanel({ mail, setMail, mailPass, passClear, onPassChange, onPassClear }) {
  const [editing, setEditing] = useState(() => !mail.host && !mail.user && !mail.to);
  return (
    <div className="set-panel card">
      <PanelHead icon={<MailOutlined />} color="ico-orange" title="邮件（SMTP）" desc="异常告警与日报/周报推送共用这一套配置" />
      <SettingRows>
        <SettingRow label="启用邮件">
          <Switch checked={!!mail.enabled} onChange={(v) => setMail({ enabled: v })} />
        </SettingRow>
        {editing && <div className="settings-edit-actions">
          <span>邮件服务器与收件人配置</span>
          <Button size="small" onClick={() => setEditing(false)}>完成</Button>
        </div>}
        {editing ? (
          <>
            <SettingRow label="SMTP 服务器" hint="选择常用邮箱会自动填入服务器、端口和加密方式">
              <AutoComplete
                className="w-lg"
                options={SMTP_PRESETS.map(({ value, label }) => ({ value, label }))}
                placeholder="选择服务商或输入服务器地址"
                value={mail.host ?? ''}
                onChange={(value) => setMail({ host: value })}
                onSelect={(value) => {
                  const preset = SMTP_PRESETS.find((item) => item.value === value);
                  if (preset) setMail({ host: preset.value, port: preset.port, ssl: preset.ssl });
                }}
              />
            </SettingRow>
            <SettingRow label="端口">
              <PresetNumber value={mail.port ?? 465} min={1} max={65535}
                options={[25, 465, 587, 2525].map((port) => ({ value: port, label: String(port) }))}
                onChange={(value) => setMail({ port: value })} />
            </SettingRow>
            <SettingRow label="连接加密" hint="选择常用方式会同步切换默认端口">
              <Segmented
                value={(mail.ssl ?? Number(mail.port ?? 465) === 465) ? 'ssl' : 'starttls'}
                options={[{ label: 'SSL · 465', value: 'ssl' }, { label: 'STARTTLS · 587', value: 'starttls' }]}
                onChange={(value) => setMail({ ssl: value === 'ssl', port: value === 'ssl' ? 465 : 587 })}
              />
            </SettingRow>
            <SettingRow label="账号">
              <Input placeholder="例如 user@example.com" value={mail.user}
                onChange={(e) => setMail({ user: e.target.value })} />
            </SettingRow>
            <SettingRow
              label="密码"
              hint={passClear ? '保存后将清除已存密码；输入新密码即撤销'
                : mail.has_password ? '已保存，留空不修改；「清除」删除已存密码'
                : '仅保存在本机'}
            >
              <div className="llm-inline">
                <Input.Password
                  className="llm-inline-main"
                  placeholder={mail.has_password ? '留空则不改' : '请输入密码或授权码'}
                  value={mailPass}
                  onChange={(e) => onPassChange(e.target.value)}
                />
                {(mail.has_password || passClear) && (
                  <Button size="small" danger disabled={passClear} onClick={onPassClear}>
                    {passClear ? '已标记清除' : '清除'}
                  </Button>
                )}
              </div>
            </SettingRow>
            <SettingRow label="收件人" hint="多个地址用逗号分隔">
              <Input placeholder="例如 a@x.com, b@x.com" value={mail.to}
                onChange={(e) => setMail({ to: e.target.value })} />
            </SettingRow>
          </>
        ) : (
          <SettingRow label="邮件配置">
            <div className="settings-config-summary">
              <div><span>服务器</span><b>{mail.host || '未设置'}</b></div>
              <div><span>账号</span><b>{mail.user || '未设置'}</b></div>
              <div><span>端口 / 加密</span><b>{mail.port || 465} · {(mail.ssl ?? Number(mail.port ?? 465) === 465) ? 'SSL' : 'STARTTLS'}</b></div>
              <div><span>密码</span><b>{mail.has_password ? '已配置 · 已脱敏' : '未配置'}</b></div>
              <div><span>收件人</span><b>{mail.to || '未设置'}</b></div>
              <Button size="small" onClick={() => setEditing(true)}>编辑邮件配置</Button>
            </div>
          </SettingRow>
        )}
      </SettingRows>
    </div>
  );
}
