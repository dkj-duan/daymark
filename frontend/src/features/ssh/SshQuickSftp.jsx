/* SSH 快捷窗口的轻量 SFTP 侧边抽屉：浏览远端目录、下载、拖放上传、一键 cd/引用路径进终端。 */
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Input, Spin, Tooltip } from 'antd';
import {
  ArrowUpOutlined, CloseOutlined, CodeOutlined, DownloadOutlined,
  FileOutlined, FolderOutlined, ReloadOutlined, UploadOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { joinRemote, normRemote, parentRemote } from './sftpFs.js';
import { fmtBytes } from '../../pages/upload/constants.jsx';
import { nativePaths, stageDroppedItems } from './dropStage.js';

export default function SshQuickSftp({ sessionId, onClose, onInsertPath, onCdDir }) {
  const { message } = AntApp.useApp();
  const [curPath, setCurPath] = useState('.');
  const [pathInput, setPathInput] = useState('.');
  const [entries, setEntries] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [uploading, setUploading] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const fileInputRef = useRef(null);
  const sidRef = useRef(sessionId);
  sidRef.current = sessionId;

  const loadDir = useCallback(async (targetPath) => {
    if (!sessionId) return;
    const sid = sessionId;
    setLoading(true);
    setError('');
    try {
      const d = await api(
        'GET',
        `/api/ssh/sftp/list?session_id=${encodeURIComponent(sid)}&path=${encodeURIComponent(targetPath || '.')}`,
      );
      if (sidRef.current !== sid) return;
      const resolved = normRemote(d.path || targetPath || '/');
      setCurPath(resolved);
      setPathInput(resolved);
      const list = (d.entries || []).slice().sort((a, b) => {
        if (!!a.is_dir !== !!b.is_dir) return a.is_dir ? -1 : 1;
        return String(a.name || '').localeCompare(String(b.name || ''));
      });
      setEntries(list);
    } catch (e) {
      if (sidRef.current !== sid) return;
      setError(e.message || '目录读取失败');
    } finally {
      if (sidRef.current === sid) setLoading(false);
    }
  }, [sessionId]);

  useEffect(() => {
    setCurPath('.');
    setPathInput('.');
    setEntries([]);
    if (sessionId) loadDir('.');
  }, [sessionId, loadDir]);

  const uploadLocalPaths = useCallback(async (paths) => {
    if (!sessionId || !paths?.length) return;
    setUploading(true);
    try {
      const targetDir = curPath === '.' ? '.' : curPath;
      const d = await api('POST', '/api/ssh/sftp/upload', {
        session_id: sessionId,
        paths,
        remote_dir: targetDir,
        mode: 'overwrite',
      });
      const jobId = d.job_id;
      if (!jobId) {
        message.success('已上传');
        loadDir(targetDir);
        return;
      }
      for (let i = 0; i < 300; i += 1) {
        await new Promise((r) => setTimeout(r, 450));
        const st = await api('GET', `/api/ssh/sftp/upload/status?job_id=${encodeURIComponent(jobId)}`);
        if (st.status !== 'running') {
          if (st.status === 'done') {
            message.success(`上传完成（${st.done_files || paths.length} 项）`);
            loadDir(targetDir);
          } else {
            message.error(st.error || '上传失败');
          }
          break;
        }
      }
    } catch (e) {
      message.error(e.message || '上传失败');
    } finally {
      setUploading(false);
    }
  }, [curPath, loadDir, message, sessionId]);

  const handleDrop = async (e) => {
    e.preventDefault();
    e.stopPropagation();
    setDragOver(false);
    if (!sessionId || uploading) return;
    const direct = nativePaths(e.dataTransfer);
    if (direct.length) {
      await uploadLocalPaths(direct);
      return;
    }
    setUploading(true);
    try {
      const staged = await stageDroppedItems(e.dataTransfer);
      if (staged.paths.length) await uploadLocalPaths(staged.paths);
      else message.info('没有可上传的文件');
    } catch (err) {
      message.error(err.message || '文件暂存失败');
      setUploading(false);
    }
  };

  const handleFilePick = async (e) => {
    const files = Array.from(e.target.files || []);
    e.target.value = '';
    if (!files.length || !sessionId) return;
    const direct = files.map((f) => f.path).filter(Boolean);
    if (direct.length === files.length) {
      await uploadLocalPaths(direct);
      return;
    }
    setUploading(true);
    try {
      const staged = await stageDroppedItems({ files });
      if (staged.paths.length) await uploadLocalPaths(staged.paths);
    } catch (err) {
      message.error(err.message || '上传准备失败');
      setUploading(false);
    }
  };

  const downloadFile = async (entry) => {
    if (!sessionId) return;
    const remote = joinRemote(curPath, entry.name);
    try {
      const d = await api('POST', '/api/ssh/sftp/download', {
        session_id: sessionId,
        remote_path: remote,
      });
      if (d.saved_to) message.success(`已下载到 ${d.saved_to}`);
      else if (d.job_id) message.success(`已开始下载 ${entry.name}`);
      else message.success(`已触发下载 ${entry.name}`);
    } catch (e) {
      message.error(e.message || '下载失败');
    }
  };

  return (
    <aside
      className={`sshq-sftp${dragOver ? ' is-drag' : ''}`}
      aria-label="快捷 SFTP 文件浏览"
      onDragOver={(e) => { e.preventDefault(); e.stopPropagation(); setDragOver(true); }}
      onDragLeave={(e) => { e.stopPropagation(); setDragOver(false); }}
      onDrop={handleDrop}
    >
      <div className="sshq-sftp-head">
        <strong>SFTP 文件</strong>
        <div className="sshq-sftp-ops">
          <Tooltip title="上传文件到当前目录（也支持直接拖入）">
            <button
              type="button"
              className="sshq-sftp-ibtn"
              disabled={!sessionId || uploading}
              onClick={() => fileInputRef.current?.click()}
              aria-label="上传文件"
            >
              <UploadOutlined />
            </button>
          </Tooltip>
          <Tooltip title="终端 cd 到当前目录">
            <button
              type="button"
              className="sshq-sftp-ibtn"
              disabled={!sessionId || curPath === '.'}
              onClick={() => onCdDir?.(curPath)}
              aria-label="终端进入当前目录"
            >
              <CodeOutlined />
            </button>
          </Tooltip>
          <Tooltip title="刷新目录">
            <button
              type="button"
              className="sshq-sftp-ibtn"
              disabled={!sessionId || loading}
              onClick={() => loadDir(curPath)}
              aria-label="刷新目录"
            >
              <ReloadOutlined spin={loading} />
            </button>
          </Tooltip>
          <Tooltip title="关闭 SFTP 面板">
            <button type="button" className="sshq-sftp-ibtn" onClick={onClose} aria-label="关闭 SFTP">
              <CloseOutlined />
            </button>
          </Tooltip>
        </div>
        <input
          ref={fileInputRef}
          type="file"
          multiple
          style={{ display: 'none' }}
          onChange={handleFilePick}
        />
      </div>

      <div className="sshq-sftp-bar">
        <Tooltip title="上一级目录">
          <button
            type="button"
            className="sshq-sftp-ibtn"
            disabled={!sessionId || curPath === '/'}
            onClick={() => loadDir(parentRemote(curPath))}
            aria-label="上一级目录"
          >
            <ArrowUpOutlined />
          </button>
        </Tooltip>
        <Input
          size="small"
          value={pathInput}
          onChange={(e) => setPathInput(e.target.value)}
          onPressEnter={() => loadDir(pathInput.trim() || '/')}
          placeholder="输入远端路径回车跳转"
        />
      </div>

      <div className="sshq-sftp-list">
        {loading && !entries.length ? (
          <div className="sshq-sftp-msg"><Spin size="small" /> 读取中…</div>
        ) : error ? (
          <div className="sshq-sftp-msg is-err">{error}</div>
        ) : !entries.length ? (
          <div className="sshq-sftp-msg">空目录（可直接拖入文件上传）</div>
        ) : (
          entries.map((entry) => {
            const full = joinRemote(curPath, entry.name);
            return (
              <div
                key={entry.name}
                className="sshq-sftp-row"
                title={full}
                onClick={() => {
                  if (entry.is_dir) loadDir(full);
                  else onInsertPath?.(full);
                }}
              >
                <span className={`sshq-sftp-ico${entry.is_dir ? ' is-dir' : ''}`}>
                  {entry.is_dir ? <FolderOutlined /> : <FileOutlined />}
                </span>
                <span className="sshq-sftp-name">{entry.name}</span>
                {!entry.is_dir && entry.size != null && (
                  <span className="sshq-sftp-size">{fmtBytes(entry.size)}</span>
                )}
                <span className="sshq-sftp-row-acts">
                  {!entry.is_dir && (
                    <Tooltip title="下载到本机">
                      <button
                        type="button"
                        onClick={(ev) => { ev.stopPropagation(); downloadFile(entry); }}
                        aria-label={`下载 ${entry.name}`}
                      >
                        <DownloadOutlined />
                      </button>
                    </Tooltip>
                  )}
                  <Tooltip title="把路径粘贴到终端">
                    <button
                      type="button"
                      onClick={(ev) => { ev.stopPropagation(); onInsertPath?.(full); }}
                      aria-label={`发送路径 ${entry.name}`}
                    >
                      <CodeOutlined />
                    </button>
                  </Tooltip>
                </span>
              </div>
            );
          })
        )}
      </div>

      <div className="sshq-sftp-foot">
        {uploading ? '正在上传文件到远端…' : `共 ${entries.length} 项 · 拖入文件即可上传`}
      </div>

      {dragOver && <div className="sshq-sftp-drop">松开上传到 {curPath}</div>}
    </aside>
  );
}
