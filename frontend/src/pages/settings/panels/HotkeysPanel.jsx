import React, { useEffect, useState } from 'react';
import { Switch, Tag } from 'antd';
import { ThunderboltOutlined } from '@ant-design/icons';
import { api } from '../../../lib/api.js';
import { HotkeyRow, PanelHead, SettingsSection } from '../fields.jsx';

/* 热键实际注册状态：注册失败的会自动重试，这里只负责把现状亮出来 */
function useHotkeyStatus() {
  const [status, setStatus] = useState(null);
  useEffect(() => {
    let alive = true;
    const load = () => api('GET', '/api/hotkeys/status')
      .then((d) => { if (alive) setStatus(d.hotkeys || []); })
      .catch(() => {});
    load();
    const t = setInterval(load, 10000);
    return () => { alive = false; clearInterval(t); };
  }, []);
  return status;
}

function HotkeyStatusBar({ hotkeys }) {
  if (!hotkeys || !hotkeys.length) return null;   // 浏览器模式：没有全局热键
  const active = hotkeys.filter((h) => h.enabled);
  if (!active.length) return null;
  const retrying = active.filter((h) => !h.registered);
  if (!retrying.length) {
    return (
      <div className="hk-status ok">
        <Tag color="green" style={{ margin: 0 }}>全部已注册</Tag>
        <span className="hk-status-text">{active.length} 个热键均在监听</span>
      </div>
    );
  }
  return (
    <div className="hk-status warn">
      <Tag color="orange" style={{ margin: 0 }}>注册中</Tag>
      <span className="hk-status-text">
        {retrying.map((h) => `${h.label}（${h.combo}）`).join('、')} 正在自动重试——常见于重装或升级后旧进程尚未退出，稍候即可恢复；长时间未恢复说明组合键被其他软件占用，换一个组合保存。
      </span>
    </div>
  );
}

export default function HotkeysPanel({ appCfg, report, clip, todoCfg, recordCfg, sshCfg = {}, ipCfg = {}, filesCfg = {}, hotkeySaving, applyHotkeyChange }) {
  const hotkeys = useHotkeyStatus();
  return (
    <div className="set-panel card">
      <PanelHead icon={<ThunderboltOutlined />} color="ico-green" title="全局热键" desc="任意界面唤起主面板、命令面板与各功能小窗" />
      <div className="set-grid set-grid-stack hotkey-settings-content">
        <HotkeyStatusBar hotkeys={hotkeys} />
        <SettingsSection title="应用与记录" description="主窗口、命令搜索、速记与剪贴板入口">
        <div className="settings-tile wide hotkey-list">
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
            label="全局启动器"
            hint="uTools 式：搜应用 / 笔记 / 待办 / 剪贴板，回车直接速记一句话（默认 Ctrl+Alt+D）"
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
        </div>
        </SettingsSection>
        <SettingsSection title="截图与录制" description="快速采集当前屏幕内容">
        <div className="settings-tile wide hotkey-list">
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
        </div>
        </SettingsSection>
        <SettingsSection title="快捷工具窗" description="待办、SSH、IP 与文件工具；小窗热键需要桌面端运行">
        <div className="settings-tile wide hotkey-list">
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
          <HotkeyRow
            label="SSH 终端"
            hint="呼出 SSH 快捷终端小窗；再次按下隐藏（会话保活，默认 Ctrl+Alt+S）"
            enabled={sshCfg.quick_hotkey_enabled !== false}
            combo={sshCfg.quick_hotkey || 'ctrl+alt+s'}
            defaultCombo="ctrl+alt+s"
            busy={hotkeySaving}
            onEnabled={(v) => applyHotkeyChange('ssh', { quick_hotkey_enabled: v })}
            onCombo={(v) => applyHotkeyChange('ssh', { quick_hotkey: v })}
          />
          <HotkeyRow
            label="IP 工具"
            hint="呼出 IP 工具小窗：内网/公网/延迟/DNS 出口一键探测（默认 Ctrl+Alt+I）"
            enabled={ipCfg.hotkey_enabled !== false}
            combo={ipCfg.hotkey || 'ctrl+alt+i'}
            defaultCombo="ctrl+alt+i"
            busy={hotkeySaving}
            onEnabled={(v) => applyHotkeyChange('ip', { hotkey_enabled: v })}
            onCombo={(v) => applyHotkeyChange('ip', { hotkey: v })}
          />
          <HotkeyRow
            label="文件搜索"
            hint="呼出文件搜索小窗：本地索引即时搜索，Enter 打开、Ctrl+Enter 定位（默认 Ctrl+Alt+F）"
            enabled={filesCfg.hotkey_enabled !== false}
            combo={filesCfg.hotkey || 'ctrl+alt+f'}
            defaultCombo="ctrl+alt+f"
            busy={hotkeySaving}
            onEnabled={(v) => applyHotkeyChange('files', { hotkey_enabled: v })}
            onCombo={(v) => applyHotkeyChange('files', { hotkey: v })}
          />
          <div className="hotkey-row">
            <div className="hotkey-row-label">
              <div className="hotkey-row-title">文件预览</div>
              <div className="hotkey-row-hint">
                资源管理器里选中文件按空格 = Quick Look 预览（图片/视频/音频/PDF/文本；固定 Space）
              </div>
            </div>
            <div className="hotkey-row-ctrl">
              <Switch
                size="small"
                checked={filesCfg.peek_enabled !== false}
                disabled={hotkeySaving}
                onChange={(v) => applyHotkeyChange('files', { peek_enabled: v })}
              />
              <span className="hotkey-fixed">Space</span>
              {hotkeySaving && <span style={{ fontSize: 12, color: 'var(--text3)' }}>保存中…</span>}
            </div>
          </div>
        </div>
        </SettingsSection>
        <div className="sf-note">
          支持组合键 / 单键 / 双击修饰键。改动后立即保存并生效，无需点击「保存设置」，重启桌面端也会保留；小窗需在桌面端运行。
        </div>
      </div>
    </div>
  );
}
