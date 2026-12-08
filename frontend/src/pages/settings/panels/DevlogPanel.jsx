import React from 'react';
import { Button, TimePicker } from 'antd';
import { BookOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import {
  FieldSwitch, GroupHead, PanelHead, SettingRow, SettingRows, TemplateBlock,
} from '../fields.jsx';
import { DEVLOG_DRAFT_PRESETS } from '../devlogPresets.js';

/**
 * 开发日志设置页只管提醒与草稿骨架；AI 连接、写作参数和样例在开发日志页面配置。
 * 旧库由 storage 迁移一次性补齐 devlog.llm。
 */
export default function DevlogPanel({ devlog, setDevlog }) {
  const draftPh = (devlog.draft_placeholders || [])
    .map((p) => `${p.key}（${p.desc}）`).join(' · ')
    || '{{title}} {{今日完成}} {{进行中}} {{问题与风险}} {{明日计划}}';

  return (
    <div className="set-panel card ai-panel">
      <PanelHead
        icon={<BookOutlined />}
        color="ico-green"
        title="开发日志"
        desc="按天成文的长篇日志；提醒和草稿骨架在此设置，模型与写作参数在开发日志页面配置"
      />

      <GroupHead title="提醒与草稿" desc="到点提醒走「通知渠道」；草稿骨架不调模型" />
      <SettingRows>
        <SettingRow label="到点提醒" hint="当天还没写就提醒（走「通知渠道」）">
          <FieldSwitch checked={devlog.enabled !== false}
                       onChange={(v) => setDevlog({ enabled: v })} />
          <TimePicker
            className="w-time"
            allowClear={false}
            format="HH:mm:ss"
            value={dayjs(devlog.time || '18:00:00', 'HH:mm:ss')}
            onChange={(v) => v && setDevlog({ time: v.format('HH:mm:ss') })}
          />
        </SettingRow>
        <SettingRow label="自动草稿" hint="提醒时若当天为空，先按「草稿骨架」出一版">
          <FieldSwitch checked={!!devlog.auto_generate}
                       onChange={(v) => setDevlog({ auto_generate: v })} />
        </SettingRow>
      </SettingRows>
      <div className="set-grid set-grid-stack">
        <TemplateBlock
          title="草稿骨架"
          hint={`占位符：${draftPh}`}
          items={DEVLOG_DRAFT_PRESETS}
          onPick={(p) => setDevlog({ draft_template: p.body })}
          value={devlog.draft_template ?? ''}
          onChange={(v) => setDevlog({ draft_template: v })}
          rows={7}
          placeholder={devlog.default_draft_template || DEVLOG_DRAFT_PRESETS[0].body}
          actions={(
            <>
              <Button size="small"
                      onClick={() => setDevlog({ draft_template: devlog.default_draft_template || '' })}>
                恢复默认
              </Button>
              <Button size="small" danger onClick={() => setDevlog({ draft_template: '' })}>
                清空
              </Button>
            </>
          )}
        />
      </div>

    </div>
  );
}
