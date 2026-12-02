import React from 'react';
import { Button, Dropdown } from 'antd';
import { DownloadOutlined, EditOutlined, FolderOpenOutlined, MoreOutlined } from '@ant-design/icons';
import { fmtSize } from './sftpFs.js';

export default function SftpSelectionBar({ entry, shown, total, menu, onOpen, onDownload }) {
  return (
    <div className="ssh-fm-selection">
      <div className="ssh-fm-selection-info">
        <strong title={entry?.name}>{entry?.name ?? '远程文件'}</strong>
        <span>{entry ? (entry.is_dir ? '文件夹' : fmtSize(entry.size)) : shown === total ? `${total} 项` : `${shown} / ${total} 项`}</span>
      </div>
      {entry && <div className="ssh-fm-selection-actions" role="toolbar" aria-label="所选文件操作">
        <Button size="small" type="primary" icon={entry.is_dir ? <FolderOpenOutlined /> : <EditOutlined />}
          aria-label={entry.is_dir ? '打开所选文件夹' : '在线编辑所选文件'} onClick={onOpen}>
          {entry.is_dir ? '打开' : '在线编辑'}
        </Button>
        <Button size="small" icon={<DownloadOutlined />} aria-label="下载所选项" onClick={onDownload}>下载</Button>
        <Dropdown menu={menu} trigger={['click']}>
          <Button size="small" type="text" icon={<MoreOutlined />} aria-label="所选项更多操作" />
        </Dropdown>
      </div>}
    </div>
  );
}
