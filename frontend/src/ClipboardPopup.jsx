import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Empty, Input, Spin } from 'antd';
import {
  FileOutlined, FileTextOutlined, PictureOutlined, SearchOutlined,
  VideoCameraOutlined,
} from '@ant-design/icons';
import BrandMark from './BrandMark.jsx';
import TodoStrip from './TodoStrip.jsx';

const KIND_LABEL = { text: '文本', image: '图片', files: '文件', video: '视频' };

function timeText(ms) {
  const d = new Date(ms || 0);
  const now = new Date();
  const p = (n) => String(n).padStart(2, '0');
  const hm = `${p(d.getHours())}:${p(d.getMinutes())}`;
  if (d.toDateString() === now.toDateString()) return `今天 ${hm}`;
  return `${d.getMonth() + 1}-${d.getDate()} ${hm}`;
}

function fileNames(it) {
  try {
    const arr = JSON.parse(it.content || '[]');
    return Array.isArray(arr) ? arr : [];
  } catch {
    return [];
  }
}

function closeWin() {
  if (window.pywebview?.api?.close_clipboard) {
    window.pywebview.api.close_clipboard();
  } else {
    window.close();
  }
}

async function loadItems(q) {
  // 桌面小窗优先走 pywebview（免鉴权）；浏览器里降级 fetch
  if (window.pywebview?.api?.list_clipboard) {
    const r = await window.pywebview.api.list_clipboard(q || '', '', 80);
    return (r && r.items) || [];
  }
  const kw = encodeURIComponent(q || '');
  const res = await fetch(`/api/clipboard/list?page=1&page_size=80${kw ? `&q=${kw}` : ''}`);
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

/** 全局热键呼出的剪贴板历史小窗：点击条目复制后自动关窗 */
export default function ClipboardPopup() {
  const { message } = AntApp.useApp();
  const [q, setQ] = useState('');
  const [items, setItems] = useState(null);
  const [copiedId, setCopiedId] = useState(null);
  const inputRef = useRef(null);

  const load = useCallback(async (kw) => {
    try {
      setItems(await loadItems(kw));
    } catch (e) {
      setItems([]);
      message.error(e.message || '读取剪贴板历史失败');
    }
  }, [message]);

  useEffect(() => { load(q.trim()); }, [q, load]);

  useEffect(() => {
    const focus = () => inputRef.current?.focus?.();
    window.addEventListener('pywebviewready', () => setTimeout(focus, 50));
    // 窗口被呼出抢到前台时（OS 焦点就绪晚于首次聚焦）重新聚焦搜索框
    const onFocus = () => setTimeout(focus, 30);
    window.addEventListener('focus', onFocus);
    const t = setTimeout(focus, 200);
    return () => {
      window.removeEventListener('focus', onFocus);
      clearTimeout(t);
    };
  }, []);

  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') closeWin(); };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, []);

  const onPick = async (it) => {
    if (copiedId != null) return;
    setCopiedId(it.id);
    try {
      await copyBack(it.id);
      message.success('已复制，可直接粘贴');
      setTimeout(closeWin, 300);
    } catch (e) {
      message.error(e.message || '复制失败');
      setCopiedId(null);
    }
  };

  return (
    <div className="cb-root">
      <div className="cb-shell">
        <header className="cb-header">
          <BrandMark size={32} />
          <div className="cb-brand">
            <span className="cb-title">剪贴板历史</span>
            <span className="cb-sub">点击条目重新复制</span>
          </div>
          <span className="cb-kbd">Esc 关闭</span>
        </header>
        <TodoStrip />

        <div className="cb-search">
          <Input
            ref={inputRef}
            allowClear
            className="cb-search-input"
            prefix={<SearchOutlined />}
            placeholder="搜索复制过的内容…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </div>

        <main className="cb-list">
          {items === null ? (
            <Spin style={{ display: 'block', margin: '36px auto' }} size="small" />
          ) : items.length === 0 ? (
            <Empty
              imageStyle={{ height: 60 }}
              style={{ padding: '32px 0' }}
              description={q ? '没有匹配的记录' : '还没有记录：复制任意内容都会出现在这里'}
            />
          ) : items.map((it) => (
            <button
              key={it.id}
              type="button"
              className={`cb-item${copiedId === it.id ? ' copied' : ''}${it.pinned ? ' pinned' : ''}`}
              onClick={() => onPick(it)}
              disabled={copiedId != null}
            >
              <span className={`cb-kind cb-kind-${it.kind}`}>
                {it.kind === 'image'
                  ? <PictureOutlined />
                  : it.kind === 'video' ? <VideoCameraOutlined />
                    : it.kind === 'files' ? <FileOutlined /> : <FileTextOutlined />}
              </span>
              <span className="cb-item-body">
                {it.kind === 'image' ? (
                  <img
                    className="cb-thumb"
                    src={`/api/clipboard/image/${it.id}.png`}
                    alt="图片"
                    loading="lazy"
                  />
                ) : it.kind === 'files' || it.kind === 'video' ? (
                  <span className="cb-text">{(it.text_preview || '').split('\n').slice(0, 3).join('；')}</span>
                ) : (
                  <span className="cb-text">{String(it.content || '').slice(0, 200)}</span>
                )}
                <span className="cb-meta">
                  {KIND_LABEL[it.kind] || it.kind} · {timeText(it.created_at)}
                  {it.pinned ? ' · 置顶' : ''}
                </span>
              </span>
            </button>
          ))}
        </main>

        <footer className="cb-footer">
          <span className="cb-hint">↑ 选择后粘贴即可 · 记录保留 7 天</span>
        </footer>
      </div>
    </div>
  );
}
