import React from 'react';
import { App as AntApp, Button, Select, Switch } from 'antd';
import { BulbOutlined, CheckOutlined, ReloadOutlined } from '@ant-design/icons';
import { PanelHead, SettingTile, SettingsSection } from '../fields.jsx';
import { DARK_PALETTES, LIGHT_PALETTES } from '../../../lib/util.js';
import {
  CHANNEL_OPTIONS,
  INSTALL_MODE_OPTIONS,
  openUpdateModal,
  skipUpdateVersion,
} from '../../../lib/updaterStore.js';

export default function AppearancePanel({
  themeMode, onToggleTheme,
  lightPalette = 'pure', onChangePalette,
  darkPalette = 'charcoal', onChangeDarkPalette,
  autostart, updater, set,
}) {
  const { message } = AntApp.useApp();
  const upd = updater || {};
  const setUpd = (patch) => set({ updater: { ...upd, ...patch } });

  const clearSkipped = async () => {
    try {
      await skipUpdateVersion('');
      setUpd({ skipped_version: '' });
      message.success('已恢复新版本提醒');
    } catch (e) {
      message.error(e.message || '恢复失败');
    }
  };

  return (
    <div className="set-panel card">
      <PanelHead icon={<BulbOutlined />} color="ico-blue" title="外观与启动" desc="界面主题、系统自启与应用更新偏好" />
      <SettingsSection title="界面与启动" description="选择适合当前环境的显示方式，并管理 Windows 登录启动行为">
        <SettingTile label="颜色模式" description={themeMode === 'dark' ? '当前使用深色界面' : '当前使用浅色界面'}>
          <Switch
            checked={themeMode === 'dark'}
            onChange={(v, event) => onToggleTheme?.(v ? 'dark' : 'light', event)}
          />
          <span className="sf-unit">{themeMode === 'dark' ? '深色' : '浅色'}</span>
          <span className="settings-instant-pill">即改即生效</span>
        </SettingTile>
        <div className="palette-picker-block">
          <div className="palette-picker-head">
            <span className="palette-picker-title">浅色配色方案</span>
            <span className="palette-picker-sub">点击即刻切换，默认以纯白清朗为主；深色模式下点击会自动切回浅色预览</span>
          </div>
          <div className="palette-grid" role="radiogroup" aria-label="浅色配色方案">
            {LIGHT_PALETTES.map((p) => {
              const active = themeMode !== 'dark' && lightPalette === p.id;
              return (
                <button
                  key={p.id}
                  type="button"
                  role="radio"
                  aria-checked={active}
                  className={`palette-card${active ? ' on' : ''}`}
                  onClick={(event) => onChangePalette?.(p.id, event)}
                >
                  <div className="palette-preview" style={{ background: p.bg, borderColor: p.border }}>
                    <div className="palette-prev-side" style={{ background: p.side, borderRightColor: p.borderSoft }}>
                      <i style={{ background: p.primary }} />
                      <i style={{ background: p.s2 }} />
                      <i style={{ background: p.s2 }} />
                    </div>
                    <div className="palette-prev-main">
                      <div className="palette-prev-bar" style={{ background: p.card, borderColor: p.borderSoft }}>
                        <span style={{ background: p.primary }} />
                        <span style={{ background: p.s2 }} />
                      </div>
                      <div className="palette-prev-dots">
                        <em style={{ background: p.card, borderColor: p.border }} />
                        <em style={{ background: p.s2, borderColor: p.borderSoft }} />
                        <em style={{ background: p.primaryWeak, borderColor: p.borderSoft }} />
                        <em style={{ background: p.primary }} />
                      </div>
                    </div>
                  </div>
                  <div className="palette-meta">
                    <span className="palette-name">
                      {p.name}
                      {active && <CheckOutlined className="palette-check" />}
                    </span>
                    <span className="palette-desc">{p.desc}</span>
                  </div>
                </button>
              );
            })}
          </div>
        </div>
        <div className="palette-picker-block">
          <div className="palette-picker-head">
            <span className="palette-picker-title">深色配色方案</span>
            <span className="palette-picker-sub">点击即刻切换并进入深色模式，全站与快捷小窗同步生效</span>
          </div>
          <div className="palette-grid" role="radiogroup" aria-label="深色配色方案">
            {DARK_PALETTES.map((p) => {
              const active = themeMode === 'dark' && darkPalette === p.id;
              return (
                <button
                  key={p.id}
                  type="button"
                  role="radio"
                  aria-checked={active}
                  className={`palette-card${active ? ' on' : ''}`}
                  onClick={(event) => onChangeDarkPalette?.(p.id, event)}
                >
                  <div className="palette-preview" style={{ background: p.bg, borderColor: p.border }}>
                    <div className="palette-prev-side" style={{ background: p.side, borderRightColor: p.borderSoft }}>
                      <i style={{ background: p.primary }} />
                      <i style={{ background: p.s2 }} />
                      <i style={{ background: p.s2 }} />
                    </div>
                    <div className="palette-prev-main">
                      <div className="palette-prev-bar" style={{ background: p.card, borderColor: p.borderSoft }}>
                        <span style={{ background: p.primary }} />
                        <span style={{ background: p.s2 }} />
                      </div>
                      <div className="palette-prev-dots">
                        <em style={{ background: p.card, borderColor: p.border }} />
                        <em style={{ background: p.s2, borderColor: p.borderSoft }} />
                        <em style={{ background: p.primaryWeak, borderColor: p.borderSoft }} />
                        <em style={{ background: p.primary }} />
                      </div>
                    </div>
                  </div>
                  <div className="palette-meta">
                    <span className="palette-name">
                      {p.name}
                      {active && <CheckOutlined className="palette-check" />}
                    </span>
                    <span className="palette-desc">{p.desc}</span>
                  </div>
                </button>
              );
            })}
          </div>
        </div>
        <SettingTile label="开机自启动" description={autostart?.supported === false
          ? '此启动方式仅在 Windows 桌面端可用' : '开启后登录 Windows 时自动启动日迹'}>
          <Switch
            checked={!!autostart?.enabled}
            disabled={autostart?.supported === false}
            onChange={(v) => set({ autostart: { ...(autostart ?? {}), enabled: v } })}
          />
        </SettingTile>
      </SettingsSection>

      <SettingsSection
        title="应用更新"
        description="后台自动检查新版本（Gitee / GitHub 双源回退 + SHA-256 校验），点击保存后生效"
      >
        <SettingTile label="启动时自动检查更新" description="启动后延迟静默检查，并在常驻期间每 12 小时复查一次">
          <Switch
            checked={upd.auto_check !== false}
            onChange={(v) => setUpd({ auto_check: v })}
          />
        </SettingTile>
        <SettingTile label="自动后台下载安装包" description="开启后检出新版本即静默下载（支持断点续传），下完仅在顶栏提示「重启以更新」">
          <Switch
            checked={!!upd.auto_download}
            onChange={(v) => setUpd({ auto_download: v })}
          />
        </SettingTile>
        <SettingTile label="更新通道" description="默认自动匹配当前安装包档位，避免精简包被误覆写成完整包">
          <Select
            style={{ width: 320, maxWidth: '100%' }}
            value={upd.channel || 'auto'}
            options={CHANNEL_OPTIONS}
            onChange={(v) => setUpd({ channel: v })}
          />
        </SettingTile>
        <SettingTile
          label="接收测试版（Beta）更新"
          description="开启后同时比对 dev 测试分支与 master 正式分支版本号，可抢先体验 beta 测试版并平滑升级至后续正式版；关闭仅接收正式版"
        >
          <Switch
            checked={!!upd.include_prerelease}
            onChange={(v) => setUpd({ include_prerelease: v })}
          />
        </SettingTile>
        <SettingTile label="默认安装方式" description="静默模式只展示极简安装进度条并在完成后自动重启日迹">
          <Select
            style={{ width: 320, maxWidth: '100%' }}
            value={upd.install_mode || 'silent'}
            options={INSTALL_MODE_OPTIONS}
            onChange={(v) => setUpd({ install_mode: v })}
          />
        </SettingTile>
        <SettingTile label="手动检查" description="立即拉取最新清单并查看版本说明">
          <div className="upd-set-actions">
            <Button size="small" icon={<ReloadOutlined />} onClick={() => openUpdateModal({ check: true })}>
              立即检查更新
            </Button>
            {upd.skipped_version ? (
              <span className="upd-set-skip-note">
                已跳过 v{upd.skipped_version} ·{' '}
                <button type="button" className="upd-inline-link" onClick={clearSkipped}>
                  恢复提醒
                </button>
              </span>
            ) : null}
          </div>
        </SettingTile>
      </SettingsSection>
    </div>
  );
}
