import React from 'react';
import { Button, Space, Tooltip } from 'antd';
import {
  DownloadOutlined, FileOutlined, FolderFilled,
  FolderOpenOutlined, PlusOutlined, ReloadOutlined,
} from '@ant-design/icons';

const fmtSize = (n) => {
  if (n == null) return '';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`;
};

/* SFTP 面板：作为右侧悬浮坞的「SFTP」页签内容。
   数据与动作都由父级持有，这里只负责面包屑、目录列表与行内下载入口。 */
export default function SshSftpPanel({
  list, busy, connected,
  onNavigate, onReload, onUpload, onDownload,
}) {
  return (
    <div className="ssh-sftp-pane">
      <div className="ssh-grp">
        <span>SFTP 文件</span>
        <Space size={0}>
          <Tooltip title="刷新">
            <Button size="small" type="text" icon={<ReloadOutlined />}
              onClick={onReload} />
          </Tooltip>
          <Tooltip title="上传本地文件到当前目录">
            <Button size="small" type="text" icon={<PlusOutlined />}
              disabled={!connected} onClick={onUpload} />
          </Tooltip>
        </Space>
      </div>
      <div className="ssh-sftp-crumbs">
        {(() => {
          const raw = (list?.path || '/').replace(/\/+$/, '') || '/';
          const parts = raw.split('/').filter(Boolean);
          const crumbs = [{ name: '根目录', path: '/' }];
          let acc = '';
          for (const part of parts) {
            acc += '/' + part;
            crumbs.push({ name: part, path: acc });
          }
          return crumbs.map((c, i) => (
            <span key={c.path} className="crumb">
              {i > 0 && <span className="sep">/</span>}
              <button type="button"
                className={i === crumbs.length - 1 ? ' on' : ''}
                onClick={() => onNavigate(c.path)}>{c.name}</button>
            </span>
          ));
        })()}
      </div>
      <div className="ssh-sftp-list ssh-scroll">
        {busy ? (
          <div className="ssh-sftp-empty">读取中…</div>
        ) : list?.entries?.length ? (
          list.entries.map((e) => (
            <div key={e.name} className={`ssh-sftp-row${e.is_dir ? ' is-dir' : ''}`}
              onClick={() => {
                if (e.is_dir) {
                  onNavigate(`${(list.path || '').replace(/\/+$/, '')}/${e.name}`);
                }
              }}>
              <span className={`ssh-sftp-ico${e.is_dir ? ' dir' : ''}`}>
                {e.is_dir ? <FolderFilled /> : <FileOutlined />}
              </span>
              <span className="nm" title={e.name}>{e.name}</span>
              <span className="sz">{e.is_dir ? '—' : fmtSize(e.size)}</span>
              {!e.is_dir && (
                <Tooltip title="下载到电脑（数据目录/ssh-files）">
                  <Button size="small" type="text" className="row-dl"
                    icon={<DownloadOutlined />}
                    onClick={(ev) => { ev.stopPropagation(); onDownload(e); }} />
                </Tooltip>
              )}
            </div>
          ))
        ) : (
          <div className="ssh-sftp-empty">
            <FolderFilled className="ico" />
            <span>{connected ? '目录为空' : '连接后可浏览远端文件'}</span>
          </div>
        )}
      </div>
    </div>
  );
}
