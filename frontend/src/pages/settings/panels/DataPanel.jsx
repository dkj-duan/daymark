import React from 'react';
import { Button } from 'antd';
import { DatabaseOutlined, FolderOpenOutlined } from '@ant-design/icons';
import { PanelHead, PresetNumber, SettingRow, SettingRows } from '../fields.jsx';
import SlideConfirm from '../../../components/SlideConfirm.jsx';
import BackupSettings from './BackupSettings.jsx';

export default function DataPanel({ dataDir, changeFolder, moving, exporting, downloadExport, retentionDays, set, orphans, purging, doPurge, fmtMb }) {
  return (
    <div className="set-panel card">
      <PanelHead icon={<DatabaseOutlined />} color="ico-cyan" title="存储与备份" desc="数据文件夹、导出归档与历史清理" />
      <SettingRows>
        <SettingRow label="数据文件夹">
          <div className="path-row">
            <code className="path-code">{dataDir?.data_dir || '…'}</code>
            <Button size="small" icon={<FolderOpenOutlined />} onClick={changeFolder} loading={moving}>更换文件夹</Button>
          </div>
          <div className="sf-note">
            迁移后会校验数据并保留旧目录；桌面端自动重启生效
          </div>
        </SettingRow>

        <BackupSettings />

        <SettingRow label="导出归档">
          <Button size="small" loading={exporting} onClick={() => downloadExport('json')}>
            导出 JSON
          </Button>
          <Button size="small" loading={exporting} onClick={() => downloadExport('md')}>
            导出 Markdown 摘要
          </Button>
          <div className="sf-note">
            JSON 含完整数据（密钥已脱敏）；Markdown 为按日摘要。同名导出文件会覆盖
          </div>
        </SettingRow>

        <SettingRow label="心跳保留">
          <PresetNumber value={retentionDays} min={1} max={3650} suffix="天"
            options={[7, 14, 30, 60, 90, 180, 365].map((days) => ({
              value: days, label: `${days} 天`,
            }))}
            onChange={(value) => set({ retention_days: value })} />
        </SettingRow>

        <SettingRow label="本机附件回收">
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
          <div className="sf-note">
            回收只在本机执行，滑到底清一次；正在被笔记引用的附件不会被删
          </div>
        </SettingRow>
      </SettingRows>
    </div>
  );
}
