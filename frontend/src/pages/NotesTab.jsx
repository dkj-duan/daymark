import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Alert, Button, Dropdown, Empty, Input, Modal, Popconfirm, Select,
  Space, Spin, Tooltip,
} from 'antd';
import {
  ApartmentOutlined, DeleteOutlined, DownloadOutlined, ExclamationCircleFilled,
  FileOutlined, FileTextOutlined, FolderAddOutlined,
  MenuFoldOutlined, MoreOutlined, PictureOutlined, PlayCircleOutlined, PlusOutlined,
  CheckSquareOutlined, HistoryOutlined, LinkOutlined, ProfileOutlined, SnippetsOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { DOMParser as PMDOMParser, Slice } from '@tiptap/pm/model';
import { TextSelection } from '@tiptap/pm/state';
import { api } from '../lib/api.js';
import { useFocusScroll } from '../components/TabSearch.jsx';
import { debounce } from '../hooks/index.js';
import { BackToTop } from '../lib/ui.jsx';
import AiModelControl from '../components/AiModelControl.jsx';
import NoteAiBar from '../components/NoteAiBar.jsx';
import PageHead from '../components/PageHead.jsx';
import SearchInput from '../components/SearchInput.jsx';
import TiptapEditor from '../components/TiptapEditor.jsx';
import NotesRail from '../features/notes/NotesRail.jsx';
import NoteExport from '../features/notes/NoteExport.jsx';
import NoteQuickOpen from '../features/notes/NoteQuickOpen.jsx';
import NoteOutline from '../features/notes/NoteOutline.jsx';
import NoteMetadata from '../features/notes/NoteMetadata.jsx';
import NoteHistory from '../features/notes/NoteHistory.jsx';
import NoteLinks from '../features/notes/NoteLinks.jsx';
import NoteTemplateModal from '../features/notes/NoteTemplateModal.jsx';
import NoteGraphModal from '../features/notes/NoteGraphModal.jsx';
import NoteToTodo from '../features/notes/NoteToTodo.jsx';
import DraftRecovery from '../features/notes/DraftRecovery.jsx';
import { isSameNoteSnapshot } from '../features/notes/saveSnapshot.js';
import { hasNewNoteContent } from '../features/notes/newNote.js';
import { clearDraft, readDraft, writeDraft } from '../features/notes/drafts.js';
import { findInNote } from '../features/notes/findInNote.js';
import { markdownHeadings } from '../lib/markdownOutline.js';

const AUTOSAVE_MS = 1500;
const LIST_HASH = '#/notes';
const LAST_NOTE_KEY = 'daymark_notes_last_uid';
const RAIL_MIN = 220;
const RAIL_MAX = 420;
const RAIL_DEFAULT = 292;

function readLastNoteUid() {
  try {
    return (localStorage.getItem(LAST_NOTE_KEY) || '').trim();
  } catch { return ''; }
}

function writeLastNoteUid(uid) {
  try {
    if (uid) localStorage.setItem(LAST_NOTE_KEY, String(uid));
    else localStorage.removeItem(LAST_NOTE_KEY);
  } catch { /* ignore */ }
}

function prefBool(key, fallback) {
  try {
    const v = localStorage.getItem(key);
    return v == null ? fallback : v !== '0';
  } catch { return fallback; }
}

function prefNum(key, fallback, min, max) {
  try {
    const raw = localStorage.getItem(key);
    if (raw == null || raw === '') return fallback;
    const n = Number(raw);
    if (Number.isFinite(n)) return Math.max(min, Math.min(max, n));
  } catch { /* ignore */ }
  return fallback;
}

function useMediaQuery(query) {
  const [matches, setMatches] = useState(() => (
    typeof window !== 'undefined' && window.matchMedia
      ? window.matchMedia(query).matches : false));
  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return undefined;
    const m = window.matchMedia(query);
    const onChange = () => setMatches(m.matches);
    onChange();
    m.addEventListener?.('change', onChange);
    return () => m.removeEventListener?.('change', onChange);
  }, [query]);
  return matches;
}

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

/**
 * 笔记（独立菜单页，由 NotesPage 包装）：双页面结构——
 *   #/notes        列表页：搜索 / 筛选 / 卡片流，点击卡片进入编辑页
 *   #/notes/<uid>  全屏编辑页：返回 + 标题 + 附件 + 编辑器 + 状态条
 * 编辑器是 TipTap（ProseMirror 文档模型），滚动仍由 .ne-editor 外层容器接管，
 * 未保存改动由导航守卫 + 卸载兜底保存保护；AI 写入走 TipTap 原生命令。
 */
export default function NotesTab({ openUid = null, focus = null, hl = '', isNew = false, themeMode = 'light', setGuard, onProceed }) {
  const { message, modal } = AntApp.useApp();
  const [items, setItems] = useState(null);
  const [listTotal, setListTotal] = useState(0);
  const [listPage, setListPage] = useState(1);
  const [listLoading, setListLoading] = useState(false);
  const [moreLoading, setMoreLoading] = useState(false);
  const [listHasMore, setListHasMore] = useState(false);
  const [listError, setListError] = useState('');
  const [tags, setTags] = useState([]);
  const [groups, setGroups] = useState([]);          // [{name,count}]（含空分组）
  const [tag, setTag] = useState(null);
  const [folderFilter, setFolderFilter] = useState(null);
  const [ungrouped, setUngrouped] = useState(0);
  const [current, setCurrent] = useState(null);      // 当前打开的笔记（含 attachments）
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [noteTags, setNoteTags] = useState('');      // 当前笔记的标签（逗号串，随自动保存落盘）
  const [trash, setTrash] = useState(null);
  const [trashBusy, setTrashBusy] = useState(false);
  const [historyUid, setHistoryUid] = useState(null);
  const [linksOpen, setLinksOpen] = useState(false);
  const [templatesOpen, setTemplatesOpen] = useState(false);
  const [graphOpen, setGraphOpen] = useState(false);
  const [todoSelection, setTodoSelection] = useState(null);
  const [recovery, setRecovery] = useState(null);
  const [draftError, setDraftError] = useState('');
  const [saveError, setSaveError] = useState('');
  const [group, setGroup] = useState('');            // 当前笔记的分组名，'' = 未分组
  const [groupModalOpen, setGroupModalOpen] = useState(false);
  const [groupName, setGroupName] = useState('');
  const [groupAssignUid, setGroupAssignUid] = useState(null);
  const [groupBusy, setGroupBusy] = useState(false);
  const [renameGroupTarget, setRenameGroupTarget] = useState(null);
  const [renameGroupBusy, setRenameGroupBusy] = useState(false);
  const [newNoteDraft, setNewNoteDraft] = useState(null);
  const [newNoteBusy, setNewNoteBusy] = useState(false);
  const [inlineGroupOpen, setInlineGroupOpen] = useState(false);
  const [inlineGroupName, setInlineGroupName] = useState('');
  const [inlineGroupBusy, setInlineGroupBusy] = useState(false);
  const [railOpen, setRailOpen] = useState(() => prefBool('vigil_notes_rail_open', true));
  const [railWidth, setRailWidth] = useState(
    () => prefNum('vigil_notes_rail_width', RAIL_DEFAULT, RAIL_MIN, RAIL_MAX));
  const [outlineOpen, setOutlineOpen] = useState(
    () => prefBool('vigil_notes_outline', true));
  const [compactOutline, setCompactOutline] = useState(false);
  const wideOutline = useMediaQuery('(min-width: 1600px)');
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savedAt, setSavedAt] = useState(0);
  const [busyAtt, setBusyAtt] = useState(false);
  const [video, setVideo] = useState(null);          // 正在播放的附件
  const [syncInfo, setSyncInfo] = useState(null);    // /api/sync/status（冲突横幅）
  const [syncStatusError, setSyncStatusError] = useState('');
  const [remoteChanged, setRemoteChanged] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [q, setQ] = useState('');                    // 页内搜索（列表标题/正文过滤）
  const [edReady, setEdReady] = useState(false);     // 编辑器就绪（决定加载遮罩）
  const [editorUid, setEditorUid] = useState(null);
  const [findRequest, setFindRequest] = useState(null);
  // 正文打开即可编辑，分组和标签有独立的编辑入口。
  const [aiOpen, setAiOpen] = useState(false);       // AI 写作助手浮层（仅编辑态）
  const [aiPos, setAiPos] = useState(null);          // 召唤点（视口坐标），面板贴它出现
  const editorRef = useRef(null);                    // TipTap 实例
  const cardsRef = useRef(null);                     // 列表滚动容器（返回顶部用）
  const editorScrollRef = useRef(null);              // 编辑器滚动容器（返回顶部用）
  const followRef = useRef(true);                    // AI 流式插入时是否把最新一块带进视野
  const autoScrollAtRef = useRef(0);                 // 上一次「我们自己」滚动的时间戳
  const timerRef = useRef(null);
  const targetRef = useRef(null);
  const snapRef = useRef({ title: '', body: '', tags: '', folder: '' });
  const baseRef = useRef(null);
  const savedBasesRef = useRef(new Map());
  const curUidRef = useRef(null);
  const fileInputRef = useRef(null);
  const imgInputRef = useRef(null);
  const aiOpenRef = useRef(false);
  const noteAiRef = useRef(null);                    // NoteAiBar 暴露的右键菜单入口
  const splitRef = useRef(null);                     // 三栏容器（拖拽调左栏宽度）
  const railWidthRef = useRef(railWidth);
  const finishRailResize = useRef(null);

  const flushTimer = () => {
    if (timerRef.current) { clearTimeout(timerRef.current); timerRef.current = null; }
  };
  useEffect(() => () => flushTimer(), []);
  useEffect(() => {
    snapRef.current = { title, body, tags: noteTags, folder: group };
  }, [title, body, noteTags, group]);
  useEffect(() => { railWidthRef.current = railWidth; }, [railWidth]);
  useEffect(() => () => finishRailResize.current?.(false), []);
  useEffect(() => {
    try { localStorage.setItem('vigil_notes_rail_open', railOpen ? '1' : '0'); } catch { /* ignore */ }
  }, [railOpen]);
  useEffect(() => {
    try { localStorage.setItem('vigil_notes_outline', outlineOpen ? '1' : '0'); } catch { /* ignore */ }
  }, [outlineOpen]);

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

  const listSeqRef = useRef(0);
  const listContextRef = useRef({ q: '', tag: null, folder: null });
  const loadList = useCallback(async (opts = {}) => {
    const t = opts.tag ?? tag;
    const kw = opts.q ?? qRef.current;
    const folder = Object.hasOwn(opts, 'folder') ? opts.folder : folderFilter;
    const page = opts.page || 1;
    const seq = page === 1 ? ++listSeqRef.current : listSeqRef.current;
    if (page === 1) listContextRef.current = { q: kw, tag: t, folder };
    setListLoading(true);
    setMoreLoading(page > 1);
    setListError('');
    try {
      const sp = new URLSearchParams({ page_size: '100', page: String(page) });
      if (t) sp.set('tag', t);
      if (folder !== null && !kw.trim()) sp.set('folder', folder);
      if (kw.trim()) sp.set('q', kw.trim());
      const d = await api('GET', `/api/notes?${sp.toString()}`);
      if (seq !== listSeqRef.current) return [];
      const rows = d.items || [];
      setItems((old) => {
        if (page === 1) return rows;
        const existing = new Set((old || []).map((item) => item.uid));
        return [...(old || []), ...rows.filter((item) => !existing.has(item.uid))];
      });
      setListTotal(d.total || 0);
      setListHasMore(rows.length > 0 && page * 100 < d.total);
      setListPage(page);
      setTags(d.tags || []);
      setGroups(d.groups || []);
      setUngrouped(d.ungrouped || 0);
      return d.items || [];
    } catch (e) {
      if (seq === listSeqRef.current) { setListError(e.message || '加载失败'); message.error(e.message); }
      return [];
    } finally { if (seq === listSeqRef.current) setListLoading(false); }
  }, [tag, folderFilter, message]);

  const loadListRef = useRef(loadList);
  useEffect(() => { loadListRef.current = loadList; }, [loadList]);

  /* 从全屏编辑页返回列表：标题/摘要/字数可能已随自动保存变化，重拉一遍 */
  const prevOpenRef = useRef(openUid);
  useEffect(() => {
    if (prevOpenRef.current && !openUid) loadListRef.current({});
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
    listSeqRef.current += 1;
    setListLoading(true);
    setMoreLoading(false);
    runListSearch(s);
  }, [runListSearch]);

  const onTagFilter = useCallback((value) => {
    if (value === tag) return;
    listSeqRef.current += 1; setListLoading(true); setMoreLoading(false); setTag(value);
  }, [tag]);

  const loadSyncInfo = useCallback(async () => {
    try { setSyncInfo(await api('GET', '/api/sync/status')); setSyncStatusError(''); }
    catch (e) { setSyncStatusError(e.message || '未知错误'); }
  }, []);

  useEffect(() => { loadList(); }, [loadList]);
  useEffect(() => { loadSyncInfo(); }, [loadSyncInfo]);

  /* ---------- 详情缓存 / 悬停预取 ---------- */

  const dirtyRef = useRef(false);
  useEffect(() => { dirtyRef.current = dirty; }, [dirty]);

  const openSeqRef = useRef(0);
  const autoOpenTriedRef = useRef('');      // 最近一次自动打开尝试的 uid（打开成功即清空）：失败时挡住反复重试
  const failedAutoUidsRef = useRef(new Set()); // 自动打开失败过的 uid（已删/不存在），避免回退死循环
  const noteCacheRef = useRef(new Map());   // uid -> Promise<note>：悬停预加载，点击秒开
  const savingPromisesRef = useRef(new Map());   // uid -> 保存中的 Promise：快速切回同一篇时先等落盘
  const MAX_NOTE_CACHE = 12;

  /* 顶栏全局同步完成：刷新列表与冲突提示，并清掉详情缓存，下次打开笔记
     能拿到刚拉下来的附件与正文；正在编辑的草稿不在这里覆盖。 */
  useEffect(() => {
    const onSyncDone = async () => {
      loadListRef.current({});
      loadSyncInfo();
      noteCacheRef.current.clear();
      const uid = curUidRef.current;
      if (!uid) return;
      try {
        const { note } = await api('GET', `/api/notes/${uid}`);
        const base = savedBasesRef.current.get(uid);
        if (curUidRef.current === uid && base) {
          setRemoteChanged(['rev', 'rev_at', 'device_id'].some((key) => base[key] !== note[key]));
        }
      } catch (e) { setSyncStatusError(`无法检查当前笔记：${e.message}`); }
    };
    window.addEventListener('vigil-sync-done', onSyncDone);
    return () => window.removeEventListener('vigil-sync-done', onSyncDone);
  }, [loadSyncInfo]);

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
      baseRef.current = { rev: note.rev, rev_at: note.rev_at, device_id: note.device_id };
      savedBasesRef.current.set(note.uid, baseRef.current);
      const serverSnapshot = { title: note.title || '', body: note.body || '',
        tags: note.tags || '', folder: note.folder || '' };
      snapRef.current = serverSnapshot;
      dirtyRef.current = false;
      setTitle(note.title || '');
      setBody(note.body || '');
      setNoteTags(note.tags || '');
      setGroup(note.folder || '');
      setDirty(false);
      setSavedAt(0);
      setSaveError('');
      setRemoteChanged(false);
      try {
        const draft = readDraft(localStorage, note.uid);
        if (draft && isSameNoteSnapshot(draft.snapshot, serverSnapshot)) {
          clearDraft(localStorage, note.uid);
          setRecovery(null);
        } else setRecovery(draft ? { draft, note } : null);
      } catch (e) { setDraftError(`本地草稿读取失败：${e.message}`); }
      writeLastNoteUid(note.uid);
      api('POST', `/api/notes/${note.uid}/visit`, {}).catch((e) => {
        if (!cancelled) message.warning(`无法记录最近访问：${e.message}`);
      });
      autoOpenTriedRef.current = '';
    })().catch((e) => {
      const wasAuto = autoOpenTriedRef.current === openUid;
      if (wasAuto) {
        failedAutoUidsRef.current.add(openUid);
        autoOpenTriedRef.current = '';
      }
      if (readLastNoteUid() === openUid) writeLastNoteUid('');
      if (!wasAuto) message.error(e.message);
      onProceedRef.current?.(LIST_HASH);
    });
    return () => { cancelled = true; };
  }, [openUid, notePromise, message]);

  /* 列表页默认优先打开「上一次点击/查看的笔记」（localStorage 记忆）；
     若无记忆或该笔记已删除，则回退到列表第一篇（置顶优先 + 最近更新）。
     筛选（搜索/标签）期间不抢焦点；自动打开失败的 uid 记入 failedAutoUidsRef 不再死循环。 */
  useEffect(() => {
    if (openUid || isNew) return;
    if (q.trim() || tag) return;
    const remembered = readLastNoteUid();
    if (remembered && !failedAutoUidsRef.current.has(remembered)) {
      if (autoOpenTriedRef.current === remembered) return;
      autoOpenTriedRef.current = remembered;
      onProceedRef.current?.(`#/notes/${remembered}`);
      return;
    }
    if (!items?.length) return;
    const first = items.find((n) => n?.uid && !failedAutoUidsRef.current.has(n.uid));
    if (!first?.uid || first.uid === autoOpenTriedRef.current) return;
    autoOpenTriedRef.current = first.uid;
    onProceedRef.current?.(`#/notes/${first.uid}`);
  }, [items, openUid, isNew, q, tag]);

  /* 窗口关闭时不能绕过保存队列发送 PUT；草稿已在每次编辑时写入本机。 */
  useEffect(() => {
    if (!openUid) return undefined;
    const beforeUnload = (event) => {
      if (!dirtyRef.current && !timerRef.current && !savingPromisesRef.current.size) return;
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', beforeUnload);
    return () => { window.removeEventListener('beforeunload', beforeUnload); flushTimer(); };
  }, [openUid]);

  /* 离开编辑页（回列表）：TipTap 实例随 TiptapEditor 卸载自毁，无需手动清理 */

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
        const base = savedBasesRef.current.get(uid);
        const r = await api('PUT', `/api/notes/${uid}`, {
          ...snapshot, ...(base ? { expected_rev: base.rev, expected_rev_at: base.rev_at,
            expected_device_id: base.device_id } : {}),
        });
        savedBasesRef.current.set(uid, { rev: r.note.rev, rev_at: r.note.rev_at,
          device_id: r.note.device_id });
        if (curUidRef.current === uid) setRemoteChanged(false);
        setSaveError('');
        noteCacheRef.current?.delete(uid);   // 缓存的详情已过期
        setCurrent((old) => (old && old.uid === uid ? { ...old, ...r.note } : old));
        // 就地把这一篇合并进列表（标题/摘要/字数/附件数都随 r.note 更新），不整表重拉
        setItems((old) => (old ? old.map((n) => (n.uid === uid ? { ...n, ...r.note } : n)) : old));
        // 只有快照仍是当前编辑内容时才清 dirty，避免旧 PUT 成功把未保存状态误清
        const stillSame = isSameNoteSnapshot(snapRef.current, snapshot);
        if (curUidRef.current === uid) {
          baseRef.current = { rev: r.note.rev, rev_at: r.note.rev_at, device_id: r.note.device_id };
          try {
            if (stillSame) clearDraft(localStorage, uid, snapshot);
            else writeDraft(localStorage, uid, snapRef.current, baseRef.current);
            setDraftError('');
          } catch (e) { setDraftError(`本地草稿保存失败：${e.message}`); }
        }
        if (curUidRef.current === uid && stillSame) {
          dirtyRef.current = false;
          setDirty(false);
          setSavedAt(Date.now());
        }
        return curUidRef.current === uid && stillSame;
      } catch (e) {
        setSaveError(e.message || '未知错误');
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

  const markEdit = useCallback((change) => {
    snapRef.current = { ...snapRef.current, ...change };
    dirtyRef.current = true;
    setDirty(true);
    try {
      if (curUidRef.current) writeDraft(localStorage, curUidRef.current, snapRef.current, baseRef.current);
      setDraftError('');
    } catch (e) { setDraftError(`本地草稿保存失败：${e.message}`); }
    scheduleSave();
  }, [scheduleSave]);

  /* ---------- 打开另一篇 / 导航守卫 ---------- */

  /* 左栏切换笔记：有未保存改动时复用「保存并离开」弹窗，不让脏稿静默丢失 */
  const openNote = useCallback((uid) => {
    if (!uid) return;
    if (qRef.current.trim()) setFindRequest({ uid, query: qRef.current.trim() });
    if (uid === openUid) {
      writeLastNoteUid(uid);
      return;
    }
    if (dirty || timerRef.current) {
      targetRef.current = `#/notes/${uid}`;
      setLeaving(true);
      return;
    }
    writeLastNoteUid(uid);
    onProceedRef.current?.(`#/notes/${uid}`);
  }, [dirty, openUid]);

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
        try { clearDraft(localStorage, curUidRef.current); }
        catch (e) { message.error(`无法清除本地草稿：${e.message}`); return; }
        dirtyRef.current = false;
        setDirty(false);
      }
      onProceed?.(target);
    } finally {
      bypassRef.current = false;
    }
  };

  /* Esc：只关 AI 浮层；左侧列表常驻，不再承担「返回列表」导航 */
  useEffect(() => { aiOpenRef.current = aiOpen; }, [aiOpen]);
  useEffect(() => {
    if (!openUid) return undefined;
    const onKey = (e) => {
      if (e.key !== 'Escape') return;
      if (aiOpenRef.current) setAiOpen(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [openUid]);

  /* 切笔记时收起 AI 浮层（选区与 uid 都变了，旧面板状态不可信） */
  useEffect(() => { setAiOpen(false); }, [openUid]);

  /* 标签增删：走同一条自动保存管道（快照里带 tags，PUT 全量落盘） */
  const onTagsChange = useCallback((arr) => {
    const s = (arr || []).map((t) => String(t).trim()).filter(Boolean).join(',');
    setNoteTags(s);
    markEdit({ tags: s });
  }, [markEdit]);

  /* 分组移动：立即更新左栏（不等保存回包），正文仍走 1.5s 自动保存 */
  const onGroupChange = useCallback((value) => {
    const next = value || '';
    if (next === group) return;
    setGroup(next);
    markEdit({ folder: next });
    setCurrent((old) => (old ? { ...old, folder: next } : old));
    setItems((old) => (old ? old.flatMap((n) => {
      if (n.uid !== curUidRef.current) return [n];
      return folderFilter !== null && !qRef.current.trim() && next !== folderFilter ? [] : [{ ...n, folder: next }];
    }) : old));
  }, [group, markEdit, folderFilter]);

  const openGroupModal = useCallback((assignUid = null) => {
    setGroupAssignUid(assignUid);
    setGroupName('');
    setGroupModalOpen(true);
  }, []);

  const submitGroup = useCallback(async () => {
    if (groupBusy) return;
    const name = groupName.trim();
    if (!name) { message.warning('请输入分组名称'); return; }
    setGroupBusy(true);
    try {
      const d = await api('POST', '/api/notes/groups', { name });
      setGroups(d.groups || []);
      if (groupAssignUid && groupAssignUid === curUidRef.current && openUid) {
        onGroupChange(name);
      } else if (groupAssignUid) {
        await api('PUT', `/api/notes/${groupAssignUid}`, { folder: name });
        noteCacheRef.current.delete(groupAssignUid);
        await loadList({});
      }
      setGroupModalOpen(false);
      setGroupName('');
      setGroupAssignUid(null);
      message.success(`已创建分组「${name}」`);
    } catch (e) {
      message.error(e.message);
    } finally {
      setGroupBusy(false);
    }
  }, [groupBusy, groupName, groupAssignUid, message, onGroupChange, loadList, openUid]);

  const quickCreateGroup = useCallback(async (rawName) => {
    const name = String(rawName || '').trim();
    if (!name) { message.warning('请输入分组名称'); return false; }
    try {
      const d = await api('POST', '/api/notes/groups', { name });
      setGroups(d.groups || []);
      message.success(`已创建分组「${name}」`);
      return true;
    } catch (e) {
      message.error(e.message);
      return false;
    }
  }, [message]);

  const openRenameGroup = useCallback((oldName) => {
    if (!oldName) return;
    setRenameGroupTarget({ oldName, newName: oldName });
  }, []);

  const submitRenameGroup = useCallback(async () => {
    if (!renameGroupTarget || renameGroupBusy) return;
    const oldName = renameGroupTarget.oldName;
    const newName = (renameGroupTarget.newName || '').trim();
    if (!newName) { message.warning('请输入新的分组名称'); return; }
    if (newName === oldName) { setRenameGroupTarget(null); return; }
    setRenameGroupBusy(true);
    try {
      const d = await api('PUT', '/api/notes/groups', { old_name: oldName, new_name: newName });
      setGroups(d.groups || []);
      if (d.ungrouped != null) setUngrouped(d.ungrouped);
      if (folderFilter === oldName) setFolderFilter(newName);
      noteCacheRef.current.clear();
      setItems((old) => (old ? old.map((n) => (
        (n.folder || '') === oldName ? { ...n, folder: newName } : n)) : old));
      setCurrent((old) => (old && (old.folder || '') === oldName
        ? { ...old, folder: newName } : old));
      if ((group || '') === oldName) {
        setGroup(newName);
        snapRef.current = { ...snapRef.current, folder: newName };
      }
      setRenameGroupTarget(null);
      message.success(`已重命名为「${newName}」`);
    } catch (e) {
      message.error(e.message);
    } finally {
      setRenameGroupBusy(false);
    }
  }, [renameGroupTarget, renameGroupBusy, folderFilter, group, message]);

  const deleteGroup = useCallback((name) => {
    modal.confirm({
      title: `删除分组「${name}」？`,
      content: '组内笔记会移到「未分组」，笔记本身不会删除。',
      okText: '删除分组',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          const d = await api('DELETE', '/api/notes/groups', { name });
          setGroups(d.groups || []);
          if (d.ungrouped != null) setUngrouped(d.ungrouped);
          if (folderFilter === name) setFolderFilter(null);
          noteCacheRef.current.clear();
          setItems((old) => (old ? old.map((n) => (
            n.folder === name ? { ...n, folder: '' } : n)) : old));
          setCurrent((old) => (old && (old.folder || '') === name
            ? { ...old, folder: '' } : old));
          if ((group || '') === name) {
            setGroup('');
            snapRef.current = { ...snapRef.current, folder: '' };
          }
          message.success(`已删除分组「${name}」，笔记已移到未分组`);
        } catch (e) {
          message.error(e.message);
        }
      },
    });
  }, [modal, message, group, folderFilter]);

  const togglePinNote = useCallback(async (note) => {
    if (!note?.uid) return;
    const nextPinned = !note.pinned;
    try {
      await api('PUT', `/api/notes/${note.uid}`, { pinned: nextPinned });
      noteCacheRef.current.delete(note.uid);
      if (curUidRef.current === note.uid) {
        setCurrent((old) => (old ? { ...old, pinned: nextPinned } : old));
      }
      await loadList({});
      message.success(nextPinned ? '已置顶' : '已取消置顶');
    } catch (e) {
      message.error(e.message);
    }
  }, [loadList, message]);

  const moveNoteToGroup = useCallback(async (note, targetFolder) => {
    if (!note?.uid) return;
    const next = targetFolder || '';
    if ((note.folder || '') === next) return;
    try {
      if (note.uid === curUidRef.current && openUid) {
        onGroupChange(next);
        message.success(`已移至「${next || '未分组'}」`);
        return;
      }
      await api('PUT', `/api/notes/${note.uid}`, { folder: next });
      noteCacheRef.current.delete(note.uid);
      await loadList({});
      message.success(`已移至「${next || '未分组'}」`);
    } catch (e) {
      message.error(e.message);
    }
  }, [openUid, onGroupChange, loadList, message]);

  const deleteNoteFromRail = useCallback((note) => {
    if (!note?.uid) return;
    modal.confirm({
      title: '删除这篇笔记？',
      content: `「${note.title || '无标题'}」将移入回收站，并同步到其他设备。`,
      okText: '删除',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          if (note.uid === curUidRef.current && (dirtyRef.current || timerRef.current)) {
            flushTimer();
            try { clearDraft(localStorage, note.uid); } catch { /* ignore */ }
            dirtyRef.current = false;
            setDirty(false);
          }
          await api('DELETE', `/api/notes/${note.uid}`);
          if (readLastNoteUid() === note.uid) writeLastNoteUid('');
          noteCacheRef.current.delete(note.uid);
          setItems((old) => (old ? old.filter((n) => n.uid !== note.uid) : old));
          if (note.uid === curUidRef.current) {
            setCurrent(null); curUidRef.current = null;
            setTitle(''); setBody(''); setNoteTags(''); setGroup('');
            onProceedRef.current?.(LIST_HASH);
          }
          loadList({});
          loadSyncInfo();
          message.success('已删除');
        } catch (e) {
          message.error(e.message);
        }
      },
    });
  }, [modal, loadList, loadSyncInfo, message]);

  /* ---------- TipTap 编辑器（打开即编辑，Markdown 进出） ---------- */

  const bodyRef = useRef('');
  useEffect(() => { bodyRef.current = body; }, [body]);

  const onEditorReady = useCallback((ed) => {
    editorRef.current = ed;
    setEdReady(true);
    setEditorUid(openUid);
  }, [openUid]);

  useEffect(() => {
    if (openUid && hl) setFindRequest({ uid: openUid, query: hl });
  }, [openUid, hl]);
  useEffect(() => {
    if (!findRequest || findRequest.uid !== openUid || editorUid !== openUid
        || current?.uid !== openUid) return undefined;
    const timer = setTimeout(() => {
      const ed = editorRef.current;
      if (!ed || ed.isDestroyed) return;
      const match = findInNote(ed.state.doc, findRequest.query);
      if (match) ed.chain().focus().setTextSelection(match).scrollIntoView().run();
      else message.info('正文中没有直接匹配，结果可能命中标题或标签');
      setFindRequest(null);
    }, 120);
    return () => clearTimeout(timer);
  }, [findRequest, openUid, editorUid, current?.uid, message]);

  const onEditorChange = useCallback((md) => {
    setBody(md);
    markEdit({ body: md });
  }, [markEdit]);

  /* 换笔记的正文换装由 TiptapEditor 的 key={uid} 重挂载 + value 同步负责，
     不再需要 vditor 时代的 lastSet/switching 防抖逻辑 */

  /* ---------- TipTap AI 桥（面板与 chip 状态都在 NoteAiBar 内部） ---------- */

  /* AI 流式「跟写」：刚插入的那一块贴着容器底边时，把视野往下带一格。
     用户往上翻阅就停手（别拽人），滚回生成位置自动恢复——保持阅读位置稳定的同一口径。
     用时间戳区分「自己滚出来的 scroll 事件」和用户意图：scroll 不冒泡，绑在容器上。 */
  const anchorNodeRef = useRef(null);

  const anchorSeen = useCallback(() => {
    const box = editorScrollRef.current?.getBoundingClientRect();
    const node = anchorNodeRef.current;
    if (!box || !node || !node.isConnected) return true;   // 还没插过/节点已换 → 默认继续跟
    const r = node.getBoundingClientRect();
    return r.bottom > box.top && r.top < box.bottom;
  }, []);

  const onEditorScroll = useCallback(() => {
    if (Date.now() - autoScrollAtRef.current < 200) return;
    followRef.current = anchorSeen();
  }, [anchorSeen]);

  const revealAnchor = useCallback((node) => {
    const el = editorScrollRef.current;
    if (!node || !node.isConnected) return;
    anchorNodeRef.current = node;
    if (!el || !followRef.current) return;
    const box = el.getBoundingClientRect();
    const r = node.getBoundingClientRect();
    let delta = 0;
    if (r.bottom > box.bottom - 16) delta = r.bottom - box.bottom + 16;
    else if (r.top < box.top) delta = r.top - box.top;
    if (!delta) return;
    el.scrollTop += delta;                    // 不用 smooth：跟写要即时到位，缓动会落在内容后面
    autoScrollAtRef.current = Date.now();
  }, []);

  /* 选区快照 + 应用：位置与文本在快照时冻结，应用时校验没被编辑挪走。
     insertContentAt 已被 tiptap-markdown 接管，Markdown 字符串原子写入，
     表格/代码块内也成立；流式插入用 stream()（块级，位置内部推进）。 */
  const getAiSelection = useCallback(() => {
    const ed = editorRef.current;
    if (!ed || ed.isDestroyed) return null;
    const { from, to, empty } = ed.state.selection;
    const text = empty ? '' : ed.state.doc.textBetween(from, to, '\n\n');

    /* 流式块按「完整 Markdown 块」解析后插入。不能走 insertContentAt 的
       inline 解析：普通段落会被拆成行内文本，插在标题/列表末尾时会粘成
       「## 标题正文」；代码块和 Mermaid 也会失去块边界。 */
    const insertBlock = (md, pos) => {
      if (!ed || ed.isDestroyed) return null;
      let html = '';
      try {
        html = ed.storage.markdown.parser.parse(md);
      } catch { return null; }
      const dom = new window.DOMParser().parseFromString(
        `<body>${html}</body>`, 'text/html');
      const at = Math.min(Math.max(0, pos), ed.state.doc.content.size);
      const $at = ed.state.doc.resolve(at);
      let from = at;
      let to = at;
      if ($at.parent.isTextblock) {
        // 光标在段落/标题里：块级内容必须插到所在文本块之后，否则
        // ProseMirror 会把标题/代码块压成行内文本，粘在上一段末尾。
        // 空的文本块直接让位（不留下开头的空段落）。
        if ($at.parent.content.size === 0) {
          from = $at.before($at.depth);
          to = $at.after($at.depth);
        } else {
          from = to = $at.after($at.depth);
        }
      }
      let slice;
      try {
        // 闭合切片（openStart/openEnd 都为 0）：parseSlice 会把首个块「打开」，
        // 列表第一项会掉成普通段落——这里按整篇解析后自己封一个闭合切片。
        const parsedDoc = PMDOMParser.fromSchema(ed.state.schema).parse(dom.body);
        slice = new Slice(parsedDoc.content, 0, 0);
      } catch { return null; }
      const tr = ed.state.tr.replace(from, to, slice);
      const end = tr.mapping.map(to, 1);
      try {
        tr.setSelection(TextSelection.near(
          tr.doc.resolve(Math.min(tr.doc.content.size, end)), -1));
      } catch { /* 落点算不出就保持原选区 */ }
      try {
        ed.view.dispatch(tr);
      } catch { return null; }
      return end;
    };

    let streamPos = null;
    return {
      text,
      empty,
      apply(mode, md) {
        if (!ed || ed.isDestroyed) return false;
        const size = ed.state.doc.content.size;
        const f = Math.min(from, size);
        const t = Math.min(to, size);
        const valid = empty || ed.state.doc.textBetween(f, t, '\n\n') === text;
        if (mode === 'replace') {
          if (empty || !valid) return false;   // 选区已被编辑挪走
          ed.chain().focus().insertContentAt({ from: f, to: t }, md).run();
          return true;
        }
        if (mode === 'after') {
          ed.chain().focus().insertContentAt(t, `\n\n${md}\n`).run();
          return true;
        }
        ed.chain().focus().insertContentAt(f, md).run();   // caret：无选区直插
        return true;
      },
      /* 流式：每次插一个完整块，插入位置内部推进（用户在插入点之前的编辑会
         使位置漂移——生成只花几秒，接受这个边缘情况） */
      stream(md) {
        if (!ed || ed.isDestroyed) return false;
        const size = ed.state.doc.content.size;
        if (streamPos == null) {
          streamPos = Math.min(empty ? from : to, size);
          followRef.current = true;            // 本轮开始：先按「跟着走」处理
        }
        const next = insertBlock(md, streamPos);
        if (next == null) return false;
        streamPos = next;
        /* 视野跟到刚插入的顶层块：从插入点前一位取节点，向上爬到 ProseMirror 直属子 */
        try {
          const pm = ed.view.dom;
          let n = ed.view.domAtPos(Math.max(0, streamPos - 1)).node;
          if (n && n.nodeType !== 1) n = n.parentElement;
          while (n && n.parentElement && n.parentElement !== pm) n = n.parentElement;
          if (n && n !== pm && pm.contains(n)) revealAnchor(n);
        } catch { /* 跟写失败绝不能拖垮生成 */ }
        return true;
      },
    };
  }, [revealAnchor]);

  /* AI 流式撤销：恢复快照正文（编辑器经 value 同步全量重解析） */
  const resetBodyText = useCallback((text) => {
    setBody(text);
    markEdit({ body: text });
  }, [markEdit]);

  /* 召唤点：光标在屏幕上的位置，AI 面板贴着它出现。
     用 ProseMirror 的 coordsAtPos 而不是 DOM getSelection——面板一打开编辑器就失焦，
     原生选区会给出别处甚至空值。拿不到就返回 null，面板退回右上角老位置。 */
  const caretPoint = useCallback(() => {
    const ed = editorRef.current;
    if (!ed || ed.isDestroyed) return null;
    try {
      const r = ed.view.coordsAtPos(ed.state.selection.from);
      return { x: Math.round(r.left), y: Math.round(r.bottom) + 8 };
    } catch { return null; }
  }, []);

  /* 空行按空格召唤（TiptapEditor 的 handleKeyDown 判定空块后回调） */
  const summonAi = useCallback(() => { setAiPos(caretPoint()); setAiOpen(true); }, [caretPoint]);

  /* 工具栏 ✦：开的时候同样贴光标，关就干净地关 */
  const toggleAi = useCallback(() => {
    if (!aiOpenRef.current) setAiPos(caretPoint());
    setAiOpen(!aiOpenRef.current);
  }, [caretPoint]);

  /* 选区右键转发给 NoteAiBar（无选区时 TiptapEditor 已放行原生菜单） */
  const onCtxRelay = useCallback((e) => {
    noteAiRef.current?.openContextMenu(e.clientX, e.clientY);
  }, []);

  const undoAi = useCallback(() => {
    try { editorRef.current?.commands.undo(); } catch { /* ignore */ }
  }, []);

  /* ---------- 附件 ---------- */

  const refreshCurrent = useCallback(async () => {
    const uid = curUidRef.current;
    if (!uid) return;
    try {
      const d = await api('GET', `/api/notes/${uid}`);
      setCurrent((old) => (old && old.uid === uid ? d.note : old));
    } catch { /* ignore */ }
  }, []);

  const insertImageAt = useCallback((att, pos = null) => {
    if (att.kind !== 'image') return;
    const ed = editorRef.current;
    if (!ed || ed.isDestroyed) return;
    // ProseMirror JSON 的 attrs 必须嵌套：扁平写 {type, alt, src} 顶层字段会被
    // nodeFromJSON 静默丢弃 → 插进 src=null 的空图（且 getMarkdown 对 null src
    // 直接抛错，连带自动保存整条死掉——2026-10 图片上传后不显示的真凶）
    const node = { type: 'image',
                   attrs: { alt: att.name || '图片', src: `/api/notes/file/${att.sha256}` } };
    if (pos != null) ed.chain().insertContentAt(pos, node).run();
    else ed.chain().focus().insertContent(node).run();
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

  const handleFiles = useCallback(async (files, insertPos = null) => {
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
    doneImgs.forEach((att) => insertImageAt(att, insertPos));
    if (doneImgs.length) message.success(`已插入 ${doneImgs.length} 张图片`);
  }, [uploadFile, refreshCurrent, loadList, insertImageAt, message]);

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

  const createNote = async (folder = folderFilter ?? group ?? '') => {
    // 先保存当前笔记；新建窗口取消或不填写时不产生空记录。
    if (openUid && (dirty || timerRef.current)) {
      const ok = await saveNow();
      if (!ok) return;
    }
    setInlineGroupOpen(false);
    setInlineGroupName('');
    setNewNoteDraft({ title: '', body: '', folder: folder ?? '' });
  };

  const cancelNewNote = () => {
    setNewNoteDraft(null);
    setInlineGroupOpen(false);
    setInlineGroupName('');
    if (isNew && !openUid) onProceedRef.current?.(LIST_HASH);
  };

  const submitInlineGroup = async () => {
    if (inlineGroupBusy) return;
    const name = inlineGroupName.trim();
    if (!name) { message.warning('请输入分组名称'); return; }
    setInlineGroupBusy(true);
    try {
      const d = await api('POST', '/api/notes/groups', { name });
      setGroups(d.groups || []);
      setNewNoteDraft((old) => (old ? { ...old, folder: name } : old));
      setInlineGroupOpen(false);
      setInlineGroupName('');
      message.success(`已创建并选中分组「${name}」`);
    } catch (e) {
      message.error(e.message);
    } finally {
      setInlineGroupBusy(false);
    }
  };

  const submitNewNote = async () => {
    if (!newNoteDraft || newNoteBusy) return;
    if (!hasNewNoteContent(newNoteDraft)) {
      message.warning('请先输入标题或正文');
      return;
    }
    setNewNoteBusy(true);
    try {
      const targetFolder = newNoteDraft.folder || '';
      const result = await api('POST', '/api/notes', newNoteDraft);
      writeLastNoteUid(result.note.uid);
      setNewNoteDraft(null);
      setInlineGroupOpen(false);
      setInlineGroupName('');
      if (folderFilter !== null && folderFilter !== targetFolder) {
        setFolderFilter(targetFolder);
        loadList({ folder: targetFolder });
      } else {
        loadList({});
      }
      onProceedRef.current?.(`#/notes/${result.note.uid}`);
      setTimeout(() => editorRef.current?.focus?.(), 800);
    } catch (e) { message.error(`创建笔记失败：${e.message}`); }
    finally { setNewNoteBusy(false); }
  };

  /* 外部新建入口只打开草稿窗口；未确认时不写入数据库。 */
  const autoNewRef = useRef(false);
  useEffect(() => {
    if (!isNew) { autoNewRef.current = false; return; }
    if (openUid || autoNewRef.current) return;
    autoNewRef.current = true;
    createNote();
  }, [isNew, openUid]);

  const doDelete = () => {
    if (!current) return;
    modal.confirm({
      title: '删除这篇笔记？',
      content: `「${current.title || '无标题'}」将移入回收站，并同步到其他设备。`,
      okText: '删除',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          if ((dirty || timerRef.current || saving) && !await saveNow()) return;
          await api('DELETE', `/api/notes/${current.uid}`);
          if (readLastNoteUid() === current.uid) writeLastNoteUid('');
          noteCacheRef.current.delete(current.uid);
          flushTimer();
          // 先从列表摘掉再回列表页：否则自动打开会先抓到这篇已删的，弹一次 404 再跳回
          setItems((old) => (old ? old.filter((n) => n.uid !== current.uid) : old));
          setCurrent(null); curUidRef.current = null;
          setTitle(''); setBody(''); setNoteTags(''); setGroup(''); setDirty(false);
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
  const openHistory = async (revisionId = null) => {
    const uid = curUidRef.current;
    if (!uid) return;
    if ((dirty || timerRef.current || saving) && !await saveNow()) return;
    if (uid === curUidRef.current) setHistoryUid({ uid, revisionId });
  };
  const openTodoFromNote = async () => {
    const ed = editorRef.current;
    const uid = curUidRef.current;
    if (!ed || ed.isDestroyed || !uid) return;
    const { from, to } = ed.state.selection;
    const selectedText = ed.state.doc.textBetween(from, to, '\n');
    if ((dirty || timerRef.current || saving) && !await saveNow()) return;
    if (curUidRef.current === uid) setTodoSelection({ uid, selectedText, noteTitle: snapRef.current.title });
  };
  const acknowledgeConflict = async (revisionId) => {
    try {
      const result = await api('POST', `/api/sync/conflicts/${revisionId}/ack`);
      setSyncInfo((old) => ({ ...old, conflicts: result.conflicts }));
      return true;
    } catch (e) { message.error(`无法标记冲突已处理：${e.message}`); return false; }
  };
  const applyRestoredNote = (note) => {
    noteCacheRef.current.delete(note.uid);
    if (curUidRef.current === note.uid) {
      flushTimer();
      baseRef.current = { rev: note.rev, rev_at: note.rev_at, device_id: note.device_id };
      savedBasesRef.current.set(note.uid, baseRef.current);
      snapRef.current = { title: note.title || '', body: note.body || '',
        tags: note.tags || '', folder: note.folder || '' };
      dirtyRef.current = false;
      setCurrent(note); setTitle(note.title || ''); setBody(note.body || '');
      setNoteTags(note.tags || ''); setGroup(note.folder || '');
      setDirty(false); setSavedAt(Date.now());
      setSaveError('');
      setRemoteChanged(false);
    }
    setHistoryUid(null);
    loadListRef.current({});
  };
  const compareSaved = async () => {
    const uid = curUidRef.current;
    if (!uid) return;
    try {
      const result = await api('GET', `/api/notes/${uid}`);
      setRecovery({ note: result.note, draft: { snapshot: { ...snapRef.current },
        base: baseRef.current, savedAt: Date.now() } });
    } catch (e) { message.error(`读取已保存版本失败：${e.message}`); }
  };
  const loadLatest = async () => {
    const uid = curUidRef.current;
    if (!uid) return;
    if (dirtyRef.current || savingPromisesRef.current.has(uid)) return compareSaved();
    try {
      const { note } = await api('GET', `/api/notes/${uid}`);
      if (curUidRef.current !== uid) return;
      if (dirtyRef.current || savingPromisesRef.current.has(uid)) return compareSaved();
      applyRestoredNote(note);
      message.success('已加载本机最新版本');
    } catch (e) { message.error(`加载最新版本失败：${e.message}`); }
  };

  /* ---------- 派生 ---------- */

  const listHl = hl || q.trim();
  const loadingNote = !!openUid && (!current || current.uid !== openUid || !edReady);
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
      : savedAt ? `已保存到本机 ${dayjs(savedAt).format('HH:mm:ss')}`
        : current ? '已保存到本机' : '';

  /* ================= 双栏：左列表 + 右编辑 ================= */
  const headings = useMemo(() => markdownHeadings(body), [body]);
  const outlineVisible = !!openUid && !loadingNote && headings.length > 0
    && (wideOutline ? outlineOpen : compactOutline);
  const toggleOutline = () => wideOutline ? setOutlineOpen((v) => !v) : setCompactOutline((v) => !v);

  const startRailResize = useCallback((e) => {
    if (e.button !== 0) return;
    const split = splitRef.current;
    if (!split) return;
    e.preventDefault();
    const left = split.getBoundingClientRect().left;
    const prevSelect = document.body.style.userSelect;
    document.body.style.userSelect = 'none';
    split.setAttribute('data-rail-resizing', '');
    const onMove = (ev) => {
      const w = Math.max(RAIL_MIN, Math.min(RAIL_MAX, ev.clientX - left));
      railWidthRef.current = w;
      split.style.setProperty('--notes-rail-w', `${w}px`);
    };
    const finish = (commit) => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', onUp);
      window.removeEventListener('blur', onUp);
      split.removeAttribute('data-rail-resizing');
      document.body.style.userSelect = prevSelect;
      finishRailResize.current = null;
      if (!commit) return;
      const w = railWidthRef.current;
      setRailWidth(w);
      try { localStorage.setItem('vigil_notes_rail_width', String(w)); } catch { /* ignore */ }
    };
    const onUp = () => finish(true);
    finishRailResize.current = finish;
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onUp);
    window.addEventListener('blur', onUp);
  }, []);

  const resetRailWidth = useCallback(() => {
    setRailWidth(RAIL_DEFAULT);
    try { localStorage.setItem('vigil_notes_rail_width', String(RAIL_DEFAULT)); } catch { /* ignore */ }
  }, []);

  const groupOptions = useMemo(() => {
    const names = (groups || []).map((g) => g.name).filter(Boolean);
    if (group && !names.includes(group)) names.unshift(group);
    return [{ value: '', label: '未分组' },
            ...names.map((name) => ({ value: name, label: name }))];
  }, [groups, group]);

  const emptyPane = (
    <div className="notes-main-empty">
      <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
             description={items?.length ? '从左侧选择一篇笔记，或新建一篇' : '还没有笔记'} />
      <Space size={8}>
        <Button type="primary" icon={<PlusOutlined />} onClick={() => createNote()}>新建笔记</Button>
        <Button icon={<SnippetsOutlined />} onClick={() => setTemplatesOpen(true)}>从模板新建</Button>
        <Button icon={<FolderAddOutlined />} onClick={() => openGroupModal()}>新建分组</Button>
      </Space>
    </div>
  );

  /* 列表已回来但自动打开还没落地时先显示加载：空面板一闪而过反而像没打开成功 */
  const rememberedUid = readLastNoteUid();
  const hasRemembered = !!rememberedUid && !failedAutoUidsRef.current.has(rememberedUid);
  const autoPending = !openUid && !isNew && !q.trim() && !tag
    && (hasRemembered
      || items == null
      || items.some((n) => n?.uid && !failedAutoUidsRef.current.has(n.uid) && n.uid !== autoOpenTriedRef.current));

  const openTrash = async () => {
    setTrashBusy(true);
    setTrash([]);
    try {
      const result = await api('GET', '/api/notes/trash');
      setTrash((old) => old === null ? null : (result.items || []));
    } catch (e) {
      setTrash(null);
      message.error(`回收站加载失败：${e.message}`);
    } finally { setTrashBusy(false); }
  };

  const restoreTrashNote = async (uid) => {
    setTrashBusy(true);
    try {
      await api('POST', `/api/notes/${uid}/trash/restore`);
      setTrash((old) => old && old.filter((item) => item.uid !== uid));
      noteCacheRef.current.delete(uid);
      await loadListRef.current({});
      message.success('笔记已恢复，附件可在笔记中查看');
    } catch (e) { message.error(`恢复失败：${e.message}`); }
    finally { setTrashBusy(false); }
  };

  const deleteTrashNote = (item) => {
    modal.confirm({
      title: '永久删除这篇笔记？',
      content: `「${item.title || '无标题'}」将无法从回收站恢复，此操作会同步到其他设备。`,
      okText: '永久删除', okButtonProps: { danger: true }, cancelText: '取消',
      onOk: async () => {
        setTrashBusy(true);
        try {
          await api('DELETE', `/api/notes/${item.uid}/trash`);
          setTrash((old) => old && old.filter((note) => note.uid !== item.uid));
          noteCacheRef.current.delete(item.uid);
          message.success('已永久删除');
        } catch (e) { message.error(`删除失败：${e.message}`); }
        finally { setTrashBusy(false); }
      },
    });
  };

  const editorPane = openUid ? (
    <div className={`notes-full${focusNow === `note-${openUid}` ? ' focus-hit' : ''}`}>
      <div className="fit-none nf-top">
        <input
          className="nf-title"
          placeholder="无标题"
          value={title}
          maxLength={200}
          onChange={(e) => { setTitle(e.target.value); markEdit({ title: e.target.value }); }}
          onBlur={() => { if (dirty) saveNow(); }}
        />
        <div className="nf-ops">
          <Tooltip title="导出这篇笔记">
            <NoteExport noteUid={openUid} beforeStart={() => (dirty || timerRef.current || saving) ? saveNow() : Promise.resolve(true)} />
          </Tooltip>
          <Tooltip title="从选中文字创建待办">
            <Button size="small" type="text" icon={<CheckSquareOutlined />}
              onClick={openTodoFromNote} aria-label="从笔记创建待办" />
          </Tooltip>
          <Tooltip title="模板库（插入模板或将当前笔记存为模板）">
            <Button size="small" type="text" icon={<SnippetsOutlined />}
              onClick={() => setTemplatesOpen(true)} aria-label="笔记模板库" />
          </Tooltip>
          <Tooltip title="插入链接或查看反向引用（正文中也可输入 [[ 实时联想）">
            <Button size="small" type="text" icon={<LinkOutlined />}
              onClick={() => setLinksOpen(true)} aria-label="关联笔记" />
          </Tooltip>
          <Tooltip title="查看版本历史">
            <Button size="small" type="text" icon={<HistoryOutlined />}
              onClick={() => openHistory()} aria-label="查看版本历史" />
          </Tooltip>
          {!loadingNote && headings.length > 0 && (
            <Tooltip title={outlineVisible ? '隐藏大纲' : '显示大纲'}>
              <Button
                size="small"
                className={`icon-only notes-outline-toggle${outlineVisible ? ' is-on' : ''}`}
                type="text"
                icon={<ProfileOutlined />}
                onClick={toggleOutline}
                aria-expanded={outlineVisible}
                aria-controls={outlineVisible ? 'notes-outline' : undefined}
                aria-label={outlineVisible ? '隐藏大纲' : '显示大纲'}
              />
            </Tooltip>
          )}
          <span className="nf-ops-sep" aria-hidden="true" />
          <Button
            size="small"
            className="icon-only"
            title="删除这篇笔记"
            danger
            type="text"
            icon={<DeleteOutlined />}
            onClick={doDelete}
            aria-label="删除这篇笔记"
          />
        </div>
      </div>

      {current?.uid === openUid ? (
        <NoteMetadata key={openUid} noteUid={openUid} go={(hash) => onProceedRef.current?.(hash)}
          value={{ group, tags: noteTags }}
          groups={groupOptions} availableTags={tags} onGroupChange={onGroupChange}
          onTagsChange={onTagsChange} onCreateGroup={() => openGroupModal(openUid)} />
      ) : <div className="nf-metadata" aria-hidden="true" />}

      <div className="ne-editor" ref={editorScrollRef} onScroll={onEditorScroll}>
        {loadingNote && (
          <div className="ne-loading" aria-label="正在加载笔记">
            <Spin size="large" />
          </div>
        )}
        <TiptapEditor
          key={`ntt-${openUid}`}
          value={body}
          noteTools
          currentNoteUid={openUid}
          placeholder="开始写笔记，输入 / 插入块，输入 [[ 联想双链笔记"
          onReady={onEditorReady}
          onOpenNote={openNote}
          onChange={onEditorChange}
          onSaveShortcut={saveNow}
          onImages={handleFiles}
          onSpaceSummon={summonAi}
          onContextMenuRelay={onCtxRelay}
          onAiToggle={toggleAi}
          onPickImages={() => imgInputRef.current?.click()}
        />
      </div>

      <div className="notes-statusbar">
        <span className={`sb-status${dirty ? ' dirty' : ''}`}>{status}</span>
        <span className="sb-sep">·</span>
        <span>{liveCount} 字</span>
        <span className="sb-flex" />
        {imgCount > 0 && (
          <span className="sb-item" title="正文图片"><PictureOutlined /> {imgCount}</span>)}
      </div>
    </div>
  ) : autoPending ? (
    <div className="notes-main-empty" aria-label="正在打开笔记">
      <Spin size="large" />
    </div>
  ) : emptyPane;

  const allNotesCount = useMemo(
    () => Number(ungrouped || 0) + (groups || []).reduce((acc, g) => acc + Number(g.count || 0), 0),
    [groups, ungrouped],
  );
  const headSub = items
    ? (folderFilter !== null || q.trim() || tag
      ? `当前 ${listTotal} / 共 ${allNotesCount || listTotal} 篇`
      : `${allNotesCount || listTotal} 篇笔记`)
    : null;

  return (
    <div className="notes-page">
      <PageHead
        className="fit-none"
        icon={<FileTextOutlined />}
        title="笔记"
        sub={headSub}
        acts={(
          <>
            <AiModelControl scene="notes" buttonLabel="AI 设置" />
            <NoteQuickOpen onOpen={openNote} />
            <Button icon={<ApartmentOutlined />} onClick={() => setGraphOpen(true)}>图谱</Button>
            <Button icon={<SnippetsOutlined />} onClick={() => setTemplatesOpen(true)}>模板</Button>
            <Dropdown trigger={['click']} menu={{ items: [
              { key: 'group', label: '新建分组', icon: <FolderAddOutlined />, onClick: () => openGroupModal() },
              { key: 'trash', label: '回收站', icon: <DeleteOutlined />, onClick: openTrash },
            ] }}>
              <Button icon={<MoreOutlined />}>管理</Button>
            </Dropdown>
            <NoteExport beforeStart={() => (dirty || timerRef.current || saving) ? saveNow() : Promise.resolve(true)} />
            <Button type="primary" icon={<PlusOutlined />} onClick={() => createNote()}>
              新建
            </Button>
          </>
        )}
      />

      {conflicts.length > 0 && (
        <Alert
          className="fit-none notes-conflict"
          type="warning" showIcon icon={<ExclamationCircleFilled />}
          message={`同步检测到 ${conflicts.length} 处并发修改，已保留本机旧版本`}
          description={conflicts.map((c) => (
            <div key={c.revision_id} className="conflict-row">
              <span className="conflict-title">{c.title}</span>
              <Space size={6}>
                <Button size="small" onClick={() => openNote(c.uid)}>打开</Button>
                {openUid === c.uid && <Button size="small" type="primary" onClick={() => openHistory(c.revision_id)}>比较版本</Button>}
                <Popconfirm title="标记为已处理？" description="冲突提醒将移除，历史版本仍会保留。"
                  onConfirm={() => acknowledgeConflict(c.revision_id)} okText="确认" cancelText="取消">
                  <Button size="small">已处理</Button>
                </Popconfirm>
              </Space>
            </div>
          ))}
        />
      )}
      {(saveError || draftError) && <Alert className="fit-none" type="error" showIcon
        message={saveError ? `笔记保存失败：${saveError}` : draftError}
        description={saveError && draftError ? draftError : undefined}
        action={saveError && <Space>
          <Button size="small" onClick={compareSaved}>对照已保存版本</Button>
          <Button size="small" loading={saving} onClick={saveNow}>重试保存</Button>
        </Space>} />}
      {syncStatusError && <Alert className="fit-none" type="warning" showIcon
        message={`无法读取云同步状态：${syncStatusError}`}
        action={<Button size="small" onClick={loadSyncInfo}>重试</Button>} />}
      {remoteChanged && <Alert className="fit-none" type="warning" showIcon
        message="这篇笔记在其他地方有更新，当前编辑内容尚未替换。"
        action={<Button size="small" onClick={dirty ? compareSaved : loadLatest}>
          {dirty ? '比较并处理' : '加载最新版本'}
        </Button>} />}

      <div
        ref={splitRef}
        className={`notes-split${railOpen ? '' : ' rail-closed'}${outlineVisible ? ' has-outline' : ''}`}
        style={{ '--notes-rail-w': `${railWidth}px` }}
      >
        <div className="notes-rail-slot">
          <NotesRail
            items={items}
            groups={groups}
            folderFilter={folderFilter}
            ungrouped={ungrouped}
            onFolderFilter={(folder) => {
              if (qRef.current.trim()) onSearch('');
              if (folder === folderFilter) return;
              listSeqRef.current += 1; setListLoading(true); setMoreLoading(false);
              setFolderFilter(folder);
              cardsRef.current?.scrollTo({ top: 0 });
            }}
            q={q}
            tag={tag}
            tags={tags}
            hl={listHl}
            selectedUid={openUid}
            selectedFolder={current?.uid === openUid ? (current.folder || '') : undefined}
            focusNow={focusNow}
            loading={(listLoading && !moreLoading) || (!items && !listError)}
            moreLoading={moreLoading && listLoading}
            hasMore={listHasMore}
            error={listError}
            total={listTotal}
            onRetry={() => loadList({})}
            onLoadMore={() => loadList({ ...listContextRef.current, page: listPage + 1 })}
            bodyRef={cardsRef}
            onSearch={onSearch}
            onTag={onTagFilter}
            onOpen={openNote}
            onHover={hoverPrefetch}
            onLeave={cancelHover}
            onCreateInGroup={(name) => createNote(name)}
            onCreateGroup={() => openGroupModal()}
            onQuickCreateGroup={quickCreateGroup}
            onRenameGroup={openRenameGroup}
            onDeleteGroup={deleteGroup}
            onTogglePin={togglePinNote}
            onMoveNote={moveNoteToGroup}
            onMoveToNewGroup={(uid) => openGroupModal(uid)}
            onDeleteNote={deleteNoteFromRail}
          />
        </div>
        {railOpen && (
          <div
            className="notes-rail-resizer"
            role="separator"
            aria-orientation="vertical"
            title="拖动调整列表宽度；双击复位"
            onPointerDown={startRailResize}
            onDoubleClick={resetRailWidth}
          />
        )}
        <button
          type="button"
          className={`notes-rail-handle${railOpen ? '' : ' closed'}`}
          onClick={() => setRailOpen((v) => !v)}
          title={railOpen ? '收起笔记列表' : '展开笔记列表'}
          aria-label={railOpen ? '收起笔记列表' : '展开笔记列表'}
        >
          <MenuFoldOutlined className="notes-rail-handle-ico" />
        </button>
        <main className="notes-main">
          {editorPane}
          <BackToTop containerRef={editorScrollRef} threshold={160} />
        </main>
        {outlineVisible && <NoteOutline key={openUid} headings={headings} compact={!wideOutline}
          editorRef={editorRef} scrollRef={editorScrollRef}
          onClose={() => { if (wideOutline) setOutlineOpen(false); else setCompactOutline(false); }} />}
      </div>

      <input
        ref={imgInputRef} type="file" multiple hidden
        accept="image/*"
        onChange={onPickFiles}
      />

      <Modal open={newNoteDraft !== null} title="新建笔记" onCancel={cancelNewNote}
        onOk={submitNewNote} okText="创建笔记" cancelText="取消" confirmLoading={newNoteBusy}
        maskClosable={!newNoteBusy} closable={!newNoteBusy} keyboard={!newNoteBusy}
        cancelButtonProps={{ disabled: newNoteBusy }}>
        <div className="notes-new-folder-row">
          <span className="notes-new-folder-lbl">所属分组</span>
          <Select
            showSearch
            optionFilterProp="label"
            className="notes-new-folder-sel"
            value={newNoteDraft?.folder ?? ''}
            onChange={(val) => setNewNoteDraft((old) => old && { ...old, folder: val ?? '' })}
            options={[
              { value: '', label: `未分组 (${ungrouped || 0})` },
              ...(groups || []).map((g) => ({ value: g.name, label: `${g.name} (${g.count || 0})` })),
            ]}
            aria-label="选择新笔记所属分组"
            virtual={false}
          />
          <Tooltip title="新建分组并选中">
            <Button
              icon={<FolderAddOutlined />}
              onClick={() => setInlineGroupOpen((v) => !v)}
              aria-label="新建分组"
            />
          </Tooltip>
        </div>
        {inlineGroupOpen && (
          <div className="notes-new-inline-group">
            <Input
              size="small"
              autoFocus
              maxLength={60}
              value={inlineGroupName}
              placeholder="输入新分组名，回车创建"
              onChange={(e) => setInlineGroupName(e.target.value)}
              onPressEnter={submitInlineGroup}
            />
            <Button size="small" type="primary" loading={inlineGroupBusy} onClick={submitInlineGroup}>
              创建
            </Button>
            <Button size="small" onClick={() => { setInlineGroupOpen(false); setInlineGroupName(''); }}>
              取消
            </Button>
          </div>
        )}
        <Input
          autoFocus={!inlineGroupOpen}
          value={newNoteDraft?.title || ''}
          maxLength={200}
          placeholder="笔记标题（可选）"
          aria-label="新笔记标题"
          onChange={(e) => setNewNoteDraft((old) => old && { ...old, title: e.target.value })}
          onKeyDown={(e) => {
            if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') { e.preventDefault(); submitNewNote(); }
          }}
        />
        <Input.TextArea
          className="notes-new-body"
          value={newNoteDraft?.body || ''}
          rows={7}
          placeholder="写点什么…（支持 Markdown，Ctrl+Enter 快速创建）"
          aria-label="新笔记正文"
          onChange={(e) => setNewNoteDraft((old) => old && { ...old, body: e.target.value })}
          onKeyDown={(e) => {
            if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') { e.preventDefault(); submitNewNote(); }
          }}
        />
      </Modal>

      <Modal open={trash !== null} title="笔记回收站" footer={null}
             width={600} onCancel={() => setTrash(null)}>
        <p className="notes-trash-hint">恢复或永久删除会同步到其他设备。旧笔记的附件可能需要重新下载。</p>
        <div className="notes-trash-list">
          {trashBusy && !trash?.length && <div className="notes-trash-empty"><Spin /></div>}
          {!trashBusy && !trash?.length && <div className="notes-trash-empty"><Empty description="回收站为空" /></div>}
          {(trash || []).map((item) => (
            <div key={item.uid} className="notes-trash-row">
              <div className="notes-trash-details">
                <div className="notes-trash-title" title={item.title || '无标题'}>{item.title || '无标题'}</div>
                <div className="notes-trash-date">删除于 {dayjs(item.deleted_at).format('YYYY-MM-DD HH:mm')}</div>
              </div>
              <div className="notes-trash-actions">
                <Button size="small" disabled={trashBusy} onClick={() => restoreTrashNote(item.uid)}>恢复</Button>
                <Button size="small" danger disabled={trashBusy} onClick={() => deleteTrashNote(item)}>删除</Button>
              </div>
            </div>
          ))}
        </div>
      </Modal>

      {historyUid && <NoteHistory uid={historyUid.uid} revisionId={historyUid.revisionId}
        onClose={() => setHistoryUid(null)}
        onRestored={async (note, revisionId) => {
          applyRestoredNote(note);
          message.success('已恢复所选版本，恢复前的内容已保留在历史中');
          if (conflicts.some((item) => item.revision_id === revisionId)) await acknowledgeConflict(revisionId);
        }} />}

      {linksOpen && current && <NoteLinks uid={current.uid} onClose={() => setLinksOpen(false)}
        onNavigate={(uid) => { setLinksOpen(false); openNote(uid); }}
        onInsert={(note) => {
          const ed = editorRef.current;
          if (!ed || ed.isDestroyed) { message.error('编辑器尚未准备好'); return; }
          const href = `#/notes/${note.uid}`;
          if (ed.state.selection.empty) {
            ed.chain().focus().insertContent({ type: 'text', text: note.title || '无标题',
              marks: [{ type: 'link', attrs: { href } }] }).run();
          } else ed.chain().focus().setLink({ href }).run();
          setLinksOpen(false);
        }} />}

      {todoSelection && <NoteToTodo {...todoSelection} onClose={() => setTodoSelection(null)}
        onCreated={() => { setTodoSelection(null); message.success('待办已创建，可从待办详情返回来源笔记'); }} />}

      <NoteTemplateModal
        open={templatesOpen}
        onClose={() => setTemplatesOpen(false)}
        currentNote={openUid && current ? { ...current, title, body, folder: group, tags: noteTags } : null}
        onCreateFromTemplate={async ({ title: tTitle, body: tBody, folder: tFolder, tags: tTags }) => {
          try {
            const res = await api('POST', '/api/notes', {
              title: tTitle || '未命名笔记',
              body: tBody || '',
              folder: tFolder || '',
              tags: tTags || '',
            });
            const created = res?.note;
            if (created?.uid) {
              await loadListRef.current({});
              openNote(created.uid);
              message.success('已从模板新建笔记');
            }
          } catch (e) {
            message.error(e.message || '从模板新建失败');
          }
        }}
        onInsertTemplate={(tBody) => {
          const ed = editorRef.current;
          if (!ed || ed.isDestroyed) { message.error('编辑器尚未准备好'); return; }
          ed.chain().focus().insertContent(tBody).run();
          message.success('模板内容已插入');
        }}
      />

      <NoteGraphModal
        open={graphOpen}
        onClose={() => setGraphOpen(false)}
        activeNoteUid={openUid || ''}
        onOpenNote={(uid) => openNote(uid)}
        onOpenProject={(pid) => onProceedRef.current?.(`#/git?view=project&project=${encodeURIComponent(pid)}`)}
      />

      {recovery && <DraftRecovery {...recovery}
        onDiscard={(note) => {
          clearDraft(localStorage, recovery.note.uid);
          setRecovery(null);
          applyRestoredNote(note);
        }}
        onRestored={(note, snapshot) => {
          try { clearDraft(localStorage, note.uid, snapshot); }
          catch (e) { setDraftError(`草稿已恢复，但本地清理失败：${e.message}`); }
          setRecovery(null);
          applyRestoredNote(note);
          message.success('草稿已恢复，恢复前的内容已保留在历史中');
        }} />}

      {openUid && current && (
        <NoteAiBar
          ref={noteAiRef}
          open={aiOpen}
          uid={current.uid}
          summonPoint={aiPos}
          getAiSelection={getAiSelection}
          getBody={() => bodyRef.current}
          resetBody={resetBodyText}
          onUndoAi={undoAi}
          onClose={() => setAiOpen(false)}
          go={onProceed}
          message={message}
        />
      )}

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
          <Button key="save" type="primary" loading={saving} onClick={() => leave(true)}>保存并切换</Button>,
        ]}
      >
        <p style={{ margin: 0, color: 'var(--text2)' }}>正文还没落盘，先保存再切走吗？</p>
      </Modal>

      <Modal
        open={groupModalOpen}
        title={groupAssignUid ? '新建分组并放入当前笔记' : '新建分组'}
        okText="创建" confirmLoading={groupBusy}
        onOk={submitGroup}
        onCancel={() => {
          if (groupBusy) return;
          setGroupModalOpen(false);
          setGroupAssignUid(null);
        }}
      >
        <Input
          autoFocus maxLength={60}
          value={groupName}
          placeholder="例如：运维、项目、学习"
          onChange={(e) => setGroupName(e.target.value)}
          onPressEnter={submitGroup}
        />
      </Modal>

      <Modal
        open={renameGroupTarget !== null}
        title="重命名分组"
        okText="保存"
        cancelText="取消"
        confirmLoading={renameGroupBusy}
        onOk={submitRenameGroup}
        onCancel={() => { if (!renameGroupBusy) setRenameGroupTarget(null); }}
      >
        <Input
          autoFocus
          maxLength={60}
          value={renameGroupTarget?.newName || ''}
          placeholder="输入新的分组名称"
          onChange={(e) => setRenameGroupTarget((old) => old && { ...old, newName: e.target.value })}
          onPressEnter={submitRenameGroup}
        />
      </Modal>
    </div>
  );
}
