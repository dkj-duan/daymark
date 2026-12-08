import React, { useMemo, useState } from 'react';
import { Badge, Button, Dropdown, Popover } from 'antd';
import {
  DownOutlined, DownloadOutlined, FolderAddOutlined, UploadOutlined,
} from '@ant-design/icons';
import TransferBar from './TransferBar.jsx';

/** SSH 文件传输入口与任务面板：锚定在终端右上角，避免挤压远程文件列表。 */
export default function SshTransferPopover({
  canAct, selectedEntries = [], onUploadFiles, onUploadFolder, onDownload,
  transfers = [], onCancelTransfer,
}) {
  const [open, setOpen] = useState(false);
  const jobs = useMemo(() => transfers.filter(
    (job) => job && job.status && job.status !== 'idle'), [transfers]);
  const runningCount = jobs.filter(
    (job) => ['queued', 'starting', 'running'].includes(job.status)).length;
  const panel = (
    <aside className="ssh-transfer-panel floating" aria-label="文件传输">
      <div className="ssh-transfer-panel-head">
        <div>
          <strong>文件传输</strong>
          <span>{jobs.length ? `${jobs.length} 个任务` : '上传与下载'}</span>
        </div>
        <span className="ssh-transfer-live-dot" />
      </div>
      <div className="ssh-transfer-actions">
        <Dropdown trigger={['click']} disabled={!canAct} menu={{
          items: [
            { key: 'files', icon: <UploadOutlined />, label: '选择文件上传' },
            { key: 'folder', icon: <FolderAddOutlined />, label: '选择文件夹上传' },
          ],
          onClick: ({ key }) => (key === 'files' ? onUploadFiles : onUploadFolder)(),
        }}>
          <Button size="small" type="primary" icon={<UploadOutlined />} disabled={!canAct}>
            上传 <DownOutlined />
          </Button>
        </Dropdown>
        <Button size="small" icon={<DownloadOutlined />}
          disabled={!selectedEntries.length || !canAct}
          onClick={() => onDownload(selectedEntries)}>
          下载{selectedEntries.length ? ` ${selectedEntries.length} 项` : ''}
        </Button>
      </div>
      <div className="ssh-transfer-list-title">
        <strong>传输任务</strong>
        {runningCount > 0 && <span>{runningCount} 进行中</span>}
      </div>
      <div className="ssh-transfers">
        {jobs.length ? jobs.map((job) => (
          <TransferBar key={job.localId || job.kind} job={job} onCancel={onCancelTransfer} />
        )) : (
          <div className="ssh-transfer-placeholder">
            <span className="ssh-transfer-placeholder-icon"><UploadOutlined /></span>
            <strong>传输记录会显示在这里</strong>
            <span>可上传本地文件，或选择远程文件下载</span>
          </div>
        )}
      </div>
    </aside>
  );

  return (
    <Popover
      content={panel}
      open={open}
      onOpenChange={setOpen}
      trigger="click"
      placement="bottomRight"
      overlayClassName="ssh-transfer-popover"
      destroyTooltipOnHide
    >
      <Badge count={runningCount} size="small" overflowCount={9}>
        <Button size="small" type="text" icon={<UploadOutlined />}
          aria-label="文件传输" aria-expanded={open} title="文件传输" />
      </Badge>
    </Popover>
  );
}
