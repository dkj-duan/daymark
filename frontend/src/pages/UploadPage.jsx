import React, { useEffect, useRef, useState } from 'react';
import {
  App as AntApp, Button, Dropdown, Empty, Input, Result, Segmented,
} from 'antd';
import {
  AppstoreOutlined, BarsOutlined, CloudDownloadOutlined, CloudServerOutlined,
  CloudSyncOutlined, CloudUploadOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import { fmtBytes, rowType, TYPE_LABEL } from './upload/constants.jsx';
import {
  getUploadState, startUpload as mgrStartUpload, subscribeUpload, uploadBusy,
} from './upload/manager.js';
import UploadInfoModal from './upload/UploadInfoModal.jsx';
import FileDetailModal from './upload/FileDetailModal.jsx';
import FilePreviewModal from './upload/FilePreviewModal.jsx';
import ShareModal from './upload/ShareModal.jsx';
import FileListView from './upload/FileListView.jsx';
import FileGridView from './upload/FileGridView.jsx';
import '../styles/upload.css';

/* 文件库（工具箱）· 列表 / 网格双视图：
   工具栏右侧切换视图（localStorage 记忆）；列表是文件管理器式紧凑行，
   网格沿用与工具箱同套的类型渐变磁贴。
   上传流程：点「上传文件」先弹窗，在弹窗里选文件并填名称/类型/描述；
   上传状态在全局管理器（manager.js）里，进度浮层挂 App 级展示，
   切换菜单回来进度不丢。本页只负责：订阅管理器刷新列表行、
   完成时高亮新行，以及对刷新前遗留的上传行做兜底轮询。 */

const VIEW_KEY = 'vigil_upload_view';

function readView() {
  try {
    return localStorage.getItem(VIEW_KEY) === 'grid' ? 'grid' : 'list';
  } catch {
    return 'list';
  }
}

export default function UploadPage({ go, focus }) {
  const { message, modal } = AntApp.useApp();
  const [cfg, setCfg] = useState(null);
  const [files, setFiles] = useState([]);
  const [query, setQuery] = useState('');
  const [cat, setCat] = useState('all');
  const [view, setView] = useState(readView);   // list | grid
  const [upl, setUpl] = useState(getUploadState());
  const [pickOpen, setPickOpen] = useState(false);
  const [initFile, setInitFile] = useState(null); // 从页面拖放进来的文件直接预填
  const [editing, setEditing] = useState(null); // 详情弹窗中的记录
  const [previewing, setPreviewing] = useState(null); // 预览弹窗中的记录
  const [sharing, setSharing] = useState(null);       // 分享弹窗中的记录
  const [saving, setSaving] = useState(false);
  const [copiedId, setCopiedId] = useState(null);
  const [freshId, setFreshId] = useState(null);
  const [dragOver, setDragOver] = useState(false);
  const [syncing, setSyncing] = useState('');   // '' | push | pull（轮询期间）
  const dragDepth = useRef(0);
  const pollRef = useRef(null);
  const syncTimerRef = useRef(null);
  const seenEvent = useRef(getUploadState().event?.seq ?? 0);

  const loadList = async () => {
    try {
      const d = await api('GET', '/api/uploads');
      setFiles(d.files || []);
      return d.files || [];
    } catch {
      return [];
    }
  };

  /* 兜底轮询：刷新页面后遗留的「上传中」行（不属于本会话的全局管理器），
     有则定时拉列表刷新行内进度，没有或全局管理器接管了就停。 */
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
      .catch((e) => setCfg({ configured: false, reason: e.message, bucket: '' }));
    return stopOrphanWatch;
  }, []);

  /* 订阅全局管理器：同步忙碌态；轮询带回的列表直接刷新行；
     完成事件给新行绿色高亮（提示文案由全局浮层统一弹）。 */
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

  /* 全局搜索跳转（#/upload?focus=<id>）：找到该行就清空筛选并打开详情 */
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
          setEditing(hit);
        } else {
          message.info('该文件可能已被删除');
        }
      })
      .catch(() => {});
    return () => { alive = false; };
  }, [focus, message]);

  const copyLink = async (row) => {
    try {
      await navigator.clipboard.writeText(row.url || '');
      setCopiedId(row.id);
      setTimeout(() => setCopiedId(null), 1600);
    } catch {
      message.warning('复制失败，请手动选中链接复制');
    }
  };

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
          loadList();
        } catch (e) {
          message.error(e.message || '删除失败');
          throw e;
        }
      },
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
      const d = await api('PUT', `/api/uploads/${editing.id}`,
        { name, desc, type });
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
    try { localStorage.setItem(VIEW_KEY, v); } catch { /* 本地不可写时仅本次生效 */ }
  };

  /* ---------- 云同步（推/拉快照是全局动作，入口放文件库页头） ---------- */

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
          // updated_at 晚于发起时刻才算这一轮的终态（否则会读到上一轮结果）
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
        } catch { /* 单次状态查询失败，下个周期再试 */ }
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

  /* ---------- 过滤与统计 ---------- */

  const withType = files.map((f) => ({ ...f, type: rowType(f) }));
  const kw = query.trim().toLowerCase();
  const filtered = withType.filter((f) => {
    if (cat !== 'all' && f.type !== cat) return false;
    if (kw && !(`${f.name}\n${f.desc || ''}`.toLowerCase().includes(kw))) return false;
    return true;
  });
  const counts = withType.reduce((acc, f) => ({ ...acc, [f.type]: (acc[f.type] || 0) + 1 }), {});
  const catOptions = [
    { label: `全部 ${withType.length}`, value: 'all' },
    ...Object.keys(TYPE_LABEL).map((k) => ({
      label: `${TYPE_LABEL[k]}${counts[k] ? ` ${counts[k]}` : ''}`, value: k,
    })),
  ];
  const totalBytes = withType.reduce((s, f) => s + (f.size || 0), 0);

  const busy = upl.phase !== 'idle';

  const openPickModal = (f) => {
    if (busy) return;
    setInitFile(f || null);
    setPickOpen(true);
  };

  const startUpload = (file, meta) => {
    if (!meta.name) {
      message.warning('请填写文件名');
      return;
    }
    mgrStartUpload(file, meta);
    setPickOpen(false);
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
        openPickModal(e.dataTransfer.files?.[0]);
      }}
    >
      <header className="fl-head">
        <div className="fl-title">
          <h3>文件库</h3>
          <span>直传 {cfg.bucket} 桶 · 大文件自动分片 · 链接 24 小时有效</span>
        </div>
        <Input.Search
          className="fl-search"
          placeholder="搜索文件名、描述…"
          allowClear
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <Dropdown
          trigger={['click']}
          menu={{
            items: [
              { key: 'push', icon: <CloudUploadOutlined />,
                label: '立即上传（推送本机记录）' },
              { key: 'pull', icon: <CloudDownloadOutlined />,
                label: '立即拉取（合并其他设备）' },
            ],
            onClick: ({ key }) => triggerSync(key),
            disabled: !!syncing,
          }}
        >
          <Button icon={<CloudSyncOutlined />} loading={!!syncing}>
            同步
          </Button>
        </Dropdown>
        <Button
          type="primary"
          icon={<CloudUploadOutlined />}
          disabled={busy}
          onClick={() => openPickModal(null)}
        >
          上传文件
        </Button>
      </header>

      {/* 分类筛选 + 统计 + 视图切换 */}
      <div className="fl-toolbar">
        <Segmented value={cat} onChange={setCat} options={catOptions} />
        <div className="fl-toolbar-right">
          <span className="fl-stats">
            共 {withType.length} 个文件 · {fmtBytes(totalBytes)}
            {filtered.length !== withType.length && ` · 匹配 ${filtered.length}`}
          </span>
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

      {/* 视图 */}
      {withType.length === 0 ? (
        <div className="fl-empty">
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description="文件库还是空的，上传第一个文件吧"
          >
            <Button type="primary" icon={<CloudUploadOutlined />}
              onClick={() => openPickModal(null)}>
              上传文件
            </Button>
            <p className="fl-empty-hint">也可以把文件直接拖进页面</p>
          </Empty>
        </div>
      ) : filtered.length === 0 ? (
        <div className="fl-empty">
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="没有匹配的文件" />
          <Button onClick={() => { setQuery(''); setCat('all'); }}>清除筛选</Button>
        </div>
      ) : view === 'list' ? (
        <FileListView
          rows={filtered}
          freshId={freshId}
          copiedId={copiedId}
          onPreview={setPreviewing}
          onDetail={setEditing}
          onCopy={copyLink}
          onRemove={removeFile}
        />
      ) : (
        <FileGridView
          rows={filtered}
          freshId={freshId}
          copiedId={copiedId}
          onPreview={setPreviewing}
          onDetail={setEditing}
          onCopy={copyLink}
          onRemove={removeFile}
        />
      )}

      {/* 拖放遮罩（仅视觉提示，drop 落在页面容器上） */}
      {dragOver && (
        <div className="fl-drop-mask" aria-hidden>
          <div className="fl-drop-inner">
            <CloudUploadOutlined />
            <p>松开以上传</p>
          </div>
        </div>
      )}

      {/* 上传弹窗：先选文件，再填名称/类型/描述 */}
      <UploadInfoModal
        open={pickOpen}
        initialFile={initFile}
        onClose={() => setPickOpen(false)}
        onStart={startUpload}
      />

      {/* 详情 / 编辑弹窗 */}
      <FileDetailModal
        file={editing}
        saving={saving}
        copiedId={copiedId}
        onClose={() => setEditing(null)}
        onRemove={() => editing && removeFile(editing)}
        onCopy={() => editing && copyLink(editing)}
        onPreview={(f) => setPreviewing(f)}
        onShare={(f) => setSharing(f)}
        onSave={saveDetail}
      />

      {/* 在线预览弹窗（按类型分派，见 constants.previewKindOf） */}
      <FilePreviewModal
        file={previewing}
        onClose={() => setPreviewing(null)}
        onCopy={() => previewing && copyLink(previewing)}
      />

      {/* 分享链接弹窗（自定义时效签名） */}
      <ShareModal
        file={sharing}
        onClose={() => setSharing(null)}
      />
    </div>
  );
}
