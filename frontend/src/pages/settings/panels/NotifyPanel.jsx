import React from 'react';
import { Button, Input, Select, Switch, Tooltip } from 'antd';
import { BellOutlined, DeleteOutlined } from '@ant-design/icons';
import { WEBHOOK_TYPES } from '../settingsMeta.js';
import { Field, FieldSwitch, GroupHead, PanelHead } from '../fields.jsx';

export default function NotifyPanel({ notify, setNotify }) {
  return (
    <div className="set-panel card">
      <PanelHead icon={<BellOutlined />} color="ico-orange" title="通知渠道" desc="桌面提醒弹窗与 Webhook 推送" />
      <div className="set-grid">
        <Field label="桌面提醒弹窗" hint="待办到点、开发日志、监控异常时在桌面右上角弹出提醒卡片，10 秒自动消失，点击可跳到对应页面（默认开启）" wide>
          <FieldSwitch checked={notify.desktop_popup !== false} onChange={(v) => setNotify({ desktop_popup: v })} />
        </Field>
        <div className="set-field wide">
          <div className="sf-note">
            待办的到点提醒走以上渠道：重复任务（每天 / 每周 / 工作日 / 每月）完成时自动滚动到下一次；待办本身的增删改在「待办」页面完成。
          </div>
        </div>

        <GroupHead title="Webhook" desc="支持钉钉 / 飞书 / 企业微信 / Discord / Slack" />
        <div className="set-field wide">
          <div className="webhook-list">
            {(notify.webhooks ?? []).map((w, idx) => (
              <div key={idx} className="webhook-row">
                <Select
                  value={w.type}
                  style={{ width: 120, flex: 'none' }}
                  options={WEBHOOK_TYPES}
                  onChange={(v) => setNotify({ webhooks: notify.webhooks.map((x, i) => i === idx ? { ...x, type: v } : x) })}
                />
                <Input
                  style={{ flex: 1, minWidth: 180 }}
                  placeholder="Webhook 地址"
                  value={w.url}
                  onChange={(e) => setNotify({ webhooks: notify.webhooks.map((x, i) => i === idx ? { ...x, url: e.target.value } : x) })}
                />
                <Switch size="small" checked={w.enabled !== false}
                  onChange={(v) => setNotify({ webhooks: notify.webhooks.map((x, i) => i === idx ? { ...x, enabled: v } : x) })} />
                <Tooltip title="删除">
                  <Button type="text" size="small" danger icon={<DeleteOutlined />}
                    aria-label="删除 Webhook"
                    onClick={() => setNotify({ webhooks: notify.webhooks.filter((_, i) => i !== idx) })} />
                </Tooltip>
              </div>
            ))}
            <Button size="small" onClick={() => setNotify({ webhooks: [...(notify.webhooks ?? []), { type: 'generic', url: '', enabled: true }] })}>
              ＋ 添加 Webhook
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}
