import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { usePagePending } from '../components/PagePreparation.jsx';
import { App as AntApp, Button, Empty, Image, Input, Modal, Popconfirm, Space, Tag, Tooltip } from 'antd';
import SearchInput from '../components/SearchInput.jsx';
import {
  CopyOutlined, DeleteOutlined, EyeInvisibleOutlined, EyeOutlined, FileOutlined, FileTextOutlined,
  FormOutlined, PictureOutlined, PlusOutlined, PushpinFilled, PushpinOutlined, ReloadOutlined,
  SafetyCertificateOutlined, SearchOutlined, InboxOutlined, SnippetsOutlined, VideoCameraOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { onDomainChange } from '../lib/bus.js';
import { PageLoadingDeferred, PageError, FreshAt, BackToTop } from '../lib/ui.jsx';
import PageHead from '../components/PageHead.jsx';
import SlideConfirm from '../components/SlideConfirm.jsx';
import { useInfiniteScroll, debounce } from '../hooks/index.js';
import {
  CLIP_TEMPLATES_KEY, DEFAULT_CLIP_TEMPLATES, detectSecret,
  extractTemplateVars, maskSecretText, renderTemplateVars,
} from '../features/clipboard/clipUtils.js';

const PAGE_SIZE = 50;
const KIND_LABEL = { text: '文本', image: '图片', files: '文件', video: '视频' };
/* 超过这个长度才给"全文"入口：短文本在卡片里已经能看完 */
const READER_MIN_CHARS = 120;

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

/* 卡片上只露文件名，完整路径放 tooltip：下载件的哈希全路径对用户没有信息量 */
const baseName = (p) => String(p).split(/[\\/]/).pop() || String(p);

function dayLabel(ms) {
  const d = new Date(ms || 0);
  const now = new Date();
  const startOf = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = Math.round((startOf(now) - startOf(d)) / 86400000);
  if (diff === 0) return '今天';
  if (diff === 1) return '昨天';
  const p = (n) => String(n).padStart(2, '0');
  const wd = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'][d.getDay()];
  return d.getFullYear() === now.getFullYear()
    ? `${p(d.getMonth() + 1)}-${p(d.getDate())} ${wd}`
    : `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

function kindIcon(kind) {
  if (kind === 'image') return <PictureOutlined />;
  if (kind === 'video') return <VideoCameraOutlined />;
  if (kind === 'files') return <FileOutlined />;
  return <FileTextOutlined />;
}

/* 取目录部分：文件名已经在主行露出，副行给文件夹上下文 */
const dirName = (p) => {
  const base = baseName(p);
  const dir = String(p).slice(0, String(p).length - base.length).replace(/[\\/]+$/, '');
  return dir;
};

/**
 * 单条剪贴板记录：一行一条——左缩略图 / 中内容 / 右元信息。
 * 文本直接两行预览当主内容；图片文件露文件名 + 文件夹；位图截图露尺寸。
 */
function ClipCard({ it, revealed, onToggleReveal, onCopy, onPin, onDelete, onRead, onCollect }) {
  const names = fileNames(it);
  const thumb = !!it.file;
  const isText = it.kind === 'text';
  const secretInfo = useMemo(() => (isText ? detectSecret(it.content) : { isSecret: false }), [isText, it.content]);
  const maskedText = useMemo(
    () => (secretInfo.isSecret && !revealed ? maskSecretText(it.content) : it.content),
    [secretInfo.isSecret, revealed, it.content],
  );
  const longText = isText && String(it.content || '').length > READER_MIN_CHARS;
  const primary = isText
    ? null
    : (names[0] ? baseName(names[0]) : (it.text_preview || KIND_LABEL[it.kind]));
  return (
    <div className={`clip-card${it.pinned ? ' pinned' : ''}`} data-id={it.id}>
      <div className="clip-acts" onClick={(e) => e.stopPropagation()}>
        {secretInfo.isSecret && (
          <Tooltip title={revealed ? '隐藏敏感内容' : '临时显示明文'}>
            <Button
              size="small"
              type="text"
              icon={revealed ? <EyeInvisibleOutlined /> : <EyeOutlined />}
              onClick={() => onToggleReveal(it.id)}
            />
          </Tooltip>
        )}
        <Tooltip title="复制到剪贴板">
          <Button size="small" type="text" icon={<SnippetsOutlined />} onClick={() => onCopy(it)} />
        </Tooltip>
        <Tooltip title="存入收件箱">
          <Button size="small" type="text" icon={<InboxOutlined />} aria-label="存入收件箱" onClick={() => onCollect(it)} />
        </Tooltip>
        <Tooltip title={it.pinned ? '取消置顶' : '置顶'}>
          <Button
            size="small"
            type="text"
            icon={it.pinned ? <PushpinFilled style={{ color: 'var(--primary)' }} /> : <PushpinOutlined />}
            onClick={() => onPin(it)}
          />
        </Tooltip>
        <Popconfirm title="删除这条记录？" okText="删除" cancelText="取消" onConfirm={() => onDelete(it)}>
          <Tooltip title="删除">
            <Button size="small" type="text" danger icon={<DeleteOutlined />} />
          </Tooltip>
        </Popconfirm>
      </div>

      <div className="clip-lead">
        {thumb ? (
          <div className="clip-media" onClick={(e) => e.stopPropagation()}>
            <Image
              src={`/api/clipboard/image/${it.id}.png`}
              alt={it.kind === 'image' ? '剪贴板图片' : '图片预览'}
              preview={{ mask: <span className="clip-preview-mask">查看大图</span> }}
            />
          </div>
        ) : !isText ? (
          <div className="clip-media clip-ph">{kindIcon(it.kind)}</div>
        ) : (
          <div className="clip-type-tile" aria-hidden="true">{kindIcon(it.kind)}</div>
        )}
      </div>

      <div className="clip-card-main" onClick={() => onCopy(it)} title="点击复制">
        {isText ? (
          <div className="clip-textzone">
            {secretInfo.isSecret && (
              <Tag color="volcano" style={{ marginRight: 6, fontSize: 11, lineHeight: '16px' }}>
                {secretInfo.label}
              </Tag>
            )}
            {maskedText}
          </div>
        ) : (
          <div className="clip-name" title={names.join('\n') || undefined}>
            {primary}
            {names.length > 1 && <em> 等 {names.length} 个文件</em>}
          </div>
        )}
        {!isText && names.length > 0 && (
          <div className="clip-sub" title={names.join('\n')}>
            {names.length > 1 ? names.slice(0, 2).map(baseName).join('、') : dirName(names[0])}
          </div>
        )}
      </div>

      <div className="clip-meta">
        <span className={`clip-kind-tag clip-kind-${it.kind}`}>{KIND_LABEL[it.kind] || it.kind}</span>
        <span className="clip-meta-time">{timeText(it.created_at)}</span>
        {sizeText(it.size) && <span className="clip-meta-size">{sizeText(it.size)}</span>}
        {it.pinned && <span className="clip-pin">置顶</span>}
        {longText && (
          <button
            type="button"
            className="clip-read"
            onClick={(e) => { e.stopPropagation(); onRead(it); }}
          >
            全文
          </button>
        )}
      </div>
    </div>
  );
}

export default function ClipboardPage({ initialQ = '' }) {
  const { message } = AntApp.useApp();
  const [items, setItems] = useState(null);
  const [total, setTotal] = useState(0);
  /* 全部＝整个剪贴板的总数，不随类型筛选/搜索变化（total 是当前筛选下的条数，只用于分页与「N 条匹配」） */
  const [allTotal, setAllTotal] = useState(0);
  const [stats, setStats] = useState({ text: 0, image: 0, files: 0, video: 0 });
  const [freshAt, setFreshAt] = useState(null);
  const [loadError, setLoadError] = useState(false);
  const [qInput, setQInput] = useState(initialQ);
  const [q, setQ] = useState(initialQ);
  const [kind, setKind] = useState('');
  const [busy, setBusy] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [reader, setReader] = useState(null);
  const [revealedIds, setRevealedIds] = useState(() => new Set());
  const [tplOpen, setTplOpen] = useState(false);
  const [templates, setTemplates] = useState(() => {
    try {
      const raw = localStorage.getItem(CLIP_TEMPLATES_KEY);
      if (raw) {
        const arr = JSON.parse(raw);
        if (Array.isArray(arr) && arr.length) return arr;
      }
    } catch { /* ignore */ }
    return DEFAULT_CLIP_TEMPLATES;
  });
  const [tplFill, setTplFill] = useState(null); // { tpl, vars, values }
  const [tplEdit, setTplEdit] = useState(null); // { id?, name, body }
  const pageRef = useRef(1);
  const reqRef = useRef(0);
  const listRef = useRef(null);
  /* 按筛选键（kind|q）缓存首屏列表，切 Tab 秒出零闪烁，再静默校验更新 */
  const cacheRef = useRef(new Map());
  const hasLoadedRef = useRef(false);
  const [syncing, setSyncing] = useState(false);

  const debouncedQ = useRef(debounce((v) => setQ(v), 240)).current;
  useEffect(() => () => debouncedQ.cancel(), [debouncedQ]);
  useEffect(() => { debouncedQ(qInput.trim()); }, [qInput, debouncedQ]);
  // 全局搜索跳转带入关键词（#/clipboard?q=...）
  useEffect(() => {
    if (initialQ) { setQInput(initialQ); setQ(initialQ); }
  }, [initialQ]);

  const fetchPage = useCallback(async (page, { reset = false, targetKind = kind, targetQ = q } = {}) => {
    const rid = ++reqRef.current;
    const key = `${targetKind}|${targetQ.trim()}`;
    const params = new URLSearchParams();
    params.set('page', String(page));
    params.set('page_size', String(PAGE_SIZE));
    if (targetKind) params.set('kind', targetKind);
    if (targetQ.trim()) params.set('q', targetQ.trim());
    try {
      const d = await api('GET', `/api/clipboard/list?${params.toString()}`);
      if (rid !== reqRef.current) return; // 过期响应丢弃
      const list = d.items || [];
      const nextTotal = d.total || 0;
      setTotal(nextTotal);
      setItems((prev) => {
        const merged = reset || page === 1 ? list : [...(prev || []), ...list];
        if (reset || page === 1) {
          cacheRef.current.set(key, { items: merged, total: nextTotal, page: 1 });
        } else {
          cacheRef.current.set(key, { items: merged, total: nextTotal, page });
        }
        return merged;
      });
      pageRef.current = page;
      hasLoadedRef.current = true;
      setFreshAt(Date.now());
      setLoadError(false);
      return nextTotal;
    } catch (e) {
      if (rid !== reqRef.current) return undefined;
      if (page === 1) {
        if (!hasLoadedRef.current) setLoadError(true);
        message.error(e.message);
      }
      return undefined;
    }
  }, [kind, q, message]);

  const loadStats = useCallback(async () => {
    try {
      const [all, t, i, f, v] = await Promise.all([
        api('GET', '/api/clipboard/list?page=1&page_size=1'),
        api('GET', '/api/clipboard/list?page=1&page_size=1&kind=text'),
        api('GET', '/api/clipboard/list?page=1&page_size=1&kind=image'),
        api('GET', '/api/clipboard/list?page=1&page_size=1&kind=files'),
        api('GET', '/api/clipboard/list?page=1&page_size=1&kind=video'),
      ]);
      setAllTotal(all.total || 0);
      setStats({ text: t.total || 0, image: i.total || 0, files: f.total || 0, video: v.total || 0 });
    } catch { /* 非关键 */ }
  }, []);

  /* 手动刷新：清缓存并同步拉取列表与计数 */
  const load = useCallback(async () => {
    cacheRef.current.clear();
    setBusy(true);
    await fetchPage(1, { reset: true });
    setBusy(false);
    loadStats();
  }, [fetchPage, loadStats]);

  /* 首次加载：同时拉首屏和统计 */
  useEffect(() => {
    fetchPage(1, { reset: true });
    loadStats();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /* 切换 Tab / 搜索：优先命中缓存秒出，再静默校验；不重拉 5 个统计接口、不转刷新按钮 */
  useEffect(() => {
    if (!hasLoadedRef.current) return;
    const key = `${kind}|${q.trim()}`;
    const hit = cacheRef.current.get(key);
    if (hit) {
      setItems(hit.items);
      setTotal(hit.total);
      pageRef.current = hit.page || 1;
      if (listRef.current) listRef.current.scrollTop = 0;
    }
    let alive = true;
    setSyncing(true);
    fetchPage(1, { reset: true, targetKind: kind, targetQ: q }).finally(() => {
      if (alive) {
        setSyncing(false);
        if (!hit && listRef.current) listRef.current.scrollTop = 0;
      }
    });
    return () => { alive = false; };
  }, [kind, q, fetchPage]);

  useEffect(() => {
    const syncRefresh = () => {
      cacheRef.current.clear();
      fetchPage(1, { reset: true });
      loadStats();
    };
    const offBus = onDomainChange('clipboard', syncRefresh);
    const onVis = () => { if (!document.hidden) syncRefresh(); };
    document.addEventListener('visibilitychange', onVis);
    return () => {
      offBus();
      document.removeEventListener('visibilitychange', onVis);
    };
  }, [fetchPage, loadStats]);

  const loadMore = useCallback(async () => {
    if (loadingMore || pageRef.current * PAGE_SIZE >= total) return;
    setLoadingMore(true);
    await fetchPage(pageRef.current + 1);
    setLoadingMore(false);
  }, [fetchPage, loadingMore, total]);

  const hasMore = useMemo(() => (items?.length || 0) < total, [items, total]);
  useInfiniteScroll(listRef, { onLoadMore: loadMore, hasMore, loading: loadingMore });

  /* 所有 useMemo 必须在提前 return 之前：首屏 items 为 null 时若少跑一个钩子，
     数据到达后再次渲染就会触发 React #310（钩子数量不一致）。
     切换 Tab 时保留已缓存/当前服务器页，不再提前用旧页前端过滤导致「闪烁 + 双跳」。 */
  const shown = useMemo(() => items || [], [items]);

  const secretItems = useMemo(
    () => (items || []).filter((it) => it.kind === 'text' && detectSecret(it.content).isSecret),
    [items],
  );

  const toggleReveal = useCallback((id) => {
    setRevealedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  const purgeSecretItems = async () => {
    if (!secretItems.length) return;
    let deleted = 0;
    for (const it of secretItems) {
      try {
        await api('DELETE', `/api/clipboard/${it.id}`);
        deleted += 1;
      } catch { /* ignore single failure */ }
    }
    if (deleted > 0) {
      const delIds = new Set(secretItems.map((x) => x.id));
      cacheRef.current.clear();
      setItems((prev) => (prev || []).filter((x) => !delIds.has(x.id)));
      setTotal((t) => Math.max(0, t - deleted));
      loadStats();
      message.success(`已清理 ${deleted} 条敏感剪贴板记录`);
    }
  };

  const persistTemplates = (next) => {
    setTemplates(next);
    try { localStorage.setItem(CLIP_TEMPLATES_KEY, JSON.stringify(next)); } catch { /* ignore */ }
  };

  const copyTemplateText = async (text) => {
    try {
      await navigator.clipboard.writeText(text);
      message.success('模板内容已复制到剪贴板');
    } catch {
      message.error('复制失败');
    }
  };

  const useTemplate = (tpl) => {
    const vars = extractTemplateVars(tpl.body);
    if (!vars.length) {
      copyTemplateText(tpl.body);
      return;
    }
    const values = {};
    vars.forEach((v) => { values[v] = ''; });
    setTplFill({ tpl, vars, values });
  };

  const saveTemplateEdit = () => {
    if (!tplEdit?.name?.trim() || !tplEdit?.body?.trim()) {
      message.warning('请填写模板名称和内容');
      return;
    }
    if (tplEdit.id) {
      persistTemplates(templates.map((t) => (t.id === tplEdit.id ? { ...t, name: tplEdit.name.trim(), body: tplEdit.body } : t)));
    } else {
      persistTemplates([{ id: `tpl-${Date.now()}`, name: tplEdit.name.trim(), body: tplEdit.body }, ...templates]);
    }
    setTplEdit(null);
    message.success('模板已保存');
  };

  /* 置顶单独成组放最前，其余按天分组：剪贴板天然是时间流，分组比一堵平铺卡片好扫读 */
  const sections = useMemo(() => {
    const out = [];
    const pinned = shown.filter((x) => x.pinned);
    if (pinned.length) out.push({ key: 'pinned', label: '置顶', items: pinned });
    let cur = null;
    for (const it of shown) {
      if (it.pinned) continue;
      const label = dayLabel(it.created_at);
      if (!cur || cur.label !== label) {
        cur = { key: label, label, items: [] };
        out.push(cur);
      }
      cur.items.push(it);
    }
    return out;
  }, [shown]);

  const copyItem = async (it) => {
    try {
      const d = await api('POST', `/api/clipboard/${it.id}/copy`, {});
      // 后端已把该条刷成最新，本地同步重排并清缓存，避免切回旧 Tab 时顺序过时
      cacheRef.current.clear();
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
      cacheRef.current.clear();
      setItems((prev) => sortItems((prev || []).map(
        (x) => (x.id === it.id ? { ...x, pinned: !!d.pinned } : x))));
      message.success(d.pinned ? '已置顶（不会被自动清理）' : '已取消置顶');
    } catch (e) {
      message.error(e.message || '操作失败');
    }
  };

  const collectItem = async (it) => {
    try {
      await api('POST', '/api/inbox', { source: 'clipboard', ids: [it.id] });
      message.success('已存入收件箱');
    } catch (error) { message.error(error.message); }
  };

  const deleteItem = async (it) => {
    try {
      await api('DELETE', `/api/clipboard/${it.id}`);
      cacheRef.current.clear();
      setItems((prev) => (prev || []).filter((x) => x.id !== it.id));
      setTotal((t) => Math.max(0, t - 1));
      loadStats();
      message.success('已删除');
    } catch (e) {
      message.error(e.message || '删除失败');
    }
  };

  /* 滑动确认到位后直接执行（滑块自身就是确认闸）；失败抛出让滑块弹回 */
  const runClear = async () => {
    try {
      const d = await api('POST', '/api/clipboard/clear', { keep_pinned: true });
      message.success(`已清空 ${d.cleared || 0} 条`);
      load();
    } catch (e) {
      message.error(e.message || '清空失败');
      throw e;
    }
  };

  usePagePending(items === null && !loadError);
  if (items === null && loadError) return <PageError onRetry={load} />;
  /* 占位延迟 220ms 才出现：本地 SQLite 几十毫秒就返回，立刻转圈会「闪一下再换内容」，
     那一下正是头部看起来「突然冒出来」的来源（AGENTS 的加载占位约定） */
  if (items === null) return <PageLoadingDeferred minHeight={200} />;

  const pinnedCount = items.filter((it) => it.pinned).length;

  const pills = [
    { v: '', label: '全部', n: allTotal },
    { v: 'text', label: '文本', n: stats.text },
    { v: 'image', label: '图片', n: stats.image },
    { v: 'files', label: '文件', n: stats.files },
    { v: 'video', label: '视频', n: stats.video },
  ];

  return (
    /* switch-enter：内容替换占位时整块进场（头部 + 主体一起），别让头部单独「冒出来」 */
    <div className="page-screen clipboard-screen switch-enter">
      <PageHead
        icon={<SnippetsOutlined />}
        title="剪贴板"
        sub={`共 ${allTotal} 条${pinnedCount ? ` · 置顶 ${pinnedCount}` : ''} · 复制过的文字 / 图片 / 文件，点一下就能再复制`}
        acts={(
          <>
            <FreshAt time={freshAt} />
            <Button icon={<FormOutlined />} onClick={() => setTplOpen(true)}>变量模板</Button>
            {secretItems.length > 0 && (
              <Popconfirm
                title={`清理当前已加载的 ${secretItems.length} 条疑似密钥/令牌记录？`}
                okText="立即清理"
                okButtonProps={{ danger: true }}
                cancelText="取消"
                onConfirm={purgeSecretItems}
              >
                <Button danger icon={<SafetyCertificateOutlined />}>
                  清理敏感 ({secretItems.length})
                </Button>
              </Popconfirm>
            )}
            <Button icon={<ReloadOutlined spin={busy} />} loading={busy} onClick={load}>刷新</Button>
            <SlideConfirm danger label="滑动清空历史" doneLabel="已清空" busy={false}
              style={{ width: 210, flex: 'none' }}
              onConfirm={runClear} />
          </>
        )}
      />

      <div className="clip-body card">
        <div className="clip-toolbar">
          <SearchInput
            placeholder="搜索复制过的内容…"
            value={qInput}
            onChange={(e) => setQInput(e.target.value)}
          />
          {/* 计数并进筛选：原来那排统计卡和筛选说的是同一件事，留一个就够 */}
          <div className="clip-pills" role="tablist" aria-label="按类型筛选">
            {pills.map((p) => (
              <button
                key={p.v || 'all'}
                type="button"
                role="tab"
                aria-selected={kind === p.v}
                className={`clip-pill${kind === p.v ? ' active' : ''}${!q && p.n === 0 && p.v ? ' zero' : ''}`}
                onClick={() => setKind(p.v)}
              >
                {p.label}
                {!q && <b>{p.n}</b>}
              </button>
            ))}
          </div>
          {q && <span className="clip-match">{total} 条匹配</span>}
        </div>

        <div className={`clip-syncbar${syncing ? ' is-loading' : ''}`} aria-hidden="true" />
        <div className="clip-list" ref={listRef}>
          {/* 切类型 / 搜索时保持容器挂载（移除 key 与 switch-enter 淡入重挂），配合 SWR 缓存实现零闪屏秒切 */}
          <div className="clip-switch">
            {shown.length === 0 ? (
              <Empty
                style={{ padding: '56px 0' }}
                imageStyle={{ height: 72 }}
                description={q || kind
                  ? '没有匹配的记录'
                  : '还没有记录。复制任意文字、图片或文件，就会自动出现在这里（桌面模式）。'}
              />
            ) : sections.map((sec) => (
              <React.Fragment key={sec.key}>
                <div className="clip-day">
                  <span className="clip-day-label">{sec.label}</span>
                  <span className="clip-day-count">{sec.items.length}</span>
                  <span className="clip-day-line" aria-hidden="true" />
                </div>
                {sec.items.map((it) => (
                  <ClipCard
                    key={it.id}
                    it={it}
                    revealed={revealedIds.has(it.id)}
                    onToggleReveal={toggleReveal}
                    onCopy={copyItem}
                    onPin={pinItem}
                    onCollect={collectItem}
                    onDelete={deleteItem}
                    onRead={setReader}
                  />
                ))}
              </React.Fragment>
            ))}
          </div>
          {hasMore && !loadingMore && <div className="scroll-load-end"><span className="scroll-load-text">下拉加载更多…</span></div>}
          {loadingMore && <div className="scroll-load-end"><span className="scroll-load-text">加载中…</span></div>}
          {!hasMore && shown.length > 0 && (
            <div className="scroll-load-end"><span className="scroll-load-text">已显示全部 {shown.length} 条</span></div>
          )}
        </div>
        <BackToTop containerRef={listRef} />
      </div>

      <Modal
        open={!!reader}
        title={reader ? `${KIND_LABEL[reader.kind] || '文本'} · ${timeText(reader.created_at)}` : ''}
        width={680}
        onCancel={() => setReader(null)}
        footer={[
          <Button key="close" onClick={() => setReader(null)}>关闭</Button>,
          <Button key="copy" type="primary" icon={<CopyOutlined />} onClick={() => copyItem(reader)}>
            复制
          </Button>,
        ]}
      >
        <pre className="clip-reader">{reader?.content}</pre>
      </Modal>

      {/* 变量模板库弹窗 */}
      <Modal
        open={tplOpen}
        title="剪贴板变量模板（支持 {{变量}} 占位填充）"
        width={680}
        onCancel={() => setTplOpen(false)}
        footer={(
          <div style={{ display: 'flex', justifyContent: 'space-between' }}>
            <Button icon={<PlusOutlined />} onClick={() => setTplEdit({ name: '', body: '' })}>新建模板</Button>
            <Button onClick={() => setTplOpen(false)}>关闭</Button>
          </div>
        )}
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10, maxHeight: 420, overflowY: 'auto' }}>
          {templates.map((tpl) => {
            const vars = extractTemplateVars(tpl.body);
            return (
              <div
                key={tpl.id}
                style={{
                  border: '1px solid var(--border)', borderRadius: 10, padding: '10px 12px',
                  display: 'flex', flexDirection: 'column', gap: 6, background: 'var(--surface)',
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                  <Space size={6} wrap>
                    <strong>{tpl.name}</strong>
                    {vars.map((v) => <Tag key={v} color="blue">{`{{${v}}}`}</Tag>)}
                  </Space>
                  <Space size={4}>
                    <Button size="small" type="primary" icon={<CopyOutlined />} onClick={() => useTemplate(tpl)}>
                      {vars.length ? '填参并复制' : '复制'}
                    </Button>
                    <Button size="small" onClick={() => setTplEdit({ ...tpl })}>编辑</Button>
                    <Popconfirm
                      title={`删除模板「${tpl.name}」？`}
                      onConfirm={() => persistTemplates(templates.filter((x) => x.id !== tpl.id))}
                    >
                      <Button size="small" danger type="text" icon={<DeleteOutlined />} />
                    </Popconfirm>
                  </Space>
                </div>
                <pre style={{ margin: 0, fontSize: 12, color: 'var(--ink-muted)', whiteSpace: 'pre-wrap', fontFamily: 'var(--font-mono)' }}>
                  {tpl.body}
                </pre>
              </div>
            );
          })}
        </div>
      </Modal>

      {/* 填写模板参数弹窗 */}
      <Modal
        open={!!tplFill}
        title={tplFill ? `填写参数 · ${tplFill.tpl.name}` : ''}
        width={520}
        okText="生成并复制"
        cancelText="取消"
        onCancel={() => setTplFill(null)}
        onOk={() => {
          const out = renderTemplateVars(tplFill.tpl.body, tplFill.values);
          copyTemplateText(out);
          setTplFill(null);
        }}
      >
        {tplFill && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {tplFill.vars.map((v) => (
              <div key={v} style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <label style={{ fontSize: 12, color: 'var(--ink-muted)' }}>{`{{${v}}}`}</label>
                <Input
                  value={tplFill.values[v] || ''}
                  onChange={(e) => setTplFill((cur) => ({
                    ...cur,
                    values: { ...cur.values, [v]: e.target.value },
                  }))}
                  placeholder={`输入 ${v}`}
                />
              </div>
            ))}
            <pre style={{ margin: 0, padding: 8, borderRadius: 8, background: 'var(--surface-alt, rgba(127,127,127,0.06))', fontSize: 12, whiteSpace: 'pre-wrap' }}>
              {renderTemplateVars(tplFill.tpl.body, tplFill.values)}
            </pre>
          </div>
        )}
      </Modal>

      {/* 新建/编辑模板弹窗 */}
      <Modal
        open={!!tplEdit}
        title={tplEdit?.id ? '编辑剪贴板模板' : '新建剪贴板模板'}
        width={520}
        okText="保存"
        cancelText="取消"
        onCancel={() => setTplEdit(null)}
        onOk={saveTemplateEdit}
      >
        {tplEdit && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <Input
              value={tplEdit.name}
              onChange={(e) => setTplEdit((cur) => ({ ...cur, name: e.target.value }))}
              placeholder="模板名称，如：线上排障简报"
            />
            <Input.TextArea
              rows={6}
              value={tplEdit.body}
              onChange={(e) => setTplEdit((cur) => ({ ...cur, body: e.target.value }))}
              placeholder={'模板正文，使用 {{变量名}} 标记待填字段，例如：\n【服务】{{service}}\n【版本】{{version}}'}
              style={{ fontFamily: 'var(--font-mono)', fontSize: 12.5 }}
            />
          </div>
        )}
      </Modal>
    </div>
  );
}
