import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { usePagePending } from '../components/PagePreparation.jsx';
import {
  App as AntApp, Button, Dropdown, Empty, Progress, Result, Segmented, Select,
} from 'antd';
import {
  AppstoreOutlined, BarsOutlined, CheckSquareOutlined, CloudDownloadOutlined,
  CloudServerOutlined, CloudSyncOutlined, CloudUploadOutlined, DeleteOutlined,
  ReloadOutlined, StopOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { takePendingDrop } from '../lib/dropHandoff.js';
import PageHead from '../components/PageHead.jsx';
import SearchInput from '../components/SearchInput.jsx';
import { fmtBytes, rowType, TYPE_LABEL } from './upload/constants.jsx';
import {
  cancelUpload, enqueueUploads, getUploadState, setUploadMinimized,
  subscribeUpload, uploadBusy,
} from './upload/manager.js';
import UploadInfoModal from './upload/UploadInfoModal.jsx';
import FileDetailModal from './upload/FileDetailModal.jsx';
import FilePreviewModal from './upload/FilePreviewModal.jsx';
import ShareModal from './upload/ShareModal.jsx';
import FileListView from './upload/FileListView.jsx';
import FileGridView from './upload/FileGridView.jsx';
import '../styles/upload.css';

/* 文件库（工具箱）：支持多文件批量队列上传、拖拽/Ctrl+V 粘贴上传、
   分类 + 状态筛选 + 多维排序、批量勾选删除、音频/视频/图片/PDF/文本预览
   与 ←/→ 切换、二维码分享及 Markdown 引用复制。 */

const VIEW_KEY = 'vigil_upload_view';
const SORT_KEY = 'vigil_upload_sort';

function readView() {
  try {
    return localStorage.getItem(VIEW_KEY) === 'grid' ? 'grid' : 'list';
  } catch {
    return 'list';
  }
}

function readSort() {
  try {
    return localStorage.getItem(SORT_KEY) || 'newest';
  } catch {
    return 'newest';
  }
}

export default function UploadPage({ go, focus }) {
  const { message, modal } = AntApp.useApp();
  const [cfg, setCfg] = useState(null);
  const [initialListReady, setInitialListReady] = useState(false);
  usePagePending(!initialListReady);
  const [files, setFiles] = useState([]);
  const [refreshing, setRefreshing] = useState(false);
  const [query, setQuery] = useState('');
  const [cat, setCat] = useState('all');
  const [onlyFailed, setOnlyFailed] = useState(false);
  const [sortBy, setSortBy] = useState(readSort);
  const [view, setView] = useState(readView);   // list | grid
  const [upl, setUpl] = useState(getUploadState());
  const [pickOpen, setPickOpen] = useState(false);
  const [initFiles, setInitFiles] = useState([]); // 拖放/粘贴预填文件数组
  const [editing, setEditing] = useState(null);
  const [previewing, setPreviewing] = useState(null);
  const [sharing, setSharing] = useState(null);
  const [saving, setSaving] = useState(false);
  const [freshId, setFreshId] = useState(null);
  const [dragOver, setDragOver] = useState(false);
  const [syncing, setSyncing] = useState('');   // '' | push | pull
  const [selectMode, setSelectMode] = useState(false);
  const [selectedIds, setSelectedIds] = useState(() => new Set());
  const [batchDeleting, setBatchDeleting] = useState(false);
  const dragDepth = useRef(0);
  const pollRef = useRef(null);
  const syncTimerRef = useRef(null);
  const seenEvent = useRef(getUploadState().event?.seq ?? 0);

  const loadList = useCallback(async (showSpin = false) => {
    if (showSpin) setRefreshing(true);
    try {
      const d = await api('GET', '/api/uploads');
      const rows = d.files || [];
      setFiles(rows);
      return rows;
    } catch {
      return [];
    } finally {
      if (showSpin) setRefreshing(false);
    }
  }, []);

  const stopOrphanWatch = () => {
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
  };

  const startOrphanWatch = () => {
    stopOrphanWatch();
    pollRef.current = setInterval(async () => {
      if (uploadBusy()) { stopOrphanWatch(); return; }
      const rows = await loadList();
      if (!rows.some((r) => r.state === 'uploading')) stopOrphanWatch();
    }, 500);
  };

  useEffect(() => {
    api('GET', '/api/upload/config')
      .then(async (c) => {
        setCfg(c);
        if (!c.configured) return;
        const rows = await loadList();
        if (rows.some((r) => r.state === 'uploading')) startOrphanWatch();
      })
      .catch((e) => setCfg({ configured: false, reason: e.message, bucket: '' }))
      .finally(() => setInitialListReady(true));
    return stopOrphanWatch;
  }, [loadList]);

  useEffect(() => {
    const onSyncDone = () => loadList();
    window.addEventListener('vigil-sync-done', onSyncDone);
    return () => window.removeEventListener('vigil-sync-done', onSyncDone);
  }, [loadList]);

  /* 订阅全局上传管理器 */
  useEffect(() => subscribeUpload((s, rows) => {
    setUpl(s);
    if (rows) setFiles(rows);
    if (s.event && s.event.seq > seenEvent.current) {
      seenEvent.current = s.event.seq;
      if (s.event.type === 'done' && s.event.id) {
        setFreshId(s.event.id);
        setTimeout(() => setFreshId(null), 2500);
      }
    }
  }), []);

  /* Ctrl+V 粘贴文件/截图直接打开上传弹窗预填 */
  useEffect(() => {
    if (!cfg?.configured) return undefined;
    const onPaste = (e) => {
      if (pickOpen || editing || previewing || sharing) return;
      const tag = e.target?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || e.target?.isContentEditable) return;
      const pasted = [];
      const items = e.clipboardData?.items || [];
      for (const it of items) {
        if (it.kind === 'file') {
          const f = it.getAsFile();
          if (f) pasted.push(f);
        }
      }
      if (pasted.length) {
        e.preventDefault();
        setInitFiles(pasted);
        setPickOpen(true);
      }
    };
    window.addEventListener('paste', onPaste);
    return () => window.removeEventListener('paste', onPaste);
  }, [cfg?.configured, pickOpen, editing, previewing, sharing]);

  /* 全局搜索跳转（#/upload?focus=<id>） */
  useEffect(() => {
    if (!focus) return undefined;
    let alive = true;
    api('GET', '/api/uploads')
      .then((d) => {
        if (!alive) return;
        const hit = (d.files || []).find((r) => r.id === focus);
        if (hit) {
          setQuery('');
          setCat('all');
          setOnlyFailed(false);
          setEditing(hit);
        } else {
          message.info('该文件可能已被删除');
        }
      })
      .catch(() => {});
    return () => { alive = false; };
  }, [focus, message]);

  const removeFile = (row) => {
    modal.confirm({
      title: row.state === 'done' ? '删除文件？' : '移除记录？',
      content: row.state === 'done'
        ? `将同时从云端桶删除「${row.name}」，不可恢复。`
        : `从文件库移除「${row.name}」的记录。`,
      okText: '删除',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: async () => {
        try {
          await api('DELETE', `/api/uploads/${row.id}`);
          message.success('已删除');
          if (editing?.id === row.id) setEditing(null);
          if (previewing?.id === row.id) setPreviewing(null);
          setSelectedIds((prev) => {
            if (!prev.has(row.id)) return prev;
            const next = new Set(prev);
            next.delete(row.id);
            return next;
          });
          loadList();
        } catch (e) {
          message.error(e.message || '删除失败');
          throw e;
        }
      },
    });
  };

  const toggleSelect = (id) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const saveDetail = async ({ name, desc, type }) => {
    if (!editing) return;
    if (!name) {
      message.warning('文件名不能为空');
      return;
    }
    setSaving(true);
    try {
      const d = await api('PUT', `/api/uploads/${editing.id}`, { name, desc, type });
      setFiles((prev) => prev.map((f) => (f.id === editing.id ? d.file : f)));
      setEditing(null);
      message.success('已保存');
    } catch (e) {
      message.error(e.message || '保存失败');
    } finally {
      setSaving(false);
    }
  };

  const switchView = (v) => {
    setView(v);
    try { localStorage.setItem(VIEW_KEY, v); } catch { /* ignore */ }
  };

  const switchSort = (v) => {
    setSortBy(v);
    try { localStorage.setItem(SORT_KEY, v); } catch { /* ignore */ }
  };

  useEffect(() => () => {
    if (syncTimerRef.current) clearInterval(syncTimerRef.current);
  }, []);

  const triggerSync = async (kind) => {
    if (syncing) {
      message.info('已有同步任务在进行，可到设置 → 云同步看进度');
      return;
    }
    try {
      const r = await api('POST', `/api/sync/${kind}`);
      if (r.queued === false) {
        message.info(r.message || '已有同步任务在进行');
        return;
      }
      setSyncing(kind);
      message.success(kind === 'push'
        ? '已开始上传：本机记录推送到云端…'
        : '已开始拉取：合并其他设备的记录…');
      const startedAt = Date.now();
      syncTimerRef.current = setInterval(async () => {
        try {
          const st = await api('GET', '/api/sync/status');
          const p = st.progress || {};
          if (p.status !== 'running' && (p.updated_at || 0) > startedAt) {
            clearInterval(syncTimerRef.current);
            syncTimerRef.current = null;
            setSyncing('');
            if (kind === 'pull') loadList();
            if (p.status === 'done') message.success(p.message || '同步完成');
            else if (p.status === 'error') message.error(p.message || '同步失败');
            else if (p.status === 'stale') {
              message.warning('同步耗时异常，可到设置 → 云同步查看进度');
            }
            return;
          }
        } catch { /* ignore */ }
        if (Date.now() - startedAt > 180_000) {
          clearInterval(syncTimerRef.current);
          syncTimerRef.current = null;
          setSyncing('');
          message.info('同步仍在后台进行，稍后可刷新页面查看');
        }
      }, 1200);
    } catch (e) {
      message.error(e.message || '同步触发失败');
    }
  };

  /* ---------- 过滤、排序与统计 ---------- */

  const withType = useMemo(() => files.map((f) => ({ ...f, type: rowType(f) })), [files]);
  const failedCount = useMemo(
    () => withType.filter((f) => f.state === 'error' || f.state === 'cancelled').length,
    [withType],
  );
  const totalBytes = useMemo(
    () => withType.reduce((s, f) => s + (f.size || 0), 0),
    [withType],
  );

  const filtered = useMemo(() => {
    const kw = query.trim().toLowerCase();
    const list = withType.filter((f) => {
      if (cat !== 'all' && f.type !== cat) return false;
      if (onlyFailed && f.state !== 'error' && f.state !== 'cancelled') return false;
      if (kw && !(`${f.name}\n${f.desc || ''}`.toLowerCase().includes(kw))) return false;
      return true;
    });
    if (sortBy === 'oldest') {
      list.sort((a, b) => (a.created_at || 0) - (b.created_at || 0));
    } else if (sortBy === 'largest') {
      list.sort((a, b) => (b.size || 0) - (a.size || 0));
    } else if (sortBy === 'smallest') {
      list.sort((a, b) => (a.size || 0) - (b.size || 0));
    } else if (sortBy === 'name') {
      list.sort((a, b) => String(a.name || '').localeCompare(String(b.name || ''), 'zh-CN'));
    } else {
      list.sort((a, b) => (b.created_at || 0) - (a.created_at || 0));
    }
    return list;
  }, [withType, cat, onlyFailed, query, sortBy]);

  const counts = useMemo(
    () => withType.reduce((acc, f) => ({ ...acc, [f.type]: (acc[f.type] || 0) + 1 }), {}),
    [withType],
  );
  const catOptions = [
    { label: `全部 ${withType.length}`, value: 'all' },
    ...Object.keys(TYPE_LABEL).map((k) => ({
      label: `${TYPE_LABEL[k]}${counts[k] ? ` ${counts[k]}` : ''}`, value: k,
    })),
  ];

  // 批量删除
  const selectedRows = useMemo(
    () => withType.filter((f) => selectedIds.has(f.id) && f.state !== 'uploading'),
    [withType, selectedIds],
  );
  const selectedBytes = selectedRows.reduce((s, f) => s + (f.size || 0), 0);
  const allVisibleSelected = filtered.length > 0
    && filtered.filter((f) => f.state !== 'uploading').every((f) => selectedIds.has(f.id));

  const toggleSelectAll = () => {
    if (allVisibleSelected) {
      setSelectedIds(new Set());
    } else {
      setSelectedIds(new Set(filtered.filter((f) => f.state !== 'uploading').map((f) => f.id)));
    }
  };

  const batchDelete = () => {
    if (!selectedRows.length) return;
    modal.confirm({
      title: `批量删除 ${selectedRows.length} 个文件？`,
      content: `共 ${fmtBytes(selectedBytes)}，已完成的文件将同时从云端桶删除，不可恢复。`,
      okText: `删除 ${selectedRows.length} 项`,
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: async () => {
        setBatchDeleting(true);
        let ok = 0;
        let fail = 0;
        for (const r of selectedRows) {
          try {
            await api('DELETE', `/api/uploads/${r.id}`);
            ok += 1;
          } catch {
            fail += 1;
          }
        }
        setBatchDeleting(false);
        setSelectedIds(new Set());
        setSelectMode(false);
        await loadList();
        if (fail) message.warning(`已删除 ${ok} 项，失败 ${fail} 项`);
        else message.success(`已删除 ${ok} 个文件`);
      },
    });
  };

  // 预览上/下一个（仅 completed 行）
  const previewList = useMemo(
    () => filtered.filter((f) => f.state === 'done' && f.url),
    [filtered],
  );
  const previewIdx = previewing ? previewList.findIndex((f) => f.id === previewing.id) : -1;

  const busy = upl.phase !== 'idle';

  const openPickModal = useCallback((list) => {
    const arr = Array.isArray(list) ? list.filter(Boolean) : (list ? [list] : []);
    setInitFiles(arr);
    setPickOpen(true);
  }, []);

  // 接收全局拖放分流带来的文件：配置就绪后立刻打开上传弹窗并预填文件
  useEffect(() => {
    if (!cfg?.configured) return;
    const handed = takePendingDrop('upload');
    if (Array.isArray(handed) && handed.length) {
      openPickModal(handed);
    }
  }, [cfg?.configured, openPickModal]);

  const handleStartEntries = (entries) => {
    if (!entries?.length) return;
    const wasBusy = uploadBusy();
    enqueueUploads(entries);
    setPickOpen(false);
    if (wasBusy) {
      message.success(`已加入上传队列（+${entries.length} 个文件）`);
    }
  };

  /* ---------- 配置门禁 ---------- */

  if (cfg === null) {
    return <div className="fl-page fl-loading">加载中…</div>;
  }
  if (!cfg.configured) {
    return (
      <div className="fl-page">
        <Result
          status="info"
          icon={<CloudServerOutlined />}
          title="还不能上传"
          subTitle={cfg.reason}
          extra={(
            <Button type="primary" onClick={() => go('#/settings?section=sync')}>
              去配置云同步
            </Button>
          )}
        />
        <p className="fl-gate-note">上传与笔记同步共用同一套 OSS 配置，密钥只存在你本机。</p>
      </div>
    );
  }

  /* ---------- 主界面 ---------- */

  return (
    <div
      className="fl-page"
      onDragOver={(e) => e.preventDefault()}
      onDragEnter={(e) => {
        e.preventDefault();
        dragDepth.current += 1;
        setDragOver(true);
      }}
      onDragLeave={() => {
        dragDepth.current -= 1;
        if (dragDepth.current <= 0) {
          dragDepth.current = 0;
          setDragOver(false);
        }
      }}
      onDrop={(e) => {
        e.preventDefault();
        dragDepth.current = 0;
        setDragOver(false);
        const dropped = Array.from(e.dataTransfer.files || []);
        if (dropped.length) openPickModal(dropped);
      }}
    >
      <PageHead
        icon={<CloudUploadOutlined />}
        title="文件库"
        sub={`直传 ${cfg.bucket} 桶 · 支持批量队列 / 拖拽 / Ctrl+V 粘贴 · 链接可生成二维码分享`}
        tools={(
          <SearchInput
            className="fl-search"
            placeholder="搜索文件名、描述…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        )}
        acts={(
          <>
            <Button
              icon={<ReloadOutlined spin={refreshing} />}
              onClick={() => loadList(true)}
              title="刷新文件列表"
            >
              刷新
            </Button>
            <Button
              type={selectMode ? 'primary' : 'default'}
              ghost={selectMode}
              icon={<CheckSquareOutlined />}
              onClick={() => {
                setSelectMode((v) => !v);
                setSelectedIds(new Set());
              }}
            >
              {selectMode ? '退出管理' : '批量管理'}
            </Button>
            <Dropdown
              trigger={['click']}
              menu={{
                items: [
                  { key: 'push', icon: <CloudUploadOutlined />, label: '立即上传（推送本机记录）' },
                  { key: 'pull', icon: <CloudDownloadOutlined />, label: '立即拉取（合并其他设备）' },
                ],
                onClick: ({ key }) => triggerSync(key),
                disabled: !!syncing,
              }}
            >
              <Button icon={<CloudSyncOutlined />} loading={!!syncing}>同步</Button>
            </Dropdown>
            <Button
              type="primary"
              icon={<CloudUploadOutlined />}
              onClick={() => openPickModal([])}
            >
              {busy ? '追加上传' : '上传文件'}
            </Button>
          </>
        )}
      />

      {/* 分类筛选 + 异常胶囊 + 排序 + 视图切换 */}
      <div className="fl-toolbar">
        <div className="fl-toolbar-left">
          <Segmented value={cat} onChange={setCat} options={catOptions} />
          {failedCount > 0 && (
            <button
              type="button"
              className={`fl-warn-pill${onlyFailed ? ' on' : ''}`}
              onClick={() => setOnlyFailed((v) => !v)}
            >
              异常 {failedCount}
            </button>
          )}
        </div>
        <div className="fl-toolbar-right">
          <span className="fl-stats">
            共 {withType.length} 个 · {fmtBytes(totalBytes)}
            {filtered.length !== withType.length && ` · 匹配 ${filtered.length}`}
          </span>
          <Select
            size="small"
            value={sortBy}
            onChange={switchSort}
            style={{ width: 108 }}
            options={[
              { value: 'newest', label: '最新上传' },
              { value: 'oldest', label: '最早上传' },
              { value: 'largest', label: '体积最大' },
              { value: 'smallest', label: '体积最小' },
              { value: 'name', label: '名称 A-Z' },
            ]}
          />
          <Segmented
            value={view}
            onChange={switchView}
            options={[
              { value: 'list', label: '列表', icon: <BarsOutlined /> },
              { value: 'grid', label: '网格', icon: <AppstoreOutlined /> },
            ]}
          />
        </div>
      </div>

      {/* 批量管理操作条 */}
      {selectMode && (
        <div className="fl-batch-bar">
          <Button size="small" onClick={toggleSelectAll}>
            {allVisibleSelected ? '取消全选' : '全选当前'}
          </Button>
          <span className="fl-batch-stat">
            已选 <b>{selectedRows.length}</b> 项（{fmtBytes(selectedBytes)}）
          </span>
          <div style={{ marginLeft: 'auto', display: 'flex', gap: 8 }}>
            <Button
              size="small"
              danger
              type="primary"
              icon={<DeleteOutlined />}
              loading={batchDeleting}
              disabled={!selectedRows.length}
              onClick={batchDelete}
            >
              删除所选
            </Button>
          </div>
        </div>
      )}

      {/* 页内实时上传队列条（浮层最小化后也可随时查看与操作） */}
      {busy && (
        <div className="fl-live-bar">
          <CloudUploadOutlined className="fl-live-ico" />
          <div className="fl-live-main">
            <div className="fl-live-top">
              <span className="fl-live-name" title={upl.name}>{upl.name}</span>
              {upl.queueTotal > 1 && (
                <span className="fl-live-q">{upl.queueIndex}/{upl.queueTotal}</span>
              )}
              <span className="fl-live-stage">
                {upl.stage === 'send' ? '本机接收中…' : `直传 OSS ${upl.pct}%`}
                {upl.queueCount > 0 ? ` · 排队 ${upl.queueCount}` : ''}
              </span>
            </div>
            <Progress
              percent={upl.pct}
              size="small"
              showInfo={false}
              status="active"
            />
          </div>
          <div className="fl-live-acts">
            <Button size="small" type="text" onClick={() => setUploadMinimized(false)}>
              展开浮层
            </Button>
            <Button size="small" type="text" danger icon={<StopOutlined />} onClick={() => cancelUpload(true)}>
              取消
            </Button>
          </div>
        </div>
      )}

      {/* 视图 */}
      {withType.length === 0 ? (
        <div className="fl-empty">
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description="文件库还是空的，上传第一个文件吧"
          >
            <Button type="primary" icon={<CloudUploadOutlined />} onClick={() => openPickModal([])}>
              上传文件
            </Button>
            <p className="fl-empty-hint">支持批量拖入页面，或直接 Ctrl+V 粘贴截图/文件</p>
          </Empty>
        </div>
      ) : filtered.length === 0 ? (
        <div className="fl-empty">
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="没有匹配的文件" />
          <Button onClick={() => { setQuery(''); setCat('all'); setOnlyFailed(false); }}>清除筛选</Button>
        </div>
      ) : view === 'list' ? (
        <FileListView
          rows={filtered}
          freshId={freshId}
          selectMode={selectMode}
          selectedIds={selectedIds}
          onToggleSelect={toggleSelect}
          onPreview={setPreviewing}
          onDetail={setEditing}
          onShare={setSharing}
          onRemove={removeFile}
        />
      ) : (
        <FileGridView
          rows={filtered}
          freshId={freshId}
          selectMode={selectMode}
          selectedIds={selectedIds}
          onToggleSelect={toggleSelect}
          onPreview={setPreviewing}
          onDetail={setEditing}
          onShare={setSharing}
          onRemove={removeFile}
        />
      )}

      {/* 拖放遮罩 */}
      {dragOver && (
        <div className="fl-drop-mask" aria-hidden>
          <div className="fl-drop-inner">
            <CloudUploadOutlined />
            <p>松开以加入上传队列</p>
          </div>
        </div>
      )}

      {/* 上传弹窗：单文件精细编辑 / 多文件批量队列 */}
      <UploadInfoModal
        open={pickOpen}
        initialFiles={initFiles}
        onClose={() => setPickOpen(false)}
        onStart={handleStartEntries}
      />

      {/* 编辑弹窗 */}
      <FileDetailModal
        file={editing}
        saving={saving}
        onClose={() => setEditing(null)}
        onRemove={() => editing && removeFile(editing)}
        onSave={saveDetail}
      />

      {/* 在线预览弹窗（支持 ←/→ 切换、音频、复制链接） */}
      <FilePreviewModal
        file={previewing}
        onClose={() => setPreviewing(null)}
        hasPrev={previewIdx > 0}
        hasNext={previewIdx >= 0 && previewIdx < previewList.length - 1}
        onPrev={() => { if (previewIdx > 0) setPreviewing(previewList[previewIdx - 1]); }}
        onNext={() => { if (previewIdx >= 0 && previewIdx < previewList.length - 1) setPreviewing(previewList[previewIdx + 1]); }}
      />

      {/* 分享链接弹窗（二维码 + 直链 / Markdown） */}
      <ShareModal
        file={sharing}
        onClose={() => setSharing(null)}
      />
    </div>
  );
}
