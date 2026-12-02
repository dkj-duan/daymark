import React from 'react';
import { Button, InputNumber } from 'antd';
import { DatabaseOutlined, FolderOpenOutlined } from '@ant-design/icons';
import { PanelHead, SettingRow, SettingRows } from '../fields.jsx';
import SlideConfirm from '../../../components/SlideConfirm.jsx';
import BackupSettings from './BackupSettings.jsx';

export default function DataPanel({ dataDir, changeFolder, moving, exporting, downloadExport, retentionDays, set, orphans, purging, doPurge, fmtMb }) {
  return (
    <div className="set-panel card">
      <PanelHead icon={<DatabaseOutlined />} color="ico-cyan" title="存储与备份" desc="数据文件夹、导出归档与历史清理" />
      <SettingRows>
        <SettingRow label="数据文件夹" hint="SQLite 单文件，可整目录备份或迁移到其他磁盘">
          <div className="path-row">
            <code className="path-code">{dataDir?.data_dir || '…'}</code>
            <Button size="small" icon={<FolderOpenOutlined />} onClick={changeFolder} loading={moving}>更换文件夹</Button>
          </div>
          <div className="sf-note">
            迁移会把全部数据完整复制到新文件夹并校验；旧目录保留作备份，桌面端校验通过后会自动重启生效
          </div>
        </SettingRow>

        <BackupSettings />

        <SettingRow label="导出归档" hint="先选保存文件夹，日报、周报、待办、监听配置会导出为 daymark-export-日期 文件">
          <Button size="small" loading={exporting} onClick={() => downloadExport('json')}>
            导出 JSON
          </Button>
          <Button size="small" loading={exporting} onClick={() => downloadExport('md')}>
            导出 Markdown 摘要
          </Button>
          <div className="sf-note">
            JSON 含完整业务数据（密钥已脱敏）；Markdown 按日汇总工作记录与待办，便于人工归档。
            桌面端由本机直接写入所选文件夹；浏览器模式走下载，同一天重复导出会覆盖同名文件
          </div>
        </SettingRow>

        <SettingRow label="心跳保留" hint="网站/端口监控历史超期自动清理">
          <InputNumber className="w-num" min={1} max={3650}
                       value={retentionDays} onChange={(v) => set({ retention_days: v })} />
          <span className="sf-unit">天</span>
        </SettingRow>

        <SettingRow label="本机附件回收" hint="笔记或附件删掉后，本机磁盘上没人引用的图片/视频不会自动消失">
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
