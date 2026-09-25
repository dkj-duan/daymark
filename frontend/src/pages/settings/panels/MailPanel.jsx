import React from 'react';
import { Input, InputNumber } from 'antd';
import { MailOutlined } from '@ant-design/icons';
import { Field, FieldSwitch, PanelHead } from '../fields.jsx';

export default function MailPanel({ mail, setMail, mailPass, setMailPass }) {
  return (
    <div className="set-panel card">
      <PanelHead icon={<MailOutlined />} color="ico-orange" title="邮件（SMTP）" desc="异常告警与日报/周报推送共用这一套配置" />
      <div className="set-grid">
        <Field label="启用邮件" wide>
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
}
