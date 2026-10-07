import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  App as AntApp, Alert, Button, Dropdown, Empty, Modal, Segmented, Select,
  Space, Spin, Tag, Tooltip,
} from 'antd';
import {
  ArrowLeftOutlined, CloudDownloadOutlined, CloseOutlined, CloudUploadOutlined,
  DeleteOutlined, DownloadOutlined, EditOutlined, CheckOutlined, ExclamationCircleFilled,
  FileOutlined, FolderOpenOutlined,
  PictureOutlined, PlayCircleOutlined, PlusOutlined, PushpinOutlined,
  SearchOutlined, SyncOutlined,
  TagOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../api.js';
import { fmtTime } from '../util.js';
import { Hi } from '../search.jsx';
import { useFocusScroll } from '../TabSearch.jsx';
import { debounce } from '../hooks.js';
import { BackToTop } from '../ui.jsx';
import NoteAiBar from '../components/NoteAiBar.jsx';

const AUTOSAVE_MS = 1500;
const VIEWS = [
  { value: 'all', label: '全部' },
  { value: 'today', label: '今天' },
  { value: 'recent7', label: '近7天' },
];
const LIST_HASH = '#/notes';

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
  video: <PlayCircleOutlined />, file: <FileOutlined />,
};
/* WebView2 (Chromium) 能直接播的容器/编码有限，播不走的引导去系统播放器 */
const PLAYABLE = (att) => /\.(mp4|m4v|webm)$/i.test(att.name || '') || att.mime === 'video/mp4' || att.mime === 'video/webm';

const fmtBytes = (n) => {
  if (!n) return '';
  if (n >= 1024 * 1024 * 1024) return `${(n / 1024 / 1024 / 1024).toFixed(1)}GB`;
  if (n >= 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)}MB`;
  return `${Math.max(1, Math.round(n / 1024))}KB`;
};

/* 列表卡片：memo 化，列表滚动/悬停预取不重渲染全部卡片 */
const NoteCard = React.memo(function NoteCard({ n, hit, hl, onOpen, onHover, onLeave }) {
  return (
    <article
      id={`focus-note-${n.uid}`}
      className={`note-card${hit ? ' focus-hit' : ''}`}
      onClick={(e) => {
        // 刚用鼠标划选正文时不跳详情，否则选完一点就“进洞”，复制不了
        const sel = typeof window !== 'undefined' && window.getSelection
          ? String(window.getSelection()) : '';
        if (sel.trim()) return;
        // 从文字上拖选结束的 click 也忽略（选区仍在）
        if (e.detail > 1 && sel) return;
        onOpen(n.uid);
      }}
      onMouseEnter={() => onHover(n.uid)}
      onMouseLeave={() => onLeave(n.uid)}
    >
      <div className="nc-title">
        {n.pinned && <span className="nc-pin"><PushpinOutlined /></span>}
        <Hi text={n.title || '（无标题）'} q={hl} />
      </div>
      {n.excerpt ? (
        <div className="nc-excerpt"><Hi text={n.excerpt} q={hl} /></div>
      ) : null}
      <div className="nc-foot">
        {(n.tags || '').trim() ? (
          <div className="nc-tags">
            {n.tags.split(',').filter(Boolean).slice(0, 3).map((t) => (
              <Tag key={t} className="nc-tag"><Hi text={t} q={hl} /></Tag>))}
          </div>
        ) : <span className="nc-tags" />}
        <div className="nc-meta">
          <span>{fmtTime(n.updated_at)}</span>
          {!!n.word_count && <span>{n.word_count} 字</span>}
          {!!n.file_count && <span title="图片 / 附件">{n.file_count} 附件</span>}
        </div>
      </div>
    </article>
  );
});

/* 云同步 chip（列表工具栏与编辑页顶栏共用）：点击出「立即上传 / 立即拉取」 */
function SyncChip({ syncInfo, syncBusy, onRun, small = false }) {
  if (!syncInfo) return null;
  const on = syncInfo.enabled && syncInfo.configured;
  const running = syncBusy != null;
  const percent = syncInfo.progress?.status === 'running'
    ? Math.max(0, Math.min(100, syncInfo.progress.percent || 0)) : null;
  return (
    <Dropdown
      trigger={['click']}
      menu={{
        items: [
          { key: 'push', icon: <CloudUploadOutlined />, disabled: !on || running,
            label: `立即上传（待传 ${syncInfo.blob_states?.to_upload ?? 0} 个）` },
          { key: 'pull', icon: <CloudDownloadOutlined />, disabled: !on || running,
            label: `立即拉取（待拉 ${syncInfo.blob_states?.to_download ?? 0} 个）` },
        ],
        onClick: ({ key }) => onRun(key),
      }}
    >
      <Tooltip title={on
        ? `最近上传 ${syncInfo.last_push_at ? fmtTime(syncInfo.last_push_at) : '—'} · 最近拉取 ${syncInfo.last_pull_at ? fmtTime(syncInfo.last_pull_at) : '—'} · 点击上传/拉取`
        : '到 设置 → 云同步 开启后，笔记可在多台设备间同步'}>
        <span
          className={`notes-sync-chip${on ? ' on clickable' : ''}${small ? ' small' : ''}`}
          role="button"
          aria-label="云同步操作"
        >
          <SyncOutlined spin={running} />
          {running ? `同步 ${percent ?? 0}%`
            : on ? '云同步' : '未同步'}
          {syncInfo.blob_states?.to_upload > 0 && !running && (
            <span className="chip-badge up" title="本机有字节、还没传上云的附件">
              <CloudUploadOutlined /> {syncInfo.blob_states.to_upload}
            </span>)}
          {syncInfo.blob_states?.to_download > 0 && !running && (
            <span className="chip-badge down" title="已排队等待下载的附件">
              <CloudDownloadOutlined /> {syncInfo.blob_states.to_download}
            </span>)}
        </span>
      </Tooltip>
    </Dropdown>
  );
}

/**
 * 笔记（独立菜单页，由 NotesPage 包装）：双页面结构——
 *   #/notes        列表页：搜索 / 筛选 / 卡片流，点击卡片进入编辑页
 *   #/notes/<uid>  全屏编辑页：返回 + 标题 + 附件 + 编辑器 + 状态条
 * 编辑器滚动由 .ne-editor 外层容器接管（WebView2 下 vditor 可编辑 pre
 * 自己滚没有合成器平滑滚动），未保存改动由导航守卫 + 卸载兜底保存保护。
 */
export default function NotesTab({ openUid = null, focus = null, hl = '', themeMode = 'light', setGuard, onProceed }) {
  const { message, modal } = AntApp.useApp();
  const [items, setItems] = useState(null);
  const [tags, setTags] = useState([]);
  const [view, setView] = useState('all');
  const [tag, setTag] = useState(null);
  const [current, setCurrent] = useState(null);      // 当前打开的笔记（含 attachments）
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [noteTags, setNoteTags] = useState('');      // 当前笔记的标签（逗号串，随自动保存落盘）
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savedAt, setSavedAt] = useState(0);
  const [busyAtt, setBusyAtt] = useState(false);
  const [video, setVideo] = useState(null);          // 正在播放的附件
  const [syncInfo, setSyncInfo] = useState(null);    // /api/sync/status（冲突横幅）
  const [leaving, setLeaving] = useState(false);
  const [q, setQ] = useState('');                    // 页内搜索（列表标题/正文过滤）
  const [syncBusy, setSyncBusy] = useState(null);    // 'push' | 'pull'：手动同步进行中
  const [edReady, setEdReady] = useState(false);     // vditor 初始化完成（决定加载遮罩）
  const [editMode, setEditMode] = useState(false);   // 默认预览，点「编辑」才进编辑器
  const [aiOpen, setAiOpen] = useState(false);       // AI 写作助手浮层（仅编辑态）
  const [aiAnchor, setAiAnchor] = useState('');      // 空行召唤的插入锚点（光标前文本片段）
  const pendingEditRef = useRef(false);              // 新建后进入编辑
  const editorRef = useRef(null);                    // vditor 实例
  const editorElRef = useRef(null);
  const previewElRef = useRef(null);                 // 预览 DOM
  const cardsRef = useRef(null);                     // 列表滚动容器（返回顶部用）
  const editorScrollRef = useRef(null);              // 编辑器滚动容器（返回顶部用）
  const editorReadyRef = useRef(false);
  const switchingRef = useRef(false);                // setValue 期间忽略 input
  const timerRef = useRef(null);
  const targetRef = useRef(null);
  const snapRef = useRef({ title: '', body: '' });
  const curUidRef = useRef(null);
  const fileInputRef = useRef(null);
  const imgInputRef = useRef(null);
  const aiToggleRef = useRef(null);                  // vditor 工具栏按钮 → 开关 AI 浮层（initEditor 闭包要最新值）
  const aiOpenRef = useRef(false);
  const noteAiRef = useRef(null);                    // NoteAiBar 暴露的右键菜单入口

  const flushTimer = () => {
    if (timerRef.current) { clearTimeout(timerRef.current); timerRef.current = null; }
  };
  useEffect(() => () => flushTimer(), []);
  useEffect(() => { snapRef.current = { title, body, tags: noteTags }; }, [title, body, noteTags]);

  /* 全局搜索跳转的描边只亮 6 秒：focus 来自 URL 参数不自动变化，得本地清掉 */
  const [focusNow, setFocusNow] = useState(focus);
  useEffect(() => { setFocusNow(focus); }, [focus]);
  useEffect(() => {
    if (!focusNow) return undefined;
    const t = setTimeout(() => setFocusNow(null), 6000);
    return () => clearTimeout(t);
  }, [focusNow]);
  useFocusScroll(focusNow, [items]);

  /* ---------- 列表 ---------- */

  const loadList = useCallback(async (opts = {}) => {
    const v = opts.view ?? view;
    const t = opts.tag ?? tag;
    const kw = opts.q ?? qRef.current;
    try {
      const sp = new URLSearchParams({ view: v, page_size: '100' });
      if (t) sp.set('tag', t);
      if (kw.trim()) sp.set('q', kw.trim());
      const d = await api('GET', `/api/notes?${sp.toString()}`);
      setItems(d.items || []);
      setTags(d.tags || []);
      return d.items || [];
    } catch (e) { message.error(e.message); return []; }
  }, [view, tag, message]);

  const loadListRef = useRef(loadList);
  useEffect(() => { loadListRef.current = loadList; }, [loadList]);

  /* 从全屏编辑页返回列表：标题/摘要/字数可能已随自动保存变化，重拉一遍 */
  const prevOpenRef = useRef(openUid);
  useEffect(() => {
    if (prevOpenRef.current && !openUid) loadListRef.current({});
    // 打开已有笔记默认预览；新建标记 pendingEditRef 进入编辑
    if (openUid) {
      setEditMode(!!pendingEditRef.current);
      if (pendingEditRef.current) pendingEditRef.current = false;
    }
    prevOpenRef.current = openUid;
  }, [openUid]);

  /* 页内搜索：防抖后带 q 重拉列表 */
  const qRef = useRef('');
  const runListSearch = useRef(debounce((term) => { loadListRef.current({ q: term }); }, 280)).current;
  useEffect(() => () => runListSearch.cancel(), [runListSearch]);
  const onSearch = useCallback((v) => {
    const s = typeof v === 'string' ? v : v.target.value;
    setQ(s);
    qRef.current = s;
    runListSearch(s);
  }, [runListSearch]);

  const loadSyncInfo = useCallback(async () => {
    try { setSyncInfo(await api('GET', '/api/sync/status')); } catch { /* ignore */ }
  }, []);

  /* 手动上传 / 拉取：触发后轮询进度，结束刷新角标与列表 */
  const syncPollRef = useRef(null);
  useEffect(() => () => clearInterval(syncPollRef.current), []);
  const runSync = useCallback(async (kind) => {
    if (syncBusy) return;
    setSyncBusy(kind);
    clearInterval(syncPollRef.current);
    try {
      const r = await api('POST', `/api/sync/${kind}`);
      if (r.queued === false) {
        message.info(r.message || '已有同步任务在进行');
        setSyncBusy(null);
        return;
      }
      message.success(kind === 'push' ? '已开始上传' : '已开始拉取');
      let ticks = 0;
      syncPollRef.current = setInterval(async () => {
        ticks += 1;
        try {
          const st = await api('GET', '/api/sync/status');
          setSyncInfo(st);
          if (st.progress?.status !== 'running' || ticks > 150) {
            clearInterval(syncPollRef.current);
            setSyncBusy(null);
            if (st.progress?.status === 'done') {
              message.success(st.progress.message || '同步完成');
              loadList({});
            } else if (st.progress?.status === 'error' || st.last_error) {
              message.error(`同步失败：${st.progress?.message || st.last_error}`);
            }
          }
        } catch { /* ignore */ }
      }, 2000);
    } catch (e) {
      message.error(e.message);
      setSyncBusy(null);
    }
  }, [syncBusy, message, loadList]);

  useEffect(() => { loadList(); }, [loadList]);
  useEffect(() => { loadSyncInfo(); }, [loadSyncInfo]);

  /* ---------- 详情缓存 / 悬停预取 ---------- */

  const dirtyRef = useRef(false);
  useEffect(() => { dirtyRef.current = dirty; }, [dirty]);

  const openSeqRef = useRef(0);
  const noteCacheRef = useRef(new Map());   // uid -> Promise<note>：悬停预加载，点击秒开
  const savingPromisesRef = useRef(new Map());   // uid -> 保存中的 Promise：快速切回同一篇时先等落盘
  const MAX_NOTE_CACHE = 12;

  /* 缓存里的详情承诺统一走这里：超出上限就淘汰最早的，避免长会话里无限攒详情 */
  const notePromise = useCallback((uid) => {
    let p = noteCacheRef.current.get(uid);
    if (p) return p;
    while (noteCacheRef.current.size >= MAX_NOTE_CACHE) {
      const oldest = noteCacheRef.current.keys().next().value;
      noteCacheRef.current.delete(oldest);
    }
    p = api('GET', `/api/notes/${uid}`).then((d) => d.note);
    p.catch(() => noteCacheRef.current.delete(uid));
    noteCacheRef.current.set(uid, p);
    return p;
  }, []);

  /* 悬停停顿 160ms 才预取：滚动时卡片从指针下连续扫过，立即预取会变成
     一串整篇详情请求（实测一次滚动 13 次 GET），停顿过滤掉"路过"的卡片 */
  const hoverTimersRef = useRef(new Map());
  const hoverPrefetch = useCallback((uid) => {
    if (!uid || noteCacheRef.current.has(uid) || hoverTimersRef.current.has(uid)) return;
    hoverTimersRef.current.set(uid, setTimeout(() => {
      hoverTimersRef.current.delete(uid);
      notePromise(uid);   // 统一走带缓存上限的入口
    }, 160));
  }, [notePromise]);
  const cancelHover = useCallback((uid) => {
    const t = hoverTimersRef.current.get(uid);
    if (t) { clearTimeout(t); hoverTimersRef.current.delete(uid); }
  }, []);
  useEffect(() => () => {
    hoverTimersRef.current.forEach((t) => clearTimeout(t));
    hoverTimersRef.current.clear();
  }, []);

  /* ---------- 打开笔记（路由驱动）/ 卸载兜底保存 ---------- */

  const onProceedRef = useRef(onProceed);
  useEffect(() => { onProceedRef.current = onProceed; }, [onProceed]);

  useEffect(() => {
    if (!openUid) return undefined;
    let cancelled = false;
    openSeqRef.current += 1;
    const seq = openSeqRef.current;
    (async () => {
      // 快速切回同一篇时先等在途保存落盘，避免 GET 读到保存前的旧正文
      const inflight = savingPromisesRef.current.get(openUid);
      if (inflight) { try { await inflight; } catch { /* 保存失败也继续读 */ } }
      const note = await notePromise(openUid);
      if (cancelled || seq !== openSeqRef.current) return;
      setCurrent(note);
      curUidRef.current = note.uid;
      setTitle(note.title || '');
      setBody(note.body || '');
      setNoteTags(note.tags || '');
      setDirty(false);
      setSavedAt(0);
    })().catch((e) => { message.error(e.message); onProceedRef.current?.(LIST_HASH); });
    return () => { cancelled = true; };
  }, [openUid, notePromise, message]);

  /* 离开编辑页（返回列表 / 浏览器返回 / 切别的菜单页）兜底：
     有没落盘的改动就尽力保存——fetch keepalive 能穿过页面卸载。
     正常返回路径先过守卫弹窗，这里是保险网，不作为主路径。 */
  useEffect(() => {
    if (!openUid) return undefined;
    return () => {
      const uid = curUidRef.current;
      if (uid && (dirtyRef.current || timerRef.current)) {
        const snap = { ...snapRef.current };
        flushTimer();
        try {
          fetch(`/api/notes/${uid}`, {
            method: 'PUT', keepalive: true,
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(snap),
          }).catch(() => { /* 兜底失败不打扰 */ });
        } catch { /* ignore */ }
      }
    };
  }, [openUid]);

  /* 离开编辑页（回列表）时必须销毁 vditor 实例：编辑页分支卸载时 .ne-vditor
     DOM 一起被移除，实例若还活着，再次进入时 initEditor 看到实例存在会跳过，
     新容器绑不上任何实例——表现成"第二次打开笔记是空的" */
  useEffect(() => {
    if (openUid) return undefined;
    try { editorRef.current?.destroy(); } catch { /* ignore */ }
    editorRef.current = null;
    editorReadyRef.current = false;
    switchingRef.current = false;
    lastSetRef.current = { uid: null, body: null };
    setEdReady(false);
    return undefined;
  }, [openUid]);

  /* ---------- 自动保存 ---------- */

  const savingCountRef = useRef(0);          // 重叠的后台保存计数
  const flushRef = useRef(null);             // 上面的 effect 在 flush 定义之前先引用它

  const flush = useCallback(async (uid, snapshot) => {
    if (!uid) return false;
    flushTimer();
    savingCountRef.current += 1;
    setSaving(true);
    // 同一 uid 的 PUT 串行：定时器 flush 与 blur/「完成」并发时，
    // 旧稿后到会把新稿盖掉。链式排队，后者覆盖前者。
    const prev = savingPromisesRef.current.get(uid) || Promise.resolve();
    const run = prev.then(async () => {
      try {
        const r = await api('PUT', `/api/notes/${uid}`, snapshot);
        noteCacheRef.current?.delete(uid);   // 缓存的详情已过期
        setCurrent((old) => (old && old.uid === uid ? { ...old, ...r.note } : old));
        // 就地把这一篇合并进列表（标题/摘要/字数/附件数都随 r.note 更新），不整表重拉
        setItems((old) => (old ? old.map((n) => (n.uid === uid ? { ...n, ...r.note } : n)) : old));
        // 只有快照仍是当前编辑内容时才清 dirty，避免旧 PUT 成功把未保存状态误清
        const stillSame = snapRef.current
          && snapRef.current.uid === snapshot.uid
          && snapRef.current.body === snapshot.body
          && snapRef.current.title === snapshot.title;
        if (curUidRef.current === uid && stillSame) {
          setDirty(false);
          setSavedAt(Date.now());
        }
        return true;
      } catch (e) {
        message.error(`保存失败：${e.message}`);
        return false;
      }
    });
    savingPromisesRef.current.set(uid, run);
    let ok = false;
    try { ok = await run; } finally {
      if (savingPromisesRef.current.get(uid) === run) {
        savingPromisesRef.current.delete(uid);
      }
      savingCountRef.current -= 1;
      setSaving(savingCountRef.current > 0);
    }
    return ok;
  }, [message]);

  const saveNow = useCallback(() => flush(curUidRef.current, snapRef.current), [flush]);
  const saveNowRef = useRef(saveNow);
  useEffect(() => { saveNowRef.current = saveNow; flushRef.current = flush; }, [saveNow, flush]);

  const scheduleSave = useCallback(() => {
    flushTimer();
    timerRef.current = setTimeout(() => {
      timerRef.current = null;
      flush(curUidRef.current, snapRef.current);
    }, AUTOSAVE_MS);
  }, [flush]);

  /* ---------- 返回列表 / 导航守卫 ---------- */

  const closeEditor = useCallback(() => {
    if (dirty || timerRef.current) {
      targetRef.current = LIST_HASH;
      setLeaving(true);
      return;
    }
    onProceedRef.current?.(LIST_HASH);
  }, [dirty]);

  /* 切页守卫：有未保存改动时先问；guard 的 target 是目标 hash 字符串 */
  const bypassRef = useRef(false);
  useEffect(() => {
    setGuard?.((target) => {
      if (bypassRef.current) return true;
      if (!dirty && !timerRef.current) return true;
      if (!openUid) return true;
      targetRef.current = target;
      setLeaving(true);
      return false;
    });
    return () => setGuard?.(null);
  }, [dirty, openUid, setGuard]);

  const leave = async (save) => {
    const target = targetRef.current;
    targetRef.current = null;
    setLeaving(false);
    if (!target) return;
    /* 保存/放弃都会把 dirty 压下去，但 effect 重挂前守卫闭包还是旧值，
       先挂 bypass 再回放导航，避免刚确认完又弹一次 */
    bypassRef.current = true;
    try {
      if (save) {
        const ok = await saveNow();
        if (!ok) return;
      } else {
        flushTimer();
        setDirty(false);
      }
      onProceed?.(target);
    } finally {
      bypassRef.current = false;
    }
  };

  /* Esc：AI 浮层开着先关浮层，否则返回列表（编辑页内） */
  useEffect(() => { aiOpenRef.current = aiOpen; }, [aiOpen]);
  useEffect(() => {
    if (!openUid) return undefined;
    const onKey = (e) => {
      if (e.key !== 'Escape') return;
      if (aiOpenRef.current) { setAiOpen(false); return; }
      if (!video && !leaving) closeEditor();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [openUid, video, leaving, closeEditor]);

  /* 切笔记 / 离开编辑态时收起 AI 浮层（选区与 uid 都变了，旧面板状态不可信） */
  useEffect(() => { setAiOpen(false); }, [openUid, editMode]);

  /* 标签增删：走同一条自动保存管道（快照里带 tags，PUT 全量落盘） */
  const onTagsChange = useCallback((arr) => {
    const s = (arr || []).map((t) => String(t).trim()).filter(Boolean).join(',');
    setNoteTags(s);
    setDirty(true);
    scheduleSave();
  }, [scheduleSave]);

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
      const dark = themeMode === 'dark';
      const inst = new Vditor(editorElRef.current, {
        lang: 'zh_CN',
        mode: 'ir',
        height: 'auto',   // 跟随内容生长，滚动交给外层 .ne-editor（合成器平滑滚动）
        cache: { enable: false },
        cdn: '/static/vditor',
        theme: dark ? 'dark' : 'classic',
        preview: { theme: { current: dark ? 'dark' : 'light', path: '/static/vditor/dist/css/content-theme' } },
        value: bodyRef.current || '',
        placeholder: '记下点什么…支持 Markdown，可直接粘贴/拖入图片',
        toolbar: [
          'headings', 'bold', 'italic', 'strike', '|',
          'list', 'ordered-list', 'check', '|',
          'quote', 'inline-code', 'code', 'link', 'table', '|',
          {
            name: 'note-image',
            tip: '上传图片（也可粘贴 / 拖入）',
            icon: '<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor" aria-hidden="true"><path d="M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zm0 2v9.3l3.3-3.3a1 1 0 0 1 1.4 0L14 16l2.3-2.3a1 1 0 0 1 1.4 0L20 16V6H5zm3.5 2.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3z"/></svg>',
            click: () => imgInputRef.current?.click(),
          },
          {
            name: 'note-ai',
            tip: 'AI 写作（续写 / 总结 / 摘要 / 解释 / 翻译）',
            icon: '<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor" aria-hidden="true"><path d="M12 2.5l2.3 6.4 6.2 2.6-6.2 2.6L12 20.5l-2.3-6.4-6.2-2.6 6.2-2.6L12 2.5z"/></svg>',
            click: () => aiToggleRef.current?.(),
          },
          'undo', 'redo', '|',
          'fullscreen',
        ],
        after: () => {
          editorReadyRef.current = true;
          setEdReady(true);
        },
        input: (value) => {
          if (switchingRef.current) return;
          setBody(value);
          setDirty(true);
          scheduleSave();
        },
        upload: {
          accept: 'image/*',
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
  }, [scheduleSave, themeMode]);

  /* 编辑页挂载且选中笔记后初始化（列表页没有编辑器元素，先跳过；预览态不建编辑器） */
  useEffect(() => {
    if (editMode && openUid && current) initEditor();
  }, [editMode, openUid, current, initEditor]);
  /* 组件卸载（切到别的标签）时销毁实例，回来后能重新初始化 */
  useEffect(() => () => {
    try { editorRef.current?.destroy(); } catch { /* ignore */ }
    editorRef.current = null;
    editorReadyRef.current = false;
    setEdReady(false);
  }, []);

  /* 主题切换时编辑器跟随（初始化后 vditor 不会自动跟随） */
  useEffect(() => {
    const dark = themeMode === 'dark';
    try {
      editorRef.current?.setTheme?.(dark ? 'dark' : 'classic', dark ? 'dark' : 'light');
    } catch { /* ignore */ }
  }, [themeMode]);

  /* 预览渲染：非编辑态用 Vditor.preview（完整 Markdown/图） */
  useEffect(() => {
    if (editMode || !openUid || !previewElRef.current) return undefined;
    const el = previewElRef.current;
    let cancelled = false;
    (async () => {
      try {
        let Vditor;
        try {
          ({ default: Vditor } = await import('vditor'));
          await import('vditor/dist/index.css');
        } catch { Vditor = null; }
        if (cancelled || !Vditor?.preview || !previewElRef.current) return;
        const dark = themeMode === 'dark';
        await Vditor.preview(previewElRef.current, bodyRef.current || '', {
          cdn: '/static/vditor',
          mode: dark ? 'dark' : 'light',
          theme: {
            current: dark ? 'dark' : 'light',
            path: '/static/vditor/dist/css/content-theme',
          },
        });
      } catch {
        if (el) el.textContent = bodyRef.current || '';
      }
    })();
    return () => { cancelled = true; };
  }, [editMode, openUid, current?.uid, body, themeMode]);

  /* 预览 → 编辑：确保编辑器就绪并灌入正文 */
  const enterEdit = useCallback(async () => {
    setEditMode(true);
    setEdReady(false);
    await initEditor();
    // 编辑器挂载后把当前正文灌进去（setValue 会触发 after）
    const t = setInterval(() => {
      const inst = editorRef.current;
      if (inst?.setValue) {
        inst.setValue(bodyRef.current || '');
        clearInterval(t);
        setEdReady(true);
        try { inst.focus?.(); } catch { /* ignore */ }
      }
    }, 50);
    setTimeout(() => clearInterval(t), 3000);
  }, [initEditor]);

  /* 编辑 → 预览：先保存再切 */
  const leaveEdit = useCallback(async () => {
    if (dirty || timerRef.current) {
      const ok = await saveNow();
      if (!ok) return;
    }
    setEditMode(false);
    setEdReady(true);
  }, [dirty, saveNow]);

  /* 换笔记时把正文灌进编辑器（编辑器就绪前先短暂等待）；
     同 uid 同正文就跳过——避免重复整篇重解析 */
  const lastSetRef = useRef({ uid: null, body: null });
  useEffect(() => {
    if (!current?.uid) return undefined;
    let cancelled = false;
    const trySet = (n) => {
      if (cancelled) return;
      const inst = editorRef.current;
      if (inst && editorReadyRef.current) {
        const bodyNow = bodyRef.current || '';
        if (lastSetRef.current.uid !== current.uid || lastSetRef.current.body !== bodyNow) {
          lastSetRef.current = { uid: current.uid, body: bodyNow };
          switchingRef.current = true;
          inst.setValue(bodyNow);
          requestAnimationFrame(() => { switchingRef.current = false; });
        }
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

  /* ---------- AI 写作助手（面板与 chip 状态都在 NoteAiBar 内部） ---------- */

  /* 打开面板时快照选区文本：选区必须真在编辑器里（防列表页/别处的残留
     选区混进 AI 上下文）。IR 模式 DOM 选区文本≈Markdown 源文本。 */
  const captureSelection = useCallback(() => {
    try {
      const sel = window.getSelection();
      const text = String(sel || '');
      const irEl = editorRef.current?.vditor?.ir?.element;
      if (!text.trim() || !irEl || !sel.anchorNode
          || !irEl.contains(sel.anchorNode)) {
        return { text: '' };
      }
      return { text };
    } catch { return { text: '' }; }
  }, []);

  /* AI 整段写入（插入与撤销共用）：源码拼接出的全量正文经 setValue 重解析，
     switchingRef 挡住 input 回调防抖动 */
  const resetBodyText = useCallback((text) => {
    setBody(text);
    setDirty(true);
    scheduleSave();
    lastSetRef.current = { uid: curUidRef.current, body: text };
    const inst = editorRef.current;
    if (inst?.setValue) {
      switchingRef.current = true;
      inst.setValue(text);
      requestAnimationFrame(() => { switchingRef.current = false; });
    }
  }, [scheduleSave]);

  /* 空行召唤的插入锚点：光标前最后一段非空白文本（之后在源码里 indexOf 定位） */
  const anchorBeforeCaret = useCallback(() => {
    try {
      const irEl = editorRef.current?.vditor?.ir?.element;
      const sel = window.getSelection();
      if (!irEl || !sel || !sel.anchorNode || !irEl.contains(sel.anchorNode)) return '';
      const r = document.createRange();
      r.selectNodeContents(irEl);
      r.setEnd(sel.anchorNode, sel.anchorOffset);
      const m = r.toString().match(/(\S{1,24})\s*$/);
      return m ? m[1] : '';
    } catch { return ''; }
  }, []);

  /* initEditor 的 toolbar 闭包不会随渲染刷新，经 ref 转发最新的开关；
     工具栏入口没有空行锚点语义，打开时清掉 */
  useEffect(() => {
    aiToggleRef.current = () => {
      setAiAnchor('');
      setAiOpen((v) => !v);
    };
  }, []);

  /* 编辑器就绪后绑定两个召唤入口：
     ① 空行按空格 → 打开 AI 并吞掉这个空格（行内有内容/输入法选字/带修饰键都不触发）。
        必须是严格空行：「-」「1.」这类 marker 行不能拦——拦了用户就永远打不出列表标记 */
  useEffect(() => {
    if (!edReady || !editMode || !openUid) return undefined;
    const irEl = editorRef.current?.vditor?.ir?.element;
    if (!irEl) return undefined;
    const onKeyDown = (e) => {
      if (e.key !== ' ') return;
      if (e.isComposing || e.keyCode === 229) return;          // 输入法选字
      if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
      try {
        const sel = window.getSelection();
        if (!sel || !sel.anchorNode || !irEl.contains(sel.anchorNode)) return;
        let node = sel.anchorNode;
        if (node === irEl) node = irEl.childNodes[sel.anchorOffset] || null;
        let block = node && node.nodeType === 3 ? node.parentElement : node;
        while (block && block.parentElement !== irEl) block = block.parentElement;
        if (!block || block === irEl) return;
        const text = (block.textContent || '').replace(/\u200B/g, '');
        if (/\S/.test(text)) return;          // 行内有任何内容 → 就是普通空格
        e.preventDefault();
        e.stopPropagation();
        setAiAnchor(anchorBeforeCaret());
        setAiOpen(true);
      } catch { /* ignore */ }
    };
    const onCtx = (e) => {
      try {
        const cap = captureSelection();
        if (!cap.text) return;               // 无选区 → 原生右键
        e.preventDefault();
        noteAiRef.current?.openContextMenu(e.clientX, e.clientY, cap.text);
      } catch { /* ignore */ }
    };
    irEl.addEventListener('keydown', onKeyDown);
    irEl.addEventListener('contextmenu', onCtx);
    return () => {
      irEl.removeEventListener('keydown', onKeyDown);
      irEl.removeEventListener('contextmenu', onCtx);
    };
  }, [edReady, editMode, openUid, captureSelection, anchorBeforeCaret]);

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

  const uploadFile = useCallback(async (file, buf) => {
    const uid = curUidRef.current;
    if (!uid) { message.warning('先选择一篇笔记'); return null; }
    const buffer = buf ?? await file.arrayBuffer();
    const res = await fetch(
      `/api/notes/file?note=${encodeURIComponent(uid)}&name=${encodeURIComponent(file.name)}`,
      { method: 'PUT', body: buffer });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data.attachment;
  }, [message]);

  /* 只保留图片：正文 Markdown 嵌入；其他附件类型不再提供入口 */
  const isImageFile = (f) => (f.type || '').startsWith('image/')
    || /\.(png|jpe?g|gif|webp|bmp|svg|avif)$/i.test(f.name || '');

  const handleFiles = useCallback(async (files) => {
    if (!files?.length) return;
    const imgs = [];
    // 同一次粘贴里浏览器可能把同一位图以多个条目暴露（截图/剪贴板回写的位图常见），
    // 按内容 sha256 去重，否则一张图会被插入两遍
    const seen = new Set();
    for (const f of files) {
      if (!isImageFile(f)) {
        message.warning('只支持插入图片');
        continue;
      }
      try {
        const buf = await f.arrayBuffer();
        const digest = await crypto.subtle.digest('SHA-256', buf);
        const key = [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, '0')).join('');
        if (seen.has(key)) continue;
        seen.add(key);
        imgs.push({ file: f, buf });
      } catch (e) {
        message.error(`${f.name}：${e.message}`);
      }
    }
    if (!imgs.length) return;
    setBusyAtt(true);
    const doneImgs = [];
    for (const it of imgs) {
      try { doneImgs.push(await uploadFile(it.file, it.buf)); } catch (e) { message.error(`${it.file.name}：${e.message}`); }
    }
    setBusyAtt(false);
    if (doneImgs.length) {
      await refreshCurrent();
      loadList({});
    }
    doneImgs.forEach(insertMarkdownFor);
    if (doneImgs.length) message.success(`已插入 ${doneImgs.length} 张图片`);
  }, [uploadFile, refreshCurrent, loadList, insertMarkdownFor, message]);
  useEffect(() => { filesHandlerRef.current = handleFiles; }, [handleFiles]);

  const pickViaNative = useCallback(async () => {
    const bridge = typeof window !== 'undefined' ? window.pywebview?.api : null;
    if (bridge?.pick_note_files && bridge?.add_note_files) {
      // 原生选择器只收图片；视频/任意文件附件已退役
      const paths = await bridge.pick_note_files();
      if (!paths?.length) return;
      const r = await bridge.add_note_files(curUidRef.current, paths);
      if (!r?.ok) { message.error(r?.error || '导入失败'); return; }
      message.success(`正在导入 ${r.queued} 张图片…`);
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
      loadList({});
      pendingEditRef.current = true;
      onProceedRef.current?.(`#/notes/${r.note.uid}`);
      setTimeout(() => editorRef.current?.focus?.(), 800);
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
          noteCacheRef.current.delete(current.uid);
          flushTimer();
          setCurrent(null); curUidRef.current = null;
          setTitle(''); setBody(''); setNoteTags(''); setDirty(false);
          onProceedRef.current?.(LIST_HASH);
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
      onProceedRef.current?.(`#/notes/${uid}`);
    } catch (e) { message.error(e.message); }
  };

  /* ---------- 派生 ---------- */

  const listHl = hl || q.trim();
  const loadingNote = !!openUid && (!current || current.uid !== openUid || (editMode && !edReady));
  /* 附件区：视频/文件全显；图片是正文的一部分默认不显示——
     但字节没到位（云端仅存/排队/失败）或历史遗留没被正文引用的照显，留拉取入口 */
  // 只保留图片：正文 Markdown 嵌入；非图片附件不再展示
  const visibleAtts = (current?.attachments || []).filter((a) => {
    if (a.kind !== 'image') return false;
    if (!(a.url && body.includes(a.url))) return true;
    return a.download_state !== 'present';
  });
  const liveCount = body.replace(/\s/g, '').length;
  const imgCount = (current?.attachments || []).filter((a) => a.kind === 'image').length;

  const status = saving ? '保存中…'
    : dirty ? '有改动未保存'
      : savedAt ? `已保存 ${dayjs(savedAt).format('HH:mm:ss')}`
        : current ? '已保存' : '';

  /* ================= 列表页 ================= */
  if (!openUid) {
    return (
      <div className="notes-home">
        <div className="fit-none notes-top">
          <span className="notes-top-name">笔记</span>
          <div className="notes-search">
            <SearchOutlined className="ns-ico" />
            <input
              value={q}
              onChange={onSearch}
              placeholder="搜标题或正文…"
              aria-label="搜索笔记"
            />
            {q && (
              <button type="button" className="ns-clear" aria-label="清空搜索"
                      onClick={() => onSearch('')}>
                <CloseOutlined />
              </button>
            )}
          </div>
          <div className="notes-top-r">
            <SyncChip syncInfo={syncInfo} syncBusy={syncBusy} onRun={runSync} />
            <Button type="primary" size="small" icon={<PlusOutlined />} onClick={createNote}>
              新建
            </Button>
          </div>
        </div>

        {conflicts.length > 0 && (
          <Alert
            className="fit-none notes-conflict"
            type="warning" showIcon icon={<ExclamationCircleFilled />}
            message={`同步检测到 ${conflicts.length} 处并发修改，已保留本机旧版本`}
            description={conflicts.map((c) => (
              <div key={c.uid} className="conflict-row">
                <span className="conflict-title">{c.title}</span>
                <Space size={6}>
                  <Button size="small" onClick={() => onProceed?.(`#/notes/${c.uid}`)}>打开</Button>
                  <Button size="small" type="primary" onClick={() => dismissConflict(c.uid, c.revision_id)}>
                    恢复本机版
                  </Button>
                </Space>
              </div>
            ))}
            closable onClose={() => setSyncInfo((s) => ({ ...s, conflicts: [] }))}
          />
        )}

        <div className="ns-filters">
          <Segmented size="small" options={VIEWS} value={view}
            onChange={(v) => setView(v)} />
          <Select
            size="small" allowClear placeholder="标签" style={{ minWidth: 120 }}
            value={tag} onChange={(v) => setTag(v || null)}
            options={tags.map((t) => ({ value: t.tag, label: `${t.tag} (${t.count})` }))}
          />
        </div>

        <div className="notes-cards" ref={cardsRef}>
          {!items && <div className="notes-loading">加载中…</div>}
          {items && items.length === 0 && (
            <div className="notes-empty">
              <Empty description={tag || q.trim() ? '没有匹配的笔记' : '还没有笔记，点右上角「新建」开始'} />
            </div>
          )}
          {items && items.map((n) => (
            <NoteCard key={n.uid} n={n}
              hit={focusNow === `note-${n.uid}`}
              hl={listHl}
              onOpen={(uid) => onProceed?.(`#/notes/${uid}`)}
              onHover={hoverPrefetch} onLeave={cancelHover}
            />
          ))}
        </div>

        <input
          ref={imgInputRef} type="file" multiple hidden
          accept="image/*"
          onChange={onPickFiles}
        />

        <BackToTop containerRef={cardsRef} />
      </div>
    );
  }

  /* ================= 全屏编辑页 ================= */
  return (
    <div className={`notes-full${focusNow === `note-${openUid}` ? ' focus-hit' : ''}`}>
      <div className="fit-none nf-top">
        <Tooltip title="返回列表（Esc）">
          <Button type="text" size="small" aria-label="返回笔记列表"
                  icon={<ArrowLeftOutlined />} onClick={closeEditor} />
        </Tooltip>
        <input
          className="nf-title"
          placeholder="无标题"
          value={title}
          maxLength={200}
          onChange={(e) => { setTitle(e.target.value); setDirty(true); scheduleSave(); }}
          onBlur={() => { if (dirty) saveNow(); }}
        />
        <div className="nf-ops">
          {!editMode && (
            <Button
              size="small"
              icon={<EditOutlined />}
              onClick={enterEdit}
            >
              编辑
            </Button>
          )}
          <SyncChip small syncInfo={syncInfo} syncBusy={syncBusy} onRun={runSync} />
          <span className="nf-ops-sep" aria-hidden="true" />
          <Button
            size="small"
            className="icon-only"
            danger
            type="text"
            icon={<DeleteOutlined />}
            onClick={doDelete}
            aria-label="删除这篇笔记"
          />
          {editMode && (
            <Button
              size="small"
              type="primary"
              icon={<CheckOutlined />}
              onClick={leaveEdit}
              loading={saving}
            >
              完成
            </Button>
          )}
        </div>
      </div>

      {/* 标签行：tags 模式 Select，可选已有标签也可输入新标签，随自动保存落盘 */}
      <div className="nf-tags-row">
        <TagOutlined className="nft-ico" />
        <Select
          mode="tags" size="small"
          placeholder="添加标签，回车确认"
          value={noteTags ? noteTags.split(',').map((t) => t.trim()).filter(Boolean) : []}
          onChange={onTagsChange}
          options={(tags || []).map((t) => ({ value: t.tag, label: t.tag }))}
          className="nf-tags"
          tokenSeparators={[',']}
          aria-label="笔记标签"
        />
      </div>

      <div className="ne-editor" ref={editorScrollRef}>
        {loadingNote && (
          <div className="ne-loading" aria-label="正在加载笔记">
            <Spin size="large" />
          </div>
        )}
        {editMode ? (
          <div ref={editorElRef} className="ne-vditor" />
        ) : (
          <div ref={previewElRef} className="nf-preview vditor-reset" />
        )}
      </div>

      <div className="notes-statusbar">
        <span className={`sb-status${dirty ? ' dirty' : ''}`}>{status}</span>
        <span className="sb-sep">·</span>
        <span>{liveCount} 字</span>
        <span className="sb-flex" />
        {imgCount > 0 && (
          <span className="sb-item" title="正文图片"><PictureOutlined /> {imgCount}</span>)}
      </div>

      {editMode && current && (
        <NoteAiBar
          ref={noteAiRef}
          open={aiOpen}
          uid={current.uid}
          anchorText={aiAnchor}
          captureSelection={captureSelection}
          getBody={() => bodyRef.current}
          resetBody={resetBodyText}
          onClose={() => setAiOpen(false)}
          go={onProceed}
          message={message}
        />
      )}

      <input
        ref={imgInputRef} type="file" multiple hidden
        accept="image/*"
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

      <BackToTop containerRef={editorScrollRef} threshold={160} fixed />
    </div>
  );
}
