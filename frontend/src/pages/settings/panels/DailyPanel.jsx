import React from 'react';
import { TimePicker } from 'antd';
import dayjs from 'dayjs';
import { CalendarOutlined } from '@ant-design/icons';
import { PanelHead, PresetChips, SettingTile, SettingsSection } from '../fields.jsx';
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
      <SettingsSection title="自动入库" description="日报固定汇总当天内容，不调用 AI 改写">
        <SettingTile label="生成时间" description="每天在所选时间汇总工作记录并写入日报">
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
        </SettingTile>
      </SettingsSection>
      <SettingsSection title="日报内容" description="入库章节由系统固定整理，保持每天结构一致">
        <SettingTile label="汇总来源" description="不改变原始记录，生成后可在日报页面继续查看">
          <div className="settings-choice-list">
            {['今日工作', '代码提交', '完成待办', '服务运行情况'].map((item) => (
              <span key={item}>{item}</span>
            ))}
          </div>
        </SettingTile>
      </SettingsSection>
    </div>
  );
}
