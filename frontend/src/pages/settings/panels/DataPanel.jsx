import React, { useRef } from 'react';
import { App as AntApp, Button } from 'antd';
import { DatabaseOutlined, ExportOutlined, FileMarkdownOutlined, FolderOpenOutlined, ImportOutlined } from '@ant-design/icons';
import { api } from '../../../lib/api.js';
import { PanelHead, PresetNumber, SettingTile, SettingsSection } from '../fields.jsx';
import SlideConfirm from '../../../components/SlideConfirm.jsx';
import BackupSettings from './BackupSettings.jsx';
import StorageAndModels from './StorageAndModels.jsx';

export default function DataPanel({ dataDir, changeFolder, moving, exporting, downloadExport, retentionDays, set, orphans, purging, doPurge, fmtMb }) {
  const { message } = AntApp.useApp();
  const wsInputRef = useRef(null);

  const exportWorkspace = async () => {
    try {
      const bundle = await api('GET', '/api/data-dir/workspace-export');
      const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: 'application/json;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `daymark-workspace-${new Date().toISOString().slice(0, 10)}.json`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      message.success('已导出工作区迁移包（不含明文密钥）');
    } catch (e) {
      message.error(e.message || '导出迁移包失败');
    }
  };

  const importWorkspace = async (ev) => {
    const file = ev.target?.files?.[0];
    ev.target.value = '';
    if (!file) return;
    try {
      const text = await file.text();
      const bundle = JSON.parse(text);
      const res = await api('POST', '/api/data-dir/workspace-import', { bundle });
      const c = res?.imported || {};
      message.success(`导入完成：监控 ${c.monitors || 0}、抓包规则 ${c.proxy_rules || 0}、任务 ${c.auto_tasks || 0}、SSH 主机 ${c.ssh_hosts || 0}`);
    } catch (e) {
      message.error(e.message || '导入迁移包失败');
    }
  };

  return (
    <div className="set-panel card">
      <PanelHead icon={<DatabaseOutlined />} color="ico-cyan" title="存储与备份" desc="空间体检、本地模型管理、数据文件夹与备份清理" />
      <StorageAndModels />
      <SettingsSection title="数据位置" description="应用数据库与本地文件的存储目录">
        <SettingTile label="当前数据文件夹" description="迁移后保留旧目录，桌面端自动重启生效">
          <div className="path-row">
            <code className="path-code" title={dataDir?.data_dir || ''}>{dataDir?.data_dir || '…'}</code>
            <Button icon={<FolderOpenOutlined />} onClick={changeFolder} loading={moving}>更换文件夹</Button>
          </div>
        </SettingTile>
      </SettingsSection>
      <SettingsSection title="备份与导出" description="备份可校验并恢复到新目录；导出文件会覆盖同名文件">
        <SettingTile label="本地备份" description="每周备份主数据库，只保留最新一份，可校验并恢复到新目录">
          <BackupSettings />
        </SettingTile>
        <SettingTile label="导出归档" description="JSON 含完整数据（密钥已脱敏）；Markdown 为按日摘要">
          <div className="settings-inline-actions">
            <Button icon={<ExportOutlined />} loading={exporting} onClick={() => downloadExport('json')}>
              导出 JSON
            </Button>
            <Button icon={<FileMarkdownOutlined />} loading={exporting} onClick={() => downloadExport('md')}>
              导出 Markdown 摘要
            </Button>
          </div>
        </SettingTile>
        <SettingTile label="工作区迁移包" description="导入脱敏设置、监控、抓包规则、自动化任务、SSH 主机信息和倒数日。保留本机模型连接和自动同步开关，服务地址或账号冲突时保留本机凭据及对应配置。">
          <div className="settings-inline-actions">
            <Button icon={<ExportOutlined />} onClick={exportWorkspace}>导出配置包</Button>
            <Button icon={<ImportOutlined />} onClick={() => wsInputRef.current?.click()}>导入配置包</Button>
            <input ref={wsInputRef} type="file" accept=".json,application/json" style={{ display: 'none' }} onChange={importWorkspace} />
          </div>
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
        <SettingTile label="本机附件回收" description="仅清理未被笔记引用的附件，滑动确认执行">
          <div className="settings-inline-actions">
            {/* 滑动确认没有 CSS 宽度，必须占一个自适应槽位，否则在 flex 行里会塌成 0 宽 */}
            <div className="data-confirm-slot">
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
          </div>
        </SettingTile>
      </SettingsSection>
    </div>
  );
}
