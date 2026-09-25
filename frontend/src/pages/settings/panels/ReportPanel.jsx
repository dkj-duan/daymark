import React from 'react';
import { Input, Select, Space } from 'antd';
import { EditOutlined } from '@ant-design/icons';
import { WEEKDAY_OPTIONS } from '../settingsMeta.js';
import { Field, FieldSwitch, GroupHead, PanelHead } from '../fields.jsx';

export default function ReportPanel({ report, setReport, tpl, setTpl }) {
  return (
    <div className="set-panel card">
      <PanelHead icon={<EditOutlined />} color="ico-purple" title="日报 / 周报" desc="定时生成与周报模板" />
      <div className="set-grid">
        <Field label="生成日报" hint="每天到点自动汇总当日记录">
          <Space size={8} wrap>
            <span className="sf-unit">每天</span>
            <Input style={{ width: 90 }} placeholder="22:00" value={report.daily_time ?? '22:00'} onChange={(e) => setReport({ daily_time: e.target.value })} />
            <span className="sf-unit">生成</span>
          </Space>
        </Field>
        <Field label="生成周报" hint="按所选星期汇总本周记录">
          <Space size={8} wrap>
            <span className="sf-unit">每</span>
            <Select
              style={{ width: 100 }} value={report.weekly_day ?? 5}
              options={WEEKDAY_OPTIONS}
              onChange={(v) => setReport({ weekly_day: v })}
            />
            <Input style={{ width: 90 }} placeholder="18:00" value={report.weekly_time ?? '18:00'} onChange={(e) => setReport({ weekly_time: e.target.value })} />
          </Space>
        </Field>
        <Field label="邮件推送" hint="生成后自动发送（SMTP 配置见「邮件」分类）">
          <FieldSwitch checked={!!report.email_enabled} onChange={(v) => setReport({ email_enabled: v })} />
        </Field>

        <GroupHead title="周报模板" desc="留空则使用默认结构" />
        <Field
          label="模板内容"
          hint="占位符：{{range}} 周期 · {{overview}} 概览 · {{days}} 每日明细 · {{monitor}} 监控概况"
          wide
        >
          <Input.TextArea
            rows={7}
            className="tpl-textarea"
            value={tpl}
            onChange={(e) => setTpl(e.target.value)}
            placeholder={'# 工作周报 · {{range}}\n\n**概览**：{{overview}}\n\n{{days}}\n\n{{monitor}}'}
          />
        </Field>
      </div>
    </div>
  );
}
