import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, Button, Empty, Image, Input, Popconfirm, Segmented, Tooltip } from 'antd';
import {
  ClearOutlined, CopyOutlined, DeleteOutlined, FileOutlined, FileTextOutlined,
  PictureOutlined, PushpinFilled, PushpinOutlined, ReloadOutlined, SearchOutlined,
  SnippetsOutlined, VideoCameraOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import { PageLoading, PageError, FreshAt, BackToTop } from '../ui.jsx';
import { useInfiniteScroll, debounce } from '../hooks.js';

const PAGE_SIZE = 50;
const KIND_LABEL = { text: '文本', image: '图片', files: '文件', video: '视频' };

/* 与后端 ORDER BY 保持一致：置顶在前，其余按最近复制时间倒序 */
const sortItems = (list) => [...list].sort(
  (a, b) => (b.pinned - a.pinned) || (b.created_at - a.created_at) || (b.id - a.id));

function timeText(ms) {
  const d = new Date(ms || 0);
  const now = new Date();
  const p = (n) => String(n).padStart(2, '0');
  const hm = `${p(d.getHours())}:${p(d.getMinutes())}`;
  if (d.toDateString() === now.toDateString()) return `今天 ${hm}`;
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${hm}`;
}

function sizeText(n) {
  if (!n || n <= 0) return '';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`;
}

function fileNames(it) {
  try {
    const arr = JSON.parse(it.content || '[]');
    return Array.isArray(arr) ? arr : [];
  } catch {
    return [];
  }
}

const TEXT_COLLAPSE_CHARS = 280;

/** 单条剪贴板历史：左侧类型图标，中间内容（图片为完整分辨率），右侧操作 */
function ClipRow({ it, expanded, onToggleExpand, onCopy, onPin, onDelete }) {
  const label = KIND_LABEL[it.kind] || it.kind;
  const longText = it.kind === 'text' && String(it.content || '').length > TEXT_COLLAPSE_CHARS;
  const isOpen = expanded.has(it.id);
  return (
    <div className={`clip-row${it.pinned ? ' pinned' : ''}`} data-id={it.id}>
      <div className="clip-row-main" onClick={() => onCopy(it)} title="点击复制">
        <span className={`clip-kind clip-kind-${it.kind}`}>
          {it.kind === 'image'
            ? <PictureOutlined />
            : it.kind === 'video' ? <VideoCameraOutlined />
              : it.kind === 'files' ? <FileOutlined /> : <FileTextOutlined />}
        </span>
        <div className="clip-row-body">
          {it.kind === 'image' ? (
            <div className="clip-img-wrap" onClick={(e) => e.stopPropagation()}>
              <Image
                className="clip-img"
                src={`/api/clipboard/image/${it.id}.png`}
                alt="剪贴板图片"
                preview={{ mask: <span className="clip-preview-mask">查看大图</span> }}
              />
            </div>
          ) : it.kind === 'files' || it.kind === 'video' ? (
            <div className="clip-files">
              {fileNames(it).slice(0, 4).map((p, i) => (
                <div className="clip-file" key={i}><code>{p}</code></div>
              ))}
              {fileNames(it).length > 4 && (
                <div className="clip-file more">… 共 {fileNames(it).length} 个</div>
              )}
            </div>
          ) : (
            <div
              className={`clip-text${longText && !isOpen ? ' collapsed' : ''}`}
            >
              {it.content}
            </div>
          )}
          <div className="clip-row-meta">
            <span className="clip-tag">{label}</span>
            {it.pinned && <span className="clip-tag pin">置顶</span>}
            <span>{timeText(it.created_at)}</span>
            {sizeText(it.size) && <span>· {sizeText(it.size)}</span>}
            {longText && (
              <button
                type="button"
                className="clip-expand link-btn"
                onClick={(e) => { e.stopPropagation(); onToggleExpand(it.id); }}
              >
                {isOpen ? '收起' : '展开全文'}
              </button>
            )}
          </div>
        </div>
      </div>
      <div className="clip-row-acts">
        <Tooltip title="复制到剪贴板">
          <Button
            size="small"
            type="text"
            icon={<CopyOutlined />}
            onClick={(e) => { e.stopPropagation(); onCopy(it); }}
          />
        </Tooltip>
        <Tooltip title={it.pinned ? '取消置顶' : '置顶收藏（不自动清理）'}>
          <Button
            size="small"
            type="text"
            icon={it.pinned ? <PushpinFilled style={{ color: 'var(--primary)' }} /> : <PushpinOutlined />}
            onClick={(e) => { e.stopPropagation(); onPin(it); }}
          />
        </Tooltip>
        <Popconfirm
          title="删除这条记录？"
          okText="删除"
          cancelText="取消"
          onConfirm={() => onDelete(it)}
        >
          <Tooltip title="删除">
            <Button size="small" type="text" danger icon={<DeleteOutlined />}
              onClick={(e) => e.stopPropagation()} />
          </Tooltip>
        </Popconfirm>
      </div>
    </div>
  );
}

export default function ClipboardPage({ initialQ = '' }) {
  const { message, modal } = AntApp.useApp();
  const [items, setItems] = useState(null);
  const [total, setTotal] = useState(0);
  const [stats, setStats] = useState({ text: 0, image: 0, files: 0, video: 0 });
  const [freshAt, setFreshAt] = useState(null);
  const [loadError, setLoadError] = useState(false);
  const [qInput, setQInput] = useState(initialQ);
  const [q, setQ] = useState(initialQ);
  const [kind, setKind] = useState('');
  const [busy, setBusy] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const pageRef = useRef(1);
  const reqRef = useRef(0);
  const listRef = useRef(null);
  const [expanded, setExpanded] = useState(() => new Set());

  const toggleExpand = useCallback((id) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  const debouncedQ = useRef(debounce((v) => setQ(v), 300)).current;
  useEffect(() => () => debouncedQ.cancel(), [debouncedQ]);
  useEffect(() => { debouncedQ(qInput.trim()); }, [qInput, debouncedQ]);
  // 全局搜索跳转带入关键词（#/clipboard?q=...）
  useEffect(() => {
    if (initialQ) { setQInput(initialQ); setQ(initialQ); }
  }, [initialQ]);

  const fetchPage = useCallback(async (page, { reset = false } = {}) => {
    const rid = ++reqRef.current;
    const params = new URLSearchParams();
    params.set('page', String(page));
    params.set('page_size', String(PAGE_SIZE));
    if (kind) params.set('kind', kind);
    if (q.trim()) params.set('q', q.trim());
    try {
      const d = await api('GET', `/api/clipboard/list?${params.toString()}`);
      if (rid !== reqRef.current) return; // 过期响应丢弃
      const list = d.items || [];
      setTotal(d.total || 0);
      setItems((prev) => (reset || page === 1 ? list : [...(prev || []), ...list]));
      pageRef.current = page;
      setFreshAt(Date.now());
      setLoadError(false);
      return d.total || 0;
    } catch (e) {
      if (rid !== reqRef.current) return undefined;
      if (page === 1) {
        setLoadError(true);
        message.error(e.message);
      }
      return undefined;
    }
  }, [kind, q, message]);

  const loadStats = useCallback(async () => {
    try {
      const [t, i, f, v] = await Promise.all([
        api('GET', '/api/clipboard/list?page=1&page_size=1&kind=text'),
        api('GET', '/api/clipboard/list?page=1&page_size=1&kind=image'),
        api('GET', '/api/clipboard/list?page=1&page_size=1&kind=files'),
        api('GET', '/api/clipboard/list?page=1&page_size=1&kind=video'),
      ]);
      setStats({ text: t.total || 0, image: i.total || 0, files: f.total || 0, video: v.total || 0 });
    } catch { /* 非关键 */ }
  }, []);

  const load = useCallback(async () => {
    setBusy(true);
    await fetchPage(1, { reset: true });
    setBusy(false);
    loadStats();
  }, [fetchPage, loadStats]);

  useEffect(() => { load(); }, [load]);

  const loadMore = useCallback(async () => {
    if (loadingMore || pageRef.current * PAGE_SIZE >= total) return;
    setLoadingMore(true);
    await fetchPage(pageRef.current + 1);
    setLoadingMore(false);
  }, [fetchPage, loadingMore, total]);

  const hasMore = useMemo(() => (items?.length || 0) < total, [items, total]);
  useInfiniteScroll(listRef, { onLoadMore: loadMore, hasMore, loading: loadingMore });

  const copyItem = async (it) => {
    try {
      const d = await api('POST', `/api/clipboard/${it.id}/copy`, {});
      // 后端已把该条刷成最新，本地同步重排，省得手动刷新才能看到它回到第一位
      setItems((prev) => sortItems((prev || []).map(
        (x) => (x.id === it.id ? { ...x, created_at: d.created_at || Date.now() } : x))));
      message.success('已复制，可直接粘贴');
    } catch (e) {
      // 服务端写剪贴板不可用（非 Windows）时，文本降级浏览器 API
      if (it.kind === 'text') {
        try {
          await navigator.clipboard.writeText(it.content || '');
          message.success('已复制，可直接粘贴');
          return;
        } catch { /* 忽略，走统一报错 */ }
      }
      message.error(e.message || '复制失败');
    }
  };

  const pinItem = async (it) => {
    try {
      const d = await api('POST', `/api/clipboard/${it.id}/pin`, { pinned: !it.pinned });
      setItems((prev) => sortItems((prev || []).map(
        (x) => (x.id === it.id ? { ...x, pinned: !!d.pinned } : x))));
      message.success(d.pinned ? '已置顶（不会被自动清理）' : '已取消置顶');
    } catch (e) {
      message.error(e.message || '操作失败');
    }
  };

  const deleteItem = async (it) => {
    try {
      await api('DELETE', `/api/clipboard/${it.id}`);
      setItems((prev) => (prev || []).filter((x) => x.id !== it.id));
      setTotal((t) => Math.max(0, t - 1));
      message.success('已删除');
    } catch (e) {
      message.error(e.message || '删除失败');
    }
  };

  const clearAll = () => {
    modal.confirm({
      title: '清空剪贴板历史？',
      width: 460,
      content: '将删除全部未置顶的记录（含图片副本），置顶的保留。',
      okText: '清空',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: async () => {
        try {
          const d = await api('POST', '/api/clipboard/clear', { keep_pinned: true });
          message.success(`已清空 ${d.cleared || 0} 条`);
          load();
        } catch (e) {
          message.error(e.message || '清空失败');
        }
      },
    });
  };

  if (items === null && loadError) return <PageError onRetry={load} />;
  if (items === null) return <PageLoading minHeight={200} />;

  const shown = items.filter((it) => !kind || it.kind === kind);

  return (
    <div className="page-screen clipboard-screen">
      <header className="fit-none clip-head">
        <div className="clip-head-top">
          <div className="clip-head-title">
            <span className="clip-head-ico"><SnippetsOutlined /></span>
            <h1 className="page-title" style={{ margin: 0 }}>
              剪贴板
              <span className="sub">电脑上复制过的文字 / 图片 / 文件，点一下就能再复制</span>
            </h1>
          </div>
          <FreshAt time={freshAt} />
          <Button icon={<ReloadOutlined spin={busy} />} loading={busy} onClick={load}>
            刷新
          </Button>
          <Button danger icon={<ClearOutlined />} onClick={clearAll}>
            清空历史
          </Button>
        </div>

        <div className="clip-metrics" aria-label="剪贴板概览">
          <div className="clip-metric">
            <b>{total}</b>
            <span>全部记录</span>
          </div>
          <div className="clip-metric">
            <b>{stats.text}</b>
            <span>文本</span>
          </div>
          <div className="clip-metric">
            <b>{stats.image}</b>
            <span>图片</span>
          </div>
          <div className="clip-metric">
            <b>{stats.files}</b>
            <span>文件</span>
          </div>
          <div className="clip-metric">
            <b>{stats.video}</b>
            <span>视频</span>
          </div>
        </div>
      </header>

      <div className="clip-body card">
        <div className="clip-toolbar">
          <Input
            allowClear
            prefix={<SearchOutlined style={{ color: 'var(--text3)' }} />}
            placeholder="搜索复制过的内容…"
            value={qInput}
            onChange={(e) => setQInput(e.target.value)}
          />
          <Segmented
            value={kind || 'all'}
            onChange={(v) => setKind(v === 'all' ? '' : v)}
            options={[
              { label: '全部', value: 'all' },
              { label: '文本', value: 'text' },
              { label: '图片', value: 'image' },
              { label: '文件', value: 'files' },
              { label: '视频', value: 'video' },
            ]}
          />
        </div>

        <div className="clip-list" ref={listRef}>
          {shown.length === 0 ? (
            <Empty
              style={{ padding: '56px 0' }}
              imageStyle={{ height: 72 }}
              description={q || kind
                ? '没有匹配的记录'
                : '还没有记录。复制任意文字、图片或文件，就会自动出现在这里（桌面模式）。'}
            />
          ) : shown.map((it) => (
            <ClipRow
              key={it.id}
              it={it}
              expanded={expanded}
              onToggleExpand={toggleExpand}
              onCopy={copyItem}
              onPin={pinItem}
              onDelete={deleteItem}
            />
          ))}
          {hasMore && !loadingMore && <div className="scroll-load-end"><span className="scroll-load-text">下拉加载更多…</span></div>}
          {loadingMore && <div className="scroll-load-end"><span className="scroll-load-text">加载中…</span></div>}
          {!hasMore && shown.length > 0 && (
            <div className="scroll-load-end"><span className="scroll-load-text">已显示全部 {shown.length} 条</span></div>
          )}
        </div>
        <BackToTop containerRef={listRef} />
      </div>
    </div>
  );
}
