import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Button, Checkbox, Dropdown, Input,
  Radio, Tooltip,
} from 'antd';
import {
  CopyOutlined, DeleteOutlined, DownloadOutlined, EditOutlined, RobotOutlined,
  MenuFoldOutlined, MenuUnfoldOutlined, UploadOutlined,
  CaretDownOutlined, CaretUpOutlined,
  FileAddOutlined, FolderAddOutlined, FolderFilled,
  FolderOpenOutlined, InboxOutlined, KeyOutlined, PlusOutlined,
  ReloadOutlined, SearchOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import SshFileTree from '../features/ssh/SshFileTree.jsx';
import { SftpActionDialog, SftpNameDialog } from '../features/ssh/SftpActionDialog.jsx';
import SftpAddressBar from '../features/ssh/SftpAddressBar.jsx';
import { readPref, writePref } from '../features/ssh/workspace.js';
import { writeClipboard } from '../features/ssh/termCopy.js';
import { nativePaths, stageDroppedItems } from '../features/ssh/dropStage.js';
import { FileTypeIcon } from '../lib/fileIcons.jsx';
import {
  bitsToMode, fmtMode, fmtModeFull, fmtMtime, fmtSize, joinRemote,
  looksLikePath, modeToBits, normRemote, sortRemoteFiles, typeLabel,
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

function FileSortButton({ column, label, sort, onSort }) {
  const direction = sort?.key === column ? sort.direction : 0;
  return (
    <button type="button" className={`c-${column} ssh-fm-sort${direction ? ' on' : ''}`}
      aria-label={`按${label}排序${direction ? (direction > 0 ? '，升序' : '，降序') : ''}`}
      onClick={() => onSort({ key: column, direction: direction === 1 ? -1 : 1 })}>
      {label}{direction === 1 && <CaretUpOutlined />}{direction === -1 && <CaretDownOutlined />}
    </button>
  );
}

/**
 * SFTP 面板：底坞「文件」页签（FinalShell 式双栏）。
 *   左：远端目录树（懒加载，见 SshFileTree）
 *   右：文件表格（文件名 / 大小 / 类型 / 修改时间 / 权限）
 * 拖放/整夹上传与进度；Ctrl/Shift 多选；搜索过滤 + 路径直达；
 *          右键新建文件/文件夹、下载、重命名、改权限、删除（二次确认）。
 * 纯函数（路径/格式化）在 features/ssh/sftpFs.js，树在 features/ssh/SshFileTree.jsx。
 */
export default function SshSftpPanel({
  list, busy, error, connected, sessionId,
  onNavigate, onReload, onDropPaths, dragOver, onDragStateChange,
  onEditFile, onSelectionChange, onDownload, onUploadFiles, onUploadFolder,
  history, hostKey, onAnalyze,
}) {
  const { message, modal } = AntApp.useApp();
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState(null);
  const [tree, setTree] = useState(() => readPref('fileTree', true));
  const [nameTarget, setNameTarget] = useState(null);
  const [activeName, setActiveName] = useState('');
  const [selectedNames, setSelectedNames] = useState([]);
  const selectionAnchor = useRef('');
  const [chmodFor, setChmodFor] = useState(null);    // { entry, path, bits, recursive, applyTo }
  const [chmodBusy, setChmodBusy] = useState(false);
  const chmodInFlight = useRef(false);
  const [watchVersion, setWatchVersion] = useState(0);
  const watchSeenRef = useRef({});                   // watch_id -> { rev, err }
  const onReloadRef = useRef(onReload);
  onReloadRef.current = onReload;
  const curPath = normRemote(list?.path || '/');
  const entries = useMemo(() => list?.entries || [], [list]);
  const canAct = connected && !!list && !busy;

  // 换目录时清空过滤与选中，避免残留
  useEffect(() => {
    setQuery('');
    setActiveName('');
    setSelectedNames([]);
    selectionAnchor.current = '';
  }, [curPath]);
  useEffect(() => {
    setSelectedNames([]);
    selectionAnchor.current = '';
  }, [query]);

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    const matching = !q || looksLikePath(query) ? entries
      : entries.filter((entry) => entry.name.toLowerCase().includes(q));
    return sort ? sortRemoteFiles(matching, sort.key, sort.direction) : matching;
  }, [entries, query, sort]);

  const selected = useMemo(() => new Set(selectedNames), [selectedNames]);
  const selectedEntries = useMemo(() => (canAct
    ? visible.filter((entry) => selected.has(entry.name)) : []),
  [canAct, visible, selected]);

  useEffect(() => {
    onSelectionChange?.(selectedEntries);
  }, [selectedEntries, onSelectionChange]);
  useEffect(() => () => onSelectionChange?.([]), [onSelectionChange]);

  const selectEntry = (entry, event) => {
    const names = visible.map((item) => item.name);
    const savedAnchor = selectionAnchor.current || activeName;
    const anchor = names.includes(savedAnchor) ? savedAnchor : entry.name;
    if (event?.shiftKey) {
      const from = names.indexOf(anchor);
      const to = names.indexOf(entry.name);
      const range = names.slice(Math.min(from, to), Math.max(from, to) + 1);
      setSelectedNames((current) => (event.ctrlKey || event.metaKey
        ? [...new Set([...current, ...range])]
        : range));
    } else if (event?.ctrlKey || event?.metaKey) {
      setSelectedNames((current) => (current.includes(entry.name)
        ? current.filter((name) => name !== entry.name)
        : [...current, entry.name]));
      selectionAnchor.current = entry.name;
    } else {
      setSelectedNames([entry.name]);
      selectionAnchor.current = entry.name;
    }
    setActiveName(entry.name);
  };

  const selectContextEntry = (entry) => {
    if (!selectedNames.includes(entry.name)) {
      setSelectedNames([entry.name]);
      selectionAnchor.current = entry.name;
    }
    setActiveName(entry.name);
  };

  const submitSearch = () => {
    if (query.trim() && visible.length === 1 && visible[0].is_dir) {
      onNavigate(joinRemote(curPath, visible[0].name));
    }
  };

  const handleDrop = async (e) => {
    e.preventDefault();
    e.stopPropagation();
    onDragStateChange?.(false);
    if (!canAct) return;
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
    if (canAct) setNameTarget({ kind, path: curPath });
  };

  const selectOpen = (entry) => {
    if (!canAct) return;
    const path = joinRemote(curPath, entry.name);
    if (entry.is_dir) onNavigate(path);
    else onEditFile({ name: entry.name, path });
  };

  const openRename = (entry) => {
    if (canAct) setNameTarget({ kind: 'rename', name: entry.name, path: joinRemote(curPath, entry.name) });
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
    if (!chmodFor || chmodInFlight.current) return;
    const mode = bitsToMode(chmodFor.bits);
    chmodInFlight.current = true;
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
      chmodInFlight.current = false;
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

  const askDelete = (entriesToDelete) => {
    const targets = (Array.isArray(entriesToDelete) ? entriesToDelete : [entriesToDelete])
      .filter(Boolean);
    if (!sessionId || !targets.length) return;
    const paths = targets.map((entry) => joinRemote(curPath, entry.name));
    const isDir = targets.length === 1 && !!targets[0].is_dir;
    modal.confirm({
      title: targets.length > 1 ? `删除所选 ${targets.length} 项？`
        : isDir ? '删除整个文件夹？' : '删除这个文件？',
      className: 'ssh-fm-dialog',
      content: (
        <div>
          <div className="ssh-fm-target">
            {paths.slice(0, 5).map((path) => <div key={path}>{path}</div>)}
            {paths.length > 5 && <div>以及另外 {paths.length - 5} 项</div>}
          </div>
          <p>{targets.length > 1
            ? '所选文件和文件夹将永久删除。'
            : isDir ? '文件夹及其内容将永久删除。' : '此文件将永久删除。'}</p>
        </div>
      ),
      okText: '确认删除',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: async () => {
        let removed = 0;
        const failures = [];
        for (const remote_path of paths) {
          try {
            await api('POST', '/api/ssh/sftp/delete', { session_id: sessionId, remote_path });
            removed += 1;
          } catch (error) {
            failures.push(error);
          }
        }
        if (failures.length) {
          message.error(`已删除 ${removed} 项，${failures.length} 项失败：${failures[0].message || '请检查连接'}`);
        } else if (targets.length > 1) {
          message.success(`已删除 ${removed} 项`);
        } else if (isDir) {
          message.success('已删除文件夹');
        } else {
          message.success('已删除文件');
        }
        setSelectedNames([]);
        setActiveName('');
        onReload();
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
        if (!alive) return;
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
        if (!d.watches?.some((w) => w.status === 'watching')) return;
      } catch (e) {
        if (!alive) return;
        fails += 1;
        if (fails >= 3 && !stopping) {
          stopping = true;
          message.warning(`保存监听状态查询失败：${e.message || '请检查连接'}`);
          return;
        }
      }
      if (alive && !stopping) timer = setTimeout(tick, 2000);
    };
    void tick();
    return () => {
      alive = false;
      if (timer) clearTimeout(timer);
    };
  }, [connected, sessionId, message, watchVersion]);

  const openSystemEdit = async (entry) => {
    if (!sessionId) { message.warning('请先连接服务器'); return; }
    try {
      const opened = await api('POST', '/api/ssh/sftp/edit/open', {
        session_id: sessionId,
        remote_path: joinRemote(curPath, entry.name),
      });
      watchSeenRef.current[opened.watch_id] = { rev: 0, err: '' };
      setWatchVersion((value) => value + 1);
      message.info(
        `已用系统编辑器打开 ${entry.name}；保存后自动回传（需保持连接）`);
    } catch (e) {
      message.error(e.message || '打开失败');
    }
  };

  /** antd 菜单配置：entry=null 表示空白区（只留新建）。
      不用 divider——antd 分隔线在窄面板里会撑出大空隙，看起来像断层。 */
  const menuFor = (entry, targetEntries = entry ? [entry] : []) => ({
    items: (() => {
      const items = [
        { key: 'new-dir', icon: <FolderAddOutlined />, label: '新建文件夹' },
        { key: 'new-file', icon: <FileAddOutlined />, label: '新建文件' },
      ];
      if (entry) {
        const multiple = targetEntries.length > 1;
        const download = {
          key: 'download', icon: <DownloadOutlined />,
          label: multiple ? `下载 ${targetEntries.length} 项` : '下载',
        };
        if (multiple) {
          items.push(
            download,
            { key: 'del', icon: <DeleteOutlined />, label: `删除 ${targetEntries.length} 项…`, danger: true },
          );
          return items;
        }
        if (entry.is_dir) {
          items.push({
            key: 'open', icon: <FolderOpenOutlined />, label: '打开文件夹',
          });
        } else {
          items.push({ key: 'open', icon: <EditOutlined />, label: '在线编辑' });
          items.push({ key: 'analyze', icon: <RobotOutlined />, label: 'AI 解读文件…' });
          items.push({
            key: 'edit', icon: <EditOutlined />,
            label: '用系统编辑器打开（自动回传）',
          });
        }
        items.push(download);
        items.push({ key: 'copy', icon: <CopyOutlined />, label: '复制完整路径' });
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
      if (!entry || !canAct) return;
      if (key === 'download') { onDownload(targetEntries); return; }
      if (key === 'del') { askDelete(targetEntries); return; }
      if (targetEntries.length > 1) return;
      if (key === 'open') { selectOpen(entry); return; }
      if (key === 'analyze') { onAnalyze(entry); return; }
      if (key === 'copy') {
        writeClipboard(joinRemote(curPath, entry.name)).then(ok => (
          ok ? message.success('路径已复制') : message.warning('写入剪贴板失败')));
        return;
      }
      if (key === 'edit' && !entry.is_dir) { openSystemEdit(entry); return; }
      if (key === 'rename') { openRename(entry); return; }
      if (key === 'chmod') { openChmod(entry); return; }
    },
  });

  return (
    <div
      className={`ssh-sftp-pane${dragOver ? ' drag-over' : ''}`}
      onDragOver={(e) => {
        if (!canAct) return;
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
      <div className="ssh-fm-bar">
        <Button className="sf-tree-toggle" size="small" type="text"
          icon={tree ? <MenuFoldOutlined /> : <MenuUnfoldOutlined />} aria-expanded={tree}
          title={tree ? '隐藏目录树' : '显示目录树'} aria-label={tree ? '隐藏目录树' : '显示目录树'}
          onClick={() => { setTree(!tree); writePref('fileTree', !tree); }} />
        <SftpAddressBar path={curPath} query={query} onFilter={setQuery}
          history={history} hostKey={hostKey} busy={busy}
          onFilterEnter={submitSearch} onNavigate={onNavigate} connected={connected} />
        <div className="ssh-fm-acts" role="toolbar" aria-label="远程目录操作">
          <Button size="small" type="text" icon={<ReloadOutlined spin={busy} />} title="刷新远程目录"
            disabled={!connected || busy} onClick={onReload} aria-label="刷新远程目录" />
          <Dropdown trigger={['click']} disabled={!canAct} menu={{ items: [
            { key: 'file', label: '上传文件', onClick: () => onUploadFiles() },
            { key: 'folder', label: '上传文件夹', onClick: () => onUploadFolder() },
          ] }}>
            <Button size="small" icon={<UploadOutlined />} aria-label="上传" title="上传" disabled={!canAct}>上传</Button>
          </Dropdown>
          <Dropdown trigger={['click']} menu={menuFor(null)} disabled={!canAct}>
            <Button size="small" icon={<PlusOutlined />} aria-label="新建">新建</Button>
          </Dropdown>
        </div>
      </div>

      {error && <div className="ssh-fm-error" role="alert">
        <span>{error}</span><Button size="small" type="link" onClick={onReload}>重试</Button>
      </div>}

      <div className="ssh-fm-workspace">
      {/* 文件浏览区：目录树 + 文件列表 */}
      <div className="ssh-fm-body">
        <div className="ssh-fm-tree-wrap" hidden={!tree}>
          <div className="ssh-fm-col-t">目录</div>
          <SshFileTree
            sessionId={sessionId}
            curPath={curPath}
            onNavigate={(p) => { setQuery(''); onNavigate(p); }}
          />
        </div>

        <div className="ssh-fm-main">
          <div className="ssh-fm-thead">
            {[['name', '文件名'], ['size', '大小']].map(([key, label]) => (
              <FileSortButton key={key} column={key} label={label} sort={sort} onSort={setSort} />
            ))}
            <span className="c-type">类型</span>
            <FileSortButton column="time" label="修改时间" sort={sort} onSort={setSort} />
            <span className="c-mode">权限</span>
          </div>

          {/* 空白区右键：antd 原生 contextMenu（挂到列表容器，弹层进 body，宽度正常） */}
          <Dropdown
            trigger={['contextMenu']}
            menu={menuFor(null)}
            overlayClassName="ssh-sftp-ctx-menu"
            disabled={!canAct}
            getPopupContainer={() => document.body}
          >
            <div key={curPath} className="ssh-fm-rows ssh-scroll" aria-busy={busy} onKeyDown={(event) => {
              if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'a') {
                event.preventDefault();
                const names = visible.map((entry) => entry.name);
                setSelectedNames(names);
                setActiveName(names[names.length - 1] || '');
                selectionAnchor.current = names[0] || '';
              } else if (event.key === 'Delete' && selectedEntries.length) {
                event.preventDefault();
                askDelete(selectedEntries);
              } else if (event.key === 'Escape') {
                setSelectedNames([]);
                setActiveName('');
                selectionAnchor.current = '';
              }
            }}>
              {busy && !list ? (
                <div className="sf-loading" role="status" aria-label="正在读取目录"><i /><i /><i /></div>
              ) : error && !list ? null : !entries.length ? (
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
                          ? '目录为空，可拖入文件或点击上传'
                          : '连接后可浏览远端文件'}
                      </span>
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
                    onContextMenu={(ev) => { ev.stopPropagation(); selectContextEntry(e); }}>
                  <Dropdown
                    trigger={['contextMenu']}
                    menu={menuFor(e, selected.has(e.name) ? selectedEntries : [e])}
                    overlayClassName="ssh-sftp-ctx-menu"
                    disabled={!canAct}
                    getPopupContainer={() => document.body}
                  >
                    <div
                      className={`ssh-fm-row${e.is_dir ? ' dir' : ''}${selected.has(e.name) ? ' act' : ''}`}
                      role="button" tabIndex={canAct ? 0 : -1} aria-pressed={selected.has(e.name)}
                      onClick={(event) => selectEntry(e, event)}
                      onDoubleClick={() => selectOpen(e)}
                      onKeyDown={(event) => {
                        if (!canAct) return;
                        if (event.key === ' ' && (event.ctrlKey || event.metaKey)) {
                          event.preventDefault();
                          selectEntry(e, { ctrlKey: true });
                          return;
                        }
                        if (!['Enter', ' ', 'F2'].includes(event.key)) return;
                        event.preventDefault();
                        if (event.key === 'Enter') selectOpen(e);
                        if (event.key === ' ') selectEntry(e, event);
                        if (event.key === 'F2') openRename(e);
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
                    </div>
                  </Dropdown>
                  </div>
                  );
                })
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

      </div>

      {nameTarget && (
        <SftpNameDialog target={nameTarget} sessionId={sessionId} onClose={() => setNameTarget(null)}
          onSaved={(name) => { setNameTarget(null); setActiveName(name); onReload(); }} />
      )}
      {chmodFor && (
        <SftpActionDialog title="修改文件权限" path={chmodFor.path} label="保存权限" busy={chmodBusy}
          onSubmit={submitChmod} onCancel={() => setChmodFor(null)}>
          <div className="ssh-sftp-chmod">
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
                      disabled={chmodBusy}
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
                  disabled={chmodBusy}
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
                    disabled={chmodBusy}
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
        </SftpActionDialog>
      )}
    </div>
  );
}
