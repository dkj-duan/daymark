import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Alert, Button, Dropdown, Empty, Modal, Segmented, Select,
  Space, Spin, Tag, Tooltip,
} from 'antd';
import {
  ArrowLeftOutlined, CloudDownloadOutlined, CloseOutlined, CloudUploadOutlined,
  DeleteOutlined, DownloadOutlined, ExclamationCircleFilled,
  FileOutlined, FileTextOutlined, FolderOpenOutlined,
  PictureOutlined, PlayCircleOutlined, PlusOutlined, PushpinOutlined,
  SearchOutlined, SyncOutlined,
  TagOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../lib/api.js';
import { fmtTime } from '../lib/util.js';
import { Hi } from '../lib/search.jsx';
import { useFocusScroll } from '../components/TabSearch.jsx';
import { debounce } from '../hooks/index.js';
import { BackToTop } from '../lib/ui.jsx';
import NoteAiBar from '../components/NoteAiBar.jsx';
import PageHead from '../components/PageHead.jsx';
import SearchInput from '../components/SearchInput.jsx';
import TiptapEditor from '../components/TiptapEditor.jsx';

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

/* 笔记列表按「更新月份」分组，置顶单独成组放最前。
   刻意不按天/相对时间切：笔记不像剪贴板一天几十条，逐天会碎成一堆只有
   一张卡的分组（右侧大片留白）；今天 / 近 7 天已经有上面的筛选。 */
function noteMonthLabel(ms) {
  if (!ms) return '更早';
  const d = new Date(ms);
  const now = new Date();
  if (d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth()) return '本月';
  return `${d.getFullYear()} 年 ${d.getMonth() + 1} 月`;
}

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
 * 编辑器是 TipTap（ProseMirror 文档模型），滚动仍由 .ne-editor 外层容器接管，
 * 未保存改动由导航守卫 + 卸载兜底保存保护；AI 写入走 TipTap 原生命令。
 */
export default function NotesTab({ openUid = null, focus = null, hl = '', isNew = false, themeMode = 'light', setGuard, onProceed }) {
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
  const snapRef = useRef({ title: '', body: '' });
  const curUidRef = useRef(null);
  const fileInputRef = useRef(null);
  const imgInputRef = useRef(null);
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

  /* 切笔记时收起 AI 浮层（选区与 uid 都变了，旧面板状态不可信） */
  useEffect(() => { setAiOpen(false); }, [openUid]);

  /* 标签增删：走同一条自动保存管道（快照里带 tags，PUT 全量落盘） */
  const onTagsChange = useCallback((arr) => {
    const s = (arr || []).map((t) => String(t).trim()).filter(Boolean).join(',');
    setNoteTags(s);
    setDirty(true);
    scheduleSave();
  }, [scheduleSave]);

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
        const before = ed.state.doc.content.size;
        ed.chain().insertContentAt(streamPos, md).run();
        streamPos += ed.state.doc.content.size - before;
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

  const createNote = async () => {
    try {
      const r = await api('POST', '/api/notes', { title: '', body: '' });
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

  /* 置顶单独成组放最前；其余按更新月份分组。
     接口已按 pinned DESC, updated_at DESC 排好，这里只切段不重排。 */
  const sections = useMemo(() => {
    const list = items || [];
    const out = [];
    const pinned = list.filter((n) => n.pinned);
    if (pinned.length) out.push({ key: 'pinned', label: '置顶', pinned: true, items: pinned });
    let cur = null;
    for (const n of list) {
      if (n.pinned) continue;
      const label = noteMonthLabel(n.updated_at || n.created_at);
      if (!cur || cur.label !== label) {
        cur = { key: `g-${out.length}`, label, items: [] };
        out.push(cur);
      }
      cur.items.push(n);
    }
    return out;
  }, [items]);

  /* ================= 列表页 ================= */
  if (!openUid) {
    return (
      <div className="notes-home">
        <PageHead
          className="fit-none"
          icon={<FileTextOutlined />}
          title="笔记"
          stats={items && items.length > 0 ? (<><b>{items.length}</b> 篇笔记</>) : null}
          tools={(
            <SearchInput
              value={q}
              onChange={onSearch}
              placeholder="搜标题或正文…"
              aria-label="搜索笔记"
              style={{ width: 240, maxWidth: '100%' }}
            />
          )}
          acts={(
            <>
              <SyncChip syncInfo={syncInfo} syncBusy={syncBusy} onRun={runSync} />
              <Button type="primary" icon={<PlusOutlined />} onClick={createNote}>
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
          {sections.map((sec) => (
            <section className="notes-group" key={sec.key}>
              <div className="notes-group-head">
                <span className="notes-group-title">
                  {sec.pinned ? <PushpinOutlined /> : null}
                  {sec.label}
                </span>
                <span className="notes-group-count">{sec.items.length} 篇</span>
              </div>
              <div className="notes-group-grid">
                {sec.items.map((n) => (
                  <NoteCard key={n.uid} n={n}
                    hit={focusNow === `note-${n.uid}`}
                    hl={listHl}
                    onOpen={(uid) => onProceed?.(`#/notes/${uid}`)}
                    onHover={hoverPrefetch} onLeave={cancelHover}
                  />
                ))}
              </div>
            </section>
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

      {current && (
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
