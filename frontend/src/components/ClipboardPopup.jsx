import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Dropdown, Empty, Spin } from 'antd';
import ClipboardImagePreview from './ClipboardImagePreview.jsx';
import PopupHeader from './PopupHeader.jsx';
import SearchInput from './SearchInput.jsx';
import {
  CheckOutlined, CheckSquareOutlined, SnippetsOutlined, DownOutlined, FileOutlined, FileTextOutlined, PictureOutlined,
  UpOutlined, VideoCameraOutlined,
} from '@ant-design/icons';
import { useInfiniteScroll } from '../hooks/index.js';

const KIND_LABEL = { text: '文本', image: '图片', files: '文件', video: '视频' };

/* 首屏只取一页，滚到列表底部再续拉 */
const PAGE = 50;

/* 与主页面同一套类型枚举；value 空串表示「全部」 */
const KIND_FILTERS = [
  { value: '', label: '全部' },
  { value: 'text', label: '文本' },
  { value: 'image', label: '图片' },
  { value: 'files', label: '文件' },
  { value: 'video', label: '视频' },
];

function timeText(ms) {
  const d = new Date(ms || 0);
  const now = new Date();
  const p = (n) => String(n).padStart(2, '0');
  const hm = `${p(d.getHours())}:${p(d.getMinutes())}`;
  if (d.toDateString() === now.toDateString()) return `今天 ${hm}`;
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
  // 桌面小窗优先走 pywebview（免鉴权）；浏览器里降级 fetch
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
    return reply;
  }
  const action = saveAsNote ? 'merge-note' : 'merge';
  const response = await fetch(`/api/clipboard/${action}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ids }),
  });
  const reply = await response.json();
  if (!response.ok || !reply.ok) throw new Error(reply.error || '合并失败');
  return reply;
}

/** 置顶 / 取消置顶（不传 pinned 时后端自动取反） */
async function pinItem(id, pinned) {
  const bridge = window.pywebview?.api;
  if (bridge?.pin_clipboard_item) {
    const reply = await bridge.pin_clipboard_item(id, pinned);
    if (!reply?.ok) throw new Error(reply?.error || '置顶失败');
    return reply;
  }
  const res = await fetch(`/api/clipboard/${id}/pin`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(pinned == null ? {} : { pinned }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok || !data.ok) throw new Error(data.error || '置顶失败');
  return data;
}

/** 全局热键呼出的剪贴板历史小窗：点击条目复制后自动关窗 */
export default function ClipboardPopup() {
  const { message } = AntApp.useApp();
  const [q, setQ] = useState('');
  const [kind, setKind] = useState('');
  const [items, setItems] = useState(null);
  const [copiedId, setCopiedId] = useState(null);
  const [sel, setSel] = useState(-1);
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [multi, setMulti] = useState(false);
  const [checked, setChecked] = useState([]);
  const [previewId, setPreviewId] = useState(null);
  const [merging, setMerging] = useState(false);
  const [savedUid, setSavedUid] = useState(null);
  const inputRef = useRef(null);
  const listRef = useRef(null);
  const pageRef = useRef(1);
  const reqRef = useRef(0);
  const busyRef = useRef(false);
  const shownRef = useRef(0);

  const load = useCallback(async (kw, k) => {
    const rid = ++reqRef.current;
    pageRef.current = 1;
    setLoadingMore(false);
    setHasMore(false);
    setItems(null);
    setSel(-1);
    try {
      const list = await loadItems(kw, k, 1);
      if (rid !== reqRef.current) return; // 打字/切筛选产生的过期响应直接丢弃
      setItems(list);
      setSel(list.length ? 0 : -1);   // 每次搜索/筛选后默认选中最新一条，回车即可复制
      setHasMore(list.length === PAGE);
    } catch (e) {
      if (rid !== reqRef.current) return;
      setItems([]);
      setSel(-1);
      setHasMore(false);
      message.error(e.message || '读取剪贴板历史失败');
    }
  }, [message]);

  useEffect(() => { load(q.trim(), kind); }, [q, kind, load]);

  // 窗口关闭改成隐藏复用：组件不再重新挂载，呼出时要自己复位状态
  useEffect(() => {
    const onReshow = () => {
      shownRef.current += 1;
      // copiedId 是"点一下就锁住整列"的闸门，只在失败时清过；复用它不重置
      // 的话第二次点击全被吞掉——看起来就是"只有第一次能复制"
      setCopiedId(null);
      setMulti(false);
      setChecked([]);
      setPreviewId(null);
      setSavedUid(null);
      // 搜索框按"新窗口"语义：上次的搜索词不能残留。q 变化会让上面的 [q] 效果
      // 再载一次列表，空查询才手动刷新
      setQ('');
      if (listRef.current) listRef.current.scrollTop = 0;   // 回到最新一条，别停在上次的位置
      if (!q) load('', kind);
      inputRef.current?.focus();
    };
    window.addEventListener('vigil-reshow', onReshow);
    return () => window.removeEventListener('vigil-reshow', onReshow);
  }, [load, kind, q]);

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

  // 快捷窗失去焦点通常意味着用户点到了别的应用；没有勾选项时收起小窗。
  // 多选期间允许切去别的应用查看内容，单条点击则仍由 onPick 完成复制并关闭。
  useEffect(() => {
    let timer;
    const dismissWhenBlurred = () => {
      if (multi || checked.length || busyRef.current || previewId != null) return;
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
  }, [checked.length, multi, previewId]);

  useEffect(() => {
    const focus = () => inputRef.current?.focus?.();
    const onReady = () => setTimeout(focus, 50);
    window.addEventListener('pywebviewready', onReady);
    // 窗口被呼出抢到前台时（OS 焦点就绪晚于首次聚焦）重新聚焦搜索框
    const onFocus = () => setTimeout(focus, 30);
    window.addEventListener('focus', onFocus);
    const t = setTimeout(focus, 200);
    return () => {
      window.removeEventListener('pywebviewready', onReady);
      window.removeEventListener('focus', onFocus);
      clearTimeout(t);
    };
  }, []);

  const onPick = async (it) => {
    if (busyRef.current) return;
    busyRef.current = true;
    const shown = shownRef.current;
    setCopiedId(it.id);
    try {
      await copyBack(it.id);
      if (shown !== shownRef.current) return;
      // 写回已成功，立刻关窗（关窗本身就是反馈），不为动画多等一帧
      closeWin();
      setCopiedId(null);   // 关不掉窗（浏览器模式）时也不能把点击永久锁死
    } catch (e) {
      message.error(e.message || '复制失败');
      setCopiedId(null);
    } finally {
      busyRef.current = false;
    }
  };

  const toggleChecked = (id) => {
    setMulti(true);
    setSavedUid(null);
    setChecked((old) => old.includes(id) ? old.filter((value) => value !== id) : [...old, id]);
  };

  const onMerge = async (saveAsNote) => {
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
  };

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

  /** 置顶切换：成功后重拉列表（置顶项会排到最前） */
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
    // 选到已加载的最后一条时顺手续一页，别让 ↓ 停在半截
    if (next === list.length - 1 && hasMore) loadMore();
  }, [items, sel, hasMore, loadMore]);

  // 选中项始终保持在列表可视区内
  useEffect(() => {
    if (sel < 0) return;
    listRef.current
      ?.querySelector(`.cb-item[data-idx="${sel}"]`)
      ?.scrollIntoView({ block: 'nearest' });
  }, [sel]);

  useEffect(() => {
    const onKey = (e) => {
      // 输入法组合中（拼音选词）上下键归候选词、回车是上屏，不能劫持
      if (e.defaultPrevented || e.isComposing || e.keyCode === 229 || previewId != null) return;
      if (e.ctrlKey && e.key.toLowerCase() === 'f') {
        e.preventDefault();
        inputRef.current?.select();
        return;
      }
      if (e.key === 'Escape') {
        if (busyRef.current) return;
        if (multi) { setMulti(false); setChecked([]); setSavedUid(null); }
        else closeWin();
        return;
      }
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        // 搜索框里上下键没有光标语义，统一用来选条目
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
      // 焦点在筛选/上下按钮上时让按钮自己响应，避免一次回车触发两个动作
      if (e.target instanceof HTMLElement && e.target.tagName === 'BUTTON') return;
      if (multi) { e.preventDefault(); onMerge(false); return; }
      const it = (items || [])[sel];
      if (!it) return;
      e.preventDefault();
      onPick(it);
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [items, sel, moveSel, onPick, onMerge, multi, previewId]);

  const stepSel = (delta) => {
    moveSel(delta);
    // 点完上下按钮把焦点还给搜索框：紧接着按回车才是复制，而不是再点一次按钮
    inputRef.current?.focus?.();
  };

  return (
    <div className="cb-root">
      <div className="cb-shell">
        <PopupHeader feature="clipboard" icon={<SnippetsOutlined />} title="剪贴板"
          detail={multi ? '按选择顺序合并' : '历史记录'} onClose={closeWin}>
          {!multi && <button type="button" className="popup-tool" onClick={() => {
            setMulti(true);
            inputRef.current?.focus();
          }}><CheckSquareOutlined />多选</button>}
        </PopupHeader>
        <div className="cb-topline">
          <div className="cb-search">
            <SearchInput
              ref={inputRef}
              placeholder="搜索剪贴板历史…"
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

        <main className="cb-list" ref={listRef}>
          {items === null ? (
            <Spin style={{ display: 'block', margin: '36px auto' }} size="small" />
          ) : items.length === 0 ? (
            <Empty
              imageStyle={{ height: 60 }}
              style={{ padding: '32px 0' }}
              description={q || kind
                ? '没有匹配的记录'
                : '还没有记录：复制任意内容都会出现在这里'}
            />
          ) : items.map((it, i) => {
            const isChecked = checked.includes(it.id);
            const row = <button
              key={it.id}
              type="button"
              data-idx={i}
              className={`cb-item${sel === i ? ' sel' : ''}${isChecked ? ' checked' : ''}${it.pinned ? ' pinned' : ''}`}
              aria-pressed={multi ? isChecked : undefined}
              onClick={(event) => {
                setSel(i);
                if (multi || event.ctrlKey || event.metaKey) toggleChecked(it.id);
                else onPick(it);
              }}
              disabled={copiedId != null || merging}
            >
              <span className={`cb-kind cb-kind-${it.kind}`}>
                {isChecked ? <CheckOutlined /> : it.kind === 'image'
                  ? <PictureOutlined />
                  : it.kind === 'video' ? <VideoCameraOutlined />
                    : it.kind === 'files' ? <FileOutlined /> : <FileTextOutlined />}
              </span>
              <span className="cb-item-body">
                {it.file ? (
                  <img
                    className="cb-thumb"
                    src={`/api/clipboard/image/${it.id}.png?size=thumb`}
                    alt="剪贴板图片缩略图"
                    loading="lazy"
                    decoding="async"
                  />
                ) : it.kind === 'files' || it.kind === 'video' || it.kind === 'image' ? (
                  <span className="cb-text">{(it.text_preview || '').split('\n').slice(0, 3).join('；')}</span>
                ) : (
                  <span className="cb-text">{String(it.content || '').slice(0, 200)}</span>
                )}
                <span className="cb-meta">
                  {KIND_LABEL[it.kind] || it.kind} · {timeText(it.created_at)}
                  {it.pinned ? ' · 置顶' : ''}
                </span>
              </span>
              {multi && <span className="cb-order">{isChecked ? checked.indexOf(it.id) + 1 : ''}</span>}
            </button>;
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
          {loadingMore && <div className="cb-more">加载中…</div>}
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
        ) : <footer className="cb-footer">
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
          <span className="cb-shortcuts">Ctrl + 单击 多选　Enter 粘贴　Esc 关闭</span>
        </footer>}
      </div>
      {previewId != null && <ClipboardImagePreview key={previewId} imageId={previewId}
        onClose={() => setPreviewId(null)} />}
    </div>
  );
}
