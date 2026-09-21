import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  App as AntApp, Alert, Button, Empty, Image, Modal, Segmented, Select,
  Space, Tag, Tooltip,
} from 'antd';
import {
  CloudDownloadOutlined, CloudUploadOutlined, DeleteOutlined,
  ExclamationCircleFilled, FileOutlined, FolderOpenOutlined, PictureOutlined,
  PlayCircleOutlined, PlusOutlined, SyncOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../api.js';
import { fmtTime } from '../util.js';
import { Hi, searchSnippet } from '../search.jsx';
import { useFocusScroll } from '../TabSearch.jsx';

const AUTOSAVE_MS = 1500;
const VIEWS = [
  { value: 'all', label: '全部' },
  { value: 'today', label: '今天' },
  { value: 'recent7', label: '近7天' },
];

/* 附件卡片的状态文案与颜色：后端 download_state + upload_state 组合出状态机 */
function attState(att) {
  const ds = att.download_state;
  if (ds === 'missing') return { key: 'cloud-only', text: '云端仅存', tone: 'gray', action: 'fetch' };
  if (ds === 'pending' || ds === 'requested') return { key: 'dl-queue', text: '排队下载', tone: 'blue', action: null };
  if (ds === 'downloading') return { key: 'dl-run', text: '下载中…', tone: 'blue', action: null };
  if (ds === 'error') return { key: 'dl-err', text: '下载失败', tone: 'red', action: 'fetch' };
  const us = att.upload_state;
  if (us === 'uploading') return { key: 'ul-run', text: '上传中…', tone: 'blue', action: null };
  if (us === 'error') return { key: 'ul-err', text: '上传失败', tone: 'red', action: null };
  if (us === 'remote') return { key: 'ok', text: '已同步', tone: 'green', action: null };
  return { key: 'local', text: '仅本机', tone: 'gray', action: null };   // local：等自动推
}

const KIND_ICON = {
  image: <PictureOutlined />, video: <PlayCircleOutlined />, file: <FileOutlined />,
};
/* WebView2 (Chromium) 能直接播的容器/编码有限，播不走的引导去系统播放器 */
const PLAYABLE = (att) => /\.(mp4|m4v|webm)$/i.test(att.name || '') || att.mime === 'video/mp4' || att.mime === 'video/webm';

const fmtBytes = (n) => {
  if (!n) return '';
  if (n >= 1024 * 1024 * 1024) return `${(n / 1024 / 1024 / 1024).toFixed(1)}GB`;
  if (n >= 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)}MB`;
  return `${Math.max(1, Math.round(n / 1024))}KB`;
};

/**
 * 笔记（「记录」页的第 4 个标签）：vditor 编辑 + 图片/视频附件 + 跨设备同步状态。
 * 切页守卫由 RecordsPage 持有（setGuard），日期导航在本标签隐藏（笔记不按天组织）。
 */
export default function NotesTab({ focus = null, hl = '', setGuard, onProceed }) {
  const { message, modal } = AntApp.useApp();
  const [items, setItems] = useState(null);
  const [tags, setTags] = useState([]);
  const [view, setView] = useState('all');
  const [tag, setTag] = useState(null);
  const [current, setCurrent] = useState(null);      // 当前打开的笔记（含 attachments）
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savedAt, setSavedAt] = useState(0);
  const [ready, setReady] = useState(false);
  const [busyAtt, setBusyAtt] = useState(false);
  const [video, setVideo] = useState(null);          // 正在播放的附件
  const [syncInfo, setSyncInfo] = useState(null);    // /api/sync/status（冲突横幅）
  const [leaving, setLeaving] = useState(false);
  const editorRef = useRef(null);                    // vditor 实例
  const editorElRef = useRef(null);
  const editorReadyRef = useRef(false);
  const switchingRef = useRef(false);                // setValue 期间忽略 input
  const timerRef = useRef(null);
  const targetRef = useRef(null);
  const snapRef = useRef({ title: '', body: '' });
  const curUidRef = useRef(null);
  const fileInputRef = useRef(null);

  const flushTimer = () => {
    if (timerRef.current) { clearTimeout(timerRef.current); timerRef.current = null; }
  };
  useEffect(() => () => flushTimer(), []);
  useEffect(() => { snapRef.current = { title, body }; }, [title, body]);

  useFocusScroll(focus, [items]);
  const ring = !!focus && focus === `note-${current?.uid}`;

  /* ---------- 列表 ---------- */

  const loadList = useCallback(async (opts = {}) => {
    const v = opts.view ?? view;
    const t = opts.tag ?? tag;
    try {
      const q = new URLSearchParams({ view: v, page_size: '100' });
      if (t) q.set('tag', t);
      const d = await api('GET', `/api/notes?${q.toString()}`);
      setItems(d.items || []);
      setTags(d.tags || []);
      return d.items || [];
    } catch (e) { message.error(e.message); return []; }
  }, [view, tag, message]);

  const loadSyncInfo = useCallback(async () => {
    try { setSyncInfo(await api('GET', '/api/sync/status')); } catch { /* ignore */ }
  }, []);

  useEffect(() => { loadList(); }, [loadList]);
  useEffect(() => { loadSyncInfo(); }, [loadSyncInfo]);

  /* ---------- 打开 / 自动保存 ---------- */

  const dirtyRef = useRef(false);
  useEffect(() => { dirtyRef.current = dirty; }, [dirty]);

  const openNote = useCallback(async (uid) => {
    try {
      // 上一篇还有没落盘的改动先保存，避免点列表切走时丢内容
      if (curUidRef.current && curUidRef.current !== uid
          && (dirtyRef.current || timerRef.current)) {
        await saveNowRef.current?.();
      }
      const d = await api('GET', `/api/notes/${uid}`);
      const note = d.note;
      setCurrent(note);
      curUidRef.current = note.uid;
      setTitle(note.title || '');
      setBody(note.body || '');
      setDirty(false);
      setSavedAt(0);
      setReady(true);
    } catch (e) { message.error(e.message); }
  }, [message]);

  const flush = useCallback(async (uid, snapshot) => {
    if (!uid) return false;
    flushTimer();
    setSaving(true);
    let ok = false;
    try {
      const r = await api('PUT', `/api/notes/${uid}`, snapshot);
      setCurrent((old) => (old && old.uid === uid ? { ...old, ...r.note } : old));
      setDirty(false);
      setSavedAt(Date.now());
      ok = true;
      loadList({});
    } catch (e) { message.error(`保存失败：${e.message}`); }
    setSaving(false);
    return ok;
  }, [message, loadList]);

  const saveNow = useCallback(() => flush(curUidRef.current, snapRef.current), [flush]);
  const saveNowRef = useRef(saveNow);
  useEffect(() => { saveNowRef.current = saveNow; }, [saveNow]);

  const scheduleSave = useCallback(() => {
    flushTimer();
    timerRef.current = setTimeout(() => {
      timerRef.current = null;
      flush(curUidRef.current, snapRef.current);
    }, AUTOSAVE_MS);
  }, [flush]);

  /* 切标签/切页守卫：有未保存改动时先问 */
  useEffect(() => {
    setGuard?.((target) => {
      if (!dirty && !timerRef.current) return true;
      targetRef.current = target;
      setLeaving(true);
      return false;
    });
    return () => setGuard?.(null);
  }, [dirty, setGuard]);

  const leave = async (save) => {
    const target = targetRef.current;
    targetRef.current = null;
    setLeaving(false);
    if (!target) return;
    if (save) {
      const ok = await saveNow();
      if (!ok) return;
    } else {
      flushTimer();
      setDirty(false);
    }
    onProceed?.(target);
  };

  /* ---------- vditor 编辑器 ---------- */

  const bodyRef = useRef('');
  useEffect(() => { bodyRef.current = body; }, [body]);
  const filesHandlerRef = useRef(null);

  const initEditor = useCallback(async () => {
    if (editorRef.current || initEditor.busy || !editorElRef.current) return;
    initEditor.busy = true;
    try {
      let Vditor;
      try {
        ({ default: Vditor } = await import('vditor'));
        await import('vditor/dist/index.css');
      } catch { Vditor = null; }
      if (!Vditor || !editorElRef.current || editorRef.current) return;
      const dark = document.documentElement.dataset.theme === 'dark';
      const inst = new Vditor(editorElRef.current, {
        lang: 'zh_CN',
        mode: 'ir',
        height: '100%',
        cache: { enable: false },
        cdn: '/static/vditor',
        theme: dark ? 'dark' : 'classic',
        preview: { theme: { current: dark ? 'dark' : 'light', path: '/static/vditor/dist/css/content-theme' } },
        value: bodyRef.current || '',
        placeholder: '记下点什么…支持 Markdown，可直接粘贴/拖入图片和视频',
        toolbar: [
          'headings', 'bold', 'italic', 'strike', '|',
          'list', 'ordered-list', 'check', '|',
          'quote', 'inline-code', 'code', 'link', 'table', '|',
          'undo', 'redo', '|', 'fullscreen',
        ],
        after: () => { editorReadyRef.current = true; },
        input: (value) => {
          if (switchingRef.current) return;
          setBody(value);
          setDirty(true);
          scheduleSave();
        },
        upload: {
          accept: 'image/*,video/*,.mkv,.avi,.flv,.rmvb,.mov',
          multiple: true,
          handler: (files) => {
            filesHandlerRef.current?.(Object.values(files || {}));
            return null;   // 自己接管插入逻辑
          },
        },
      });
      editorRef.current = inst;
    } finally {
      initEditor.busy = false;
    }
  }, [scheduleSave]);

  /* 挂载时试一次；选中笔记后编辑区元素出现，再试一次（未初始化才真正执行） */
  useEffect(() => { initEditor(); }, [initEditor]);
  useEffect(() => {
    if (current) initEditor();
  }, [current, initEditor]);
  /* 组件卸载（切到别的标签）时销毁实例，回来后能重新初始化 */
  useEffect(() => () => {
    try { editorRef.current?.destroy(); } catch { /* ignore */ }
    editorRef.current = null;
    editorReadyRef.current = false;
  }, []);

  /* 切换笔记时把正文灌进编辑器（编辑器就绪前先短暂等待） */
  useEffect(() => {
    if (!current?.uid) return undefined;
    let cancelled = false;
    const trySet = (n) => {
      if (cancelled) return;
      const inst = editorRef.current;
      if (inst && editorReadyRef.current) {
        switchingRef.current = true;
        inst.setValue(bodyRef.current || '');
        requestAnimationFrame(() => { switchingRef.current = false; });
      } else if (n < 25) {
        setTimeout(() => trySet(n + 1), 120);
      }
    };
    trySet(0);
    return () => { cancelled = true; };
  }, [current?.uid]);   // eslint-disable-line react-hooks/exhaustive-deps

  const insertToEditor = (text) => {
    if (editorRef.current?.insertValue) editorRef.current.insertValue(text);
    else setBody((b) => `${b}${text}`);
  };

  /* ---------- 附件 ---------- */

  const refreshCurrent = useCallback(async () => {
    const uid = curUidRef.current;
    if (!uid) return;
    try {
      const d = await api('GET', `/api/notes/${uid}`);
      setCurrent((old) => (old && old.uid === uid ? d.note : old));
    } catch { /* ignore */ }
  }, []);

  const insertMarkdownFor = useCallback((att) => {
    if (att.kind !== 'image') return;
    const url = `/api/notes/file/${att.sha256}`;
    insertToEditor(`\n![${att.name || '图片'}](${url})\n`);
  }, []);

  const uploadFile = useCallback(async (file) => {
    const uid = curUidRef.current;
    if (!uid) { message.warning('先选择一篇笔记'); return null; }
    const buf = await file.arrayBuffer();
    const res = await fetch(
      `/api/notes/file?note=${encodeURIComponent(uid)}&name=${encodeURIComponent(file.name)}`,
      { method: 'PUT', body: buf });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data.attachment;
  }, [message]);

  const handleFiles = useCallback(async (files) => {
    if (!files?.length) return;
    setBusyAtt(true);
    const done = [];
    for (const f of files) {
      try { done.push(await uploadFile(f)); } catch (e) { message.error(`${f.name}：${e.message}`); }
    }
    setBusyAtt(false);
    if (done.length) {
      await refreshCurrent();
      loadList({});
      done.forEach(insertMarkdownFor);
      message.success(`已添加 ${done.length} 个附件`);
    }
  }, [uploadFile, refreshCurrent, loadList, insertMarkdownFor, message]);
  useEffect(() => { filesHandlerRef.current = handleFiles; }, [handleFiles]);

  const pickViaNative = useCallback(async () => {
    const bridge = typeof window !== 'undefined' ? window.pywebview?.api : null;
    if (bridge?.pick_note_files && bridge?.add_note_files) {
      const paths = await bridge.pick_note_files();
      if (!paths?.length) return;
      const r = await bridge.add_note_files(curUidRef.current, paths);
      if (!r?.ok) { message.error(r?.error || '导入失败'); return; }
      message.success(`正在导入 ${r.queued} 个文件…`);
      setTimeout(refreshCurrent, 800);
      setTimeout(() => { refreshCurrent(); loadList({}); }, 2000);
      return;
    }
    fileInputRef.current?.click();
  }, [refreshCurrent, loadList, message]);

  const onPickFiles = (e) => {
    const files = Array.from(e.target.files || []);
    e.target.value = '';
    handleFiles(files);
  };

  const doFetchAtt = async (att) => {
    try {
      await api('POST', `/api/notes/att/${att.id}/fetch`);
      message.success('已加入下载队列');
      refreshCurrent();
    } catch (e) { message.error(e.message); }
  };

  const doDelAtt = (att) => {
    modal.confirm({
      title: '移除这个附件？',
      content: `${att.name || '附件'} 将从这篇笔记移除（其他设备同步移除；云端文件保留到手动清理）。`,
      okText: '移除',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api('DELETE', `/api/notes/att/${att.id}`);
          refreshCurrent();
          loadList({});
        } catch (e) { message.error(e.message); }
      },
    });
  };

  /* ---------- 新建 / 删除 ---------- */

  const createNote = async () => {
    try {
      const r = await api('POST', '/api/notes', { title: '', body: '' });
      await loadList({});
      openNote(r.note.uid);
      setTimeout(() => editorRef.current?.focus?.(), 200);
    } catch (e) { message.error(e.message); }
  };

  const doDelete = () => {
    if (!current) return;
    modal.confirm({
      title: '删除这篇笔记？',
      content: `「${current.title || '无标题'}」将从所有设备删除（保留 20 条历史可找回）。`,
      okText: '删除',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api('DELETE', `/api/notes/${current.uid}`);
          flushTimer();
          setCurrent(null); curUidRef.current = null;
          setTitle(''); setBody(''); setDirty(false);
          loadList({});
          loadSyncInfo();
          message.success('已删除');
        } catch (e) { message.error(e.message); }
      },
    });
  };

  /* ---------- 冲突横幅 ---------- */

  const conflicts = syncInfo?.conflicts || [];
  const dismissConflict = async (uid, rid) => {
    try {
      await api('POST', `/api/notes/${uid}/revisions/${rid}/restore`);
      message.success('已恢复旧版本');
      loadSyncInfo();
      if (curUidRef.current === uid) openNote(uid);
    } catch (e) { message.error(e.message); }
  };

  const filtered = items || [];
  const listHl = hl;

  const openFromFocus = useCallback(() => {
    if (!focus || !items?.length) return;
    const uid = String(focus).startsWith('note-') ? String(focus).slice(5) : null;
    if (uid && items.some((n) => n.uid === uid)) openNote(uid);
  }, [focus, items, openNote]);
  useEffect(() => { openFromFocus(); }, [openFromFocus]);

  const status = saving ? '保存中…'
    : dirty ? '有改动未保存'
      : savedAt ? `已保存 ${dayjs(savedAt).format('HH:mm:ss')}`
        : current ? '已保存' : '';

  return (
    <div className="notes-page">
      <div className="fit-none notes-bar">
        <Space size={8} wrap>
          <Button type="primary" size="small" icon={<PlusOutlined />} onClick={createNote}>
            新建笔记
          </Button>
          <Segmented size="small" options={VIEWS} value={view}
            onChange={(v) => setView(v)} />
          <Select
            size="small" allowClear placeholder="标签" style={{ minWidth: 110 }}
            value={tag} onChange={(v) => setTag(v || null)}
            options={tags.map((t) => ({ value: t.tag, label: `${t.tag} (${t.count})` }))}
          />
        </Space>
        <div className="notes-bar-r">
          {syncInfo && (
            <Tooltip title={syncInfo.configured
              ? `最近上传 ${syncInfo.last_push_at ? fmtTime(syncInfo.last_push_at) : '—'} · 最近拉取 ${syncInfo.last_pull_at ? fmtTime(syncInfo.last_pull_at) : '—'}`
              : '到 设置 → 数据与隐私 开启云同步后，笔记可在多台设备间同步'}>
              <span className={`notes-sync-chip${syncInfo.enabled && syncInfo.configured ? ' on' : ''}`}>
                <SyncOutlined /> {syncInfo.enabled && syncInfo.configured ? '云同步' : '未同步'}
                {syncInfo.blob_states?.to_upload > 0 && (
                  <span className="chip-badge up" title="待上传附件">
                    <CloudUploadOutlined /> {syncInfo.blob_states.to_upload}
                  </span>)}
                {syncInfo.blob_states?.to_download > 0 && (
                  <span className="chip-badge down" title="待下载附件">
                    <CloudDownloadOutlined /> {syncInfo.blob_states.to_download}
                  </span>)}
              </span>
            </Tooltip>
          )}
        </div>
      </div>

      {conflicts.length > 0 && (
        <Alert
          className="notes-conflict"
          type="warning" showIcon icon={<ExclamationCircleFilled />}
          message={`同步检测到 ${conflicts.length} 处并发修改，已保留本机旧版本`}
          description={conflicts.map((c) => (
            <div key={c.uid} className="conflict-row">
              <span className="conflict-title">{c.title}</span>
              <Space size={6}>
                <Button size="small" onClick={() => openNote(c.uid)}>打开</Button>
                <Button size="small" type="primary" onClick={() => dismissConflict(c.uid, c.revision_id)}>
                  恢复本机版
                </Button>
              </Space>
            </div>
          ))}
          closable onClose={() => setSyncInfo((s) => ({ ...s, conflicts: [] }))}
        />
      )}

      <div className="rec-body-notes">
        <div className="notes-list">
          {!items && <div className="notes-loading">加载中…</div>}
          {items && filtered.length === 0 && (
            <div className="notes-empty">
              <Empty description={tag ? '这个标签下还没有笔记' : '还没有笔记，点「新建笔记」开始'} />
            </div>
          )}
          {filtered.map((n) => (
            <button
              type="button"
              key={n.uid}
              className={`note-item${current?.uid === n.uid ? ' active' : ''}${focus === `note-${n.uid}` ? ' focus-hit' : ''}`}
              onClick={() => openNote(n.uid)}
            >
              <div className="ni-title">
                {n.pinned && <span className="ni-pin">★</span>}
                <Hi text={n.title || '（无标题）'} q={listHl} />
              </div>
              <div className="ni-sub">
                <Hi text={searchSnippet(n.body, listHl, 60) || '（空）'} q={listHl} />
              </div>
              <div className="ni-meta">
                <span>{dayjs(n.updated_at).format('MM-DD HH:mm')}</span>
                <span>{n.word_count} 字</span>
                {(n.attachments || []).length > 0 && (
                  <span className="ni-att">
                    <PictureOutlined /> {(n.attachments || []).length}
                  </span>)}
                {n.tags && n.tags.split(',').filter(Boolean).slice(0, 2).map((t) => (
                  <Tag key={t} className="ni-tag"><Hi text={t} q={listHl} /></Tag>))}
              </div>
            </button>
          ))}
        </div>

        <div className={`notes-editor${ring ? ' focus-hit' : ''}`}>
          {!current && (
            <div className="notes-editor-empty">
              <Empty description="从左侧选择一篇笔记，或新建一篇" />
            </div>
          )}
          {current && (
            <>
              <div className="ne-head">
                <input
                  className="ne-title"
                  placeholder="笔记标题"
                  value={title}
                  maxLength={200}
                  onChange={(e) => { setTitle(e.target.value); setDirty(true); scheduleSave(); }}
                  onBlur={() => { if (dirty) saveNow(); }}
                />
                <div className="ne-head-r">
                  <span className={`ne-status${dirty ? ' dirty' : ''}`}>{status}</span>
                  <Tooltip title="插入图片 / 视频（也可直接粘贴或拖进来）">
                    <Button size="small" icon={<FolderOpenOutlined />} loading={busyAtt}
                            onClick={pickViaNative}>附件</Button>
                  </Tooltip>
                  <Tooltip title="删除这篇笔记">
                    <Button size="small" danger icon={<DeleteOutlined />} onClick={doDelete} />
                  </Tooltip>
                </div>
              </div>
              {(current.attachments || []).length > 0 && (
                <div className="ne-atts">
                  {current.attachments.map((att) => {
                    const st = attState(att);
                    const present = att.download_state === 'present';
                    const isImg = att.kind === 'image';
                    const playable = att.kind === 'video' && PLAYABLE(att);
                    return (
                      <div key={att.id} className={`att-card tone-${st.tone}`}>
                        <div
                          className="att-thumb"
                          onClick={() => {
                            if (!present) { doFetchAtt(att); return; }
                            if (isImg) return;      // Image 组件自己预览
                            if (playable) setVideo(att);
                          }}
                          role={present && (isImg || playable) ? 'button' : undefined}
                        >
                          {present && isImg ? (
                            <Image
                              src={`${att.url}?name=${encodeURIComponent(att.name || '')}`}
                              alt={att.name} preview={{ mask: '预览' }} />
                          ) : (
                            <span className="att-ico">
                              {present ? KIND_ICON[att.kind] || <FileOutlined /> : <CloudDownloadOutlined />}
                            </span>
                          )}
                        </div>
                        <div className="att-info">
                          <div className="att-name" title={att.name}>{att.name || '附件'}</div>
                          <div className="att-state">
                            <span className={`att-badge ${st.tone}`}>{st.text}</span>
                            {att.size ? <span className="att-size">{fmtBytes(att.size)}</span> : null}
                            {present && att.kind === 'video' && !playable && (
                              <button
                                type="button" className="att-link" title="WebView2 播不了这个格式"
                                onClick={() => {
                                  const bridge = window.pywebview?.api;
                                  if (bridge?.open_note_file) bridge.open_note_file(att.sha256);
                                  else window.open(`${att.url}?download=1&name=${encodeURIComponent(att.name || '')}`);
                                }}
                              >系统播放器打开</button>
                            )}
                          </div>
                        </div>
                        <div className="att-ops">
                          {st.action === 'fetch' && (
                            <Tooltip title={att.download_state === 'error' ? '重试拉取' : '从云端拉取到本机'}>
                              <button type="button" className="att-op" onClick={() => doFetchAtt(att)}>
                                <CloudDownloadOutlined />
                              </button>
                            </Tooltip>)}
                          <Tooltip title="移除附件">
                            <button type="button" className="att-op danger" onClick={() => doDelAtt(att)}>
                              <DeleteOutlined />
                            </button>
                          </Tooltip>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
              <div className="ne-editor">
                <div ref={editorElRef} className="ne-vditor" />
              </div>
            </>
          )}
        </div>
      </div>

      <input
        ref={fileInputRef} type="file" multiple hidden
        accept="image/*,video/*,.mkv,.avi,.flv,.mov"
        onChange={onPickFiles}
      />

      <Modal
        open={!!video} title={video?.name || '视频播放'} footer={null} width={860}
        onCancel={() => setVideo(null)} destroyOnClose
      >
        {video && (
          <video
            style={{ width: '100%', maxHeight: '70vh', background: '#000' }}
            src={`${video.url}?name=${encodeURIComponent(video.name || '')}`}
            controls autoPlay playsInline
          />
        )}
      </Modal>

      <Modal
        open={leaving} title="这篇笔记有未保存的改动"
        onCancel={() => { targetRef.current = null; setLeaving(false); }}
        footer={[
          <Button key="stay" onClick={() => { targetRef.current = null; setLeaving(false); }}>继续编辑</Button>,
          <Button key="drop" danger onClick={() => leave(false)}>不保存离开</Button>,
          <Button key="save" type="primary" loading={saving} onClick={() => leave(true)}>保存并离开</Button>,
        ]}
      >
        <p style={{ margin: 0, color: 'var(--text2)' }}>正文还没落盘，先保存再切走吗？</p>
      </Modal>
    </div>
  );
}
