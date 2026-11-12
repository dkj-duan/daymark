import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Button, Checkbox, Dropdown, Input, Modal,
  Radio, Space, Tooltip,
} from 'antd';
import {
  DeleteOutlined, DownloadOutlined, EditOutlined, EnterOutlined,
  FileAddOutlined, FolderAddOutlined, FolderFilled,
  FolderOpenOutlined, InboxOutlined, KeyOutlined, PlusOutlined,
  ReloadOutlined, SearchOutlined, UploadOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import SshFileTree from '../features/ssh/SshFileTree.jsx';
import TransferBar from '../features/ssh/TransferBar.jsx';
import { nativePaths, stageDroppedItems } from '../features/ssh/dropStage.js';
import { FileTypeIcon } from '../lib/fileIcons.jsx';import {
  bitsToMode, fmtMode, fmtModeFull, fmtMtime, fmtSize, joinRemote,
  looksLikePath, modeToBits, normRemote, typeLabel,
} from '../features/ssh/sftpFs.js';

/** 速度：字节/秒 → 「1.8 MB/s」 */
const fmtSpeed = (bps) => (bps > 0 ? `${fmtSize(bps)}/s` : '');

/** 剩余时间：秒 → 「12s」/「1 分 30 秒」/「1 小时」 */
const fmtEta = (sec) => {
  const s = Math.max(1, Math.round(sec));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)} 分 ${s % 60} 秒`;
  return `${Math.floor(s / 3600)} 小时 ${Math.round((s % 3600) / 60)} 分`;
};

const STATUS_TEXT = {
  running: '上传中',
  done: '已完成',
  error: '失败',
  cancelled: '已取消',
};

/* 内置编辑器按需加载：CodeMirror + 语言包很大，不打开文件就不该进主包 */
const SshFileEditor = React.lazy(() => import('../features/ssh/SshFileEditor.jsx'));

/**
 * SFTP 面板：底坞「文件」页签（FinalShell 式双栏）。
 *   左：远端目录树（懒加载，见 SshFileTree）
 *   右：文件表格（文件名 / 大小 / 类型 / 修改时间 / 权限）
 * 能力不变：拖放/多选/整夹上传与进度；搜索过滤 + 路径直达；
 *          右键新建文件/文件夹、重命名、改权限、删除（二次确认）。
 * 纯函数（路径/格式化）在 features/ssh/sftpFs.js，树在 features/ssh/SshFileTree.jsx。
 */
export default function SshSftpPanel({
  list, busy, connected, sessionId,
  onNavigate, onReload, onUploadFiles, onUploadFolder,
  onDropPaths, transfers, onCancelTransfer, dragOver, onDragStateChange,
  onDownload,
}) {
  const { message } = AntApp.useApp();
  const jobs = (transfers || []).filter((j) => j && j.status && j.status !== 'idle');
  // 上传是单槽（后端一次一个上传任务），进行中就别再点；下载不受影响
  const uploadActive = jobs.some((j) => j.kind === 'up' && j.status === 'running');
  const [query, setQuery] = useState('');
  const [nameModal, setNameModal] = useState(null); // { kind: 'dir'|'file' }
  const [nameDraft, setNameDraft] = useState('');
  const [activeName, setActiveName] = useState('');   // 单击选中（双击才进目录）
  const [renameFor, setRenameFor] = useState(null);  // { entry, path }
  const [renameDraft, setRenameDraft] = useState('');
  const [chmodFor, setChmodFor] = useState(null);    // { entry, path, bits, recursive, applyTo }
  const [chmodBusy, setChmodBusy] = useState(false);
  const [editFile, setEditFile] = useState(null);    // { name, path } 内置编辑器
  const watchSeenRef = useRef({});                   // watch_id -> { rev, err }
  const onReloadRef = useRef(onReload);
  onReloadRef.current = onReload;
  const curPath = normRemote(list?.path || '/');
  const entries = list?.entries || [];

  // 换目录时清空过滤与选中，避免残留
  useEffect(() => { setQuery(''); setActiveName(''); }, [curPath]);

  const visible = useMemo(() => {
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
  }, [entries, query, curPath]);

  const selected = entries.find((e) => e.name === activeName) || null;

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

  const handleDrop = async (e) => {
    e.preventDefault();
    e.stopPropagation();
    onDragStateChange?.(false);
    const dt = e.dataTransfer;
    if (!dt) return;
    const native = nativePaths(dt);
    if (native.length) {
      onDropPaths?.(native);
      return;
    }
    const hasPayload = (dt.files && dt.files.length)
      || Array.from(dt.items || []).some((it) => it.kind === 'file');
    if (!hasPayload) {
      onDropPaths?.([], { hint: true });
      return;
    }
    /* WebView2 的 drop 事件没有 File.path（Electron 才有），webkitGetAsEntry
       的 fullPath 是页面内虚拟路径、后端根本找不到——所以把字节流到
       /api/ssh/sftp/stage 换回真实暂存路径，再走既有批量上传 job。 */
    const stageKey = 'ssh-drop-stage';
    let lastTick = 0;
    const timer = setTimeout(() => {
      message.loading({ content: '正在暂存拖入的文件…', key: stageKey, duration: 0 });
    }, 250);
    try {
      const { paths, emptyTops } = await stageDroppedItems(dt, ({ count }) => {
        const now = Date.now();
        if (now - lastTick < 400) return;
        lastTick = now;
        message.loading({
          content: `正在暂存拖入的文件… 已处理 ${count} 个`,
          key: stageKey, duration: 0,
        });
      });
      if (!paths.length) {
        message.info(emptyTops ? '拖入的目录里没有文件' : '没有可上传的文件');
        return;
      }
      if (emptyTops) message.info(`已跳过 ${emptyTops} 个空目录`);
      onDropPaths?.(paths);
    } catch (err) {
      message.error(err.message || '拖入文件暂存失败');
    } finally {
      clearTimeout(timer);
      message.destroy(stageKey);
    }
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

  /* 系统编辑器自动回传：后端下载副本 → 默认程序打开 → 监听保存写回。
     这里只轮询保存事件做提示与目录刷新（上传本身在服务端线程里跑）。 */
  useEffect(() => {
    if (!connected || !sessionId) return undefined;
    let alive = true;
    let fails = 0;
    let stopping = false;
    let timer = null;
    const tick = async () => {
      try {
        const d = await api('GET',
          `/api/ssh/sftp/edit/watches?session_id=${encodeURIComponent(sessionId)}`);
        fails = 0;
        for (const w of d.watches || []) {
          const seen = watchSeenRef.current;
          const key = w.watch_id;
          if (seen[key] === undefined) {
            /* 首次见到只记基线：页面刷新后不该把历史事件当成本次保存刷一遍 toast */
            seen[key] = { rev: w.rev, err: w.error || '' };
            if (w.status === 'error' && w.error) {
              message.error(`自动回传失败：${w.error}`);
            }
            continue;
          }
          if (w.rev > seen[key].rev) {
            seen[key].rev = w.rev;
            seen[key].err = '';
            message.success(
              `已自动回传：${String(w.remote_path || '').split('/').pop()}`);
            onReloadRef.current?.();
          }
          if (w.error && w.error !== seen[key].err) {
            seen[key].err = w.error;
            message.error(`自动回传失败：${w.error}`);
          }
        }
      } catch (e) {
        fails += 1;
        if (fails >= 3 && !stopping) {
          stopping = true;
          message.warning(`保存监听状态查询失败：${e.message || '请检查连接'}`);
          return;
        }
      }
      if (alive && !stopping) timer = setTimeout(tick, 2000);
    };
    timer = setTimeout(tick, 2000);
    return () => {
      alive = false;
      if (timer) clearTimeout(timer);
    };
  }, [connected, sessionId, message]);

  const openSystemEdit = async (entry) => {
    if (!sessionId) { message.warning('请先连接服务器'); return; }
    try {
      await api('POST', '/api/ssh/sftp/edit/open', {
        session_id: sessionId,
        remote_path: joinRemote(curPath, entry.name),
      });
      message.info(
        `已用系统编辑器打开 ${entry.name}；保存后自动回传（需保持连接）`);
    } catch (e) {
      message.error(e.message || '打开失败');
    }
  };

  /** antd 菜单配置：entry=null 表示空白区（只留新建）。
      不用 divider——antd 分隔线在窄面板里会撑出大空隙，看起来像断层。 */
  const menuFor = (entry) => ({
    items: (() => {
      const items = [
        { key: 'new-dir', icon: <FolderAddOutlined />, label: '新建文件夹' },
        { key: 'new-file', icon: <FileAddOutlined />, label: '新建文件' },
      ];
      if (entry) {
        if (entry.is_dir) {
          items.push({
            key: 'open', icon: <FolderOpenOutlined />, label: '打开文件夹',
          });
          items.push({
            key: 'dl', icon: <DownloadOutlined />, label: '下载整个文件夹到电脑',
          });
        } else {
          items.push({
            key: 'dl', icon: <DownloadOutlined />, label: '下载到电脑',
          });
          items.push({
            key: 'edit', icon: <EditOutlined />,
            label: '用系统编辑器打开（自动回传）',
          });
        }
        items.push({
          key: 'rename', icon: <EditOutlined />, label: '重命名…',
        });
        items.push({
          key: 'chmod', icon: <KeyOutlined />, label: '修改权限…',
        });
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
      if (key === 'dl') {          // 文件与目录都走后台下载
        onDownload(entry);
        return;
      }
      if (key === 'edit' && !entry.is_dir) { openSystemEdit(entry); return; }
      if (key === 'rename') { openRename(entry); return; }
      if (key === 'chmod') { openChmod(entry); return; }
      if (key === 'del') askDelete(entry);
    },
  });

  const crumbs = (() => {
    const parts = curPath.split('/').filter(Boolean);
    const out = [{ name: '根目录', path: '/' }];
    let acc = '';
    for (const part of parts) {
      acc += `/${part}`;
      out.push({ name: part, path: acc });
    }
    return out;
  })();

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
      {/* 工具条：面包屑 + 搜索 + 动作（FinalShell 顶部一行） */}
      <div className="ssh-fm-bar">
        <div className="ssh-sftp-crumbs">
          {crumbs.map((c, i) => (
            <span key={c.path} className="crumb">
              {i > 0 && <span className="sep">/</span>}
              <button type="button"
                className={i === crumbs.length - 1 ? ' on' : ''}
                onClick={() => { setQuery(''); onNavigate(c.path); }}>
                {c.name}
              </button>
            </span>
          ))}
        </div>
        <div className="ssh-fm-acts">
          <Input
            size="small"
            allowClear
            className="ssh-fm-search"
            prefix={<SearchOutlined style={{ color: 'var(--text3)' }} />}
            placeholder="过滤本目录 · 输 /路径 回车直达"
            value={query}
            disabled={!connected && !entries.length}
            onChange={(e) => setQuery(e.target.value)}
            onPressEnter={submitSearch}
          />
          {query.trim() && looksLikePath(query) && (
            <Tooltip title="按路径跳转">
              <Button size="small" type="text" icon={<EnterOutlined />}
                onClick={submitSearch} />
            </Tooltip>
          )}
          <span className="divider" />
          <Tooltip title="刷新">
            <Button size="small" type="text" icon={<ReloadOutlined />}
              onClick={onReload} />
          </Tooltip>
          <Tooltip title="上传文件到当前目录（可多选）">
            <Button size="small" type="text" icon={<UploadOutlined />}
              disabled={!connected || uploadActive}
              onClick={onUploadFiles} />
          </Tooltip>
          <Tooltip title="上传整个文件夹（保留目录结构）">
            <Button size="small" type="text" icon={<FolderAddOutlined />}
              disabled={!connected || uploadActive}
              onClick={onUploadFolder} />
          </Tooltip>
          <Tooltip title="新建">
            <Dropdown trigger={['click']} menu={menuFor(null)} disabled={!connected}>
              <Button size="small" type="text" icon={<PlusOutlined />} />
            </Dropdown>
          </Tooltip>
        </div>
      </div>

      {jobs.length > 0 && (
        <div className="ssh-transfers">
          {jobs.map((j) => (
            <TransferBar key={j.kind} job={j} onCancel={onCancelTransfer} />
          ))}
        </div>
      )}

      {/* 双栏主体：左目录树 / 右文件表格 */}
      <div className="ssh-fm-body">
        <div className="ssh-fm-tree-wrap">
          <div className="ssh-fm-col-t">目录</div>
          <SshFileTree
            sessionId={sessionId}
            curPath={curPath}
            onNavigate={(p) => { setQuery(''); onNavigate(p); }}
          />
        </div>

        <div className="ssh-fm-main">
          <div className="ssh-fm-thead">
            <span className="c-name">文件名</span>
            <span className="c-size">大小</span>
            <span className="c-type">类型</span>
            <span className="c-time">修改时间</span>
            <span className="c-mode">权限</span>
            <span className="c-acts" />
          </div>

          {/* 空白区右键：antd 原生 contextMenu（挂到列表容器，弹层进 body，宽度正常） */}
          <Dropdown
            trigger={['contextMenu']}
            menu={menuFor(null)}
            overlayClassName="ssh-sftp-ctx-menu"
            disabled={!connected}
            getPopupContainer={() => document.body}
          >
            <div className="ssh-fm-rows ssh-scroll">
              {busy ? (
                <div className="ssh-sftp-empty">读取中…</div>
              ) : !entries.length ? (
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
                visible.map((e) => {
                  return (
                  /* 行级右键菜单必须和外层「空白区」菜单隔离：
                     直接嵌套两个 Dropdown 时事件会一路冒泡，行菜单和
                     空白菜单会同时弹出（用户实拍：两份菜单叠在一起）。
                     这层 wrapper 只做冒泡截断，不承担布局。 */
                  <div key={e.name} className="ssh-fm-rowwrap"
                    onContextMenu={(ev) => ev.stopPropagation()}>
                  <Dropdown
                    trigger={['contextMenu']}
                    menu={menuFor(e)}
                    overlayClassName="ssh-sftp-ctx-menu"
                    disabled={!connected}
                    getPopupContainer={() => document.body}
                  >
                    <div
                      className={`ssh-fm-row${e.is_dir ? ' dir' : ''}${activeName === e.name ? ' act' : ''}`}
                      onClick={() => setActiveName(e.name)}
                      onDoubleClick={() => {
                        if (e.is_dir) {
                          // 双击进入文件夹（单击只选中，与资源管理器一致）
                          setQuery('');
                          onNavigate(joinRemote(curPath, e.name));
                          return;
                        }
                        // 双击文件 → 内置编辑器（Ctrl+S 写回远端）
                        setEditFile({ name: e.name, path: joinRemote(curPath, e.name) });
                      }}
                    >
                      <span className="c-name">
                        <span className={`ico${e.is_dir ? ' dir' : ' plain'}`}>
                          {e.is_dir ? <FolderFilled /> : <FileTypeIcon name={e.name} />}
                        </span>
                        <span className="nm" title={e.name}>{e.name}</span>
                      </span>
                      <span className="c-size">{e.is_dir ? '—' : fmtSize(e.size)}</span>
                      <span className="c-type">{typeLabel(e)}</span>
                      <span className="c-time">{fmtMtime(e.mtime)}</span>
                      <span className="c-mode">{fmtModeFull(e.mode, e.is_dir)}</span>
                      <span className="c-acts">
                        {e.is_dir && (
                          <Tooltip title="下载整个文件夹（后台任务，可继续操作）">
                            <Button size="small" type="text"
                              icon={<DownloadOutlined />}
                              onClick={(ev) => { ev.stopPropagation(); onDownload(e); }} />
                          </Tooltip>
                        )}
                        {!e.is_dir && (
                          <>
                            <Tooltip title="下载到电脑（后台任务，完成后自动打开目录）">
                              <Button size="small" type="text"
                                icon={<DownloadOutlined />}
                                onClick={(ev) => { ev.stopPropagation(); onDownload(e); }} />
                            </Tooltip>
                            <Tooltip title="删除">
                              <Button size="small" type="text" danger
                                icon={<DeleteOutlined />}
                                onClick={(ev) => { ev.stopPropagation(); askDelete(e); }} />
                            </Tooltip>
                          </>
                        )}
                      </span>
                    </div>
                  </Dropdown>
                  </div>
                  );
                })
              )}
              {query.trim() && visible.length > 0 && entries.length > 0 && (
                <div className="ssh-sftp-filterbar">
                  {visible.length}/{entries.length} 项匹配
                  <button type="button" onClick={() => setQuery('')}>清空</button>
                </div>
              )}
              {dragOver && entries.length > 0 && (
                <div className="ssh-sftp-drophint">
                  <InboxOutlined /> 松开上传到当前目录
                </div>
              )}
            </div>
          </Dropdown>
        </div>
      </div>

      {/* 面板状态条：当前路径 / 项数 / 选中详情（FinalShell 底部那行） */}
      <div className="ssh-fm-status">
        <span className="p" title={curPath}>{curPath}</span>
        <span className="sep">·</span>
        <span>{entries.length} 项</span>
        <span className="spacer" />
        {selected ? (
          <span className="sel" title={selected.name}>
            {selected.name} · {selected.is_dir ? '文件夹' : fmtSize(selected.size)}
            {' · '}{fmtModeFull(selected.mode, selected.is_dir)}
          </span>
        ) : (
          <span className="dim">双击文件夹进入 · 右键更多操作</span>
        )}
      </div>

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

      {/* 内置编辑器：双击文件打开，Ctrl+S 写回远端（按需加载，不打开不下载） */}
      {editFile && (
        <React.Suspense fallback={null}>
          <SshFileEditor
            open
            sessionId={sessionId}
            file={editFile}
            onClose={() => setEditFile(null)}
            onSaved={() => onReload()}
          />
        </React.Suspense>
      )}
    </div>
  );
}
