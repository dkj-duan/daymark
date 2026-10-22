import React from 'react';
import { TimePicker } from 'antd';
import dayjs from 'dayjs';
import { CalendarOutlined } from '@ant-design/icons';
import { PanelHead, PresetChips, SettingRow, SettingRows } from '../fields.jsx';
import { TIME_PRESETS } from '../reportPresets.js';

/** 日报：只负责「每天几点汇总入库」，正文结构固定。 */
export default function DailyPanel({ report, setReport }) {
  return (
    <div className="set-panel card">
      <PanelHead
        icon={<CalendarOutlined />}
        color="ico-blue"
        title="日报"
        desc="每天到点把当天记录汇总入库 · 正文结构固定"
      />
      <SettingRows>
        <SettingRow label="生成" hint="汇总工作记录、Git 提交与完成待办">
          <span className="sf-unit">每天</span>
          <TimePicker
            className="w-time"
            allowClear={false}
            format="HH:mm"
            value={dayjs(report.daily_time || '22:00', 'HH:mm')}
            onChange={(v) => v && setReport({ daily_time: v.format('HH:mm') })}
          />
          <span className="sf-unit">生成</span>
          <PresetChips
            items={TIME_PRESETS}
            activeKey={report.daily_time || '22:00'}
            onPick={(t) => setReport({ daily_time: t.value })}
          />
        </SettingRow>
        <SettingRow label="入库结构" hint="AI 不改写日报；长文用开发日志，周期总结用报告">
          <div className="set-readonly">
            今日工作 · 代码提交 · 完成待办 · 服务运行情况
          </div>
        </SettingRow>
      </SettingRows>
    </div>
  );
}
