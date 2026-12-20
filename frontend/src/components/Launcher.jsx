import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Empty } from 'antd';
import {
  ApiOutlined, AudioOutlined, BookOutlined, CheckSquareOutlined, CodeOutlined,
  DesktopOutlined, DiffOutlined, EditOutlined, FilePdfOutlined, FileTextOutlined,
  FolderOpenOutlined, GithubOutlined, GlobalOutlined, HistoryOutlined,
  PictureOutlined, ProfileOutlined, QrcodeOutlined, ReloadOutlined,
  ShareAltOutlined, SnippetsOutlined, ThunderboltOutlined, VideoCameraOutlined,
  CloseOutlined,
} from '@ant-design/icons';
import QuickNote from './QuickNote.jsx';
import SearchInput from './SearchInput.jsx';
import PopupHeader from './PopupHeader.jsx';
import { isComposing } from '../lib/popupWindow.js';

/* 结果类型 → 图标与徽标色（与主应用命令面板同语言） */
const KIND_META = {
  page: { icon: <ThunderboltOutlined />, label: '页面' },
  app: { icon: <DesktopOutlined />, label: '应用' },
  todo: { icon: <CheckSquareOutlined />, label: '待办' },
  'todo-add': { icon: <CheckSquareOutlined />, label: '待办' },
  note: { icon: <FileTextOutlined />, label: '笔记' },
  entry: { icon: <ProfileOutlined />, label: '日报' },
  devlog: { icon: <BookOutlined />, label: '日志' },
  report: { icon: <ProfileOutlined />, label: '报告' },
  project: { icon: <GithubOutlined />, label: 'Git' },
  monitor: { icon: <GlobalOutlined />, label: '监听' },
  port: { icon: <ApiOutlined />, label: '端口' },
  clip: { icon: <SnippetsOutlined />, label: '剪贴板' },
  file: { icon: <FolderOpenOutlined />, label: '文件' },
  'quick-save': { icon: <EditOutlined />, label: '速记' },
  form: { icon: <EditOutlined />, label: '速记' },
  'memory-toggle': { icon: <HistoryOutlined />, label: '记忆' },
  'app-rescan': { icon: <ReloadOutlined />, label: '扫描' },
  trending: { icon: <GithubOutlined />, label: '热榜' },
  'auto-run': { icon: <ThunderboltOutlined />, label: '自动化' },
  'content-open': { icon: <ThunderboltOutlined />, label: '打开' },
};

/* 识别动作按工具显示图标与徽标（内容卡和结果行共用） */
const CONTENT_TOOL_META = {
  json: { icon: <CodeOutlined />, label: 'JSON' },
  images: { icon: <PictureOutlined />, label: '图片' },
  videos: { icon: <VideoCameraOutlined />, label: '视频' },
  audio: { icon: <AudioOutlined />, label: '音频' },
  pdf: { icon: <FilePdfOutlined />, label: 'PDF' },
  compare: { icon: <DiffOutlined />, label: '对比' },
  qr: { icon: <QrcodeOutlined />, label: '二维码' },
  note: { icon: <EditOutlined />, label: '笔记' },
  url: { icon: <GlobalOutlined />, label: '链接' },
  open: { icon: <FolderOpenOutlined />, label: '打开' },
  reveal: { icon: <FolderOpenOutlined />, label: '定位' },
  lan: { icon: <ShareAltOutlined />, label: '局域网' },
};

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
  if (it.kind === 'content-open') {
    return CONTENT_TOOL_META[it.tool] || { icon: <ThunderboltOutlined />, label: '打开' };
  }
  return KIND_META[it.kind] || { icon: <ThunderboltOutlined />, label: it.kind };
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

/** uTools 式全局启动器：quick 小窗升级版。
 *  搜索三源：内置动作 / 本机应用 / 日迹内容；键盘 ↑↓ 选择、Enter 执行、Esc 关闭；
 *  「速记工作内容」动作内嵌原速记完整表单（onBack 返回启动器）。 */
export default function Launcher() {
  const { message } = AntApp.useApp();
  const [q, setQ] = useState('');
  const [items, setItems] = useState([]);
  /* 首屏就在加载：防抖那 160ms 里「列表空 + 不在加载」会先亮一帧
     「输入关键词开始搜索」再跳成列表，看着像没数据 */
  const [loading, setLoading] = useState(true);
  const [loaded, setLoaded] = useState(false);    // 至少查过一次，空态才有意义
  const [failed, setFailed] = useState(false);    // 取数失败（桥/接口没就绪）要明说，别装成"没结果"
  const [reloadKey, setReloadKey] = useState(0);  // 窗口复用 / 桥就绪 → 重新拉一次默认列表
  const [resultQuery, setResultQuery] = useState('');
  const [active, setActive] = useState(0);
  const [mode, setMode] = useState('search');
  const [flash, setFlash] = useState('');   // 执行成功的短暂反馈
  const [content, setContent] = useState(null);   // 剪贴板/粘贴识别结果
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
    if (!force && qRef.current.trim()) return;   // 已经在搜索了，别被迟到的剪贴板结果打断
    if (!force && next.seq && Number(next.seq) === dismissedSeqRef.current) return;
    setContent(next);
    setActive(0);
    if (force) setQ('');
  }, []);

  const scanClipboard = useCallback(async (force = false) => {
    setClipLoading(true);
    try {
      const next = await fetchClipboardContent();
      if (next) showContent(next, force);
    } catch (e) {
      // 剪贴板读失败不打扰用户：启动器仍可正常搜索
      console.debug?.('launcher clipboard scan failed', e?.message);
    } finally {
      setClipLoading(false);
    }
  }, [showContent]);

  const clearContent = useCallback(() => {
    if (content?.seq) {
      dismissedSeqRef.current = Number(content.seq);
      try {
        localStorage.setItem(CLIP_DISMISS_KEY, String(content.seq));
      } catch { /* ignore */ }
    }
    setContent(null);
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
      // 桌面端直接读系统剪贴板：图片/文件路径都能拿到；普通搜索文字返回 null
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

  const contentActions = content?.actions || [];
  // 识别动作置顶，下面仍保留常规搜索/默认入口；开始输入或点 × 就回到普通搜索
  // 防抖期间不允许 Enter 执行上一条查询的动作。
  const matches = resultQuery === q.trim() ? items : [];
  const shownItems = [...contentActions, ...matches];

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
    } catch (e) {
      if (cur !== seq.current) return;
      setItems([]);
      setFailed(true);
    }
    if (cur === seq.current) { setLoading(false); setLoaded(true); }
  }, []);

  useEffect(() => {
    /* 空查询＝默认列表（页面直达），没必要等防抖：开机/再呼出应当立刻铺出来；
       敲字时才需要 160ms 防抖 */
    setLoading(true);
    const t = setTimeout(() => runSearch(q), q.trim() ? 160 : 0);
    return () => { clearTimeout(t); seq.current++; };
  }, [q, reloadKey, runSearch]);

  /* 每次呼出自动看一次剪贴板：有 JSON/图片/文件就直接出内容卡。
     只读剪贴板、不写、不上云；用户点 × 后同一序号不再自动弹。 */
  useEffect(() => {
    setContent(null);
    const t = setTimeout(() => scanClipboard(false), 140);
    return () => clearTimeout(t);
  }, [reloadKey, scanClipboard]);

  /* 窗口隐藏复用：再次呼出按新窗口语义重置。
     必须同时 bump reloadKey——上次是空查询的话 setQ('') 不改变依赖，
     光清空会让启动器停在没有默认数据的空窗上。 */
  useEffect(() => {
    const onReshow = () => {
      clearTimeout(hideTimer.current);
      pendingAction.current = null;
      setQ(''); setItems([]); setActive(0); setMode('search'); setFlash('');
      setContent(null); setClipLoading(false); setDragOver(false);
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
      /* 已经查过一轮却还是空的（冷启动桥没就绪 / 取数失败）→ 借着焦点补一次；
         首屏那几次 focus 不参与，免得反复重置防抖把首查推后 */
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
    if (item.kind === 'form') {          // 速记完整表单：切视图不关窗
      setMode('form');
      return;
    }
    const token = Symbol();
    pendingAction.current = token;
    try {
      const r = await execItem(item);
      if (pendingAction.current !== token) return;
      if (r && r.ok) {
        if (r.navigate && !hasBridge()) {
          // 浏览器降级：启动器页直接跳主应用
          location.href = `/${r.navigate}`;
          return;
        }
        setFlash(r.message || '已执行');
        hideTimer.current = setTimeout(() => {
          pendingAction.current = null;
          closeWin();
        }, r.message ? 550 : 120);
      } else {
        pendingAction.current = null;
        message.error((r && r.error) || '执行失败');
      }
    } catch (e) {
      if (pendingAction.current !== token) return;
      pendingAction.current = null;
      message.error(e.message || '执行失败，请重试');
    }
  }, [message]);

  const onKeyDown = (e) => {
    if (isComposing(e) || e.defaultPrevented) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      closeWin();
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
  }, [active, items, content]);

  if (mode === 'form') {
    return <QuickNote embedded onBack={() => { setMode('search'); setTimeout(() => inputRef.current?.focus(), 30); }} />;
  }

  return (
    <div
      className={`lc-root${dragOver ? ' is-drag' : ''}`}
      onPaste={onPaste}
      onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
      onDragLeave={() => setDragOver(false)}
      onDrop={onDrop}
    >
      <PopupHeader feature="quick" icon={<ThunderboltOutlined />} title="启动器"
        detail={q.trim() ? (loading ? '搜索中…' : `${matches.length} 个结果`) : '应用、工具与工作记录'} onClose={closeWin}>
        <button type="button" className="popup-tool" onClick={() => commit({ kind: 'form' })}><EditOutlined />速记</button>
      </PopupHeader>
      <div className="lc-inputbar">
        <div className="lc-query">
          <SearchInput
            ref={inputRef}
            className="lc-input"
            placeholder="搜索，或直接粘贴 JSON / 图片 / 文件…"
            value={q}
            spellCheck={false}
            onChange={(e) => {
              const next = e.target.value;
              setQ(next);
              // 开始输入即回到搜索语义：剪贴板动作不抢回车
              if (next.trim() && content) {
                setContent(null);
                setActive(0);
              }
            }}
            aria-label="搜索应用、工具与记录"
          />
          {(loading || clipLoading) && <span className="lc-loading-dot" />}
        </div>
      </div>

      {content ? (
        <div className="lc-content">
          {content.image_path ? (
            <img className="lc-content-thumb" src={fileUrl(content.image_path)} alt="" />
          ) : (
            <span className="lc-content-ico">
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
          <button type="button" className="lc-content-x" title="清除识别结果" onClick={clearContent}>
            <CloseOutlined />
          </button>
        </div>
      ) : null}

      <div className="lc-list" ref={listRef}>
        {shownItems.map((it, i) => {
          const meta = itemMeta(it);
          return (
            <React.Fragment key={`${i < contentActions.length ? 'action' : 'match'}-${it.id}`}>
              {contentActions.length > 0 && i === 0 && <div className="lc-section">识别结果</div>}
              {contentActions.length > 0 && i === contentActions.length && <div className="lc-section">继续搜索</div>}
              <button type="button" className={`lc-item${i === active ? ' active' : ''}`}
                onMouseMove={() => setActive(i)} onClick={() => commit(it)}>
                <span className="lc-item-ico">{meta.icon}</span>
                <span className="lc-item-main">
                  <span className="lc-item-title">{it.title}</span>
                  {it.sub && <span className="lc-item-sub">{it.sub}</span>}
                </span>
                <span className="lc-item-kind">{meta.label}</span>
                {i < 9 && <kbd className="lc-key">Alt {i + 1}</kbd>}
              </button>
            </React.Fragment>
          );
        })}
        {loaded && !shownItems.length && !loading && (
          <Empty
            className="lc-empty"
            imageStyle={{ height: 56 }}
            description={failed
              ? '没取到数据 · Esc 关掉再按一次热键重开'
              : (q.trim() ? '没有匹配的结果' : '输入关键词开始搜索')}
          />
        )}
      </div>

      {dragOver ? <div className="lc-drop">松开以识别文件</div> : null}

      <footer className="lc-foot">
        <span className="lc-foot-hint">
          <kbd>↑</kbd><kbd>↓</kbd> 选择 · <kbd>Enter</kbd> 执行 · <kbd>Esc</kbd> 关闭
        </span>
        <span className={`lc-flash${flash ? ' show' : ''}`}>{flash || ''}</span>
      </footer>
    </div>
  );
}
