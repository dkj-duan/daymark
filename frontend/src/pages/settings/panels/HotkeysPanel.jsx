import React from 'react';
import { ThunderboltOutlined } from '@ant-design/icons';
import { HotkeyRow, PanelHead } from '../fields.jsx';

export default function HotkeysPanel({ appCfg, report, clip, todoCfg, recordCfg, hotkeySaving, applyHotkeyChange }) {
  return (
    <div className="set-panel card">
      <PanelHead icon={<ThunderboltOutlined />} color="ico-green" title="全局热键" desc="任意界面唤起主面板、命令面板与各功能小窗" />
      <div className="set-grid">
        <div className="set-field wide">
          <div className="hotkey-list">
            <HotkeyRow
              label="呼出主面板"
              hint="任意界面显示/置顶日迹主窗口（默认 Ctrl+Alt+H）"
              enabled={appCfg.hotkey_enabled}
              combo={appCfg.hotkey}
              defaultCombo="ctrl+alt+h"
              busy={hotkeySaving}
              onEnabled={(v) => applyHotkeyChange('app', { hotkey_enabled: v })}
              onCombo={(v) => applyHotkeyChange('app', { hotkey: v })}
            />
            <HotkeyRow
              label="命令面板"
              hint="搜索待办/日报/剪贴板并快速跳转（默认 Ctrl+K，窗口内与全局均生效）"
              enabled={appCfg.palette_hotkey_enabled !== false}
              combo={appCfg.palette_hotkey || 'ctrl+k'}
              defaultCombo="ctrl+k"
              busy={hotkeySaving}
              onEnabled={(v) => applyHotkeyChange('app', { palette_hotkey_enabled: v })}
              onCombo={(v) => applyHotkeyChange('app', { palette_hotkey: v })}
            />
            <HotkeyRow
              label="日报速记"
              hint="召唤速记小窗，随手记录今天做了什么"
              enabled={report.hotkey_enabled}
              combo={report.hotkey}
              defaultCombo="ctrl+alt+d"
              busy={hotkeySaving}
              onEnabled={(v) => applyHotkeyChange('report', { hotkey_enabled: v })}
              onCombo={(v) => applyHotkeyChange('report', { hotkey: v })}
            />
            <HotkeyRow
              label="剪贴板历史"
              hint="呼出剪贴板小窗，点击条目即复制"
              enabled={clip.hotkey_enabled}
              combo={clip.hotkey}
              defaultCombo="ctrl+alt+v"
              busy={hotkeySaving}
              onEnabled={(v) => applyHotkeyChange('clipboard', { hotkey_enabled: v })}
              onCombo={(v) => applyHotkeyChange('clipboard', { hotkey: v })}
            />
            <HotkeyRow
              label="自由截图"
              hint="全屏框选截图，可钉到桌面或识别文字（默认 Ctrl+Shift+S）"
              enabled={appCfg.snip_hotkey_enabled !== false}
              combo={appCfg.snip_hotkey || 'ctrl+shift+s'}
              defaultCombo="ctrl+shift+s"
              busy={hotkeySaving}
              onEnabled={(v) => applyHotkeyChange('app', { snip_hotkey_enabled: v })}
              onCombo={(v) => applyHotkeyChange('app', { snip_hotkey: v })}
            />
            <HotkeyRow
              label="屏幕录制"
              hint="按上次参数开始录制；录制中再按即停止保存（默认 Ctrl+Alt+R）"
              enabled={recordCfg?.record_hotkey_enabled !== false}
              combo={recordCfg?.record_hotkey || 'ctrl+alt+r'}
              defaultCombo="ctrl+alt+r"
              busy={hotkeySaving}
              onEnabled={(v) => applyHotkeyChange('record', { record_hotkey_enabled: v })}
              onCombo={(v) => applyHotkeyChange('record', { record_hotkey: v })}
            />
            <HotkeyRow
              label="今日待办"
              hint="呼出待办小窗，快速记录与勾选"
              enabled={todoCfg.hotkey_enabled}
              combo={todoCfg.hotkey}
              defaultCombo="ctrl+alt+t"
              busy={hotkeySaving}
              onEnabled={(v) => applyHotkeyChange('todo', { hotkey_enabled: v })}
              onCombo={(v) => applyHotkeyChange('todo', { hotkey: v })}
            />
          </div>
          <div className="sf-note">
            支持组合键 / 单键 / 双击修饰键。改动后立即保存并生效，无需点击「保存设置」，重启桌面端也会保留；小窗需在桌面端运行。
          </div>
        </div>
      </div>
    </div>
  );
}
