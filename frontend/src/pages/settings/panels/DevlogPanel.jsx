import React from 'react';
import { Button, Input, Space, TimePicker } from 'antd';
import dayjs from 'dayjs';
import { BookOutlined } from '@ant-design/icons';
import { Field, FieldSwitch, PanelHead } from '../fields.jsx';

export default function DevlogPanel({ devlog, setDevlog }) {
  return (
    <div className="set-panel card">
      <PanelHead icon={<BookOutlined />} color="ico-green" title="开发日志" desc="按天成文的长篇日志，与日报的短记录分开存放" />
      <div className="set-grid">
        <Field label="到点提醒" hint="到点检查当天日志，没写就发一条提醒（走「通知渠道」里的配置）">
          <Space size={10} wrap>
            <FieldSwitch checked={devlog.enabled !== false} onChange={(v) => setDevlog({ enabled: v })} />
            <TimePicker
              allowClear={false}
              format="HH:mm:ss"
              value={dayjs(devlog.time || '18:00:00', 'HH:mm:ss')}
              onChange={(v) => v && setDevlog({ time: v.format('HH:mm:ss') })}
            />
          </Space>
        </Field>
        <Field label="自动写草稿" hint="提醒时若当天为空，先用当日记录生成一版再提醒你">
          <FieldSwitch checked={!!devlog.auto_generate} onChange={(v) => setDevlog({ auto_generate: v })} />
        </Field>
        <Field
          label="AI 总结模板"
          hint={`留空即用默认模板。占位符：${(devlog.placeholders || []).map((p) => `${p.key}（${p.desc}）`).join(' · ')}`}
          wide
        >
          <div className="devlog-tpl">
            <Input.TextArea
              rows={5}
              className="tpl-textarea"
              value={devlog.prompt ?? ''}
              placeholder={devlog.default_prompt ?? ''}
              onChange={(e) => setDevlog({ prompt: e.target.value })}
            />
            <Space size={8} wrap>
              <Button size="small" disabled={!devlog.prompt} onClick={() => setDevlog({ prompt: '' })}>
                清空回落默认
              </Button>
              <Button size="small" onClick={() => setDevlog({ prompt: devlog.default_prompt || '' })}>
                把默认模板填入编辑
              </Button>
            </Space>
            <div className="devlog-hard">
              <span className="dh-label">固定追加的硬约束（不可改）</span>
              {devlog.hard_rule}
            </div>
          </div>
        </Field>
      </div>
    </div>
  );
}
