import React from 'react';
import { Button, TimePicker } from 'antd';
import { BookOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import {
  FieldSwitch, PanelHead, SettingTile, SettingsSection, TemplateBlock,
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

      <SettingsSection title="每日提醒" description="提醒经由通知渠道发送；自动草稿只使用下方模板，不调用模型">
        <SettingTile label="提醒时间" description="当天还没写开发日志时提醒">
          <FieldSwitch checked={devlog.enabled !== false}
                       onChange={(v) => setDevlog({ enabled: v })} />
          <TimePicker
            className="w-time"
            allowClear={false}
            format="HH:mm:ss"
            value={dayjs(devlog.time || '18:00:00', 'HH:mm:ss')}
            onChange={(v) => v && setDevlog({ time: v.format('HH:mm:ss') })}
          />
        </SettingTile>
        <SettingTile label="自动草稿" description="提醒时若当天为空，先按草稿骨架生成一版">
          <FieldSwitch checked={!!devlog.auto_generate}
                       onChange={(v) => setDevlog({ auto_generate: v })} />
        </SettingTile>
      </SettingsSection>
      <SettingsSection title="草稿模板" description="模板只负责章节骨架，可选择预设后再编辑" >
        <div className="settings-tile wide">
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
      </SettingsSection>

    </div>
  );
}
