import React from 'react';
import { Button, Input, InputNumber, Switch } from 'antd';
import { MailOutlined } from '@ant-design/icons';
import { PanelHead, SettingRow, SettingRows } from '../fields.jsx';

export default function MailPanel({ mail, setMail, mailPass, passClear, onPassChange, onPassClear }) {
  return (
    <div className="set-panel card">
      <PanelHead icon={<MailOutlined />} color="ico-orange" title="邮件（SMTP）" desc="异常告警与日报/周报推送共用这一套配置" />
      <SettingRows>
        <SettingRow label="启用邮件">
          <Switch checked={!!mail.enabled} onChange={(v) => setMail({ enabled: v })} />
        </SettingRow>
        <SettingRow label="SMTP 服务器">
          <Input placeholder="例如 smtp.example.com" value={mail.host} onChange={(e) => setMail({ host: e.target.value })} />
        </SettingRow>
        <SettingRow label="端口">
          <InputNumber className="w-num" min={1} max={65535} placeholder="例如 465"
                       value={mail.port ?? 465} onChange={(v) => setMail({ port: v })} />
        </SettingRow>
        <SettingRow label="账号">
          <Input placeholder="例如 user@example.com" value={mail.user} onChange={(e) => setMail({ user: e.target.value })} />
        </SettingRow>
        {/* 密码走掩码三态（与 LLM Key / GitHub Token 同一约定）：留空不改、
            「清除」删除已存、填了覆盖——没有「清除」通道时旧密码永远删不掉 */}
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
          <Input placeholder="例如 a@x.com, b@x.com" value={mail.to} onChange={(e) => setMail({ to: e.target.value })} />
        </SettingRow>
      </SettingRows>
    </div>
  );
}
