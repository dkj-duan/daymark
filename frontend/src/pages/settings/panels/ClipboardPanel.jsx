import React from 'react';
import { SnippetsOutlined } from '@ant-design/icons';
import { FieldSwitch, PanelHead, PresetNumber, SettingRow, SettingRows } from '../fields.jsx';

export default function ClipboardPanel({ clip, setClip }) {
  return (
    <div className="set-panel card">
      <PanelHead icon={<SnippetsOutlined />} color="ico-blue" title="剪贴板历史" desc="自动记录复制过的内容（热键见「全局热键」）" />
      <SettingRows>
        <SettingRow label="监听剪贴板">
          <FieldSwitch
            checked={clip.enabled !== false}
            onChange={(v) => setClip({ enabled: v })}
            note="文件与视频只记录路径，不复制内容；复制的内容（含密码）保留 7 天，注意隐私"
          />
        </SettingRow>
        <SettingRow label="历史保留" hint="超过天数的非置顶记录连同图片副本自动清理">
          <PresetNumber value={clip.keep_days ?? 7} min={1} max={90} suffix="天"
            options={[1, 3, 7, 14, 30, 60, 90].map((days) => ({
              value: days, label: `${days} 天`,
            }))}
            onChange={(value) => setClip({ keep_days: value })} />
        </SettingRow>
        <SettingRow label="浏览器模式">
          <div className="sf-note">
            置顶的条目不会被自动清理；清空历史请在「剪贴板」页面右上角操作
          </div>
        </SettingRow>
      </SettingRows>
    </div>
  );
}
