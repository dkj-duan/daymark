import React from 'react';
import { Button, Input, Select, Switch } from 'antd';
import { BellOutlined, DeleteOutlined } from '@ant-design/icons';
import { WEBHOOK_TYPES } from '../settingsMeta.js';
import { GroupHead, FieldSwitch, PanelHead, SettingRow, SettingRows } from '../fields.jsx';

export default function NotifyPanel({ notify, setNotify }) {
  return (
    <div className="set-panel card">
      <PanelHead icon={<BellOutlined />} color="ico-orange" title="通知渠道" desc="桌面提醒弹窗与 Webhook 推送" />
      <SettingRows>
        <SettingRow label="桌面提醒弹窗" hint="待办到点、开发日志、监控异常时在桌面右上角弹出提醒卡片，10 秒自动消失，点击可跳到对应页面（默认开启）">
          <FieldSwitch
            checked={notify.desktop_popup !== false}
            onChange={(v) => setNotify({ desktop_popup: v })}
            note="待办的到点提醒走以上渠道：重复任务（每天 / 每周 / 工作日 / 每月）完成时自动滚动到下一次；待办本身的增删改在「待办」页面完成"
          />
        </SettingRow>
      </SettingRows>

      <GroupHead title="Webhook" desc="支持钉钉 / 飞书 / 企业微信 / Discord / Slack" />
      <div className="set-grid set-grid-stack">
        <div className="webhook-list">
          {(notify.webhooks ?? []).map((w, idx) => (
            <div key={idx} className="webhook-row">
              <Select
                value={w.type}
                options={WEBHOOK_TYPES}
                onChange={(v) => setNotify({ webhooks: notify.webhooks.map((x, i) => i === idx ? { ...x, type: v } : x) })}
              />
              <Input
                placeholder="请输入 Webhook 地址"
                value={w.url}
                onChange={(e) => setNotify({ webhooks: notify.webhooks.map((x, i) => i === idx ? { ...x, url: e.target.value } : x) })}
              />
              <Switch checked={w.enabled !== false}
                onChange={(v) => setNotify({ webhooks: notify.webhooks.map((x, i) => i === idx ? { ...x, enabled: v } : x) })} />
              <Button type="text" size="small" danger icon={<DeleteOutlined />}
                title="删除"
                aria-label="删除 Webhook"
                onClick={() => setNotify({ webhooks: notify.webhooks.filter((_, i) => i !== idx) })} />
            </div>
          ))}
          <Button size="small" onClick={() => setNotify({ webhooks: [...(notify.webhooks ?? []), { type: 'generic', url: '', enabled: true }] })}>
            ＋ 添加 Webhook
          </Button>
        </div>
      </div>
    </div>
  );
}
