import React from 'react';
import { Space, TimePicker } from 'antd';
import dayjs from 'dayjs';
import { BookOutlined } from '@ant-design/icons';
import {
  FieldSwitch, GroupHead, PanelHead, SettingRow, SettingRows, TemplateBlock,
} from '../fields.jsx';
import {
  DEVLOG_DRAFT_PRESETS, DEVLOG_PROMPT_PRESETS, DEVLOG_EXAMPLE_PRESETS,
} from '../reportPresets.js';

/**
 * 开发日志：提醒开关 + 三套模板（草稿骨架 / AI 成文指令 / 参考样例）
 */
export default function DevlogPanel({ devlog, setDevlog }) {
  const draftPh = (devlog.draft_placeholders || [])
    .map((p) => `${p.key}（${p.desc}）`).join(' · ')
    || '{{title}} {{今日完成}} {{进行中}} {{问题与风险}} {{明日计划}}';
  const promptPh = (devlog.placeholders || [])
    .map((p) => `${p.key}（${p.desc}）`).join(' · ')
    || '{{day}} {{weekday}} {{sections}}';

  return (
    <div className="set-panel card">
      <PanelHead
        icon={<BookOutlined />}
        color="ico-green"
        title="开发日志"
        desc="按天成文的长篇日志 · 草稿骨架与 AI 成文模板分开配置"
      />
      <SettingRows>
        <SettingRow label="到点提醒" hint="当天还没写就提醒（走「通知渠道」）">
          <Space size={10} wrap>
            <FieldSwitch checked={devlog.enabled !== false} onChange={(v) => setDevlog({ enabled: v })} />
            <TimePicker
              allowClear={false}
              format="HH:mm:ss"
              value={dayjs(devlog.time || '18:00:00', 'HH:mm:ss')}
              onChange={(v) => v && setDevlog({ time: v.format('HH:mm:ss') })}
            />
          </Space>
        </SettingRow>
        <SettingRow label="自动草稿" hint="提醒时若当天为空，先按「草稿骨架」出一版">
          <FieldSwitch checked={!!devlog.auto_generate} onChange={(v) => setDevlog({ auto_generate: v })} />
        </SettingRow>
      </SettingRows>

      <GroupHead title="一键总结草稿" desc="不调模型时的骨架；「生成草稿 / 自动写草稿」都用这套" />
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
              <button type="button" className="set-mini-btn" onClick={() => setDevlog({ draft_template: devlog.default_draft_template || '' })}>
                恢复默认
              </button>
              <button type="button" className="set-mini-btn" onClick={() => setDevlog({ draft_template: '' })}>
                清空
              </button>
            </>
          )}
        />
      </div>

      <GroupHead title="AI 成文" desc="勾选 AI 时把草稿改写成文；模型与密钥在「AI 润色」" />
      <div className="set-grid set-grid-stack">
        <TemplateBlock
          title="成文指令"
          hint={`占位符：${promptPh}`}
          items={DEVLOG_PROMPT_PRESETS}
          onPick={(p) => setDevlog({ prompt: p.body })}
          value={devlog.prompt ?? ''}
          onChange={(v) => setDevlog({ prompt: v })}
          rows={5}
          placeholder={devlog.default_prompt || ''}
          actions={(
            <>
              <button type="button" className="set-mini-btn" disabled={!devlog.prompt} onClick={() => setDevlog({ prompt: '' })}>
                清空回落默认
              </button>
              <button type="button" className="set-mini-btn" onClick={() => setDevlog({ prompt: devlog.default_prompt || '' })}>
                填入默认
              </button>
            </>
          )}
          extra={(
            <div className="devlog-hard">
              <span className="dh-label">固定硬约束（不可改）</span>
              {devlog.hard_rule}
            </div>
          )}
        />
        <TemplateBlock
          title="参考样式（few-shot）"
          hint="只学语气与归纳，不照抄事实"
          items={DEVLOG_EXAMPLE_PRESETS}
          onPick={(p) => setDevlog({ examples: p.body })}
          value={devlog.examples ?? ''}
          onChange={(v) => setDevlog({ examples: v })}
          rows={8}
          maxLength={8000}
          placeholder={DEVLOG_EXAMPLE_PRESETS[0].body}
          actions={(
            <button type="button" className="set-mini-btn" onClick={() => setDevlog({ examples: '' })}>
              清空
            </button>
          )}
        />
      </div>
    </div>
  );
}
