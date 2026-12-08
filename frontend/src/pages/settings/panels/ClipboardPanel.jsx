import React from 'react';
import { SnippetsOutlined } from '@ant-design/icons';
import { FieldSwitch, PanelHead, PresetNumber, SettingTile, SettingsSection } from '../fields.jsx';

export default function ClipboardPanel({ clip, setClip }) {
  return (
    <div className="set-panel card">
      <PanelHead icon={<SnippetsOutlined />} color="ico-blue" title="剪贴板历史" desc="自动记录复制过的内容（热键见「全局热键」）" />
      <SettingsSection title="剪贴板采集" description="只保存本机历史；文件和视频仅记录路径">
        <SettingTile label="监听剪贴板" description="开启后自动记录复制的文本和图片">
          <FieldSwitch checked={clip.enabled !== false} onChange={(v) => setClip({ enabled: v })} />
        </SettingTile>
        <SettingTile label="历史保留" description="置顶内容不受自动清理影响">
          <PresetNumber value={clip.keep_days ?? 7} min={1} max={90} suffix="天"
            options={[1, 3, 7, 14, 30, 60, 90].map((days) => ({
              value: days, label: `${days} 天`,
            }))}
            onChange={(value) => setClip({ keep_days: value })} />
        </SettingTile>
        <SettingTile label="隐私提示" description="复制内容可能包含密码或隐私信息；需要清空时请到剪贴板页面操作" wide>
          <span className="settings-inline-note">历史按保留期限自动清理，置顶条目除外。</span>
        </SettingTile>
      </SettingsSection>
    </div>
  );
}
