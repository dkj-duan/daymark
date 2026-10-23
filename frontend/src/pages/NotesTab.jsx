import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Alert, Button, Empty, Input, Modal, Select,
  Space, Spin, Tooltip,
} from 'antd';
import {
  CloseOutlined, DeleteOutlined, DownloadOutlined, ExclamationCircleFilled,
  FileOutlined, FileTextOutlined, FolderAddOutlined, FolderOpenOutlined,
  MenuFoldOutlined, PictureOutlined, PlayCircleOutlined, PlusOutlined,
  ProfileOutlined, TagOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { DOMParser as PMDOMParser, Slice } from '@tiptap/pm/model';
import { TextSelection } from '@tiptap/pm/state';
import { api } from '../lib/api.js';
import { useFocusScroll } from '../components/TabSearch.jsx';
import { debounce } from '../hooks/index.js';
import { BackToTop } from '../lib/ui.jsx';
import NoteAiBar from '../components/NoteAiBar.jsx';
import PageHead from '../components/PageHead.jsx';
import TiptapEditor from '../components/TiptapEditor.jsx';
import NotesRail from '../features/notes/NotesRail.jsx';
import { markdownHeadings } from '../lib/markdownOutline.js';

const AUTOSAVE_MS = 1500;
const LIST_HASH = '#/notes';
const RAIL_MIN = 220;
const RAIL_MAX = 420;
const RAIL_DEFAULT = 292;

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
  const [tags, setTags] = useState([]);
  const [groups, setGroups] = useState([]);          // [{name,count}]（含空分组）
  const [tag, setTag] = useState(null);
  const [current, setCurrent] = useState(null);      // 当前打开的笔记（含 attachments）
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [noteTags, setNoteTags] = useState('');      // 当前笔记的标签（逗号串，随自动保存落盘）
  const [group, setGroup] = useState('');            // 当前笔记的分组名，'' = 未分组
  const [groupModalOpen, setGroupModalOpen] = useState(false);
  const [groupName, setGroupName] = useState('');
  const [groupAssignUid, setGroupAssignUid] = useState(null);
  const [groupBusy, setGroupBusy] = useState(false);
  const [railOpen, setRailOpen] = useState(() => prefBool('vigil_notes_rail_open', true));
  const [railWidth, setRailWidth] = useState(
    () => prefNum('vigil_notes_rail_width', RAIL_DEFAULT, RAIL_MIN, RAIL_MAX));
  const [outlineOpen, setOutlineOpen] = useState(
    () => prefBool('vigil_notes_outline', true));
  const wideOutline = useMediaQuery('(min-width: 1600px)');
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savedAt, setSavedAt] = useState(0);
  const [busyAtt, setBusyAtt] = useState(false);
  const [video, setVideo] = useState(null);          // 正在播放的附件
  const [syncInfo, setSyncInfo] = useState(null);    // /api/sync/status（冲突横幅）
  const [leaving, setLeaving] = useState(false);
  const [q, setQ] = useState('');                    // 页内搜索（列表标题/正文过滤）
  const [edReady, setEdReady] = useState(false);     // 编辑器就绪（决定加载遮罩）
  // 笔记页打开即编辑（2026-10-07 用户定稿）：不再有预览/编辑双态与「编辑」「完成」按钮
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
  const curUidRef = useRef(null);
  const fileInputRef = useRef(null);
  const imgInputRef = useRef(null);
  const aiOpenRef = useRef(false);
  const noteAiRef = useRef(null);                    // NoteAiBar 暴露的右键菜单入口
  const splitRef = useRef(null);                     // 三栏容器（拖拽调左栏宽度）
  const railWidthRef = useRef(railWidth);

  const flushTimer = () => {
    if (timerRef.current) { clearTimeout(timerRef.current); timerRef.current = null; }
  };
  useEffect(() => () => flushTimer(), []);
  useEffect(() => {
    snapRef.current = { title, body, tags: noteTags, folder: group };
  }, [title, body, noteTags, group]);
  useEffect(() => { railWidthRef.current = railWidth; }, [railWidth]);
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

  const loadList = useCallback(async (opts = {}) => {
    const t = opts.tag ?? tag;
    const kw = opts.q ?? qRef.current;
    try {
      const sp = new URLSearchParams({ page_size: '200' });
      if (t) sp.set('tag', t);
      if (kw.trim()) sp.set('q', kw.trim());
      const d = await api('GET', `/api/notes?${sp.toString()}`);
      setItems(d.items || []);
      setTags(d.tags || []);
      setGroups(d.groups || []);
      return d.items || [];
    } catch (e) { message.error(e.message); return []; }
  }, [tag, message]);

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
    runListSearch(s);
  }, [runListSearch]);

  const loadSyncInfo = useCallback(async () => {
    try { setSyncInfo(await api('GET', '/api/sync/status')); } catch { /* ignore */ }
  }, []);

  useEffect(() => { loadList(); }, [loadList]);
  useEffect(() => { loadSyncInfo(); }, [loadSyncInfo]);

  /* ---------- 详情缓存 / 悬停预取 ---------- */

  const dirtyRef = useRef(false);
  useEffect(() => { dirtyRef.current = dirty; }, [dirty]);

  const openSeqRef = useRef(0);
  const autoOpenTriedRef = useRef('');      // 最近一次自动打开尝试的 uid（打开成功即清空）：失败时挡住反复重试
  const noteCacheRef = useRef(new Map());   // uid -> Promise<note>：悬停预加载，点击秒开
  const savingPromisesRef = useRef(new Map());   // uid -> 保存中的 Promise：快速切回同一篇时先等落盘
  const MAX_NOTE_CACHE = 12;

  /* 顶栏全局同步完成：刷新列表与冲突提示，并清掉详情缓存，下次打开笔记
     能拿到刚拉下来的附件与正文；正在编辑的草稿不在这里覆盖。 */
  useEffect(() => {
    const onSyncDone = () => {
      loadListRef.current({});
      loadSyncInfo();
      noteCacheRef.current.clear();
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
      setTitle(note.title || '');
      setBody(note.body || '');
      setNoteTags(note.tags || '');
      setGroup(note.folder || '');
      setDirty(false);
      setSavedAt(0);
      autoOpenTriedRef.current = '';
    })().catch((e) => { message.error(e.message); onProceedRef.current?.(LIST_HASH); });
    return () => { cancelled = true; };
  }, [openUid, notePromise, message]);

  /* 列表页默认打开第一篇：后端按「置顶优先 + 最近更新」排序，items[0] 就是列表最前，
     进页即落到有内容的编辑区，不停在空面板上。筛选（搜索/标签）期间不抢焦点；
     自动打开失败的那篇不再重试——已被别处删掉的笔记会让页面在列表与编辑页间来回弹。 */
  useEffect(() => {
    if (openUid || isNew || !items?.length) return;
    if (q.trim() || tag) return;
    const first = items[0];
    if (!first?.uid || first.uid === autoOpenTriedRef.current) return;
    autoOpenTriedRef.current = first.uid;
    onProceedRef.current?.(`#/notes/${first.uid}`);
  }, [items, openUid, isNew, q, tag]);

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
        const r = await api('PUT', `/api/notes/${uid}`, snapshot);
        noteCacheRef.current?.delete(uid);   // 缓存的详情已过期
        setCurrent((old) => (old && old.uid === uid ? { ...old, ...r.note } : old));
        // 就地把这一篇合并进列表（标题/摘要/字数/附件数都随 r.note 更新），不整表重拉
        setItems((old) => (old ? old.map((n) => (n.uid === uid ? { ...n, ...r.note } : n)) : old));
        // 只有快照仍是当前编辑内容时才清 dirty，避免旧 PUT 成功把未保存状态误清
        const stillSame = snapRef.current
          && snapRef.current.uid === snapshot.uid
          && snapRef.current.body === snapshot.body
          && snapRef.current.title === snapshot.title
          && (snapRef.current.folder || '') === (snapshot.folder || '');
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

  /* ---------- 打开另一篇 / 导航守卫 ---------- */

  /* 左栏切换笔记：有未保存改动时复用「保存并离开」弹窗，不让脏稿静默丢失 */
  const openNote = useCallback((uid) => {
    if (!uid || uid === openUid) return;
    if (dirty || timerRef.current) {
      targetRef.current = `#/notes/${uid}`;
      setLeaving(true);
      return;
    }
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
    setDirty(true);
    scheduleSave();
  }, [scheduleSave]);

  /* 分组移动：立即更新左栏（不等保存回包），正文仍走 1.5s 自动保存 */
  const onGroupChange = useCallback((value) => {
    const next = value || '';
    if (next === group) return;
    setGroup(next);
    setDirty(true);
    setCurrent((old) => (old ? { ...old, folder: next } : old));
    setItems((old) => (old ? old.map((n) => (
      n.uid === curUidRef.current ? { ...n, folder: next } : n)) : old));
    scheduleSave();
  }, [group, scheduleSave]);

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
          setItems((old) => (old ? old.map((n) => (
            n.folder === name ? { ...n, folder: '' } : n)) : old));
          setCurrent((old) => (old && (old.folder || '') === name
            ? { ...old, folder: '' } : old));
          if ((group || '') === name) {
            setGroup('');
            setDirty(true);
            scheduleSave();
          }
          message.success(`已删除分组「${name}」，笔记已移到未分组`);
        } catch (e) {
          message.error(e.message);
        }
      },
    });
  }, [modal, message, group, scheduleSave]);

  /* ---------- TipTap 编辑器（打开即编辑，Markdown 进出） ---------- */

  const bodyRef = useRef('');
  useEffect(() => { bodyRef.current = body; }, [body]);

  const onEditorReady = useCallback((ed) => {
    editorRef.current = ed;
    setEdReady(true);
  }, []);

  const onEditorChange = useCallback((md) => {
    setBody(md);
    setDirty(true);
    scheduleSave();
  }, [scheduleSave]);

  /* 换笔记的正文换装由 TiptapEditor 的 key={uid} 重挂载 + value 同步负责，
     不再需要 vditor 时代的 lastSet/switching 防抖逻辑 */

  /* ---------- TipTap AI 桥（面板与 chip 状态都在 NoteAiBar 内部） ---------- */

  /* AI 流式「跟写」：刚插入的那一块贴着容器底边时，把视野往下带一格。
     用户往上翻阅就停手（别拽人），滚回生成位置自动恢复——与小说工作台同一口径。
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
    setDirty(true);
    scheduleSave();
  }, [scheduleSave]);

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

  const createNote = async (folder = group || '') => {
    // 页头/分组 + 在编辑中也能点：先把当前脏稿落盘，不能为了新建丢内容
    if (openUid && (dirty || timerRef.current)) {
      const ok = await saveNow();
      if (!ok) return;
    }
    try {
      const r = await api('POST', '/api/notes', { title: '', body: '', folder });
      loadList({});
      onProceedRef.current?.(`#/notes/${r.note.uid}`);
      setTimeout(() => editorRef.current?.focus?.(), 800);
    } catch (e) { message.error(e.message); }
  };

  /* 侧栏「新建 → 笔记」走 #/notes?new=1：进页即建一篇空笔记，只消费一次。
     建完会跳到 #/notes/<uid>、参数自然消失；失败也置位，避免反复重试刷屏。 */
  const autoNewRef = useRef(false);
  useEffect(() => {
    if (!isNew || openUid || autoNewRef.current) return;
    autoNewRef.current = true;
    createNote();
  }, [isNew, openUid]);   // createNote 每次渲染重建，进依赖会重复触发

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
      : savedAt ? `已保存 ${dayjs(savedAt).format('HH:mm:ss')}`
        : current ? '已保存' : '';

  /* ================= 双栏：左列表 + 右编辑 ================= */
  const headings = useMemo(() => markdownHeadings(body), [body]);
  const outlineVisible = !!openUid && !loadingNote && wideOutline
    && outlineOpen && headings.length > 0;

  const startRailResize = useCallback((e) => {
    if (e.button !== 0) return;
    const split = splitRef.current;
    if (!split) return;
    e.preventDefault();
    const left = split.getBoundingClientRect().left;
    const prevSelect = document.body.style.userSelect;
    document.body.style.userSelect = 'none';
    const onMove = (ev) => {
      const w = Math.max(RAIL_MIN, Math.min(RAIL_MAX, ev.clientX - left));
      railWidthRef.current = w;
      split.style.setProperty('--notes-rail-w', `${w}px`);
    };
    const onUp = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      document.body.style.userSelect = prevSelect;
      const w = railWidthRef.current;
      setRailWidth(w);
      try { localStorage.setItem('vigil_notes_rail_width', String(w)); } catch { /* ignore */ }
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
  }, []);

  const resetRailWidth = useCallback(() => {
    setRailWidth(RAIL_DEFAULT);
    try { localStorage.setItem('vigil_notes_rail_width', String(RAIL_DEFAULT)); } catch { /* ignore */ }
  }, []);

  const jumpToHeading = useCallback((index) => {
    const ed = editorRef.current;
    if (!ed || ed.isDestroyed) return;
    const el = ed.view.dom.querySelectorAll('h1,h2,h3,h4,h5,h6')[index];
    if (!el) return;
    try {
      const pos = ed.view.posAtDOM(el, 0);
      ed.commands.setTextSelection(Math.min(pos + 1, ed.state.doc.content.size));
    } catch { /* 大纲仍然滚动；不因定位失败挡住导航 */ }
    el.scrollIntoView({ block: 'start', behavior: 'smooth' });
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
        <Button icon={<FolderAddOutlined />} onClick={() => openGroupModal()}>新建分组</Button>
      </Space>
    </div>
  );

  /* 列表已回来但自动打开还没落地时先显示加载：空面板一闪而过反而像没打开成功 */
  const autoPending = !openUid && !isNew && !q.trim() && !tag
    && (items == null
      || (items.length > 0 && items[0]?.uid !== autoOpenTriedRef.current));

  const editorPane = openUid ? (
    <div className={`notes-full${focusNow === `note-${openUid}` ? ' focus-hit' : ''}`}>
      <div className="fit-none nf-top">
        <input
          className="nf-title"
          placeholder="无标题"
          value={title}
          maxLength={200}
          onChange={(e) => { setTitle(e.target.value); setDirty(true); scheduleSave(); }}
          onBlur={() => { if (dirty) saveNow(); }}
        />
        <div className="nf-ops">
          {!loadingNote && wideOutline && headings.length > 0 && (
            <Tooltip title={outlineOpen ? '隐藏大纲' : '显示大纲'}>
              <Button
                size="small"
                className={`icon-only notes-outline-toggle${outlineOpen ? ' is-on' : ''}`}
                type="text"
                icon={<ProfileOutlined />}
                onClick={() => setOutlineOpen((v) => !v)}
                aria-label={outlineOpen ? '隐藏大纲' : '显示大纲'}
              />
            </Tooltip>
          )}
          <Button
            size="small"
            className="icon-only"
            danger
            type="text"
            icon={<DeleteOutlined />}
            onClick={doDelete}
            aria-label="删除这篇笔记"
          />
        </div>
      </div>

      {/* 分组 + 标签行：分组单选，标签可多选可输入；两者都走自动保存 */}
      <div className="nf-tags-row">
        <FolderOpenOutlined className="nft-ico" />
        <Select
          size="small" className="nf-group"
          value={group || ''} onChange={onGroupChange}
          options={groupOptions} placeholder="分组"
          aria-label="笔记分组"
          virtual={false}
        />
        <Tooltip title="新建分组并放入当前笔记">
          <Button
            size="small" type="text" className="nf-group-add"
            icon={<FolderAddOutlined />}
            onClick={() => openGroupModal(current?.uid || null)}
            aria-label="新建分组"
          />
        </Tooltip>
        <span className="nf-meta-sep" aria-hidden="true" />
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
          virtual={false}
        />
      </div>

      <div className="ne-editor" ref={editorScrollRef} onScroll={onEditorScroll}>
        {loadingNote && (
          <div className="ne-loading" aria-label="正在加载笔记">
            <Spin size="large" />
          </div>
        )}
        <TiptapEditor
          key={`ntt-${openUid}`}
          value={body}
          onReady={onEditorReady}
          onChange={onEditorChange}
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

  return (
    <div className="notes-page">
      <PageHead
        className="fit-none"
        icon={<FileTextOutlined />}
        title="笔记"
        sub={items ? `${items.length} 篇笔记` : null}
        acts={(
          <>
            <Button icon={<FolderAddOutlined />} onClick={() => openGroupModal()}>
              新建分组
            </Button>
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

      <div
        ref={splitRef}
        className={`notes-split${railOpen ? '' : ' rail-closed'}${outlineVisible ? ' has-outline' : ''}`}
        style={{ '--notes-rail-w': `${railWidth}px` }}
      >
        <div className="notes-rail-slot">
          <NotesRail
            items={items}
            groups={groups}
            q={q}
            tag={tag}
            tags={tags}
            hl={listHl}
            selectedUid={openUid}
            focusNow={focusNow}
            loading={!items}
            bodyRef={cardsRef}
            onSearch={onSearch}
            onTag={setTag}
            onOpen={openNote}
            onHover={hoverPrefetch}
            onLeave={cancelHover}
            onCreateInGroup={(name) => createNote(name)}
            onDeleteGroup={deleteGroup}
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
        {outlineVisible && (
          <aside className="notes-outline">
            <div className="notes-outline-head">
              <span>大纲</span>
              <Button
                size="small" type="text" icon={<CloseOutlined />}
                onClick={() => setOutlineOpen(false)}
                aria-label="隐藏大纲"
              />
            </div>
            <div className="notes-outline-body">
              {headings.map((h, i) => (
                <button
                  key={`${i}-${h.text}`}
                  type="button"
                  className="notes-outline-item"
                  style={{ paddingLeft: `${8 + (h.level - 1) * 12}px` }}
                  onClick={() => jumpToHeading(i)}
                  title={h.text}
                >
                  {h.text}
                </button>
              ))}
            </div>
          </aside>
        )}
      </div>

      <input
        ref={imgInputRef} type="file" multiple hidden
        accept="image/*"
        onChange={onPickFiles}
      />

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
    </div>
  );
}
