import React, { useEffect, useMemo, useState } from 'react';
import {
  App as AntApp, Button, Checkbox, Dropdown, Input, Modal,
  Progress, Radio, Space, Tooltip,
} from 'antd';
import {
  CloseOutlined, DeleteOutlined, DownloadOutlined, EnterOutlined,
  EditOutlined, FileAddOutlined, FileOutlined, FolderAddOutlined,
  FolderFilled, FolderOpenOutlined, InboxOutlined, PauseOutlined,
  KeyOutlined, PlusOutlined, ReloadOutlined, SearchOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';

const fmtSize = (n) => {
  if (n == null) return '';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`;
};

const STATUS_TEXT = {
  running: '上传中',
  done: '已完成',
  error: '失败',
  cancelled: '已取消',
};

/** 归一化远端路径：去尾斜杠；空 → '/' */
function normRemote(p) {
  const s = String(p || '').trim().replace(/\/+$/, '');
  return s || '/';
}

/** 疑似绝对/相对远端路径（用于「路径直达」）：含 / 或以 ~ 开头 */
function looksLikePath(q) {
  const s = q.trim();
  if (!s) return false;
  if (s.startsWith('/') || s.startsWith('~')) return true;
  return s.includes('/');
}

function joinRemote(dir, name) {
  const base = normRemote(dir);
  return base === '/' ? `/${name}` : `${base}/${name}`;
}

/** mtime（秒）→ 「MM-DD HH:mm」；无效则空串 */
function fmtMtime(sec) {
  const n = Number(sec);
  if (!Number.isFinite(n) || n <= 0) return '';
  const d = new Date(n * 1000);
  if (Number.isNaN(d.getTime())) return '';
  const p = (x) => String(x).padStart(2, '0');
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

/** 权限位 → {u,g,o} 三组 {r,w,x}；mode 缺省按类型给 644/755 */
function modeToBits(mode, isDir) {
  let m = Number(mode);
  if (!Number.isFinite(m) || m <= 0) m = isDir ? 0o755 : 0o644;
  m &= 0o777;
  const g = (shift) => ({
    r: !!(m & (4 << shift)),
    w: !!(m & (2 << shift)),
    x: !!(m & (1 << shift)),
  });
  return { u: g(6), g: g(3), o: g(0) };
}

function bitsToMode(bits) {
  const one = (b) => (b.r ? 4 : 0) + (b.w ? 2 : 0) + (b.x ? 1 : 0);
  return (one(bits.u) << 6) | (one(bits.g) << 3) | one(bits.o);
}

/** 权限位 → 「rwxr-xr-x」展示 */
function fmtMode(m) {
  let v = Number(m);
  if (!Number.isFinite(v) || v < 0) return '--------';
  v &= 0o777;
  const one = (shift) => {
    const n = (v >> shift) & 7;
    return `${n & 4 ? 'r' : '-'}${n & 2 ? 'w' : '-'}${n & 1 ? 'x' : '-'}`;
  };
  return one(6) + one(3) + one(0);
}

/**
 * SFTP 面板：右坞「文件」页签。
 * 能力：拖放/多选/整夹上传与进度；搜索过滤 + 路径直达；
 *       右键新建文件/文件夹、删除（二次确认）。
 */
export default function SshSftpPanel({
  list, busy, connected, sessionId,
  onNavigate, onReload, onUploadFiles, onUploadFolder, onCancelUpload,
  onDropPaths, uploadJob, dragOver, onDragStateChange,
  onDownload,
}) {
  const { message } = AntApp.useApp();
  const jobActive = uploadJob && (uploadJob.status === 'running');
  const showJob = uploadJob && uploadJob.status && uploadJob.status !== 'idle';
  const [query, setQuery] = useState('');
  const [nameModal, setNameModal] = useState(null); // { kind: 'dir'|'file' }
  const [nameDraft, setNameDraft] = useState('');
  const [activeName, setActiveName] = useState('');   // 单击选中（双击才进目录）
  const [renameFor, setRenameFor] = useState(null);  // { entry, path }
  const [renameDraft, setRenameDraft] = useState('');
  const [chmodFor, setChmodFor] = useState(null);    // { entry, path, bits, recursive, applyTo }
  const [chmodBusy, setChmodBusy] = useState(false);

  const curPath = normRemote(list?.path || '/');

  // 换目录时清空过滤与选中，避免残留
  useEffect(() => { setQuery(''); setActiveName(''); }, [curPath]);

  const visible = useMemo(() => {
    const entries = list?.entries || [];
    const q = query.trim().toLowerCase();
    if (!q) return entries;
    return entries.filter((e) => {
      const name = String(e.name || '').toLowerCase();
      if (name.includes(q)) return true;
      if (looksLikePath(query)) {
        const full = `${curPath.replace(/\/+$/, '')}/${e.name}`.toLowerCase();
        const needle = q.replace(/\/+$/, '');
        return full.includes(needle) || full.endsWith(needle);
      }
      return false;
    });
  }, [list?.entries, query, curPath]);

  const submitSearch = () => {
    const q = query.trim();
    if (!q) return;
    if (looksLikePath(q)) {
      onNavigate(q.startsWith('~') ? q : normRemote(q));
      return;
    }
    if (visible.length === 1 && visible[0].is_dir) {
      onNavigate(joinRemote(curPath, visible[0].name));
    }
  };

  const handleDrop = (e) => {
    e.preventDefault();
    e.stopPropagation();
    onDragStateChange?.(false);
    const dt = e.dataTransfer;
    if (!dt) return;
    const files = Array.from(dt.files || []);
    const paths = files
      .map((f) => f?.path)
      .filter((p) => p && /^(?:[A-Za-z]:[\\/]|\\\\)/.test(p));
    const items = paths.length
      ? paths
      : Array.from(dt.items || [])
        .filter((it) => it.kind === 'file')
        .map((it) => (typeof it.webkitGetAsEntry === 'function'
          ? it.webkitGetAsEntry() : null))
        .filter(Boolean)
        .map((en) => en.fullPath || en.name)
        .filter(Boolean);
    if (!items.length && !paths.length) {
      onDropPaths?.([], { hint: true });
      return;
    }
    onDropPaths?.(paths.length ? paths : items);
  };

  const openCreate = (kind) => {
    if (!sessionId) { message.warning('请先连接服务器'); return; }
    setNameDraft('');
    setNameModal({ kind });
  };

  const submitCreate = async () => {
    const name = nameDraft.trim();
    if (!name) { message.warning('请输入名称'); return; }
    const kind = nameModal?.kind;
    try {
      const path = kind === 'dir' ? 'mkdir' : 'touch';
      await api('POST', `/api/ssh/sftp/${path}`, {
        session_id: sessionId,
        parent: curPath === '/' ? '' : curPath,
        name,
      });
      message.success(kind === 'dir' ? `已创建文件夹 ${name}` : `已创建文件 ${name}`);
      setNameModal(null);
      setNameDraft('');
      onReload();
    } catch (e) {
      message.error(e.message || '创建失败');
    }
  };

  const openRename = (entry) => {
    if (!sessionId || !entry) return;
    setRenameFor({ entry, path: joinRemote(curPath, entry.name) });
    setRenameDraft(entry.name);
  };

  const submitRename = async () => {
    const name = renameDraft.trim();
    if (!name) { message.warning('请输入新名称'); return; }
    if (name === renameFor?.entry?.name) { setRenameFor(null); return; }
    try {
      await api('POST', '/api/ssh/sftp/rename', {
        session_id: sessionId,
        remote_path: renameFor.path,
        name,
      });
      message.success(`已重命名为 ${name}`);
      setRenameFor(null);
      setRenameDraft('');
      setActiveName(name);
      onReload();
    } catch (e) {
      message.error(e.message || '重命名失败');
    }
  };

  const openChmod = (entry) => {
    if (!sessionId || !entry) return;
    setChmodFor({
      entry,
      path: joinRemote(curPath, entry.name),
      bits: modeToBits(entry.mode, entry.is_dir),
      recursive: false,
      applyTo: 'all',
    });
  };

  const submitChmod = async () => {
    if (!chmodFor) return;
    const mode = bitsToMode(chmodFor.bits);
    setChmodBusy(true);
    try {
      const r = await api('POST', '/api/ssh/sftp/chmod', {
        session_id: sessionId,
        remote_path: chmodFor.path,
        mode,
        recursive: chmodFor.recursive,
        apply_to: chmodFor.applyTo,
      });
      message.success(
        chmodFor.recursive
          ? `已修改权限（递归 ${r.changed ?? 0} 项）`
          : '已修改权限');
      setChmodFor(null);
      onReload();
    } catch (e) {
      message.error(e.message || '修改权限失败');
    } finally {
      setChmodBusy(false);
    }
  };

  const setChmodBit = (group, key) => {
    setChmodFor((c) => ({
      ...c,
      bits: {
        ...c.bits,
        [group]: { ...c.bits[group], [key]: !c.bits[group][key] },
      },
    }));
  };

  const askDelete = (entry) => {
    if (!sessionId || !entry) return;
    const path = joinRemote(curPath, entry.name);
    const isDir = !!entry.is_dir;
    Modal.confirm({
      title: isDir ? '删除整个文件夹？' : '删除这个文件？',
      content: (
        <div>
          <p style={{ margin: '0 0 8px' }}>
            将永久删除远端
            <b style={{ margin: '0 4px' }}>{path}</b>
            ，此操作不可恢复。
          </p>
          {isDir && (
            <p style={{ margin: 0, color: '#dc2626' }}>
              文件夹内所有内容会一并删除。
            </p>
          )}
        </div>
      ),
      okText: '确认删除',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: async () => {
        try {
          const r = await api('POST', '/api/ssh/sftp/delete', {
            session_id: sessionId,
            remote_path: path,
          });
          message.success(
            isDir
              ? `已删除文件夹（${r.removed ?? 0} 项）`
              : '已删除文件');
          onReload();
        } catch (e) {
          message.error(e.message || '删除失败');
          onReload();
        }
      },
    });
  };

  /** antd 菜单配置：entry=null 表示空白区（只留新建） */
  const menuFor = (entry) => ({
    items: (() => {
      const items = [
        { key: 'new-dir', icon: <FolderAddOutlined />, label: '新建文件夹' },
        { key: 'new-file', icon: <FileAddOutlined />, label: '新建文件' },
      ];
      if (entry) {
        items.push({ type: 'divider' });
        if (entry.is_dir) {
          items.push({
            key: 'open', icon: <FolderOpenOutlined />, label: '打开文件夹',
          });
        } else {
          items.push({
            key: 'dl', icon: <DownloadOutlined />, label: '下载到电脑',
          });
        }
        items.push({
          key: 'rename', icon: <EditOutlined />, label: '重命名…',
        });
        items.push({
          key: 'chmod', icon: <KeyOutlined />, label: '修改权限…',
        });
        items.push({ type: 'divider' });
        items.push({
          key: 'del', icon: <DeleteOutlined />,
          label: entry.is_dir ? '删除文件夹…' : '删除文件…',
          danger: true,
        });
      }
      return items;
    })(),
    onClick: ({ key }) => {
      if (key === 'new-dir') { openCreate('dir'); return; }
      if (key === 'new-file') { openCreate('file'); return; }
      if (!entry) return;
      if (key === 'open' && entry.is_dir) {
        onNavigate(joinRemote(curPath, entry.name));
        return;
      }
      if (key === 'dl' && !entry.is_dir) {
        onDownload(entry);
        return;
      }
      if (key === 'rename') { openRename(entry); return; }
      if (key === 'chmod') { openChmod(entry); return; }
      if (key === 'del') askDelete(entry);
    },
  });

  return (
    <div
      className={`ssh-sftp-pane${dragOver ? ' drag-over' : ''}`}
      onDragOver={(e) => {
        if (!connected) return;
        e.preventDefault();
        e.stopPropagation();
        e.dataTransfer.dropEffect = 'copy';
        onDragStateChange?.(true);
      }}
      onDragLeave={(e) => {
        if (e.currentTarget.contains(e.relatedTarget)) return;
        onDragStateChange?.(false);
      }}
      onDrop={handleDrop}
    >
      <div className="ssh-grp">
        <span>SFTP 文件</span>
        <Space size={0}>
          <Tooltip title="刷新">
            <Button size="small" type="text" icon={<ReloadOutlined />}
              onClick={onReload} />
          </Tooltip>
          <Tooltip title="上传文件到当前目录（可多选）">
            <Button size="small" type="text" icon={<PlusOutlined />}
              disabled={!connected || jobActive}
              onClick={onUploadFiles} />
          </Tooltip>
          <Tooltip title="上传整个文件夹（保留目录结构）">
            <Button size="small" type="text" icon={<FolderAddOutlined />}
              disabled={!connected || jobActive}
              onClick={onUploadFolder} />
          </Tooltip>
        </Space>
      </div>

      <div className="ssh-sftp-search">
        <Input
          size="small"
          allowClear
          prefix={<SearchOutlined style={{ color: 'var(--text3)' }} />}
          placeholder="过滤本目录 · 输 /路径 回车直达"
          value={query}
          disabled={!connected && !list?.entries?.length}
          onChange={(e) => setQuery(e.target.value)}
          onPressEnter={submitSearch}
        />
        {query.trim() && looksLikePath(query) && (
          <Tooltip title="按路径跳转">
            <Button size="small" type="text" icon={<EnterOutlined />}
              onClick={submitSearch} />
          </Tooltip>
        )}
      </div>

      <div className="ssh-sftp-crumbs">
        {(() => {
          const parts = curPath.split('/').filter(Boolean);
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
                onClick={() => { setQuery(''); onNavigate(c.path); }}>
                {c.name}
              </button>
            </span>
          ));
        })()}
      </div>

      {showJob && (
        <div className={`ssh-sftp-job${jobActive ? ' on' : ''}`}>
          <div className="job-head">
            <span className="job-status">
              {jobActive ? '⬆' : uploadJob.status === 'done' ? '✓'
                : uploadJob.status === 'error' ? '✕' : '■'}
              {' '}{STATUS_TEXT[uploadJob.status] || uploadJob.status}
              {uploadJob.files_total
                ? ` · ${uploadJob.files_done || 0}/${uploadJob.files_total}`
                : ''}
            </span>
            <span className="job-bytes">
              {fmtSize(uploadJob.bytes_sent || 0)}
              {uploadJob.bytes_total
                ? ` / ${fmtSize(uploadJob.bytes_total)}` : ''}
            </span>
            {jobActive && (
              <Tooltip title="取消上传">
                <Button size="small" type="text" danger
                  icon={<PauseOutlined />}
                  onClick={onCancelUpload} />
              </Tooltip>
            )}
            {!jobActive && (
              <Tooltip title="收起">
                <Button size="small" type="text"
                  icon={<CloseOutlined />}
                  onClick={() => onCancelUpload?.(true)} />
              </Tooltip>
            )}
          </div>
          <Progress
            percent={Math.min(100, Math.round(uploadJob.percent || 0))}
            size="small"
            status={uploadJob.status === 'error' ? 'exception'
              : uploadJob.status === 'cancelled' ? 'normal'
                : jobActive ? 'active' : 'success'}
          />
          {uploadJob.current && (
            <div className="job-cur" title={uploadJob.current}>
              正在传：{uploadJob.current}
              {uploadJob.current_total
                ? ` · ${fmtSize(uploadJob.current_bytes || 0)} / ${fmtSize(uploadJob.current_total)}`
                : ''}
            </div>
          )}
          {uploadJob.status === 'error' && uploadJob.error && (
            <div className="job-err" title={uploadJob.error}>{uploadJob.error}</div>
          )}
          {Array.isArray(uploadJob.errors) && uploadJob.errors.length > 0
            && uploadJob.status !== 'running' && (
              <div className="job-err">
                失败 {uploadJob.files_failed || uploadJob.errors.length} 个：
                {uploadJob.errors[0]}
                {uploadJob.errors.length > 1 ? ` 等 ${uploadJob.errors.length} 条` : ''}
              </div>
            )}
        </div>
      )}

      {/* 空白区右键：antd 原生 contextMenu（挂到列表容器，弹层进 body，宽度正常） */}
      <Dropdown
        trigger={['contextMenu']}
        menu={menuFor(null)}
        overlayClassName="ssh-sftp-ctx-menu"
        disabled={!connected}
        getPopupContainer={() => document.body}
      >
        <div className="ssh-sftp-list ssh-scroll">
          {busy ? (
            <div className="ssh-sftp-empty">读取中…</div>
          ) : !list?.entries?.length ? (
            <div className="ssh-sftp-empty">
              {dragOver ? (
                <>
                  <InboxOutlined className="ico" />
                  <span>松开即上传到当前目录</span>
                </>
              ) : (
                <>
                  <FolderFilled className="ico" />
                  <span>
                    {connected
                      ? '目录为空 · 右键可新建 · 可拖入上传'
                      : '连接后可浏览远端文件'}
                  </span>
                  {connected && (
                    <Space size={8}>
                      <Button size="small" type="primary" ghost
                        icon={<UploadOutlined />}
                        onClick={onUploadFiles}>选择文件</Button>
                      <Button size="small" icon={<FolderAddOutlined />}
                        onClick={onUploadFolder}>文件夹</Button>
                    </Space>
                  )}
                </>
              )}
            </div>
          ) : !visible.length ? (
            <div className="ssh-sftp-empty">
              <SearchOutlined className="ico" />
              <span>没有匹配「{query.trim()}」的项</span>
              <Button size="small" onClick={() => setQuery('')}>清空过滤</Button>
            </div>
          ) : (
            visible.map((e) => (
              <Dropdown
                key={e.name}
                trigger={['contextMenu']}
                menu={menuFor(e)}
                overlayClassName="ssh-sftp-ctx-menu"
                disabled={!connected}
                getPopupContainer={() => document.body}
              >
                <div
                  className={`ssh-sftp-row${e.is_dir ? ' is-dir' : ''}${activeName === e.name ? ' act' : ''}`}
                  title={`${e.name}${e.is_dir ? ' · 文件夹' : ` · ${fmtSize(e.size)}`}${fmtMtime(e.mtime) ? ` · ${fmtMtime(e.mtime)}` : ''}`}
                  onClick={() => setActiveName(e.name)}
                  onDoubleClick={() => {
                    // 双击进入文件夹（单击只选中，与资源管理器一致）
                    if (e.is_dir) onNavigate(joinRemote(curPath, e.name));
                  }}
                >
                  <span className={`ssh-sftp-ico${e.is_dir ? ' dir' : ''}`}>
                    {e.is_dir ? <FolderFilled /> : <FileOutlined />}
                  </span>
                  <span className="nm">{e.name}</span>
                  <span className="mt">{fmtMtime(e.mtime)}</span>
                  <span className="sz">{e.is_dir ? '文件夹' : fmtSize(e.size)}</span>
                  <span className="row-acts">
                    {!e.is_dir && (
                      <>
                        <Tooltip title="下载到电脑（数据目录/ssh-files）">
                          <Button size="small" type="text" className="row-dl"
                            icon={<DownloadOutlined />}
                            onClick={(ev) => { ev.stopPropagation(); onDownload(e); }} />
                        </Tooltip>
                        <Tooltip title="删除">
                          <Button size="small" type="text" className="row-del"
                            danger
                            icon={<DeleteOutlined />}
                            onClick={(ev) => { ev.stopPropagation(); askDelete(e); }} />
                        </Tooltip>
                      </>
                    )}
                  </span>
                </div>
              </Dropdown>
            ))
          )}
          {query.trim() && visible.length > 0 && list?.entries?.length > 0 && (
            <div className="ssh-sftp-filterbar">
              {visible.length}/{list.entries.length} 项匹配
              <button type="button" onClick={() => setQuery('')}>清空</button>
            </div>
          )}
          {dragOver && list?.entries?.length > 0 && (
            <div className="ssh-sftp-drophint">
              <InboxOutlined /> 松开上传到当前目录
            </div>
          )}
        </div>
      </Dropdown>

      <Modal
        open={!!nameModal}
        title={nameModal?.kind === 'dir' ? '新建文件夹' : '新建文件'}
        okText="创建"
        cancelText="取消"
        onOk={submitCreate}
        onCancel={() => { setNameModal(null); setNameDraft(''); }}
        width={360}
        destroyOnClose
      >
        <Input
          autoFocus
          placeholder={nameModal?.kind === 'dir'
            ? '例如：assets'
            : '例如：config.yml'}
          value={nameDraft}
          onChange={(e) => setNameDraft(e.target.value)}
          onPressEnter={submitCreate}
          prefix={nameModal?.kind === 'dir'
            ? <FolderAddOutlined /> : <FileAddOutlined />}
        />
        <div className="ssh-sftp-create-hint">
          创建在当前目录：{curPath}
        </div>
      </Modal>

      {/* 重命名 */}
      <Modal
        open={!!renameFor}
        title="重命名"
        okText="确定"
        cancelText="取消"
        onOk={submitRename}
        onCancel={() => { setRenameFor(null); setRenameDraft(''); }}
        width={360}
        destroyOnClose
      >
        <div className="ssh-sftp-rename-src" title={renameFor?.path}>
          {renameFor?.entry?.name}
        </div>
        <Input
          autoFocus
          value={renameDraft}
          onChange={(e) => setRenameDraft(e.target.value)}
          onPressEnter={submitRename}
          prefix={<EditOutlined />}
        />
      </Modal>

      {/* 修改权限（仿 WinSCP：所有者/组/其他 + 递归） */}
      <Modal
        open={!!chmodFor}
        title="修改文件权限"
        okText="确定"
        cancelText="取消"
        confirmLoading={chmodBusy}
        onOk={submitChmod}
        onCancel={() => setChmodFor(null)}
        width={340}
        destroyOnClose
      >
        {chmodFor && (
          <div className="ssh-sftp-chmod">
            <div className="chmod-target" title={chmodFor.path}>
              {chmodFor.entry.name}
            </div>
            <div className="chmod-cur">
              当前：<code>{fmtMode(chmodFor.entry.mode ?? (chmodFor.entry.is_dir ? 0o755 : 0o644))}</code>
              {' → '}
              <code>{fmtMode(bitsToMode(chmodFor.bits))}</code>
            </div>

            {[['u', '所有者'], ['g', '组'], ['o', '其他']].map(([g, label]) => (
              <div key={g} className="chmod-group">
                <div className="grp-label">{label}</div>
                <div className="grp-checks">
                  {['r', 'w', 'x'].map((k) => (
                    <Checkbox
                      key={k}
                      checked={chmodFor.bits[g][k]}
                      onChange={() => setChmodBit(g, k)}
                    >
                      {{ r: '读取', w: '写入', x: '执行' }[k]}
                    </Checkbox>
                  ))}
                </div>
              </div>
            ))}

            {chmodFor.entry.is_dir && (
              <div className="chmod-rec">
                <Checkbox
                  checked={chmodFor.recursive}
                  onChange={(e) => setChmodFor((c) => ({
                    ...c, recursive: e.target.checked,
                  }))}
                >
                  递归设置子目录
                </Checkbox>
                {chmodFor.recursive && (
                  <Radio.Group
                    className="chmod-apply"
                    value={chmodFor.applyTo}
                    onChange={(e) => setChmodFor((c) => ({
                      ...c, applyTo: e.target.value,
                    }))}
                  >
                    <Radio value="all">应用到文件和目录</Radio>
                    <Radio value="files">只应用到文件</Radio>
                    <Radio value="dirs">只应用到目录</Radio>
                  </Radio.Group>
                )}
              </div>
            )}
          </div>
        )}
      </Modal>
    </div>
  );
}
