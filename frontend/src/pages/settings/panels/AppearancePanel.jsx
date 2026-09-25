import React from 'react';
import { BulbOutlined } from '@ant-design/icons';
import { Field, FieldSwitch, PanelHead } from '../fields.jsx';

export default function AppearancePanel({ themeMode, onToggleTheme, autostart, set }) {
  return (
    <div className="set-panel card">
      <PanelHead icon={<BulbOutlined />} color="ico-blue" title="外观与启动" desc="界面主题与系统自启行为" />
      <div className="set-grid">
        <Field label="黑夜模式" hint="深色界面；也可在顶栏灯泡按钮一键切换">
          <FieldSwitch
            checked={themeMode === 'dark'}
            onChange={(v) => onToggleTheme?.(v === true ? 'dark' : 'light')}
            note={themeMode === 'dark' ? '当前：黑夜' : '当前：纯白浅色'}
          />
        </Field>
        <Field label="开机自启动" hint="登录 Windows 后自动启动并打开项目主窗口" wide>
          <FieldSwitch
            checked={!!autostart?.enabled}
            disabled={autostart?.supported === false}
            onChange={(v) => set({ autostart: { ...(autostart ?? {}), enabled: v } })}
            note={autostart?.supported === false ? '仅 Windows 支持' : '推荐开启，开机即可进入工作台'}
          />
        </Field>
      </div>
    </div>
  );
}
