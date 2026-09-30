import React from 'react';
import { Input, Select, Space } from 'antd';
import { FileTextOutlined } from '@ant-design/icons';
import { WEEKDAY_OPTIONS } from '../settingsMeta.js';
import {
  FieldSwitch, GroupHead, PanelHead, PresetChips, SettingRow, SettingRows, TemplateBlock,
} from '../fields.jsx';
import { TIME_PRESETS, WEEKLY_TEMPLATES } from '../reportPresets.js';

/** 周报：定时生成 + 周总结模板。 */
export default function WeeklyPanel({ report, setReport, tpl, setTpl }) {
  return (
    <div className="set-panel card">
      <PanelHead
        icon={<FileTextOutlined />}
        color="ico-purple"
        title="周报"
        desc="一周的总结 · 按项目归纳 · 可定时生成与套模板"
      />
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

      <GroupHead title="周报模板" desc="{{range}} 周期 · {{overview}} 概览 · {{work}} 本周工作 · {{todos}} 待办 · {{monitor}} 监控" />
      <div className="set-grid set-grid-stack">
        <TemplateBlock
          title="选择并编辑"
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
    </div>
  );
}
