import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, Empty, Tooltip } from 'antd';
import {
  ApiOutlined, AudioOutlined, BookOutlined, CalculatorOutlined, CheckSquareOutlined,
  ClockCircleOutlined, CloseOutlined, CodeOutlined, DesktopOutlined, DiffOutlined,
  EditOutlined, EnterOutlined, EyeOutlined, FilePdfOutlined, FileTextOutlined,
  FolderOpenOutlined, GithubOutlined, GlobalOutlined, HistoryOutlined, InboxOutlined,
  LoadingOutlined, PictureOutlined, ProfileOutlined, QrcodeOutlined, ReloadOutlined,
  ShareAltOutlined, SnippetsOutlined, ThunderboltOutlined, VideoCameraOutlined,
} from '@ant-design/icons';
import QuickNote from './QuickNote.jsx';
import SearchInput from './SearchInput.jsx';
import PopupHeader from './PopupHeader.jsx';
import { isComposing } from '../lib/popupWindow.js';
import {
  browseBucketOf, buildInstantItems, searchGroupOf,
} from '../lib/launcherInstant.js';

/* 结果类型 → 图标、徽标文案与语义色调（与主应用命令面板同语言） */
const KIND_META = {
  page: { icon: <ThunderboltOutlined />, label: '页面', tone: 'blue' },
  app: { icon: <DesktopOutlined />, label: '应用', tone: 'cyan' },
  todo: { icon: <CheckSquareOutlined />, label: '待办', tone: 'green' },
  'todo-add': { icon: <CheckSquareOutlined />, label: '待办', tone: 'green' },
  'todo-new': { icon: <CheckSquareOutlined />, label: '待办', tone: 'green' },
  'inbox-capture': { icon: <InboxOutlined />, label: '收件箱', tone: 'orange' },
  note: { icon: <FileTextOutlined />, label: '笔记', tone: 'purple' },
  entry: { icon: <ProfileOutlined />, label: '日报', tone: 'purple' },
  devlog: { icon: <BookOutlined />, label: '日志', tone: 'purple' },
  report: { icon: <ProfileOutlined />, label: '报告', tone: 'purple' },
  project: { icon: <GithubOutlined />, label: 'Git', tone: 'indigo' },
  monitor: { icon: <GlobalOutlined />, label: '监听', tone: 'cyan' },
  port: { icon: <ApiOutlined />, label: '端口', tone: 'orange' },
  clip: { icon: <SnippetsOutlined />, label: '剪贴板', tone: 'blue' },
  file: { icon: <FolderOpenOutlined />, label: '文件', tone: 'amber' },
  'quick-save': { icon: <EditOutlined />, label: '速记', tone: 'purple' },
  form: { icon: <EditOutlined />, label: '速记', tone: 'purple' },
  'memory-toggle': { icon: <HistoryOutlined />, label: '记忆', tone: 'indigo' },
  'app-rescan': { icon: <ReloadOutlined />, label: '扫描', tone: 'gray' },
  trending: { icon: <GithubOutlined />, label: '热榜', tone: 'indigo' },
  'auto-run': { icon: <ThunderboltOutlined />, label: '自动化', tone: 'orange' },
  'content-open': { icon: <ThunderboltOutlined />, label: '打开', tone: 'blue' },
  'instant-copy': { icon: <CalculatorOutlined />, label: '即时', tone: 'green' },
};

/* 识别动作按工具显示图标、徽标与色调（内容卡和结果行共用） */
const CONTENT_TOOL_META = {
  json: { icon: <CodeOutlined />, label: 'JSON', tone: 'amber' },
  images: { icon: <PictureOutlined />, label: '图片', tone: 'purple' },
  videos: { icon: <VideoCameraOutlined />, label: '视频', tone: 'pink' },
  audio: { icon: <AudioOutlined />, label: '音频', tone: 'cyan' },
  pdf: { icon: <FilePdfOutlined />, label: 'PDF', tone: 'red' },
  compare: { icon: <DiffOutlined />, label: '对比', tone: 'indigo' },
  qr: { icon: <QrcodeOutlined />, label: '二维码', tone: 'green' },
  note: { icon: <EditOutlined />, label: '笔记', tone: 'purple' },
  url: { icon: <GlobalOutlined />, label: '链接', tone: 'blue' },
  open: { icon: <FolderOpenOutlined />, label: '打开', tone: 'gray' },
  reveal: { icon: <FolderOpenOutlined />, label: '定位', tone: 'gray' },
  lan: { icon: <ShareAltOutlined />, label: '局域网', tone: 'blue' },
};

const BROWSE_TABS = [
  { key: 'all', label: '全部' },
  { key: 'recent', label: '最近常用' },
  { key: 'daily', label: '日常' },
  { key: 'work', label: '工作台' },
  { key: 'tools', label: '工具箱' },
];

const SEARCH_TABS = [
  { key: 'all', label: '全部' },
  { key: 'instant', label: '即时' },
  { key: 'auto', label: '自动化' },
  { key: 'page', label: '页面' },
  { key: 'app', label: '应用' },
  { key: 'data', label: '记录' },
  { key: 'capture', label: '新建' },
];

const CLIP_DISMISS_KEY = 'vigil_launcher_clip_dismiss';

const hasClipboardBridge = () => typeof window !== 'undefined'
  && !!window.pywebview?.api?.launcher_clipboard;

async function fetchClipboardContent() {
  if (hasClipboardBridge()) {
    const r = await window.pywebview.api.launcher_clipboard();
    return r?.content || null;
  }
  const res = await fetch('/api/launcher/clipboard');
  if (!res.ok) return null;
  const d = await res.json();
  return d?.content || null;
}

async function detectPayloadContent(payload) {
  if (window.pywebview?.api?.launcher_detect) {
    const r = await window.pywebview.api.launcher_detect(payload);
    return r?.content || null;
  }
  const res = await fetch('/api/launcher/detect', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const d = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
  return d?.content || null;
}

async function importLauncherFile(file) {
  if (file?.path && /^(?:[A-Za-z]:[\\/]|\\\\)/.test(file.path)) return file.path;
  const name = file?.name || 'clipboard.bin';
  const res = await fetch(`/api/launcher/import?name=${encodeURIComponent(name)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/octet-stream' },
    body: file,
  });
  const d = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(d.error || `导入失败（HTTP ${res.status}）`);
  return d.path;
}

function itemMeta(it) {
  if (it.kind === 'instant-copy') {
    if (it.instantType === 'time') return { icon: <ClockCircleOutlined />, label: it.badge || '时间', tone: 'cyan' };
    if (it.instantType === 'color') return { icon: null, label: it.badge || '色值', tone: 'custom', swatch: it.swatch };
    return { icon: <CalculatorOutlined />, label: it.badge || '计算', tone: 'green' };
  }
  if (it.kind === 'content-open') {
    return CONTENT_TOOL_META[it.tool] || { icon: <ThunderboltOutlined />, label: '打开', tone: 'blue' };
  }
  return KIND_META[it.kind] || { icon: <ThunderboltOutlined />, label: it.kind, tone: 'gray' };
}

function fileUrl(path) {
  return `/api/files/raw?path=${encodeURIComponent(path)}`;
}

const hasBridge = () => typeof window !== 'undefined' && !!window.pywebview?.api?.launcher_search;

async function searchAll(q) {
  if (hasBridge()) {
    const r = await window.pywebview.api.launcher_search(q);
    return r.items || [];
  }
  const res = await fetch(`/api/launcher/search?q=${encodeURIComponent(q)}`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const d = await res.json();
  return d.items || [];
}

async function execItem(item) {
  if (hasBridge()) {
    return window.pywebview.api.launcher_exec(item) || {};
  }
  const res = await fetch('/api/launcher/exec', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ item }),
  });
  const d = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
  return d;
}

function closeWin() {
  if (window.pywebview?.api?.close_launcher) {
    window.pywebview.api.close_launcher();
  } else {
    window.close();
  }
}

function HighlightText({ text, query }) {
  const str = String(text || '');
  const clean = String(query || '').trim().replace(/^(?:>|\/note\s+|\/daily\s+|\/todo\s+|\/inbox\s+|t\s+|i\s+)/i, '');
  if (!clean || clean.length < 1) return str;
  const parts = clean.split(/\s+/).filter(Boolean).slice(0, 4);
  if (!parts.length) return str;
  const escaped = parts.map((p) => p.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|');
  try {
    const re = new RegExp(`(${escaped})`, 'ig');
    const segs = str.split(re);
    return segs.map((seg, idx) => (
      idx % 2 === 1 ? <mark key={idx} className="lc-hl">{seg}</mark> : seg
    ));
  } catch {
    return str;
  }
}

function LauncherSkeleton() {
  return (
    <div className="lc-skel" aria-label="正在加载启动器列表">
      {[0, 1, 2, 3, 4].map((i) => (
        <div key={i} className="lc-skel-row">
          <span className="lc-skel-ico" />
          <span className="lc-skel-lines">
            <i className="t" style={{ width: `${38 + (i * 11) % 30}%` }} />
            <i className="s" style={{ width: `${55 + (i * 13) % 28}%` }} />
          </span>
          <span className="lc-skel-pill" />
        </div>
      ))}
    </div>
  );
}

/** uTools / Raycast 式全局启动器：quick 小窗升级版。
 *  支持即时计算/时间戳/色值/快捷前缀、动态分类筛选、剪贴板识别预览、
 *  本机应用与日迹内容聚合搜索；键盘 ↑↓ 选择、Tab 切分类、Enter 执行、Esc 关闭。 */
export default function Launcher() {
  const { message } = AntApp.useApp();
  const [q, setQ] = useState('');
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loaded, setLoaded] = useState(false);
  const [failed, setFailed] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const [resultQuery, setResultQuery] = useState('');
  const [active, setActive] = useState(0);
  const [scopeTab, setScopeTab] = useState('all');
  const [mode, setMode] = useState('search');
  const [flash, setFlash] = useState('');
  const [runningId, setRunningId] = useState('');
  const [content, setContent] = useState(null);
  const [imgZoom, setImgZoom] = useState(false);
  const [clipLoading, setClipLoading] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const inputRef = useRef(null);
  const listRef = useRef(null);
  const itemsRef = useRef([]);
  const loadedRef = useRef(false);
  const qRef = useRef('');
  const seq = useRef(0);
  const pendingAction = useRef(null);
  const hideTimer = useRef(null);
  const dismissedSeqRef = useRef((() => {
    try { return Number(localStorage.getItem(CLIP_DISMISS_KEY)) || 0; } catch { return 0; }
  })());

  useEffect(() => { itemsRef.current = items; }, [items]);
  useEffect(() => { loadedRef.current = loaded; }, [loaded]);
  useEffect(() => { qRef.current = q; }, [q]);

  const showContent = useCallback((next, force = false) => {
    if (!next) return;
    if (!force && qRef.current.trim()) return;
    if (!force && next.seq && Number(next.seq) === dismissedSeqRef.current) return;
    setContent(next);
    setImgZoom(false);
    setScopeTab('all');
    setActive(0);
    if (force) setQ('');
  }, []);

  const scanClipboard = useCallback(async (force = false) => {
    setClipLoading(true);
    try {
      const next = await fetchClipboardContent();
      if (next) showContent(next, force);
      else if (force) message.info('剪贴板暂无可识别的图片、文件或结构化内容');
    } catch (e) {
      if (force) message.warning('读取剪贴板失败');
      console.debug?.('launcher clipboard scan failed', e?.message);
    } finally {
      setClipLoading(false);
    }
  }, [message, showContent]);

  const clearContent = useCallback(() => {
    if (content?.seq) {
      dismissedSeqRef.current = Number(content.seq);
      try {
        localStorage.setItem(CLIP_DISMISS_KEY, String(content.seq));
      } catch { /* ignore */ }
    }
    setContent(null);
    setImgZoom(false);
    setActive(0);
    setTimeout(() => inputRef.current?.focus(), 0);
  }, [content]);

  const insertIntoInput = useCallback((text) => {
    const el = inputRef.current?.input;
    const start = el?.selectionStart ?? q.length;
    const end = el?.selectionEnd ?? q.length;
    const next = `${q.slice(0, start)}${text}${q.slice(end)}`;
    setQ(next);
    setTimeout(() => {
      el?.focus();
      const pos = start + text.length;
      el?.setSelectionRange?.(pos, pos);
    }, 0);
  }, [q]);

  const importDroppedFiles = useCallback(async (files) => {
    if (!files?.length) return;
    setClipLoading(true);
    try {
      const paths = [];
      for (const file of files.slice(0, 50)) {
        paths.push(await importLauncherFile(file));
      }
      const next = await detectPayloadContent({ paths });
      if (next) showContent(next, true);
      else message.warning('没有识别出可处理的文件');
    } catch (e) {
      message.error(e.message || '文件导入失败');
    } finally {
      setClipLoading(false);
    }
  }, [message, showContent]);

  const onPaste = useCallback(async (e) => {
    const dt = e.clipboardData;
    const text = dt?.getData('text/plain') || '';
    const files = Array.from(dt?.files || []);
    const imageItem = [...(dt?.items || [])].find(
      (x) => x.kind === 'file' && String(x.type || '').startsWith('image/'));
    if (!files.length && imageItem) {
      const file = imageItem.getAsFile();
      if (file) files.push(file);
    }
    e.preventDefault();
    setClipLoading(true);
    try {
      const snap = await fetchClipboardContent();
      if (snap) {
        showContent(snap, true);
        return;
      }
      if (files.length) {
        await importDroppedFiles(files);
        return;
      }
      if (text) {
        const next = await detectPayloadContent({ text });
        if (next) {
          showContent(next, true);
          return;
        }
        insertIntoInput(text);
      }
    } catch (err) {
      if (text) insertIntoInput(text);
      else message.error(err.message || '粘贴识别失败');
    } finally {
      setClipLoading(false);
    }
  }, [importDroppedFiles, insertIntoInput, message, showContent]);

  const onDrop = useCallback(async (e) => {
    e.preventDefault();
    setDragOver(false);
    const files = Array.from(e.dataTransfer?.files || []);
    if (files.length) {
      await importDroppedFiles(files);
      return;
    }
    const text = e.dataTransfer?.getData('text/plain') || '';
    if (!text) return;
    setClipLoading(true);
    try {
      const next = await detectPayloadContent({ text });
      if (next) showContent(next, true);
      else message.info('没有识别出可处理的内容');
    } catch (err) {
      message.error(err.message || '内容识别失败');
    } finally {
      setClipLoading(false);
    }
  }, [importDroppedFiles, message, showContent]);

  const trimmedQ = q.trim();
  const instantItems = useMemo(() => buildInstantItems(trimmedQ), [trimmedQ]);
  const contentActions = content?.actions || [];
  const matches = resultQuery === trimmedQ ? items : [];

  /* 计算当前可用的分类筛选胶囊 */
  const availableTabs = useMemo(() => {
    if (contentActions.length && !trimmedQ) return [];
    if (!trimmedQ) {
      if (!matches.length) return [];
      const counts = { all: matches.length, recent: 0, daily: 0, work: 0, tools: 0 };
      matches.forEach((it) => {
        const b = browseBucketOf(it);
        if (b in counts) counts[b] += 1;
      });
      return BROWSE_TABS
        .filter((t) => t.key === 'all' || counts[t.key] > 0)
        .map((t) => ({ ...t, count: counts[t.key] }));
    }
    const allSearch = [...instantItems, ...matches];
    if (allSearch.length <= 3) return [];
    const counts = { all: allSearch.length };
    allSearch.forEach((it) => {
      const g = searchGroupOf(it);
      counts[g] = (counts[g] || 0) + 1;
    });
    const tabs = SEARCH_TABS
      .filter((t) => t.key === 'all' || counts[t.key] > 0)
      .map((t) => ({ ...t, count: counts[t.key] }));
    return tabs.length > 2 ? tabs : [];
  }, [contentActions.length, instantItems, matches, trimmedQ]);

  useEffect(() => {
    if (scopeTab !== 'all' && !availableTabs.some((t) => t.key === scopeTab)) {
      setScopeTab('all');
    }
  }, [availableTabs, scopeTab]);

  /* 合并展示列表：即时计算/快捷前缀 → 剪贴板识别动作 → 常规搜索/浏览结果 */
  const shownItems = useMemo(() => {
    if (contentActions.length && !trimmedQ) {
      return [...contentActions, ...matches];
    }
    if (!trimmedQ) {
      if (scopeTab === 'all') return matches;
      return matches.filter((it) => browseBucketOf(it) === scopeTab);
    }
    const base = [...instantItems, ...matches];
    if (scopeTab === 'all') return base;
    return base.filter((it) => searchGroupOf(it) === scopeTab);
  }, [contentActions, instantItems, matches, scopeTab, trimmedQ]);

  /* 空查询全量视图下识别 MRU 最近使用的分界点 */
  const mruCount = useMemo(() => {
    if (trimmedQ || contentActions.length || scopeTab !== 'all') return 0;
    let n = 0;
    for (const it of shownItems) {
      if (it.kind === 'app' || (it.sub && it.sub.includes('最近使用'))) n += 1;
      else break;
    }
    return n;
  }, [contentActions.length, scopeTab, shownItems, trimmedQ]);

  const runSearch = useCallback(async (text) => {
    const cur = ++seq.current;
    setLoading(true);
    try {
      const list = await searchAll(text.trim());
      if (cur !== seq.current) return;
      setResultQuery(text.trim());
      setItems(list);
      setActive(0);
      setFailed(false);
    } catch {
      if (cur !== seq.current) return;
      setItems([]);
      setFailed(true);
    }
    if (cur === seq.current) { setLoading(false); setLoaded(true); }
  }, []);

  useEffect(() => {
    setLoading(true);
    const t = setTimeout(() => runSearch(q), q.trim() ? 140 : 0);
    return () => { clearTimeout(t); seq.current++; };
  }, [q, reloadKey, runSearch]);

  useEffect(() => {
    setContent(null);
    const t = setTimeout(() => scanClipboard(false), 120);
    return () => clearTimeout(t);
  }, [reloadKey, scanClipboard]);

  useEffect(() => {
    const onReshow = () => {
      clearTimeout(hideTimer.current);
      pendingAction.current = null;
      setQ(''); setItems([]); setActive(0); setScopeTab('all');
      setMode('search'); setFlash(''); setRunningId('');
      setContent(null); setImgZoom(false); setClipLoading(false); setDragOver(false);
      setReloadKey((k) => k + 1);
      setTimeout(() => inputRef.current?.focus(), 40);
    };
    window.addEventListener('vigil-reshow', onReshow);
    return () => {
      clearTimeout(hideTimer.current);
      pendingAction.current = null;
      window.removeEventListener('vigil-reshow', onReshow);
    };
  }, []);

  useEffect(() => {
    const focus = () => {
      setTimeout(() => inputRef.current?.focus(), 40);
      if (loadedRef.current && !itemsRef.current.length) setReloadKey((k) => k + 1);
    };
    window.addEventListener('pywebviewready', focus);
    window.addEventListener('focus', focus);
    const t = setTimeout(focus, 120);
    return () => {
      window.removeEventListener('pywebviewready', focus);
      window.removeEventListener('focus', focus);
      clearTimeout(t);
    };
  }, []);

  const commit = useCallback(async (item) => {
    if (!item || pendingAction.current) return;
    if (item.kind === 'instant-copy') {
      try {
        await navigator.clipboard.writeText(item.copyText || item.title || '');
        setFlash(`已复制：${String(item.copyText || item.title).slice(0, 28)}`);
        hideTimer.current = setTimeout(() => {
          setFlash('');
        }, 1600);
      } catch {
        message.error('复制失败');
      }
      return;
    }
    if (item.kind === 'form') {
      setMode('form');
      return;
    }
    const token = Symbol();
    pendingAction.current = token;
    setRunningId(item.id || 'running');
    try {
      const r = await execItem(item);
      if (pendingAction.current !== token) return;
      setRunningId('');
      if (r && r.ok) {
        if (r.navigate && !hasBridge()) {
          location.href = `/${r.navigate}`;
          return;
        }
        setFlash(r.message || '已执行');
        hideTimer.current = setTimeout(() => {
          pendingAction.current = null;
          closeWin();
        }, r.message ? 520 : 120);
      } else {
        pendingAction.current = null;
        message.error((r && r.error) || '执行失败');
      }
    } catch (e) {
      if (pendingAction.current !== token) return;
      pendingAction.current = null;
      setRunningId('');
      message.error(e.message || '执行失败，请重试');
    }
  }, [message]);

  const onKeyDown = (e) => {
    if (isComposing(e) || e.defaultPrevented) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      if (imgZoom) { setImgZoom(false); return; }
      closeWin();
      return;
    }
    if (e.key === 'Tab' && availableTabs.length > 1) {
      e.preventDefault();
      const idx = availableTabs.findIndex((t) => t.key === scopeTab);
      const nextIdx = (idx + (e.shiftKey ? -1 : 1) + availableTabs.length) % availableTabs.length;
      setScopeTab(availableTabs[nextIdx].key);
      setActive(0);
      return;
    }
    if (e.ctrlKey && e.key.toLowerCase() === 'f') {
      e.preventDefault();
      inputRef.current?.select();
      return;
    }
    if (e.altKey && !e.ctrlKey && !e.shiftKey && /^[1-9]$/.test(e.key)) {
      e.preventDefault();
      if (!e.repeat) commit(shownItems[Number(e.key) - 1]);
      return;
    }
    if (e.target.closest?.('button') || !shownItems.length) return;
    if (e.key === 'ArrowDown' || (e.key === 'n' && e.ctrlKey)) {
      e.preventDefault();
      setActive((i) => Math.min(i + 1, shownItems.length - 1));
    } else if (e.key === 'ArrowUp' || (e.key === 'p' && e.ctrlKey)) {
      e.preventDefault();
      setActive((i) => Math.max(i - 1, 0));
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (!e.repeat) commit(shownItems[active]);
    }
  };

  useEffect(() => {
    if (mode !== 'search') return;
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  });

  useEffect(() => {
    const el = listRef.current?.querySelector('.lc-item.active');
    el?.scrollIntoView({ block: 'nearest' });
  }, [active, items, content, scopeTab]);

  if (mode === 'form') {
    return (
      <QuickNote
        embedded
        onBack={() => { setMode('search'); setTimeout(() => inputRef.current?.focus(), 30); }}
      />
    );
  }

  const headDetail = trimmedQ
    ? (loading ? '搜索中…' : `${shownItems.length} 个结果`)
    : (content ? '已识别剪贴板内容' : '应用、工具与即时计算');

  return (
    <div
      className={`lc-root${dragOver ? ' is-drag' : ''}`}
      onPaste={onPaste}
      onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
      onDragLeave={() => setDragOver(false)}
      onDrop={onDrop}
    >
      <PopupHeader feature="quick" icon={<ThunderboltOutlined />} title="启动器"
        detail={headDetail} onClose={closeWin}>
        <Tooltip title="打开完整速记表单（支持日报 / 收件箱 / 待办）">
          <button type="button" className="popup-tool" onClick={() => commit({ kind: 'form' })}>
            <EditOutlined />速记
          </button>
        </Tooltip>
      </PopupHeader>

      <div className="lc-inputbar">
        <div className="lc-query">
          <SearchInput
            ref={inputRef}
            className="lc-input"
            placeholder="搜索应用/记录，或输入算式、时间戳、#色值、> 速记、t 待办…"
            value={q}
            spellCheck={false}
            onChange={(e) => {
              const next = e.target.value;
              setQ(next);
              setActive(0);
              if (next.trim() && content) {
                setContent(null);
                setImgZoom(false);
              }
            }}
            aria-label="搜索应用、工具与记录"
          />
          {!content && !trimmedQ && (
            <Tooltip title="读取当前系统剪贴板">
              <button
                type="button"
                className="lc-clip-btn"
                disabled={clipLoading}
                onClick={() => scanClipboard(true)}
                aria-label="读取剪贴板"
              >
                {clipLoading ? <LoadingOutlined /> : <SnippetsOutlined />}
              </button>
            </Tooltip>
          )}
          {(loading || clipLoading) && <span className="lc-loading-dot" />}
        </div>

        {availableTabs.length > 0 && (
          <div className="lc-tabs" role="tablist" aria-label="结果分类筛选">
            {availableTabs.map((tab) => (
              <button
                key={tab.key}
                type="button"
                role="tab"
                aria-selected={scopeTab === tab.key}
                className={`lc-tab${scopeTab === tab.key ? ' on' : ''}`}
                onClick={() => { setScopeTab(tab.key); setActive(0); inputRef.current?.focus(); }}
              >
                <span>{tab.label}</span>
                {tab.key !== 'all' && <em>{tab.count}</em>}
              </button>
            ))}
          </div>
        )}
      </div>

      {content ? (
        <div className="lc-content">
          {content.image_path ? (
            <Tooltip title="点击放大预览图片">
              <button
                type="button"
                className="lc-thumb-btn"
                onClick={() => setImgZoom(true)}
                aria-label="放大预览剪贴板图片"
              >
                <img className="lc-content-thumb" src={fileUrl(content.image_path)} alt="" />
                <span className="lc-thumb-mask"><EyeOutlined /></span>
              </button>
            </Tooltip>
          ) : (
            <span className={`lc-content-ico tone-${(CONTENT_TOOL_META[content.actions?.[0]?.tool] || CONTENT_TOOL_META.open).tone}`}>
              {(CONTENT_TOOL_META[content.actions?.[0]?.tool] || CONTENT_TOOL_META.open).icon}
            </span>
          )}
          <span className="lc-content-main">
            <span className="lc-content-head">
              <b className="lc-content-title">{content.title}</b>
              <span className="lc-content-sub">{content.sub}</span>
              <i className="lc-content-tag">{content.source === 'clipboard' ? '剪贴板' : '已识别'}</i>
            </span>
            {!content.image_path && content.preview ? (
              <code className="lc-content-preview">{content.preview}</code>
            ) : null}
          </span>
          <Tooltip title="忽略本次识别结果">
            <button type="button" className="lc-content-x" onClick={clearContent} aria-label="清除识别结果">
              <CloseOutlined />
            </button>
          </Tooltip>
        </div>
      ) : null}

      <div className="lc-list" ref={listRef}>
        {!loaded && loading && !shownItems.length ? (
          <LauncherSkeleton />
        ) : (
          shownItems.map((it, i) => {
            const meta = itemMeta(it);
            const isInstant = it.kind === 'instant-copy' || it.id?.startsWith('prefix-');
            const isActive = i === active;
            const isBusy = runningId && runningId === it.id;
            const showSection = (() => {
              if (contentActions.length > 0 && !trimmedQ) {
                if (i === 0) return '识别结果';
                if (i === contentActions.length) return '继续搜索';
              }
              if (trimmedQ && instantItems.length > 0) {
                if (i === 0) return '即时结果';
                if (i === instantItems.length) return '匹配与动作';
              }
              if (mruCount > 0) {
                if (i === 0) return '最近使用';
                if (i === mruCount) return '全部功能';
              }
              return '';
            })();

            return (
              <React.Fragment key={`${i < contentActions.length ? 'action' : 'match'}-${it.id}-${i}`}>
                {showSection && <div className="lc-section">{showSection}</div>}
                <button
                  type="button"
                  className={`lc-item${isActive ? ' active' : ''}${isInstant ? ' is-instant' : ''}`}
                  onMouseMove={() => { if (active !== i) setActive(i); }}
                  onClick={() => commit(it)}
                >
                  {meta.swatch ? (
                    <span className="lc-item-ico lc-swatch" style={{ background: meta.swatch }} />
                  ) : (
                    <span className={`lc-item-ico tone-${meta.tone || 'blue'}`}>
                      {isBusy ? <LoadingOutlined /> : meta.icon}
                    </span>
                  )}
                  <span className="lc-item-main">
                    <span className="lc-item-title">
                      {trimmedQ && !isInstant
                        ? <HighlightText text={it.title} query={trimmedQ} />
                        : it.title}
                    </span>
                    {it.sub && (
                      <span className="lc-item-sub">
                        {trimmedQ && !isInstant
                          ? <HighlightText text={it.sub} query={trimmedQ} />
                          : it.sub}
                      </span>
                    )}
                  </span>
                  <span className={`lc-item-kind tone-${meta.tone || 'blue'}`}>{meta.label}</span>
                  {isActive ? (
                    <kbd className="lc-key is-enter"><EnterOutlined /></kbd>
                  ) : i < 9 ? (
                    <kbd className="lc-key">Alt {i + 1}</kbd>
                  ) : null}
                </button>
              </React.Fragment>
            );
          })
        )}

        {loaded && !shownItems.length && !loading && (
          <Empty
            className="lc-empty"
            imageStyle={{ height: 52 }}
            description={failed
              ? '没取到数据 · Esc 关掉再按一次热键重开'
              : (trimmedQ ? '没有匹配的结果' : '输入关键词开始搜索')}
          />
        )}
      </div>

      {imgZoom && content?.image_path ? (
        <div className="lc-img-modal" onClick={() => setImgZoom(false)} role="dialog" aria-label="图片放大预览">
          <img src={fileUrl(content.image_path)} alt="" />
          <div className="lc-img-cap">
            <span>{content.title} · {content.sub}</span>
            <span>点击任意处或按 Esc 关闭预览</span>
          </div>
        </div>
      ) : null}

      {dragOver ? (
        <div className="lc-drop">
          <span className="lc-drop-card">松开文件或文本以自动识别并分流</span>
        </div>
      ) : null}

      <footer className="lc-foot">
        <span className="lc-foot-hint">
          <kbd>↑</kbd><kbd>↓</kbd> 选择
          {availableTabs.length > 1 && <> · <kbd>Tab</kbd> 分类</>}
          {' '}· <kbd>Enter</kbd> 执行 · <kbd>Esc</kbd> 关闭
        </span>
        <span className={`lc-flash${flash ? ' show' : ''}`}>{flash || ''}</span>
      </footer>
    </div>
  );
}
