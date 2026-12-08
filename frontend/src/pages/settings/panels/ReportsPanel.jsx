import React, { useState } from 'react';
import { Button, Segmented, Select, TimePicker } from 'antd';
import { FundProjectionScreenOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { WEEKDAY_OPTIONS } from '../settingsMeta.js';
import {
  FieldSwitch, GroupHead, PanelHead, SettingRow, SettingRows, TemplateBlock,
} from '../fields.jsx';
import {
  ANNUAL_TEMPLATES, MONTHLY_TEMPLATES, QUARTERLY_TEMPLATES, WEEKLY_TEMPLATES,
} from '../reportPresets.js';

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

export default function ReportsPanel({ report, setReport }) {
  const [kind, setKind] = useState('weekly');
  const row = KINDS.find((k) => k.key === kind) || KINDS[0];
  const tplKey = `${kind}_template`;
  const enabledKey = `${kind}_enabled`;
  const timeKey = `${kind}_time`;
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
          key={kind}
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

      <div className="set-note reports-settings-note">
        自动报告只包含工作项目 + 未归属项目的手动记录；个人项目需要在报告页手动生成时勾选。
      </div>
    </div>
  );
}
