import React, { useState } from 'react';
import { AutoComplete, Button, Input, Segmented, Select, TimePicker } from 'antd';
import { FundProjectionScreenOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { WEEKDAY_OPTIONS } from '../settingsMeta.js';
import {
  FieldSwitch, GroupHead, PanelHead, SettingRow, SettingRows, TemplateBlock,
} from '../fields.jsx';
import {
  ANNUAL_TEMPLATES, MONTHLY_TEMPLATES, QUARTERLY_TEMPLATES,
  REPORT_FOCUS_PRESETS, WEEKLY_TEMPLATES,
} from '../reportPresets.js';
import { REPORT_EXAMPLE_PRESETS } from '../reportExamplePresets.js';

const ROLE_SUGGESTIONS = ['软件工程师', '后端工程师', '前端工程师', '全栈工程师', '产品经理', '设计师', '运维工程师'];
const AUDIENCE_SUGGESTIONS = ['直属领导', '技术负责人', '项目团队', '产品与研发团队', '自己复盘'];

const KINDS = [
  {
    key: 'weekly', label: '周报', fixed: '每周',
    hint: '所选星期生成上一完整周（周一～周日）；错过会补跑',
    defaultTime: '18:00',
  },
  {
    key: 'monthly', label: '月报', fixed: '每月 1 日',
    hint: '次月 1 日生成上一自然月；错过会补跑',
    defaultTime: '09:00',
  },
  {
    key: 'quarterly', label: '季报', fixed: '每季首日',
    hint: '下季度首日生成上一自然季；错过会补跑',
    defaultTime: '09:00',
  },
  {
    key: 'annual', label: '年报', fixed: '每年 1 月 1 日',
    hint: '次年 1 月 1 日生成上一自然年；错过会补跑',
    defaultTime: '09:00',
  },
];

const TEMPLATE_PRESETS = {
  weekly: WEEKLY_TEMPLATES,
  monthly: MONTHLY_TEMPLATES,
  quarterly: QUARTERLY_TEMPLATES,
  annual: ANNUAL_TEMPLATES,
};

export default function ReportsPanel({ report, setReport, connections }) {
  const [kind, setKind] = useState('weekly');
  const row = KINDS.find((k) => k.key === kind) || KINDS[0];
  const tplKey = `${kind}_template`;
  const enabledKey = `${kind}_enabled`;
  const timeKey = `${kind}_time`;
  const byKind = report.llm_by_kind || {};
  const kindCfg = byKind[kind] || {};
  const legacy = report.llm || {};
  const aiEnabled = 'enabled' in kindCfg ? !!kindCfg.enabled : !!legacy.enabled;
  const setKindCfg = (patch) => setReport({
    llm_by_kind: {
      ...byKind,
      [kind]: { ...(byKind[kind] || {}), ...patch },
    },
  });
  const tplPresets = TEMPLATE_PRESETS[kind] || [];

  return (
    <div className="set-panel card ai-panel">
      <PanelHead
        icon={<FundProjectionScreenOutlined />}
        color="ico-purple"
        title="周期报告"
        desc="周报 / 月报 / 季报 / 年报各自独立：自动生成、模板、AI 要求互不影响"
      />

      <div className="reports-settings-switch">
        <Segmented
          value={kind}
          onChange={setKind}
          options={KINDS.map((k) => ({ value: k.key, label: k.label }))}
        />
        <span className="reports-settings-hint">下面的配置只作用于{row.label}</span>
      </div>

      <GroupHead title="自动生成" desc="邮件推送与 SMTP 是四类共用的；其它配置按类型独立" />
      <SettingRows>
        <SettingRow label="生成" hint={row.hint}>
          <FieldSwitch checked={report[enabledKey] !== false}
                       onChange={(v) => setReport({ [enabledKey]: v })} />
          <span className="sf-unit">{row.fixed}</span>
          {kind === 'weekly' && (
            <Select
              className="w-num"
              value={report.weekly_day ?? 5}
              options={WEEKDAY_OPTIONS}
              onChange={(v) => setReport({ weekly_day: v })}
            />
          )}
          <TimePicker
            className="w-time"
            allowClear={false}
            format="HH:mm"
            value={dayjs(report[timeKey] || row.defaultTime, 'HH:mm')}
            onChange={(v) => v && setReport({ [timeKey]: v.format('HH:mm') })}
          />
        </SettingRow>
        <SettingRow label="邮件推送" hint="生成后自动发送；SMTP 在「邮件」设置">
          <FieldSwitch checked={!!report.email_enabled}
                       onChange={(v) => setReport({ email_enabled: v })} />
        </SettingRow>
      </SettingRows>

      <GroupHead title="报告模板" desc={`只作用于${row.label}；留空则用内置模板`} />
      <div className="set-grid set-grid-stack">
        <TemplateBlock
          title="模板正文"
          hint="AI 只改文字，不会改变这里的章节骨架"
          items={tplPresets}
          onPick={(p) => setReport({ [tplKey]: p.body })}
          value={report[tplKey] ?? ''}
          onChange={(v) => setReport({ [tplKey]: v })}
          rows={8}
          placeholder={tplPresets[0]?.body || ''}
          actions={(
            <>
              <Button size="small"
                      onClick={() => setReport({ [tplKey]: tplPresets[0]?.body || '' })}>
                恢复默认
              </Button>
              <Button size="small" danger onClick={() => setReport({ [tplKey]: '' })}>
                清空
              </Button>
            </>
          )}
        />
      </div>

      <GroupHead title="AI 生成要求" desc={`只影响${row.label}；连接、提示词、样例都可以和别的报告不同`} />
      <SettingRows>
        <SettingRow label="启用 AI" hint="关掉只出模板；调用失败自动回落模板">
          <FieldSwitch checked={aiEnabled} onChange={(v) => setKindCfg({ enabled: v })} />
        </SettingRow>
        <SettingRow label="使用连接" hint="留空 = 跟随「AI 设置」里的默认连接">
          <Select
            allowClear
            className="w-lg"
            value={kindCfg.connection_id || undefined}
            placeholder="跟随默认（AI 设置）"
            options={(connections || []).map((c) => ({
              value: c.id,
              label: `${c.name || c.provider}${c.model ? ` · ${c.model}` : ''}${c.has_key || (c.api_key || '').trim() ? '' : '（未配 Key）'}`,
            }))}
            onChange={(v) => setKindCfg({ connection_id: v || '' })}
          />
        </SettingRow>
        <SettingRow label="模型覆盖" hint="留空则用连接自带模型；只影响当前类型">
          <Input
            className="w-lg"
            placeholder="留空则用连接自带模型"
            value={kindCfg.model ?? ''}
            maxLength={100}
            onChange={(e) => setKindCfg({ model: e.target.value })}
          />
        </SettingRow>
      </SettingRows>

      <div className="set-grid set-grid-stack">
        <TemplateBlock
          title="附加写作要求"
          hint="追加到当前类型的系统提示词；内置要求仍然生效"
          items={REPORT_FOCUS_PRESETS[kind]}
          onPick={(p) => setKindCfg({ system_extra: p.body })}
          value={kindCfg.system_extra ?? ''}
          onChange={(v) => setKindCfg({ system_extra: v })}
          rows={4}
          maxLength={2000}
          placeholder="例如：突出本周期成果与风险，不要按天罗列"
          actions={(
            <Button size="small" danger onClick={() => setKindCfg({ system_extra: '' })}>
              清空
            </Button>
          )}
        />
      </div>

      <GroupHead title="文风与参考样例" desc="高级选项；只作用于当前类型" />
      <SettingRows>
        <SettingRow label="角色">
          <AutoComplete className="w-lg" options={ROLE_SUGGESTIONS.map((value) => ({ value }))}
                 placeholder="选择或输入角色" maxLength={80}
                 value={kindCfg.persona_role ?? ''}
                 onChange={(value) => setKindCfg({ persona_role: value })} />
        </SettingRow>
        <SettingRow label="汇报对象">
          <AutoComplete className="w-lg" options={AUDIENCE_SUGGESTIONS.map((value) => ({ value }))}
                 placeholder="选择或输入汇报对象" maxLength={80}
                 value={kindCfg.persona_audience ?? ''}
                 onChange={(value) => setKindCfg({ persona_audience: value })} />
        </SettingRow>
        <SettingRow label="文风">
          <Input placeholder="例如 结论先行、少形容词、每条带结果" maxLength={200}
                 value={kindCfg.persona_style ?? ''}
                 onChange={(e) => setKindCfg({ persona_style: e.target.value })} />
        </SettingRow>
        <SettingRow label="分段润色" hint="按 ## 分块润色；单段失败保留原文">
          <FieldSwitch checked={!!kindCfg.segmented}
                       onChange={(v) => setKindCfg({ segmented: v })} />
        </SettingRow>
      </SettingRows>
      <div className="set-grid set-grid-stack">
        <TemplateBlock
          title="参考样例"
          hint={`留空则使用内置${row.label}样例；填写后只学结构与语气`}
          items={REPORT_EXAMPLE_PRESETS[kind]}
          onPick={(p) => setKindCfg({ examples: p.body })}
          value={kindCfg.examples ?? ''}
          onChange={(v) => setKindCfg({ examples: v })}
          rows={7}
          maxLength={8000}
          placeholder={`留空则使用内置${row.label}样例`}
          actions={(
            <Button size="small" danger onClick={() => setKindCfg({ examples: '' })}>
              清空
            </Button>
          )}
        />
      </div>

      <div className="set-note reports-settings-note">
        自动报告只包含工作项目 + 未归属项目的手动记录；个人项目需要在报告页手动生成时勾选。
      </div>
    </div>
  );
}
