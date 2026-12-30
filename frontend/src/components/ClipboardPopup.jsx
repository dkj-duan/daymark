import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Dropdown, Empty, Input, Modal, Space, Tag, Tooltip } from 'antd';
import ClipboardImagePreview from './ClipboardImagePreview.jsx';
import PopupHeader from './PopupHeader.jsx';
import SearchInput from './SearchInput.jsx';
import {
  CheckOutlined, CheckSquareOutlined, CopyOutlined, DownOutlined, EyeInvisibleOutlined,
  EyeOutlined, FileOutlined, FileTextOutlined, FormOutlined, InboxOutlined, PictureOutlined,
  PushpinFilled, PushpinOutlined, SnippetsOutlined, UpOutlined, VideoCameraOutlined,
} from '@ant-design/icons';
import { useInfiniteScroll } from '../hooks/index.js';
import { emitDomainChange } from '../lib/bus.js';
import {
  detectSecret, extractTemplateVars, loadClipTemplates, maskSecretText, renderTemplateVars,
} from '../features/clipboard/clipUtils.js';

const KIND_LABEL = { text: '文本', image: '图片', files: '文件', video: '视频' };
const CACHE_KEY = 'vigil_cb_cache_v1';

/* 首屏取 30 条：SQLite + 桥序列化更快，滚到底部自动无缝续拉 */
const PAGE = 30;

const KIND_FILTERS = [
  { value: '', label: '全部' },
  { value: 'text', label: '文本' },
  { value: 'image', label: '图片' },
  { value: 'files', label: '文件' },
  { value: 'video', label: '视频' },
];

function readCache() {
  try {
    const raw = localStorage.getItem(CACHE_KEY);
    if (!raw) return null;
    const arr = JSON.parse(raw);
    return Array.isArray(arr) ? arr : null;
  } catch { return null; }
}

function writeCache(list) {
  try {
    // 仅缓存首屏轻量字段，避免大文本占满 localStorage
    const slim = (list || []).slice(0, 24).map((it) => ({
      id: it.id,
      kind: it.kind,
      file: it.file || '',
      pinned: !!it.pinned,
      created_at: it.created_at || 0,
      text_preview: String(it.text_preview || '').slice(0, 220),
      content: it.file ? '' : String(it.content || '').slice(0, 220),
    }));
    localStorage.setItem(CACHE_KEY, JSON.stringify(slim));
  } catch { /* ignore */ }
}

function timeText(ms) {
  const d = new Date(ms || 0);
  const now = new Date();
  const p = (n) => String(n).padStart(2, '0');
  const hm = `${p(d.getHours())}:${p(d.getMinutes())}`;
  if (d.toDateString() === now.toDateString()) return `今天 ${hm}`;
  const y = new Date(now);
  y.setDate(now.getDate() - 1);
  if (d.toDateString() === y.toDateString()) return `昨天 ${hm}`;
  return `${d.getMonth() + 1}-${d.getDate()} ${hm}`;
}

function closeWin() {
  if (window.pywebview?.api?.close_clipboard) {
    window.pywebview.api.close_clipboard();
  } else {
    window.close();
  }
}

async function loadItems(q, kind, page) {
  const offset = (page - 1) * PAGE;
  if (window.pywebview?.api?.list_clipboard) {
    const r = await window.pywebview.api.list_clipboard(q || '', kind || '', PAGE, offset);
    return (r && r.items) || [];
  }
  const params = new URLSearchParams({ page: String(page), page_size: String(PAGE) });
  if (q) params.set('q', q);
  if (kind) params.set('kind', kind);
  const res = await fetch(`/api/clipboard/list?${params.toString()}`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return (await res.json()).items || [];
}

async function copyBack(id) {
  if (window.pywebview?.api?.copy_clipboard_item) {
    const r = await window.pywebview.api.copy_clipboard_item(id);
    if (!r || !r.ok) throw new Error((r && r.error) || '复制失败');
    return;
  }
  const res = await fetch(`/api/clipboard/${id}/copy`, { method: 'POST' });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(data.error || `HTTP ${res.status}`);
  }
}

async function mergeItems(ids, saveAsNote) {
  const bridge = window.pywebview?.api;
  if (bridge?.merge_clipboard) {
    const reply = await bridge.merge_clipboard(ids, saveAsNote);
    if (!reply?.ok) throw new Error(reply?.error || '合并失败');
    if (saveAsNote) emitDomainChange('note');
    return reply;
  }
  const action = saveAsNote ? 'merge-note' : 'merge';
  const response = await fetch(`/api/clipboard/${action}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ids }),
  });
  const reply = await response.json();
  if (!response.ok || !reply.ok) throw new Error(reply.error || '合并失败');
  if (saveAsNote) emitDomainChange('note');
  return reply;
}

async function pinItem(id, pinned) {
  const bridge = window.pywebview?.api;
  if (bridge?.pin_clipboard_item) {
    const reply = await bridge.pin_clipboard_item(id, pinned);
    if (!reply?.ok) throw new Error(reply?.error || '置顶失败');
    emitDomainChange('clipboard', { id, action: 'pin' });
    return reply;
  }
  const res = await fetch(`/api/clipboard/${id}/pin`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(pinned == null ? {} : { pinned }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok || !data.ok) throw new Error(data.error || '置顶失败');
  emitDomainChange('clipboard', { id, action: 'pin' });
  return data;
}

function HighlightSnippet({ text, query }) {
  const str = String(text || '');
  const kw = String(query || '').trim();
  if (!kw) return str;
  const parts = kw.split(/\s+/).filter(Boolean).slice(0, 4);
  if (!parts.length) return str;
  const escaped = parts.map((p) => p.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|');
  try {
    const re = new RegExp(`(${escaped})`, 'ig');
    return str.split(re).map((seg, i) => (
      i % 2 === 1 ? <mark key={i} className="cb-hl">{seg}</mark> : seg
    ));
  } catch {
    return str;
  }
}

function ClipboardSkeleton() {
  return (
    <div className="cb-skel" aria-label="加载剪贴板历史">
      {[0, 1, 2, 3, 4].map((i) => (
        <div key={i} className="cb-skel-card">
          <span className="cb-skel-ico" />
          <span className="cb-skel-lines">
            <i className="t" style={{ width: `${54 + (i * 11) % 36}%` }} />
            <i className="s" style={{ width: `${30 + (i * 9) % 22}%` }} />
          </span>
        </div>
      ))}
    </div>
  );
}

/** 全局热键呼出的剪贴板历史小窗：SWR 秒开 + 零闪烁复用 + 紧凑横向图文卡片 + Alt+1..9 极速粘贴 */
export default function ClipboardPopup() {
  const { message } = AntApp.useApp();
  const [q, setQ] = useState('');
  const [kind, setKind] = useState('');
  const [items, setItems] = useState(readCache);
  const [refreshing, setRefreshing] = useState(false);
  const [copiedId, setCopiedId] = useState(null);
  const [sel, setSel] = useState(() => (readCache()?.length ? 0 : -1));
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [multi, setMulti] = useState(false);
  const [checked, setChecked] = useState([]);
  const [previewId, setPreviewId] = useState(null);
  const [merging, setMerging] = useState(false);
  const [savedUid, setSavedUid] = useState(null);
  const [revealedIds, setRevealedIds] = useState(() => new Set());
  const [tplOpen, setTplOpen] = useState(false);
  const [templates, setTemplates] = useState(loadClipTemplates);
  const [tplFill, setTplFill] = useState(null); // { tpl, vars, values }
  const inputRef = useRef(null);
  const listRef = useRef(null);
  const pageRef = useRef(1);
  const reqRef = useRef(0);
  const busyRef = useRef(false);
  const shownRef = useRef(0);
  const qRef = useRef('');
  const kindRef = useRef('');
  qRef.current = q;
  kindRef.current = kind;

  /* 静默刷新：绝不 setItems(null) 清空列表闪白；只有耗时 >150ms 才亮起 2px 顶部细流光条 */
  const load = useCallback(async (kw, k) => {
    const rid = ++reqRef.current;
    pageRef.current = 1;
    setLoadingMore(false);
    const slowTimer = setTimeout(() => {
      if (rid === reqRef.current) setRefreshing(true);
    }, 150);
    try {
      const list = await loadItems(kw, k, 1);
      if (rid !== reqRef.current) return;
      setItems(list);
      setSel(list.length ? 0 : -1);
      setHasMore(list.length === PAGE);
      if (!kw && !k) writeCache(list);
    } catch (e) {
      if (rid !== reqRef.current) return;
      setItems((prev) => prev || []);
      setHasMore(false);
      message.error(e.message || '读取剪贴板历史失败');
    } finally {
      clearTimeout(slowTimer);
      if (rid === reqRef.current) setRefreshing(false);
    }
  }, [message]);

  /* 空查询/切分类 0ms 立即拉取；输入搜索词 110ms 防抖避免逐字卡顿 */
  useEffect(() => {
    const kw = q.trim();
    const delay = kw ? 110 : 0;
    const t = setTimeout(() => load(kw, kind), delay);
    return () => clearTimeout(t);
  }, [q, kind, load]);

  useEffect(() => {
    const onReshow = () => {
      shownRef.current += 1;
      setCopiedId(null);
      setMulti(false);
      setChecked([]);
      setPreviewId(null);
      setSavedUid(null);
      setRevealedIds(new Set());
      setTplOpen(false);
      setTplFill(null);
      setTemplates(loadClipTemplates());
      const hadQ = !!qRef.current;
      const hadKind = !!kindRef.current;
      setQ('');
      setKind('');
      if (listRef.current) listRef.current.scrollTop = 0;
      if (!hadQ && !hadKind) load('', '');
      inputRef.current?.focus();
    };
    window.addEventListener('vigil-reshow', onReshow);
    return () => window.removeEventListener('vigil-reshow', onReshow);
  }, [load]);

  const loadMore = useCallback(async () => {
    const rid = ++reqRef.current;
    const page = pageRef.current + 1;
    setLoadingMore(true);
    try {
      const list = await loadItems(q.trim(), kind, page);
      if (rid !== reqRef.current) return;
      pageRef.current = page;
      setItems((prev) => [...(prev || []), ...list]);
      setHasMore(list.length === PAGE);
    } catch (e) {
      if (rid === reqRef.current) message.error(e.message || '加载更多失败');
    } finally {
      if (rid === reqRef.current) setLoadingMore(false);
    }
  }, [q, kind, message]);

  useInfiniteScroll(listRef, { onLoadMore: loadMore, hasMore, loading: loadingMore });

  useEffect(() => {
    let timer;
    const dismissWhenBlurred = () => {
      if (multi || checked.length || busyRef.current || previewId != null || tplOpen || !!tplFill) return;
      if (!window.pywebview?.api?.close_clipboard) return;
      clearTimeout(timer);
      timer = window.setTimeout(() => {
        if (!document.hasFocus() && !busyRef.current) closeWin();
      }, 80);
    };
    window.addEventListener('blur', dismissWhenBlurred);
    return () => {
      clearTimeout(timer);
      window.removeEventListener('blur', dismissWhenBlurred);
    };
  }, [checked.length, multi, previewId, tplOpen, tplFill]);

  useEffect(() => {
    const focus = () => inputRef.current?.focus?.();
    const onReady = () => setTimeout(focus, 40);
    window.addEventListener('pywebviewready', onReady);
    const onFocus = () => setTimeout(focus, 20);
    window.addEventListener('focus', onFocus);
    const t = setTimeout(focus, 140);
    return () => {
      window.removeEventListener('pywebviewready', onReady);
      window.removeEventListener('focus', onFocus);
      clearTimeout(t);
    };
  }, []);

  const onPick = useCallback(async (it) => {
    if (!it || busyRef.current) return;
    busyRef.current = true;
    const shown = shownRef.current;
    setCopiedId(it.id);
    try {
      await copyBack(it.id);
      if (shown !== shownRef.current) return;
      closeWin();
      setCopiedId(null);
    } catch (e) {
      message.error(e.message || '复制失败');
      setCopiedId(null);
    } finally {
      busyRef.current = false;
    }
  }, [message]);

  const toggleChecked = useCallback((id) => {
    setMulti(true);
    setSavedUid(null);
    setChecked((old) => (old.includes(id) ? old.filter((value) => value !== id) : [...old, id]));
  }, []);

  const onMerge = useCallback(async (saveAsNote) => {
    if (!checked.length || busyRef.current) return;
    busyRef.current = true;
    const shown = shownRef.current;
    setMerging(true);
    try {
      const reply = await mergeItems(checked, saveAsNote);
      if (shown !== shownRef.current) return;
      if (saveAsNote) {
        setSavedUid(reply.uid);
        setChecked([]);
        message.success('已存为一条笔记');
      } else {
        setChecked([]);
        setMulti(false);
        if (!reply.dismissed) message.success('已合并复制');
      }
    } catch (e) {
      message.error(e.message || '合并失败');
    } finally {
      busyRef.current = false;
      setMerging(false);
    }
  }, [checked, message]);

  const collect = async (ids) => {
    if (!ids.length || busyRef.current) return;
    busyRef.current = true;
    setMerging(true);
    try {
      const bridge = window.pywebview?.api;
      const reply = bridge?.capture_clipboard_inbox
        ? await bridge.capture_clipboard_inbox(ids)
        : await fetch('/api/inbox', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ source: 'clipboard', ids }),
        }).then(async (response) => ({ ...await response.json(), ok: response.ok }));
      if (!reply?.ok) throw new Error(reply?.error || '存入收件箱失败');
      message.success('已存入收件箱');
    } catch (error) { message.error(error.message); }
    finally { busyRef.current = false; setMerging(false); }
  };

  const togglePin = async (it) => {
    if (busyRef.current) return;
    busyRef.current = true;
    try {
      const reply = await pinItem(it.id, !it.pinned);
      message.success(reply.pinned ? '已置顶' : '已取消置顶');
      await load(q.trim(), kind);
    } catch (e) {
      message.error(e.message || '置顶失败');
    } finally {
      busyRef.current = false;
    }
  };

  const openNote = async () => {
    const route = `#/notes/${encodeURIComponent(savedUid)}`;
    if (!window.pywebview?.api?.nav_main) {
      window.location.assign(`/${route}`);
      return;
    }
    try {
      const reply = await window.pywebview.api.nav_main(route);
      if (!reply?.ok) throw new Error(reply?.error || '打开笔记失败');
      closeWin();
    } catch (e) {
      message.error(e.message || '打开笔记失败');
    }
  };

  const checkedItems = checked.map((id) => (items || []).find((x) => x.id === id)).filter(Boolean);
  const canCompare = checkedItems.length === 2 && (
    (checkedItems[0].kind === 'text' && checkedItems[1].kind === 'text')
    || (checkedItems[0].kind === 'image' && checkedItems[1].kind === 'image'
      && checkedItems[0].file && checkedItems[1].file)
  );

  const onCompare = async () => {
    if (!canCompare || busyRef.current) return;
    const route = `#/compare?clip_a=${encodeURIComponent(checked[0])}&clip_b=${encodeURIComponent(checked[1])}`;
    if (!window.pywebview?.api?.nav_main) {
      window.location.assign(`/${route}`);
      return;
    }
    busyRef.current = true;
    try {
      const reply = await window.pywebview.api.nav_main(route);
      if (!reply?.ok) throw new Error(reply?.error || '打开内容对比失败');
      setChecked([]);
      setMulti(false);
      closeWin();
    } catch (e) {
      message.error(e.message || '打开内容对比失败');
    } finally {
      busyRef.current = false;
    }
  };

  const moveSel = useCallback((delta) => {
    const list = items || [];
    if (!list.length) return;
    const cur = sel < 0 ? (delta > 0 ? -1 : 0) : sel;
    const next = Math.max(0, Math.min(list.length - 1, cur + delta));
    setSel(next);
    if (next === list.length - 1 && hasMore) loadMore();
  }, [items, sel, hasMore, loadMore]);

  useEffect(() => {
    if (sel < 0) return;
    listRef.current
      ?.querySelector(`.cb-item[data-idx="${sel}"]`)
      ?.scrollIntoView({ block: 'nearest' });
  }, [sel]);

  useEffect(() => {
    const onKey = (e) => {
      if (e.defaultPrevented || e.isComposing || e.keyCode === 229 || previewId != null || tplOpen || !!tplFill) return;
      if (e.ctrlKey && e.key.toLowerCase() === 'f') {
        e.preventDefault();
        inputRef.current?.select();
        return;
      }
      if (e.altKey && !e.ctrlKey && !e.shiftKey && /^[1-9]$/.test(e.key)) {
        const hit = (items || [])[Number(e.key) - 1];
        if (hit && !e.repeat) {
          e.preventDefault();
          if (multi) toggleChecked(hit.id);
          else onPick(hit);
        }
        return;
      }
      if (e.key === 'Escape') {
        if (busyRef.current) return;
        if (multi) { setMulti(false); setChecked([]); setSavedUid(null); }
        else if (q) { setQ(''); }
        else closeWin();
        return;
      }
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        moveSel(e.key === 'ArrowDown' ? 1 : -1);
        return;
      }
      if (multi && e.code === 'Space' && e.target === document.body) {
        const it = (items || [])[sel];
        if (it) { e.preventDefault(); toggleChecked(it.id); }
        return;
      }
      if (e.key !== 'Enter') return;
      if (e.target instanceof HTMLElement && e.target.tagName === 'BUTTON') return;
      if (multi) { e.preventDefault(); onMerge(false); return; }
      const it = (items || [])[sel];
      if (!it) return;
      e.preventDefault();
      onPick(it);
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [items, sel, q, moveSel, onPick, onMerge, toggleChecked, multi, previewId, tplOpen, tplFill]);

  const toggleReveal = (id) => {
    setRevealedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const copyPlainAndClose = async (text) => {
    try {
      await navigator.clipboard.writeText(text);
      message.success('模板内容已复制到剪贴板');
      setTplFill(null);
      setTplOpen(false);
    } catch {
      message.error('复制失败');
    }
  };

  const pickTemplate = (tpl) => {
    const vars = extractTemplateVars(tpl.body);
    if (!vars.length) {
      copyPlainAndClose(tpl.body);
      return;
    }
    const values = {};
    vars.forEach((v) => { values[v] = ''; });
    setTplFill({ tpl, vars, values });
  };

  const stepSel = (delta) => {
    moveSel(delta);
    inputRef.current?.focus?.();
  };

  const trimmedQ = q.trim();

  return (
    <div className="cb-root">
      <div className="cb-shell">
        <PopupHeader feature="clipboard" icon={<SnippetsOutlined />} title="剪贴板"
          detail={multi ? `多选模式 · 已选 ${checked.length} 条` : '点击或回车即刻粘贴'} onClose={closeWin}>
          {!multi && (
            <>
              <button type="button" className="popup-tool" onClick={() => {
                setTemplates(loadClipTemplates());
                setTplOpen(true);
              }}><FormOutlined />模板</button>
              <button type="button" className="popup-tool" onClick={() => {
                setMulti(true);
                inputRef.current?.focus();
              }}><CheckSquareOutlined />多选</button>
            </>
          )}
        </PopupHeader>

        <div className="cb-topline">
          <div className="cb-search">
            <SearchInput
              ref={inputRef}
              placeholder="搜索剪贴板历史…（Alt+1~9 极速粘贴）"
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
          </div>
        </div>

        <div className="cb-filters" aria-label="按类型筛选">
          {KIND_FILTERS.map((f) => (
            <button
              key={f.value || 'all'}
              type="button"
              aria-pressed={kind === f.value}
              className={`cb-filter${f.value ? ` cb-filter-${f.value}` : ''}${kind === f.value ? ' active' : ''}`}
              onClick={() => { setKind(f.value); inputRef.current?.focus(); }}
            >
              {f.label}
            </button>
          ))}
        </div>

        <div className={`cb-syncbar${refreshing ? ' is-loading' : ''}`} aria-hidden="true" />

        <main className="cb-list" ref={listRef}>
          {items === null ? (
            <ClipboardSkeleton />
          ) : items.length === 0 ? (
            <Empty
              imageStyle={{ height: 56 }}
              style={{ padding: '36px 0' }}
              description={q || kind
                ? '没有匹配的记录'
                : '还没有记录：复制任意内容都会出现在这里'}
            />
          ) : items.map((it, i) => {
            const isChecked = checked.includes(it.id);
            const isImg = !!it.file;
            const rawText = String(it.content || '');
            const secretInfo = it.kind === 'text' ? detectSecret(rawText) : { isSecret: false, label: '' };
            const isRevealed = revealedIds.has(it.id);
            const textBody = it.kind === 'files' || it.kind === 'video' || it.kind === 'image'
              ? (it.text_preview || '').split('\n').slice(0, 3).join('；')
              : (secretInfo.isSecret && !isRevealed ? maskSecretText(rawText) : rawText).slice(0, 220);

            const row = (
              <div
                key={it.id}
                role="button"
                tabIndex={0}
                data-idx={i}
                className={`cb-item${isImg ? ' is-img' : ''}${sel === i ? ' sel' : ''}${isChecked ? ' checked' : ''}${it.pinned ? ' pinned' : ''}`}
                aria-pressed={multi ? isChecked : undefined}
                onClick={(event) => {
                  if (copiedId != null || merging) return;
                  setSel(i);
                  if (multi || event.ctrlKey || event.metaKey) toggleChecked(it.id);
                  else onPick(it);
                }}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault();
                    if (multi) toggleChecked(it.id);
                    else onPick(it);
                  }
                }}
              >
                {isImg ? (
                  <button
                    type="button"
                    className="cb-thumb-wrap"
                    title="点击查看大图"
                    onClick={(ev) => { ev.stopPropagation(); setPreviewId(it.id); }}
                  >
                    <img
                      className="cb-thumb"
                      src={`/api/clipboard/image/${it.id}.png?size=thumb`}
                      alt="剪贴板图片"
                      loading="lazy"
                      decoding="async"
                    />
                    <span className="cb-thumb-zoom"><EyeOutlined /></span>
                  </button>
                ) : (
                  <span className={`cb-kind cb-kind-${it.kind}`}>
                    {isChecked ? <CheckOutlined /> : it.kind === 'video'
                      ? <VideoCameraOutlined />
                      : it.kind === 'files' ? <FileOutlined /> : <FileTextOutlined />}
                  </span>
                )}

                <span className="cb-item-body">
                  {isImg ? (
                    <span className="cb-img-title">
                      {it.text_preview && !/^image$/i.test(it.text_preview)
                        ? it.text_preview
                        : '剪贴板图片（点击粘贴 · 点缩略图查看大图）'}
                    </span>
                  ) : (
                    <span className="cb-text">
                      <HighlightSnippet text={textBody} query={trimmedQ} />
                    </span>
                  )}
                  <span className="cb-meta">
                    <em className={`cb-kind-pill cb-kind-${it.kind}`}>{KIND_LABEL[it.kind] || it.kind}</em>
                    {secretInfo.isSecret && (
                      <em className="cb-kind-pill" style={{ background: 'rgba(239,68,68,0.12)', color: '#dc2626' }}>
                        {secretInfo.label}
                      </em>
                    )}
                    <span>{timeText(it.created_at)}</span>
                    {it.pinned && <span className="cb-pin-pill"><PushpinFilled /> 置顶</span>}
                  </span>
                </span>

                {!multi && (
                  <span className="cb-row-side">
                    <span className="cb-row-ops">
                      {secretInfo.isSecret && (
                        <Tooltip title={isRevealed ? '隐藏敏感内容' : '临时显示明文'}>
                          <button
                            type="button"
                            className="cb-op"
                            onClick={(ev) => { ev.stopPropagation(); toggleReveal(it.id); }}
                            aria-label={isRevealed ? '隐藏敏感内容' : '显示明文'}
                          >
                            {isRevealed ? <EyeInvisibleOutlined /> : <EyeOutlined />}
                          </button>
                        </Tooltip>
                      )}
                      <Tooltip title={it.pinned ? '取消置顶' : '置顶'}>
                        <button
                          type="button"
                          className={`cb-op${it.pinned ? ' on' : ''}`}
                          onClick={(ev) => { ev.stopPropagation(); togglePin(it); }}
                          aria-label={it.pinned ? '取消置顶' : '置顶'}
                        >
                          {it.pinned ? <PushpinFilled /> : <PushpinOutlined />}
                        </button>
                      </Tooltip>
                      <Tooltip title="存入统一收件箱">
                        <button
                          type="button"
                          className="cb-op"
                          onClick={(ev) => { ev.stopPropagation(); collect([it.id]); }}
                          aria-label="存入收件箱"
                        >
                          <InboxOutlined />
                        </button>
                      </Tooltip>
                    </span>
                    {i < 9 && <kbd className="cb-kbd">{i === sel ? '↵' : `Alt ${i + 1}`}</kbd>}
                  </span>
                )}

                {multi && (
                  <span className="cb-order">{isChecked ? checked.indexOf(it.id) + 1 : ''}</span>
                )}
              </div>
            );

            return (
              <Dropdown key={it.id} trigger={['contextMenu']} menu={{
                items: [
                  { key: 'pin', label: it.pinned ? '取消置顶' : '置顶' },
                  ...(it.file ? [{ key: 'preview', label: '查看大图' }] : []),
                  { key: 'inbox', label: '存入收件箱' },
                ],
                onClick: ({ key }) => {
                  if (key === 'pin') togglePin(it);
                  else if (key === 'preview') setPreviewId(it.id);
                  else collect([it.id]);
                },
              }}>{row}</Dropdown>
            );
          })}
          {loadingMore && <div className="cb-more">加载更多中…</div>}
        </main>

        {multi ? (
          <footer className="cb-footer cb-batch">
            <span className="cb-hint" aria-live="polite">已选 {checked.length} 条</span>
            <button type="button" className="cb-action"
              onClick={() => { setMulti(false); setChecked([]); setSavedUid(null); }}>
              退出多选
            </button>
            {savedUid ? <button type="button" className="cb-action primary" onClick={openNote}>打开笔记</button> : <>
              {canCompare && (
                <button type="button" className="cb-action" disabled={merging}
                  title="将选中的两条文本或两张图片直接送入内容对比"
                  onClick={onCompare}>一键对比</button>
              )}
              <button type="button" className="cb-action" disabled={!checked.length || merging}
                onClick={() => onMerge(true)}>合并存笔记</button>
              <button type="button" className="cb-action" disabled={!checked.length || merging}
                onClick={() => collect(checked)}>存收件箱</button>
              <button type="button" className="cb-action primary" disabled={!checked.length || merging}
                title="图文混合时，支持富文本的应用可接收图片；纯文本只接收文字和路径"
                onClick={() => onMerge(false)}>{merging ? '正在处理…' : '合并粘贴'}</button>
            </>}
          </footer>
        ) : (
          <footer className="cb-footer">
            <div className="cb-nav" role="group" aria-label="选择条目">
              <button
                type="button"
                className="cb-navbtn"
                title="上一条（↑）"
                aria-label="上一条"
                disabled={!items?.length}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => stepSel(-1)}
              >
                <UpOutlined />
              </button>
              <button
                type="button"
                className="cb-navbtn"
                title="下一条（↓）"
                aria-label="下一条"
                disabled={!items?.length}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => stepSel(1)}
              >
                <DownOutlined />
              </button>
            </div>
            <span className="cb-index">{sel < 0 ? 0 : sel + 1} / {items?.length || 0}{hasMore ? '+' : ''}</span>
            <span className="cb-shortcuts">Alt+1~9 速贴 · Ctrl+单击 多选 · Enter 粘贴 · Esc 关闭</span>
          </footer>
        )}
      </div>
      {previewId != null && (
        <ClipboardImagePreview key={previewId} imageId={previewId} onClose={() => setPreviewId(null)} />
      )}
      <Modal
        open={tplOpen}
        title="变量模板（点击填参并复制）"
        width={420}
        footer={null}
        onCancel={() => setTplOpen(false)}
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8, maxHeight: 340, overflowY: 'auto' }}>
          {templates.map((tpl) => {
            const vars = extractTemplateVars(tpl.body);
            return (
              <div
                key={tpl.id}
                style={{
                  border: '1px solid var(--border)', borderRadius: 8, padding: '8px 10px',
                  display: 'flex', flexDirection: 'column', gap: 4,
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
                  <strong style={{ fontSize: 13 }}>{tpl.name}</strong>
                  <Button size="small" type="primary" icon={<CopyOutlined />} onClick={() => pickTemplate(tpl)}>
                    {vars.length ? '填参复制' : '复制'}
                  </Button>
                </div>
                {vars.length > 0 && (
                  <Space size={4} wrap>
                    {vars.map((v) => <Tag key={v} color="blue" style={{ margin: 0, fontSize: 11 }}>{`{{${v}}}`}</Tag>)}
                  </Space>
                )}
              </div>
            );
          })}
        </div>
      </Modal>
      <Modal
        open={!!tplFill}
        title={tplFill ? `填写参数 · ${tplFill.tpl.name}` : ''}
        width={420}
        okText="生成并复制"
        cancelText="取消"
        onCancel={() => setTplFill(null)}
        onOk={() => copyPlainAndClose(renderTemplateVars(tplFill.tpl.body, tplFill.values))}
      >
        {tplFill && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            {tplFill.vars.map((v) => (
              <div key={v} style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
                <label style={{ fontSize: 12, color: 'var(--ink-muted)' }}>{`{{${v}}}`}</label>
                <Input
                  size="small"
                  value={tplFill.values[v] || ''}
                  onChange={(e) => setTplFill((cur) => ({
                    ...cur,
                    values: { ...cur.values, [v]: e.target.value },
                  }))}
                  placeholder={`输入 ${v}`}
                />
              </div>
            ))}
            <pre style={{ margin: 0, padding: 8, borderRadius: 6, background: 'rgba(127,127,127,0.08)', fontSize: 11.5, whiteSpace: 'pre-wrap' }}>
              {renderTemplateVars(tplFill.tpl.body, tplFill.values)}
            </pre>
          </div>
        )}
      </Modal>
    </div>
  );
}
