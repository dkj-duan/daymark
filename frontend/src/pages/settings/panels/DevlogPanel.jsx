import React from 'react';
import { Button, Input, Select, TimePicker } from 'antd';
import { BookOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import {
  FieldSwitch, GroupHead, PanelHead, SettingRow, SettingRows, TemplateBlock,
} from '../fields.jsx';
import {
  DEVLOG_DRAFT_PRESETS, DEVLOG_PROMPT_PRESETS, DEVLOG_EXAMPLE_PRESETS,
} from '../devlogPresets.js';

/**
 * 开发日志是独立场景：提醒、草稿骨架、成文指令、样例和 AI 连接都只服务日志，
 * 不再复用周期报告的 report.llm。旧库由 storage 迁移一次性补齐 devlog.llm。
 */
export default function DevlogPanel({
  devlog, setDevlog, connections, legacyLlm,
}) {
  const llm = devlog.llm || {};
  const setLlm = (patch) => setDevlog({ llm: { ...llm, ...patch } });
  const aiEnabled = 'enabled' in llm ? !!llm.enabled : !!legacyLlm?.enabled;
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
        title="开发日志"
        desc="按天成文的长篇日志；日志自己的提醒、草稿与 AI 配置，不影响周期报告"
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

      <GroupHead title="AI 成文" desc="日志独立的连接与提示词；不读写周/月/季/年报的 AI 配置" />
      <SettingRows>
        <SettingRow label="启用 AI 成文" hint="关掉只出草稿；调用失败自动回落草稿">
          <FieldSwitch checked={aiEnabled} onChange={(v) => setLlm({ enabled: v })} />
        </SettingRow>
        <SettingRow label="使用连接" hint="留空 = 跟随「AI 设置」里的默认连接">
          <Select
            allowClear
            className="w-lg"
            value={llm.connection_id || undefined}
            placeholder="跟随默认（AI 设置）"
            options={(connections || []).map((c) => ({
              value: c.id,
              label: `${c.name || c.provider}${c.model ? ` · ${c.model}` : ''}${c.has_key || (c.api_key || '').trim() ? '' : '（未配 Key）'}`,
            }))}
            onChange={(v) => setLlm({ connection_id: v || '' })}
          />
        </SettingRow>
        <SettingRow label="模型覆盖" hint="留空则用连接自带模型；只影响开发日志">
          <Input
            className="w-lg"
            placeholder="留空则用连接自带模型"
            value={llm.model ?? ''}
            maxLength={100}
            onChange={(e) => setLlm({ model: e.target.value })}
          />
        </SettingRow>
      </SettingRows>

      <GroupHead title="日志文风" desc="角色、汇报对象与附加要求只作用于开发日志" />
      <SettingRows>
        <SettingRow label="角色">
          <Input className="w-lg" placeholder="例如 后端工程师" maxLength={80}
                 value={llm.persona_role ?? ''}
                 onChange={(e) => setLlm({ persona_role: e.target.value })} />
        </SettingRow>
        <SettingRow label="汇报对象">
          <Input className="w-lg" placeholder="例如 技术负责人" maxLength={80}
                 value={llm.persona_audience ?? ''}
                 onChange={(e) => setLlm({ persona_audience: e.target.value })} />
        </SettingRow>
        <SettingRow label="文风">
          <Input placeholder="例如 简洁、第一人称、少形容词" maxLength={200}
                 value={llm.persona_style ?? ''}
                 onChange={(e) => setLlm({ persona_style: e.target.value })} />
        </SettingRow>
        <SettingRow label="附加要求">
          <Input.TextArea rows={2} className="tpl-textarea w-full" maxLength={2000}
                          placeholder="例如 风险单独成节；不要 emoji"
                          value={llm.system_extra ?? ''}
                          onChange={(e) => setLlm({ system_extra: e.target.value })} />
        </SettingRow>
      </SettingRows>

      <GroupHead title="日志模板与参考样例" desc="只作用于开发日志；留空则用内置版本" />
      <div className="set-grid set-grid-stack">
        <TemplateBlock
          title="AI 成文指令"
          hint={`占位符：${promptPh}`}
          items={DEVLOG_PROMPT_PRESETS}
          onPick={(p) => setDevlog({ prompt: p.body })}
          value={devlog.prompt ?? ''}
          onChange={(v) => setDevlog({ prompt: v })}
          rows={5}
          placeholder={devlog.default_prompt || ''}
          actions={(
            <>
              <Button size="small" danger disabled={!devlog.prompt}
                      onClick={() => setDevlog({ prompt: '' })}>
                清空
              </Button>
              <Button size="small"
                      onClick={() => setDevlog({ prompt: devlog.default_prompt || '' })}>
                恢复默认
              </Button>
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
          title="参考样例"
          hint="只学语气与归纳，不照抄事实；留空则不用样例"
          items={DEVLOG_EXAMPLE_PRESETS}
          onPick={(p) => setDevlog({ examples: p.body })}
          value={devlog.examples ?? ''}
          onChange={(v) => setDevlog({ examples: v })}
          rows={8}
          maxLength={8000}
          placeholder={DEVLOG_EXAMPLE_PRESETS[0].body}
          actions={(
            <Button size="small" danger onClick={() => setDevlog({ examples: '' })}>
              清空
            </Button>
          )}
        />
      </div>
    </div>
  );
}
