import React from 'react';
import { Button } from 'antd';
import { DatabaseOutlined, FolderOpenOutlined } from '@ant-design/icons';
import { PanelHead, PresetNumber, SettingTile, SettingsSection } from '../fields.jsx';
import SlideConfirm from '../../../components/SlideConfirm.jsx';
import BackupSettings from './BackupSettings.jsx';

export default function DataPanel({ dataDir, changeFolder, moving, exporting, downloadExport, retentionDays, set, orphans, purging, doPurge, fmtMb }) {
  return (
    <div className="set-panel card">
      <PanelHead icon={<DatabaseOutlined />} color="ico-cyan" title="存储与备份" desc="数据文件夹、导出归档与历史清理" />
      <SettingsSection title="数据位置" description="应用数据库与本地文件的存储目录">
        <SettingTile label="当前数据文件夹" description="迁移后会校验数据并保留旧目录；桌面端自动重启生效" wide>
          <div className="path-row">
            <code className="path-code">{dataDir?.data_dir || '…'}</code>
            <Button size="small" icon={<FolderOpenOutlined />} onClick={changeFolder} loading={moving}>更换文件夹</Button>
          </div>
        </SettingTile>
      </SettingsSection>
      <SettingsSection title="备份与导出" description="备份可校验并恢复到新目录；导出文件会覆盖同名文件">
        <SettingTile label="本地备份" description="校验备份中的数据库和文件，可恢复到新的数据目录">
          <BackupSettings />
        </SettingTile>
        <SettingTile label="导出归档" description="JSON 含完整数据（密钥已脱敏）；Markdown 为按日摘要" wide>
          <Button size="small" loading={exporting} onClick={() => downloadExport('json')}>
            导出 JSON
          </Button>
          <Button size="small" loading={exporting} onClick={() => downloadExport('md')}>
            导出 Markdown 摘要
          </Button>
        </SettingTile>
      </SettingsSection>
      <SettingsSection title="空间清理" description="控制运行日志保留时间，并安全回收未引用附件">
        <SettingTile label="运行日志保留">
          <PresetNumber value={retentionDays} min={1} max={3650} suffix="天"
            options={[7, 14, 30, 60, 90, 180, 365].map((days) => ({
              value: days, label: `${days} 天`,
            }))}
            onChange={(value) => set({ retention_days: value })} />
        </SettingTile>
        <SettingTile label="本机附件回收" description="只清理没有被笔记引用的本地附件，可滑动确认执行" wide>
          {/* 滑动确认没有 CSS 宽度，必须占一个定宽槽，否则在 flex 行里会塌成 0 宽 */}
          <div className="w-md">
            {/* 磁盘删除不可恢复：滑动确认替代弹窗二次点击 */}
            <SlideConfirm
              danger
              label="滑动清理附件"
              doneLabel="已清理"
              disabled={!orphans.count}
              busy={purging}
              onConfirm={doPurge}
            />
          </div>
          <span className="sf-unit">
            {orphans.count ? `${orphans.count} 个 · ${fmtMb(orphans.bytes)}` : '没有未引用的附件'}
          </span>
        </SettingTile>
      </SettingsSection>
    </div>
  );
}
