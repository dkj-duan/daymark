import React from 'react';
import { Input, Select, Space, TimePicker } from 'antd';
import { BookOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { WEEKDAY_OPTIONS } from '../settingsMeta.js';
import {
  FieldSwitch, GroupHead, PanelHead, PresetChips, SettingRow, SettingRows, TemplateBlock,
} from '../fields.jsx';
import {
  DEVLOG_DRAFT_PRESETS, DEVLOG_PROMPT_PRESETS, DEVLOG_EXAMPLE_PRESETS,
  PERSONA_PRESETS, EXAMPLE_PRESETS, TIME_PRESETS, WEEKLY_TEMPLATES,
} from '../reportPresets.js';

/**
 * 开发日志与周报：两个报告各自只管自己的提醒与模板，
 * 共用一套「报告 AI 成文」（连接在「AI 设置」里选，这里是提示词侧）。
 */
export default function ReportAiPanel({
  devlog, setDevlog, report, setReport, tpl, setTpl, reportLlm, setReportLlm, connections,
}) {
  const draftPh = (devlog.draft_placeholders || [])
    .map((p) => `${p.key}（${p.desc}）`).join(' · ')
    || '{{title}} {{今日完成}} {{进行中}} {{问题与风险}} {{明日计划}}';
  const promptPh = (devlog.placeholders || [])
    .map((p) => `${p.key}（${p.desc}）`).join(' · ')
    || '{{day}} {{weekday}} {{sections}}';

  return (
    <div className="set-panel card ai-panel">
      <PanelHead
        icon={<BookOutlined />}
        color="ico-green"
        title="开发日志与周报"
        desc="按天成文的长篇日志与一周总结 · 模板分开配、报告文风共用"
      />

      <GroupHead title="开发日志 · 提醒与草稿" desc="到点提醒走「通知渠道」；草稿骨架不调模型" />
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

      <GroupHead title="开发日志 · AI 成文" desc="勾选 AI 时把草稿改写成文；连接与密钥在「AI 设置」" />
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

      <GroupHead title="周报 · 生成与模板" desc="按项目归纳的一周总结；{{range}} 周期 · {{overview}} 概览 · {{work}} 本周工作 · {{todos}} 待办 · {{monitor}} 监控" />
      <SettingRows>
        <SettingRow label="生成" hint="按所选星期自动生成上一完整周（周一～周日）">
          <Space size={8} wrap>
            <span className="sf-unit">每</span>
            <Select
              style={{ width: 100 }}
              value={report.weekly_day ?? 5}
              options={WEEKDAY_OPTIONS}
              onChange={(v) => setReport({ weekly_day: v })}
            />
            <Input
              style={{ width: 96 }}
              placeholder="18:00"
              value={report.weekly_time ?? '18:00'}
              onChange={(e) => setReport({ weekly_time: e.target.value })}
            />
            <PresetChips
              items={TIME_PRESETS}
              activeKey={report.weekly_time || '18:00'}
              onPick={(t) => setReport({ weekly_time: t.value })}
            />
          </Space>
        </SettingRow>
        <SettingRow label="邮件推送" hint="生成后自动发送（SMTP 在「邮件」）">
          <FieldSwitch checked={!!report.email_enabled} onChange={(v) => setReport({ email_enabled: v })} />
        </SettingRow>
      </SettingRows>
      <div className="set-grid set-grid-stack">
        <TemplateBlock
          title="周报模板"
          hint="点选预设一键填入；清空则用内置周总结"
          items={WEEKLY_TEMPLATES}
          onPick={(t) => setTpl(t.body)}
          value={tpl}
          onChange={setTpl}
          rows={8}
          placeholder={WEEKLY_TEMPLATES[0].body}
          actions={(
            <>
              <button type="button" className="set-mini-btn" onClick={() => setTpl(WEEKLY_TEMPLATES[0].body)}>恢复默认</button>
              <button type="button" className="set-mini-btn" onClick={() => setTpl('')}>清空</button>
            </>
          )}
        />
      </div>

      <GroupHead title="报告 AI 成文" desc="开发日志与周报共用的模型调用：连接在「AI 设置」选，这里管提示词" />
      <SettingRows>
        <SettingRow label="启用 AI 成文" hint="关掉则只出模板文本；调用失败也会自动回落模板">
          <FieldSwitch checked={!!reportLlm.enabled} onChange={(v) => setReportLlm({ enabled: v })} />
        </SettingRow>
        <SettingRow label="使用连接" hint="留空 = 用「AI 设置」里的默认连接">
          <Select
            allowClear
            style={{ width: 320, maxWidth: '100%' }}
            value={reportLlm.connection_id || undefined}
            placeholder="默认连接"
            options={(connections || []).map((c) => ({
              value: c.id,
              label: `${c.name || c.provider}${c.model ? ` · ${c.model}` : ''}${c.has_key || (c.api_key || '').trim() ? '' : '（未配 Key）'}`,
            }))}
            onChange={(v) => setReportLlm({ connection_id: v || '' })}
          />
        </SettingRow>
      </SettingRows>

      <GroupHead title="文风画像" desc="写进 system；先选模板再微调更有效" />
      <SettingRows>
        <SettingRow label="快速套用" hint="点选会覆盖下面三项">
          <PresetChips items={PERSONA_PRESETS} onPick={(p) => setReportLlm({ ...p.patch })} />
        </SettingRow>
        <SettingRow label="角色">
          <Input
            style={{ maxWidth: 320 }}
            placeholder="后端工程师"
            maxLength={80}
            value={reportLlm.persona_role ?? ''}
            onChange={(e) => setReportLlm({ persona_role: e.target.value })}
          />
        </SettingRow>
        <SettingRow label="汇报对象">
          <Input
            style={{ maxWidth: 320 }}
            placeholder="技术负责人"
            maxLength={80}
            value={reportLlm.persona_audience ?? ''}
            onChange={(e) => setReportLlm({ persona_audience: e.target.value })}
          />
        </SettingRow>
        <SettingRow label="文风">
          <Input
            style={{ maxWidth: 480 }}
            placeholder="简报体：结论先行，少形容词，每条带结果"
            maxLength={200}
            value={reportLlm.persona_style ?? ''}
            onChange={(e) => setReportLlm({ persona_style: e.target.value })}
          />
        </SettingRow>
        <SettingRow label="附加要求" hint="追加到 system，硬约束之前">
          <Input.TextArea
            style={{ maxWidth: 560 }}
            rows={2}
            className="tpl-textarea"
            maxLength={2000}
            value={reportLlm.system_extra ?? ''}
            onChange={(e) => setReportLlm({ system_extra: e.target.value })}
            placeholder="例如：风险单独成节；不要 emoji"
          />
        </SettingRow>
        <SettingRow label="分段润色" hint="周报按 ## 分块，单段失败保留原文">
          <FieldSwitch checked={!!reportLlm.segmented}
                       onChange={(v) => setReportLlm({ segmented: v })} />
        </SettingRow>
      </SettingRows>

      <GroupHead title="周报 few-shot" desc="只对周报润色；开发日志样例在上面「AI 成文」" />
      <div className="set-grid set-grid-stack">
        <TemplateBlock
          title="参考样例"
          hint="留空则用内置「周总结」范例"
          items={EXAMPLE_PRESETS}
          onPick={(p) => setReportLlm({ examples: p.body })}
          value={reportLlm.examples ?? ''}
          onChange={(v) => setReportLlm({ examples: v })}
          rows={7}
          maxLength={8000}
          placeholder={EXAMPLE_PRESETS[0].body}
          actions={(
            <button type="button" className="set-mini-btn" onClick={() => setReportLlm({ examples: '' })}>
              清空
            </button>
          )}
        />
      </div>
    </div>
  );
}
