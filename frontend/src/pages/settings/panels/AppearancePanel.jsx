import React from 'react';
import { Switch } from 'antd';
import { BulbOutlined } from '@ant-design/icons';
import { PanelHead, SettingTile, SettingsSection } from '../fields.jsx';

export default function AppearancePanel({ themeMode, onToggleTheme, autostart, set }) {
  return (
    <div className="set-panel card">
      <PanelHead icon={<BulbOutlined />} color="ico-blue" title="外观与启动" desc="界面主题与系统自启行为" />
      <SettingsSection title="界面与启动" description="选择适合当前环境的显示方式，并管理 Windows 登录启动行为">
        <SettingTile label="颜色模式" description={themeMode === 'dark' ? '当前使用深色界面' : '当前使用浅色界面'}>
          <Switch
            checked={themeMode === 'dark'}
            onChange={(v) => onToggleTheme?.(v === true ? 'dark' : 'light')}
          />
          <span className="sf-unit">{themeMode === 'dark' ? '深色' : '浅色'}</span>
          <span className="settings-instant-pill">即改即生效</span>
        </SettingTile>
        <SettingTile label="开机自启动" description={autostart?.supported === false
          ? '此启动方式仅在 Windows 桌面端可用' : '开启后登录 Windows 时自动启动日迹'}>
          <Switch
            checked={!!autostart?.enabled}
            disabled={autostart?.supported === false}
            onChange={(v) => set({ autostart: { ...(autostart ?? {}), enabled: v } })}
          />
        </SettingTile>
      </SettingsSection>
    </div>
  );
}
