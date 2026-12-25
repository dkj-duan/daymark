import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Spin, Tooltip } from 'antd';
import 'antd/dist/reset.css';
import '../styles/scrollbar.css';
import '../styles/base.css';
import '../styles/files.css';
import '../styles/markdown.css';
import '../features/files/preview-frame.css';
import '../styles/search-quick.css';
import ThemeRoot from '../components/ThemeRoot.jsx';
import SearchInput from '../components/SearchInput.jsx';
import FmPreview from '../features/files/FmPreview.jsx';
import { fmtBytes } from '../pages/upload/constants.jsx';
import { fmIcon, fmKindLabel, fmtStamp, nameTokensOf, tailPath } from '../features/files/fmShared.jsx';
import { Hi } from '../lib/search.jsx';
import {
  CopyOutlined, ExpandOutlined, ExportOutlined, EyeInvisibleOutlined, EyeOutlined,
  FileSearchOutlined, FolderOpenOutlined, MoreOutlined, QuestionCircleOutlined,
  ReloadOutlined, ShrinkOutlined,
} from '@ant-design/icons';
import PopupHeader from '../components/PopupHeader.jsx';
import { isComposing } from '../lib/popupWindow.js';

document.title = '日迹 · 文件搜索';

const LAST_KEY = 'vigil_fq_last';
const allowedPathsCache = new Set();

async function fetchJson(path, opts) {
  const res = await fetch(path, opts);
  if (!res.ok) {
    const d = await res.json().catch(() => ({}));
    throw new Error(d.error || `HTTP ${res.status}`);
  }
  return res.json();
}

function closeWin() {
  if (window.pywebview?.api?.close_search) window.pywebview.api.close_search();
  else window.close();
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch { /* WebView2 权限缺省时走 execCommand 兜底 */ }
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}

/* 唤起主窗口并跳路由（桌面端桥；浏览器模式返回 false 由调用方降级提示） */
async function navToMain(hash) {
  const apiObj = window.pywebview?.api;
  if (!apiObj?.nav_main) return false;
  try {
    const r = await apiObj.nav_main(hash);
    return !!(r && r.ok);
  } catch {
    return false;
  }
}

async function ensurePathAllowed(filePath, signal) {
  if (!filePath || allowedPathsCache.has(filePath)) return true;
  const res = await fetch('/api/paths/allow', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ path: filePath }),
    signal,
  });
  if (res.ok) {
    allowedPathsCache.add(filePath);
    return true;
  }
  const d = await res.json().catch(() => ({}));
  throw new Error(d.error || `无法放行预览路径（HTTP ${res.status}）`);
}

async function openHit(hit) {
  try {
    await fetchJson('/api/files/open', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: hit.path }),
    });
    closeWin();
  } catch (e) {
    window.alert(e.message || '打开失败');
  }
}

async function revealHit(hit) {
  try {
    await fetchJson('/api/files/reveal', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: hit.path }),
    });
  } catch { /* 定位失败也别卡住关窗 */ }
  closeWin();
}

/* 「发去工具」：先登记单文件读放行（目标页的媒体流按路径回显），再唤起主窗带 ?in= */
async function sendToTools(base, hit) {
  try {
    await ensurePathAllowed(hit.path);
  } catch { /* 登记失败也让主窗试一次 */ }
  const ok = await navToMain(`${base}?in=${encodeURIComponent(hit.path)}`);
  if (ok) closeWin();
  else window.alert('「发去工具」需在桌面端运行');
}

const SYNTAX_ROWS = [
  { key: 'name', label: '名称', chips: ['报告', 'xmbg'], note: '文件名 / 拼音首字母' },
  { key: 'ext', label: '类型', chips: ['ext:pdf', 'ext:png,jpg'], note: '逗号分隔多个' },
  { key: 'size', label: '大小', chips: ['size:>10M', 'size:<500K'], note: '> < >= <= · K/M/G/T' },
  { key: 'mtime', label: '时间', chips: ['mtime:>2026-01-01', 'mtime:<2025-06-01'], note: '日期 YYYY-MM-DD' },
  { key: 'path', label: '路径', chips: ['path:下载'], note: '路径里包含' },
  { key: 'content', label: '正文', chips: ['内容:预算'], note: '文本 / 代码正文（content: 同义）' },
  { key: 'mix', label: '组合', chips: ['ext:pdf 内容:预算 size:>1M'], note: '空格分隔，同时满足' },
];

const pad2 = (n) => String(n).padStart(2, '0');
const isoDaysAgo = (days) => {
  const d = new Date();
  d.setDate(d.getDate() - days);
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
};

class SearchPreviewBoundary extends React.Component {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    return this.state.failed
      ? <div className="pv-empty">无法预览此文件，可点右上角「打开」用默认程序查看</div>
      : this.props.children;
  }
}

/** 右侧实时文件预览面板：点击即刻预览，方向键快速切换时做轻量防抖，自动放行读取权限。 */
function SearchPreviewPane({
  file, instant, expanded, onToggleExpand, onOpen, onReveal, onCopyPath, onMore,
}) {
  const [readyPath, setReadyPath] = useState('');
  const [allowErr, setAllowErr] = useState('');
  const [rev, setRev] = useState(0);

  useEffect(() => {
    if (!file) {
      setReadyPath('');
      setAllowErr('');
      return undefined;
    }
    if (file.is_dir || file.kind === 'dir') {
      setReadyPath(file.path);
      setAllowErr('');
      return undefined;
    }
    let alive = true;
    const controller = new AbortController();
    setAllowErr('');
    const delay = instant ? 0 : 110;
    const timer = setTimeout(async () => {
      try {
        await ensurePathAllowed(file.path, controller.signal);
        if (alive) setReadyPath(file.path);
      } catch (e) {
        if (alive && !controller.signal.aborted) {
          setAllowErr(e.message || '该文件暂时无法预览');
          setReadyPath('');
        }
      }
    }, delay);
    return () => {
      alive = false;
      clearTimeout(timer);
      controller.abort();
    };
  }, [file?.path, file?.is_dir, file?.kind, instant, rev]);

  if (!file) {
    return (
      <aside className="fq-preview is-empty" aria-label="文件预览">
        <div className="fq-pv-placeholder">
          <EyeOutlined />
          <strong>点击左侧文件即可预览</strong>
          <span>支持图片、PDF、Word / Excel / PPT、代码文本、音视频与压缩包</span>
        </div>
      </aside>
    );
  }

  const ext = String(file.ext || '').replace(/^\./, '').toLowerCase();
  const [icon, tone] = fmIcon(file.kind, ext);
  const metaBits = [
    fmKindLabel(file.kind, ext),
    !file.is_dir && file.size != null ? fmtBytes(file.size) : null,
    file.mtime != null ? fmtStamp(file.mtime) : null,
  ].filter(Boolean).join(' · ');
  const isReady = readyPath === file.path;

  return (
    <aside className="fq-preview" aria-label={`预览 ${file.name}`}>
      <header className="fq-pv-head">
        <span className={`fq-pv-ico fq-t-${tone}`}>{icon}</span>
        <div className="fq-pv-meta">
          <strong title={file.path}>{file.name}</strong>
          <small title={file.path}>{metaBits || file.path}</small>
        </div>
        <div className="fq-pv-acts">
          <Tooltip title="用默认程序打开（Enter）">
            <button type="button" className="fq-pv-btn primary" onClick={() => onOpen(file)}>
              <ExportOutlined /><span>打开</span>
            </button>
          </Tooltip>
          <Tooltip title="在资源管理器中显示（Ctrl+Enter）">
            <button type="button" className="fq-pv-btn" onClick={() => onReveal(file)}>
              <FolderOpenOutlined /><span>定位</span>
            </button>
          </Tooltip>
          <Tooltip title="复制完整路径（Ctrl+C）">
            <button type="button" className="fq-pv-btn icon-only" onClick={() => onCopyPath(file)} aria-label="复制路径">
              <CopyOutlined />
            </button>
          </Tooltip>
          <Tooltip title="刷新预览">
            <button
              type="button"
              className="fq-pv-btn icon-only"
              onClick={() => { allowedPathsCache.delete(file.path); setRev((n) => n + 1); }}
              aria-label="刷新预览"
            >
              <ReloadOutlined />
            </button>
          </Tooltip>
          <Tooltip title={expanded ? '还原双栏布局（Esc）' : '全宽预览此文件'}>
            <button
              type="button"
              className={`fq-pv-btn icon-only${expanded ? ' on' : ''}`}
              onClick={onToggleExpand}
              aria-label={expanded ? '还原双栏' : '全宽预览'}
            >
              {expanded ? <ShrinkOutlined /> : <ExpandOutlined />}
            </button>
          </Tooltip>
          <Tooltip title="更多操作与发去工具（Tab）">
            <button type="button" className="fq-pv-btn icon-only" onClick={() => onMore(file)} aria-label="更多操作">
              <MoreOutlined />
            </button>
          </Tooltip>
        </div>
      </header>

      <div className="fq-pv-path" title={file.path}>
        <span>{file.path}</span>
      </div>

      <div className="fq-pv-stage pv-frame">
        {allowErr ? (
          <div className="pv-empty">
            <span>{allowErr}</span>
            <button type="button" onClick={() => onOpen(file)}>用默认程序打开</button>
          </div>
        ) : !isReady ? (
          <div className="pv-empty"><Spin size="small" /> 准备预览…</div>
        ) : (
          <SearchPreviewBoundary key={`${file.path}|${rev}`}>
            <FmPreview key={`${file.path}|${rev}`} file={file} />
          </SearchPreviewBoundary>
        )}
      </div>
    </aside>
  );
}

function SearchQuick() {
  const [q, setQ] = useState('');
  const [items, setItems] = useState([]);
  const [recents, setRecents] = useState([]);
  const [sel, setSel] = useState(0);
  const [instantPv, setInstantPv] = useState(true);
  const [showPreview, setShowPreview] = useState(true);
  const [previewExpanded, setPreviewExpanded] = useState(false);
  const [total, setTotal] = useState(0);
  const [indexed, setIndexed] = useState(null);
  const [count, setCount] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [lastQuery, setLastQuery] = useState(() => {
    try { return localStorage.getItem(LAST_KEY) || ''; } catch { return ''; }
  });
  const [acts, setActs] = useState(null);
  const [actSel, setActSel] = useState(0);
  const [flash, setFlash] = useState('');
  const inputRef = useRef(null);
  const listRef = useRef(null);
  const [guide, setGuide] = useState(false);
  const flashTimer = useRef(null);

  const searching = q.trim().length > 0;
  const list = searching ? items : recents;
  const selected = list[sel] || null;
  const nameTokens = useMemo(() => nameTokensOf(q), [q]);
  const quickFilters = [
    ['文档', 'ext:docx,xlsx,pptx'],
    ['图片', 'ext:png,jpg'],
    ['今天', `mtime:>${isoDaysAgo(0)}`],
    ['近 7 天', `mtime:>${isoDaysAgo(6)}`],
    ['大文件', 'size:>100M'],
  ];
  const tokens = q.trim().split(/\s+/).filter(Boolean);

  const focusInput = useCallback(() => inputRef.current?.focus(), []);

  const toggleFilter = chip => {
    const prefix = chip.split(':')[0] + ':';
    const remaining = tokens.filter(token => !quickFilters.some(([, preset]) =>
      token === preset && preset.startsWith(prefix)));
    if (!tokens.includes(chip)) remaining.push(chip);
    setQ(remaining.join(' '));
    focusInput();
  };

  const fillQuery = useCallback((text) => {
    setQ(prev => {
      const existing = prev.trim();
      if (!existing) return text;
      if (existing.split(/\s+/).includes(text)) return existing;
      return `${existing} ${text}`;
    });
    setGuide(false);
    focusInput();
  }, [focusInput]);

  const showFlash = useCallback((msg) => {
    setFlash(msg);
    if (flashTimer.current) clearTimeout(flashTimer.current);
    flashTimer.current = setTimeout(() => setFlash(''), 1500);
  }, []);

  const loadRecents = useCallback(() => {
    fetchJson('/api/files/recent')
      .then((d) => setRecents(d.results || []))
      .catch(() => { /* 空态少一块而已，不打扰 */ });
  }, []);

  const loadStatus = useCallback(() => {
    fetchJson('/api/files/index/status')
      .then((d) => {
        setIndexed((d.count || 0) > 0);
        setCount(d.count || 0);
      })
      .catch(() => setIndexed(null));
  }, []);

  useEffect(() => {
    focusInput();
    loadRecents();
    loadStatus();
    const onReshow = () => {
      setQ('');
      setGuide(false);
      setPreviewExpanded(false);
      setInstantPv(true);
      setFlash('');
      if (listRef.current) listRef.current.scrollTop = 0;
      setItems([]);
      setSel(0);
      setError('');
      setActs(null);
      loadRecents();
      loadStatus();
      try { setLastQuery(localStorage.getItem(LAST_KEY) || ''); } catch { /* 无所谓 */ }
      focusInput();
    };
    window.addEventListener('vigil-reshow', onReshow);
    return () => window.removeEventListener('vigil-reshow', onReshow);
  }, [focusInput, loadRecents, loadStatus]);

  useEffect(() => {
    const key = q.trim();
    setItems([]);
    setSel(0);
    setInstantPv(false);
    setTotal(0);
    setError('');
    setLoading(!!key);
    if (!key) return;
    const controller = new AbortController();
    const { signal } = controller;
    const timer = setTimeout(async () => {
      try {
        const data = await fetchJson(`/api/files/search?q=${encodeURIComponent(key)}&limit=100`, { signal });
        if (signal.aborted) return;
        setItems(data.results || []);
        setTotal(data.total || 0);
        setLastQuery(key);
        try { localStorage.setItem(LAST_KEY, key); } catch { /* 本地存储不可用 */ }
      } catch (e) {
        if (!signal.aborted) setError(e.message || '搜索失败');
      } finally {
        if (!signal.aborted) setLoading(false);
      }
    }, 150);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [q]);

  useEffect(() => () => clearTimeout(flashTimer.current), []);

  useEffect(() => {
    listRef.current?.querySelector('.fq-row.on')?.scrollIntoView({ block: 'nearest' });
  }, [sel, list]);

  useEffect(() => {
    if (acts) document.querySelector('.fq-act-row.on')?.scrollIntoView({ block: 'nearest' });
  }, [actSel, acts]);

  const actionsFor = (hit) => {
    if (!hit) return [];
    const rows = [
      { key: 'open', label: '打开', hint: 'Enter', run: () => openHit(hit) },
      { key: 'reveal', label: '在资源管理器中显示', hint: 'Ctrl+Enter', run: () => revealHit(hit) },
      { key: 'copy-path', label: '复制路径', hint: 'Ctrl+C', run: async () => {
        showFlash((await copyText(hit.path)) ? '已复制路径' : '复制失败');
        setActs(null);
        focusInput();
      } },
      { key: 'copy-name', label: '复制文件名', run: async () => {
        showFlash((await copyText(hit.name)) ? '已复制文件名' : '复制失败');
        setActs(null);
        focusInput();
      } },
    ];
    if (!hit.is_dir) {
      if (hit.kind === 'image') {
        rows.push({ key: 'to-images', label: '发去图片处理', run: () => sendToTools('#/images', hit) });
        rows.push({ key: 'to-qr', label: '发去二维码识别', run: () => sendToTools('#/qr', hit) });
      }
      if (hit.kind === 'audio') {
        rows.push({ key: 'to-audio', label: '发去音频处理', run: () => sendToTools('#/audio', hit) });
      }
      if (hit.kind === 'video') {
        rows.push({ key: 'to-video', label: '发去视频处理', run: () => sendToTools('#/videos', hit) });
      }
      if (hit.kind === 'pdf') {
        rows.push({ key: 'to-pdf', label: '发去 PDF 工具', run: () => sendToTools('#/pdftools', hit) });
      }
      rows.push({ key: 'to-compare', label: '发去内容对比', run: () => sendToTools('#/compare', hit) });
    }
    return rows;
  };

  const openActs = useCallback((hit) => {
    setActs(hit);
    setActSel(0);
    inputRef.current?.blur();
  }, []);

  const closeActs = useCallback(() => {
    setActs(null);
    focusInput();
  }, [focusInput]);

  const goIndex = async () => {
    const ok = await navToMain('#/files');
    if (!ok) window.alert('请在桌面端使用，或直接打开「文件管理」页');
    else closeWin();
  };

  const onKey = (e) => {
    if (isComposing(e) || e.defaultPrevented) return;
    // 焦点在预览区自带输入框（文本搜索、PDF 页码、压缩包筛选）时不劫持输入按键
    const inPreviewInput = e.target.closest?.('.fq-preview input, .fq-preview textarea, .fq-preview select, .fq-preview [contenteditable="true"]');
    if (inPreviewInput) {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.target.blur?.();
        focusInput();
      }
      return;
    }
    if (!acts && e.key === 'Escape' && previewExpanded) {
      e.preventDefault();
      setPreviewExpanded(false);
      focusInput();
      return;
    }
    if (!acts && e.key === 'Escape' && guide) {
      e.preventDefault();
      setGuide(false);
      focusInput();
      return;
    }
    if (!acts && e.ctrlKey && e.key.toLowerCase() === 'f') {
      e.preventDefault();
      inputRef.current?.select();
      return;
    }
    if (!acts && e.target.closest?.('button') && ['Enter', 'Tab', ' '].includes(e.key)) return;
    if (e.key === 'Enter' && e.repeat) { e.preventDefault(); return; }
    if (acts) {
      const rows = actionsFor(acts);
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        setActSel((i) => (i + 1) % rows.length);
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        setActSel((i) => (i - 1 + rows.length) % rows.length);
      } else if (e.key === 'Enter') {
        e.preventDefault();
        rows[actSel]?.run();
      } else if (e.key === 'Escape' || e.key === 'Tab') {
        e.preventDefault();
        closeActs();
      }
      return;
    }
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (list.length) {
        setInstantPv(false);
        setSel((i) => (i + 1) % list.length);
      }
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (!searching && sel === 0) {
        let last = '';
        try { last = localStorage.getItem(LAST_KEY) || ''; } catch { /* ignore */ }
        if (last) { setQ(last); return; }
      }
      if (list.length) {
        setInstantPv(false);
        setSel((i) => (i - 1 + list.length) % list.length);
      }
    } else if (e.key === 'Enter') {
      e.preventDefault();
      const hit = list[sel];
      if (!hit) return;
      if (e.ctrlKey) revealHit(hit);
      else openHit(hit);
    } else if ((e.key === 'Tab' && !e.shiftKey && list[sel])
      || (e.key === 'ArrowRight' && !q && list[sel] && !e.target.closest?.('.fq-preview'))) {
      e.preventDefault();
      if (list[sel]) openActs(list[sel]);
    } else if ((e.ctrlKey || e.metaKey) && (e.key === 'c' || e.key === 'C')) {
      if (e.target.selectionStart !== e.target.selectionEnd || window.getSelection()?.toString()) return;
      const hit = list[sel];
      if (hit) {
        e.preventDefault();
        copyText(hit.path).then((ok) => showFlash(ok ? '已复制路径' : '复制失败'));
      }
    } else if (e.key === 'Escape') {
      e.preventDefault();
      if (q) { setQ(''); setSel(0); }
      else closeWin();
    }
  };

  useEffect(() => {
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  });

  const renderRow = (hit, i) => {
    const [icon, tone] = fmIcon(hit.kind, hit.ext || '');
    return (
      <div
        key={hit.path}
        className={`fq-row${i === sel ? ' on' : ''}`}
        title={`${hit.name}\n${hit.path}`}
        onClick={() => {
          setInstantPv(true);
          setSel(i);
          if (!showPreview) setShowPreview(true);
          focusInput();
        }}
        onDoubleClick={() => openHit(hit)}
        onContextMenu={(e) => { e.preventDefault(); setInstantPv(true); setSel(i); openActs(hit); }}
      >
        <span className={`fq-ico fq-t-${tone}`}>{icon}</span>
        <span className="fq-body">
          <span className="fq-name">
            <Hi text={hit.name} q={searching ? nameTokens : ''} />
            {searching && hit.match === 'pinyin' ? (
              <span className="fq-badge" title="拼音命中">拼</span>
            ) : null}
            {searching && hit.match === 'content' ? (
              <span className="fq-badge" title="正文命中">文</span>
            ) : null}
          </span>
          <span className="fq-dir">
            {tailPath(hit.dir || hit.path?.slice(0, -hit.name.length) || '')}
            {!hit.is_dir && hit.size != null ? ` · ${fmtBytes(hit.size)}` : ''}
          </span>
        </span>
        <span className="fq-actions">
          <button
            type="button"
            aria-label={`${hit.name} 的更多操作`}
            title="更多操作 · Tab"
            onClick={(event) => { event.stopPropagation(); setInstantPv(true); setSel(i); openActs(hit); }}
          >
            <MoreOutlined />
          </button>
        </span>
      </div>
    );
  };

  const footLeft = () => {
    if (flash) return <span className="fq-flash">{flash}</span>;
    if (error) return <span className="fq-err">{error}</span>;
    if (searching) {
      if (loading) return '搜索中…';
      if (total > items.length) return `共 ${total} 条，显示前 ${items.length}`;
      return `${items.length} 条结果`;
    }
    return recents.length ? `最近打开 ${recents.length} 项` : '空格组合多个条件';
  };

  const handleCopyPath = async (hit) => {
    showFlash((await copyText(hit.path)) ? '已复制路径' : '复制失败');
  };

  return (
    <div className="fq-shell">
      <PopupHeader feature="search" title="文件搜索" icon={<FileSearchOutlined />}
        detail={count ? `已索引 ${count.toLocaleString()} 项` : '本地文件'} onClose={closeWin}>
        <Tooltip title={showPreview ? '隐藏右侧预览面板' : '显示右侧预览面板'}>
          <button
            className="popup-tool"
            type="button"
            aria-pressed={showPreview}
            onClick={() => {
              setShowPreview((v) => {
                if (v) setPreviewExpanded(false);
                return !v;
              });
            }}
          >
            {showPreview ? <EyeOutlined /> : <EyeInvisibleOutlined />}预览
          </button>
        </Tooltip>
        <button className="popup-tool" type="button" aria-expanded={guide}
          onClick={() => { setGuide(value => !value); listRef.current?.scrollTo(0, 0); }}>
          <QuestionCircleOutlined />搜索语法
        </button>
      </PopupHeader>

      <div className="fq-head">
        <SearchInput
          ref={inputRef}
          className="fq-input"
          value={q}
          spellCheck={false}
          aria-label="搜索文件"
          placeholder="输入文件名、拼音首字母或内容关键词… 点击文件即可在右侧实时预览"
          onChange={(e) => setQ(e.target.value)}
        />
      </div>

      <div className="fq-chips" role="group" aria-label="快速筛选">
        {quickFilters.map(([label, chip]) => (
          <button type="button" key={chip} className="fq-chip" title={chip}
            aria-pressed={tokens.includes(chip)}
            onClick={() => toggleFilter(chip)}>{label}</button>
        ))}
      </div>

      <div className={`fq-workspace${showPreview ? ' has-preview' : ''}${previewExpanded ? ' is-pv-wide' : ''}`}>
        <div className="fq-list" ref={listRef}>
          {guide && (
            <div className="fq-guide">
              {SYNTAX_ROWS.map((row) => (
                <div className="fq-guide-row" key={row.key}>
                  <span className="fq-guide-label">{row.label}</span>
                  <span className="fq-guide-chips">
                    {row.chips.map((chip) => (
                      <button
                        type="button"
                        key={chip}
                        className="fq-chip"
                        onClick={() => fillQuery(chip)}
                      >
                        {chip}
                      </button>
                    ))}
                  </span>
                  <span className="fq-guide-note">{row.note}</span>
                </div>
              ))}
            </div>
          )}
          {searching ? (
            <>
              {error ? <div className="fq-msg">{error}</div> : null}
              {indexed === false && !loading && !error && !items.length &&
                <div className="fq-notice"><button type="button" onClick={goIndex}>去建立索引</button></div>}
              {!error && !loading && items.length === 0 ? (
                <div className="fq-msg">
                  {indexed === false
                    ? '建立索引后即可搜索文件'
                    : '没有匹配结果'}
                </div>
              ) : null}
              {items.map(renderRow)}
            </>
          ) : (
            <div className="fq-empty">
              {indexed === false ? (
                <div className="fq-notice">
                  <span>还没有建立索引：全盘或自选目录建立后即可秒搜</span>
                  <button type="button" onClick={goIndex}>去建立索引</button>
                </div>
              ) : null}
              {lastQuery ? (
                <div className="fq-last">
                  <span className="fq-last-label">上次搜索</span>
                  <button type="button" className="fq-chip"
                          onClick={() => { setQ(lastQuery); focusInput(); }}>
                    {lastQuery}
                  </button>
                </div>
              ) : null}

              {!recents.length && indexed && !guide && (
                <div className="fq-msg">输入关键词开始搜索，或选择上方筛选条件</div>
              )}
              {recents.length ? (
                <>
                  <div className="fq-sec">最近打开</div>
                  {recents.map(renderRow)}
                </>
              ) : null}
            </div>
          )}
        </div>

        {showPreview && (
          <SearchPreviewPane
            file={selected}
            instant={instantPv}
            expanded={previewExpanded}
            onToggleExpand={() => setPreviewExpanded((v) => !v)}
            onOpen={openHit}
            onReveal={revealHit}
            onCopyPath={handleCopyPath}
            onMore={openActs}
          />
        )}
      </div>

      <footer className="fq-foot">
        <span className="fq-foot-left">{footLeft()}</span>
        <span className="fq-spacer" />
        <span className="fq-keys">
          <kbd className="fq-kbd">点击 / ↑↓</kbd> 预览
          <kbd className="fq-kbd">Enter</kbd> 打开
          <kbd className="fq-kbd">Tab</kbd> 操作
          <kbd className="fq-kbd">Esc</kbd> {previewExpanded ? '还原' : guide ? '收起' : q ? '清空' : '关闭'}
        </span>
      </footer>

      {acts ? (
        <div
          className="fq-acts-mask"
          onMouseDown={(e) => { if (e.target === e.currentTarget) closeActs(); }}
        >
          <div className="fq-acts">
            <div className="fq-acts-title" title={acts.path}>{acts.name}</div>
            {actionsFor(acts).map((row, i) => (
              <button
                type="button"
                key={row.key}
                className={`fq-act-row${i === actSel ? ' on' : ''}`}
                onMouseMove={() => setActSel(i)}
                onClick={() => row.run()}
              >
                <span>{row.label}</span>
                {row.hint ? <kbd className="fq-kbd">{row.hint}</kbd> : null}
              </button>
            ))}
            <div className="fq-acts-foot">↑↓ 选择 · Enter 执行 · Esc 返回</div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

createRoot(document.getElementById('root')).render(
  <ThemeRoot>
    <SearchQuick />
  </ThemeRoot>,
);
