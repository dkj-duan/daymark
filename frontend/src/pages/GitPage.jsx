import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Button, Checkbox, DatePicker, Input, Modal,
  Select, Space, Switch, Tooltip, Typography,
} from 'antd';
import {
  CloudUploadOutlined, FolderOpenOutlined, GithubOutlined, PlusOutlined,
  ProjectOutlined, SearchOutlined, SyncOutlined, UserOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../api.js';
import { fmtAgo } from '../util.js';
import { PageLoading, PageEmpty, PageError, BackToTop } from '../ui.jsx';
import { useInfiniteScroll } from '../hooks.js';

const PAGE_SIZE = 40;
const WEEKDAYS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];

function splitAuthorFilter(value) {
  if (Array.isArray(value)) {
    return value.map((v) => String(v).trim()).filter(Boolean);
  }
  return String(value || '').split(',').map((s) => s.trim()).filter(Boolean);
}

function authorSelectOptions(current, authors) {
  const list = Array.isArray(authors) ? authors : [];
  const selected = splitAuthorFilter(current);
  const missing = selected.filter((v) => !list.some((a) => a.author === v));
  return [
    ...missing.map((v) => ({ value: v, label: v })),
    ...list.map((a) => ({
      value: a.author,
      label: `${a.author}（${a.n}）${a.from_repo ? ' · 本仓库' : ''}`,
    })),
  ];
}

function mergeAuthors(...lists) {
  const by = new Map();
  lists.flat().filter(Boolean).forEach((a) => {
    if (!a?.author) return;
    const prev = by.get(a.author);
    if (!prev) {
      by.set(a.author, { ...a });
      return;
    }
    prev.n = Math.max(Number(prev.n) || 0, Number(a.n) || 0);
    if (a.from_repo) prev.from_repo = true;
  });
  return [...by.values()].sort((x, y) => (y.n - x.n) || x.author.localeCompare(y.author));
}

function AuthorFilterSelect({ value, onChange, authors, placeholder }) {
  const selected = splitAuthorFilter(value);
  return (
    <Select
      mode="multiple"
      allowClear
      showSearch
      optionFilterProp="label"
      style={{ width: '100%' }}
      placeholder={placeholder || '可多选上传人；留空 = 全部作者'}
      value={selected}
      onChange={(v) => onChange(splitAuthorFilter(v))}
      options={authorSelectOptions(selected, authors)}
    />
  );
}

function AddProjectModal({ open, onClose, onAdded }) {
  const { message } = AntApp.useApp();
  const [name, setName] = useState('');
  const [path, setPath] = useState('');
  const [authorFilter, setAuthorFilter] = useState([]);
  const [globalAuthors, setGlobalAuthors] = useState([]);
  const [repoAuthors, setRepoAuthors] = useState([]);
  const [busy, setBusy] = useState(false);
  const hasPicker = typeof window !== 'undefined' && !!window.pywebview?.api?.pick_folder;
  const authors = useMemo(() => mergeAuthors(globalAuthors, repoAuthors), [globalAuthors, repoAuthors]);

  useEffect(() => {
    if (open) { setName(''); setPath(''); setAuthorFilter([]); setRepoAuthors([]); }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    api('GET', '/api/report/authors').then((d) => setGlobalAuthors(d.authors || [])).catch(() => {});
  }, [open]);

  useEffect(() => {
    if (!open || !path.trim()) { setRepoAuthors([]); return; }
    let cancelled = false;
    const t = setTimeout(() => {
      const p = path.trim();
      api('GET', `/api/report/authors?path=${encodeURIComponent(p)}`)
        .then((d) => { if (!cancelled) setRepoAuthors(d.authors || []); })
        .catch(() => { if (!cancelled) setRepoAuthors([]); });
    }, 300);
    return () => { cancelled = true; clearTimeout(t); };
  }, [open, path]);

  const pick = async () => {
    try {
      const p = await window.pywebview.api.pick_folder();
      if (p) {
        setPath(p);
        if (!name.trim()) setName(p.split(/[\\/]/).filter(Boolean).pop() || '');
      }
    } catch { message.error('打开文件夹选择器失败'); }
  };

  const submit = async () => {
    if (!path.trim()) { message.warning('请先选择或输入仓库路径'); return; }
    setBusy(true);
    try {
      const picked = splitAuthorFilter(authorFilter);
      const d = await api('POST', '/api/report/projects', {
        path: path.trim(),
        name: name.trim() || undefined,
        author_filter: picked.length ? picked : undefined,
      });
      const s = await api('POST', `/api/report/projects/${d.project.id}/sync`);
      if (s.error) message.warning(`已添加，但首次同步失败：${s.error}`);
      else {
        message.success(picked.length
          ? `已添加，仅收集上传人「${picked.join('、')}」的 ${s.added} 条提交`
          : `已添加，同步到 ${s.added} 条历史提交`);
      }
      onAdded?.();
      onClose();
    } catch (e) { message.error(e.message); }
    setBusy(false);
  };

  return (
    <Modal
      open={open} onCancel={onClose} width={560} title="添加 Git 项目"
      footer={
        <Space>
          <Button onClick={onClose}>取消</Button>
          <Button type="primary" onClick={submit} loading={busy} disabled={!path.trim()}>添加并同步</Button>
        </Space>
      }
    >
      <Space direction="vertical" size={14} style={{ width: '100%', marginTop: 10 }}>
        <div>
          <div className="set-field-lbl">项目名</div>
          <Input placeholder="可留空，默认取文件夹名" value={name} onChange={(e) => setName(e.target.value)} maxLength={50} />
        </div>
        <div>
          <div className="set-field-lbl">
            <span style={{ color: 'var(--red)' }}>* </span>仓库路径
            {hasPicker && (
              <Button size="small" style={{ marginLeft: 8 }} icon={<FolderOpenOutlined />} onClick={pick}>选择文件夹</Button>
            )}
          </div>
          <Input
            placeholder={hasPicker ? '点击「选择文件夹」，或直接粘贴路径' : '本地 git 仓库绝对路径'}
            value={path}
            onChange={(e) => setPath(e.target.value)}
            onPressEnter={submit}
          />
        </div>
        <div>
          <div className="set-field-lbl">只同步上传人（可多选）</div>
          <AuthorFilterSelect
            value={authorFilter}
            onChange={setAuthorFilter}
            authors={authors}
          />
          <div className="sf-note" style={{ marginTop: 6 }}>
            只收集所选作者的提交进日报；留空 = 所有作者。选定仓库后会列出该仓库作者，之后可在项目卡片上修改。
          </div>
        </div>
        <div className="sf-note">添加后立即同步历史提交，之后每 5 分钟自动收集。</div>
      </Space>
    </Modal>
  );
}

/* 项目筛选条：少时横排，多时搜索 + 折叠滚动 */
function ProjectStrip({ projects, activeId, onSelect, onChanged, onRefresh }) {
  const { message } = AntApp.useApp();
  const [counts, setCounts] = useState({});
  const [addOpen, setAddOpen] = useState(false);
  const [syncing, setSyncing] = useState({});
  const [delTarget, setDelTarget] = useState(null);
  const [delEntries, setDelEntries] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [pq, setPq] = useState('');
  const [expanded, setExpanded] = useState(false);
  const [authorEdit, setAuthorEdit] = useState(null);
  const [authorEditVal, setAuthorEditVal] = useState([]);
  const [authorEditBusy, setAuthorEditBusy] = useState(false);
  const [editAuthors, setEditAuthors] = useState([]);

  const list = projects ?? [];
  const many = list.length > 6;
  const visible = useMemo(() => {
    const s = pq.trim().toLowerCase();
    if (!s) return list;
    return list.filter((p) => (
      p.name.toLowerCase().includes(s) || (p.path || '').toLowerCase().includes(s)
    ));
  }, [list, pq]);

  const loadCounts = useCallback(async () => {
    try {
      const d = await api('GET', '/api/report/projects');
      setCounts(d.today_commits || {});
      onChanged?.(d.projects);
    } catch { /* ignore */ }
  }, [onChanged]);

  useEffect(() => { loadCounts(); }, [loadCounts]);

  const openAuthorEdit = async (p) => {
    setAuthorEdit(p);
    setAuthorEditVal(splitAuthorFilter(p.author_filter));
    setEditAuthors([]);
    try {
      const [g, r] = await Promise.all([
        api('GET', '/api/report/authors'),
        api('GET', `/api/report/authors?path=${encodeURIComponent(p.path || '')}`),
      ]);
      setEditAuthors(mergeAuthors(g.authors || [], r.authors || []));
    } catch { /* ignore */ }
  };

  const saveAuthorEdit = async (alsoSync) => {
    const p = authorEdit;
    if (!p) return;
    setAuthorEditBusy(true);
    try {
      const picked = splitAuthorFilter(authorEditVal);
      await api('PUT', `/api/report/projects/${p.id}`, {
        author_filter: picked,
      });
      if (alsoSync) {
        const r = await api('POST', `/api/report/projects/${p.id}/sync`);
        if (r.error) message.warning(`已保存过滤，同步失败：${r.error}`);
        else message.success(`已保存过滤并同步，新增 ${r.added} 条`);
      } else {
        message.success(picked.length
          ? `已保存上传人「${picked.join('、')}」，下次同步生效`
          : '已清除上传人过滤（收集全部作者），下次同步生效');
      }
      setAuthorEdit(null);
      loadCounts();
      onRefresh?.();
    } catch (e) { message.error(e.message); }
    setAuthorEditBusy(false);
  };

  const sync = async (p) => {
    setSyncing((s) => ({ ...s, [p.id]: true }));
    try {
      const r = await api('POST', `/api/report/projects/${p.id}/sync`);
      if (r.error) message.error(`${p.name}：${r.error}`);
      else message.success(`${p.name}：收集 ${r.added} 条新提交`);
      loadCounts();
      onRefresh?.();
    } catch (e) { message.error(e.message); }
    setSyncing((s) => ({ ...s, [p.id]: false }));
  };

  const toggle = async (p, active) => {
    try {
      await api('PUT', `/api/report/projects/${p.id}`, { active });
      loadCounts();
      onRefresh?.();
    } catch (e) { message.error(e.message); }
  };

  const del = async () => {
    const p = delTarget;
    if (!p) return;
    setDeleting(true);
    try {
      await api('DELETE', `/api/report/projects/${p.id}`, { delete_entries: delEntries });
      message.success(delEntries ? '已删除项目及其 Git 提交记录' : '已删除项目（历史提交保留）');
      if (activeId === p.id) onSelect(null);
      setDelTarget(null);
      loadCounts();
      onRefresh?.();
    } catch (e) { message.error(e.message); }
    setDeleting(false);
  };

  return (
    <div className={`proj-strip fit-none${many ? ' many' : ''}`}>
      <div className="proj-strip-bar">
        <button type="button" className="proj-chip add" onClick={() => setAddOpen(true)}>
          <PlusOutlined /> 添加项目
          <span className="proj-n">{list.length}</span>
        </button>
        <button
          type="button"
          className={`proj-chip all${!activeId ? ' on' : ''}`}
          onClick={() => onSelect(null)}
        >
          全部仓库
        </button>
        {many && (
          <Input
            allowClear
            size="small"
            className="proj-filter"
            prefix={<SearchOutlined style={{ color: 'var(--text3)' }} />}
            placeholder="筛选项目"
            value={pq}
            onChange={(e) => setPq(e.target.value)}
          />
        )}
        <span className="proj-strip-note">
          点击筛选提交 · 共 {list.length} 个
          {activeId != null && ' · 已选 1 个'}
        </span>
        {many && (
          <Button
            type="text"
            size="small"
            onClick={() => setExpanded((v) => !v)}
          >
            {expanded ? '收起' : '展开'}
          </Button>
        )}
      </div>

      <div className={`proj-strip-scroll${expanded ? ' expanded' : ''}${many ? ' multi' : ''}`}>
        {visible.length === 0 && (
          <span className="proj-chip empty">{list.length === 0 ? '还没有监听仓库' : '没有匹配项目'}</span>
        )}
        {visible.map((p) => {
          const on = activeId === p.id;
          return (
            <div
              key={p.id}
              className={`proj-chip${on ? ' on' : ''}${p.active ? '' : ' off'}`}
              onClick={() => onSelect(on ? null : p.id)}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => { if (e.key === 'Enter') onSelect(on ? null : p.id); }}
            >
              <GithubOutlined className="proj-chip-ico" />
              <div className="proj-chip-body">
                <div className="proj-chip-name" title={p.path}>
                  {p.name}
                  {!p.active && <span className="proj-chip-off">停</span>}
                </div>
                <div className="proj-chip-meta">
                  <span className="proj-chip-meta-line">
                    今日 {counts[p.id] ?? 0}
                    <span> · {p.last_sync ? fmtAgo(p.last_sync) : '未同步'}</span>
                  </span>
                  {p.author_filter && (
                    <Tooltip title={`只同步：${p.author_filter.split(',').filter(Boolean).join('、')}`}>
                      <span className="proj-author-badge">
                        ↑ {(() => {
                          const list = p.author_filter.split(',').filter(Boolean);
                          if (list.length <= 1) return list[0] || '';
                          const head = list[0];
                          return list.join('、').length <= 14
                            ? list.join('、')
                            : `${head} +${list.length - 1}`;
                        })()}
                      </span>
                    </Tooltip>
                  )}
                </div>
              </div>
              <span className="proj-chip-acts" onClick={(e) => e.stopPropagation()}>
                <Tooltip title="修改只同步上传人">
                  <button
                    type="button"
                    className="proj-mini"
                    onClick={() => openAuthorEdit(p)}
                    aria-label="上传人过滤"
                  >
                    <UserOutlined />
                  </button>
                </Tooltip>
                <Tooltip title={p.active ? '停用同步' : '启用同步'}>
                  <Switch size="small" checked={p.active} onChange={(v) => toggle(p, v)} />
                </Tooltip>
                <Tooltip title="立即同步">
                  <button
                    type="button"
                    className="proj-mini"
                    onClick={() => sync(p)}
                    disabled={!!syncing[p.id]}
                    aria-label="同步"
                  >
                    <SyncOutlined spin={!!syncing[p.id]} />
                  </button>
                </Tooltip>
                <button
                  type="button"
                  className="proj-mini danger"
                  onClick={() => { setDelTarget(p); setDelEntries(false); }}
                  aria-label="删除"
                >
                  ×
                </button>
              </span>
            </div>
          );
        })}
      </div>

      <AddProjectModal
        open={addOpen}
        onClose={() => setAddOpen(false)}
        onAdded={() => { loadCounts(); onSelect(null); onRefresh?.(); }}
      />
      <Modal
        open={!!authorEdit}
        onCancel={() => setAuthorEdit(null)}
        width={480}
        title={`只同步上传人（可多选） · ${authorEdit?.name ?? ''}`}
        footer={
          <Space>
            <Button onClick={() => setAuthorEdit(null)}>取消</Button>
            <Button loading={authorEditBusy} onClick={() => saveAuthorEdit(false)}>
              保存
            </Button>
            <Button type="primary" loading={authorEditBusy} onClick={() => saveAuthorEdit(true)}>
              保存并同步
            </Button>
          </Space>
        }
      >
        <Space direction="vertical" size={10} style={{ width: '100%', marginTop: 10 }}>
          <div>
            <div className="set-field-lbl">只同步上传人</div>
            <AuthorFilterSelect
              value={authorEditVal}
              onChange={setAuthorEditVal}
              authors={editAuthors}
            />
          </div>
          <div className="sf-note">
            可多选；仅影响之后同步收集的提交；留空 = 全部作者。「保存并同步」会立刻按新过滤拉取。
          </div>
        </Space>
      </Modal>
      <Modal
        open={!!delTarget} onCancel={() => setDelTarget(null)} width={460}
        title={`删除项目「${delTarget?.name ?? ''}」`}
        okText="删除" okButtonProps={{ danger: true, loading: deleting }} onOk={del}
      >
        <Space direction="vertical" size={10} style={{ marginTop: 10, width: '100%' }}>
          <Checkbox checked={delEntries} onChange={(e) => setDelEntries(e.target.checked)}>
            同时删除该项目的 Git 提交记录
          </Checkbox>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {delEntries ? '提交将永久删除；日报已生成文字不受影响。' : '默认保留历史，条目显示为「已删除项目」。'}
          </Typography.Text>
        </Space>
      </Modal>
    </div>
  );
}

function CommitRow({ c }) {
  const hash = (c.ref || '').slice(0, 7);
  const time = c.detail ? c.detail.split(' · ')[0] : '';
  const author = (c.author || '').trim();
  return (
    <div className="commit-row">
      <span className="commit-dot" />
      <div className="commit-main">
        <div className="commit-msg">{c.content}</div>
        <div className="commit-sub">
          <span className="commit-repo"><GithubOutlined /> {c.project_name || '已删除项目'}</span>
          {author && (
            <Tooltip title={author}>
              <span className="commit-author">↑ {author}</span>
            </Tooltip>
          )}
          {time && <span>{time}</span>}
          {hash && <code className="c-hash-pill">{hash}</code>}
        </div>
      </div>
    </div>
  );
}

export default function GitPage({ initialQ }) {
  const { message } = AntApp.useApp();
  const [projects, setProjects] = useState(null);
  const [entries, setEntries] = useState([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [hasMore, setHasMore] = useState(true);
  const [loading, setLoading] = useState(false);
  const [loadErr, setLoadErr] = useState(false);
  const [repo, setRepo] = useState(null);
  const [author, setAuthor] = useState(null);
  const [authors, setAuthors] = useState([]);
  const [q, setQ] = useState('');
  const [range, setRange] = useState(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [syncingAll, setSyncingAll] = useState(false);
  const [stats, setStats] = useState(null);
  const listRef = useRef(null);
  const abortRef = useRef(0);

  useEffect(() => {
    if (initialQ) setQ(initialQ);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialQ]);

  const buildParams = useCallback((pageNum) => {
    const params = new URLSearchParams({
      source: 'git', order: 'desc',
      page: String(pageNum), page_size: String(PAGE_SIZE),
    });
    if (repo) params.set('project_id', String(repo));
    if (author) params.set('author', author);
    if (q && q.trim()) params.set('q', q.trim());
    if (range?.[0]) params.set('start_day', range[0].format('YYYY-MM-DD'));
    if (range?.[1]) params.set('end_day', range[1].format('YYYY-MM-DD'));
    return params;
  }, [repo, author, q, range]);

  const fetchPage = useCallback(async (pageNum, { append = false } = {}) => {
    const token = ++abortRef.current;
    setLoading(true);
    setLoadErr(false);
    try {
      const d = await api('GET', `/api/report/entries?${buildParams(pageNum)}`);
      if (token !== abortRef.current) return;
      setEntries((prev) => (append ? [...prev, ...d.entries] : d.entries));
      setTotal(d.total);
      setHasMore(pageNum * PAGE_SIZE < d.total);
      setPage(pageNum);
    } catch (e) {
      if (token === abortRef.current) {
        setLoadErr(true);
        if (!append) setEntries([]);
        message.error(e.message);
      }
    } finally {
      if (token === abortRef.current) setLoading(false);
    }
  }, [buildParams, message]);

  /* 筛选变化：重置列表 */
  useEffect(() => {
    setEntries([]);
    setPage(1);
    setHasMore(true);
    fetchPage(1, { append: false });
    if (listRef.current) listRef.current.scrollTop = 0;
  }, [fetchPage, reloadKey]);

  const loadMore = useCallback(async () => {
    if (loading || !hasMore) return;
    await fetchPage(page + 1, { append: true });
  }, [loading, hasMore, fetchPage, page]);

  useInfiniteScroll(listRef, { onLoadMore: loadMore, hasMore, loading });

  useEffect(() => {
    (async () => {
      try {
        const params = new URLSearchParams({ source: 'git', page_size: '1' });
        if (author) params.set('author', author);
        if (repo) params.set('project_id', String(repo));
        const [all, today, auth] = await Promise.all([
          api('GET', `/api/report/entries?${params}`),
          api('GET', `/api/report/entries?${params}&day=${dayjs().format('YYYY-MM-DD')}`),
          api('GET', '/api/report/authors'),
        ]);
        setStats({
          total: all.total,
          today: today.total,
          active: (projects ?? []).filter((p) => p.active).length,
          projects: (projects ?? []).length,
        });
        setAuthors(auth.authors || []);
      } catch { /* ignore */ }
    })();
  }, [projects, reloadKey, author, repo]);

  const syncAll = async () => {
    setSyncingAll(true);
    try {
      const results = await Promise.all(
        (projects ?? []).filter((p) => p.active)
          .map((p) => api('POST', `/api/report/projects/${p.id}/sync`)),
      );
      const added = results.reduce((a, r) => a + (r.added || 0), 0);
      message.success(`已同步，收集 ${added} 条新提交`);
      setReloadKey((k) => k + 1);
    } catch (e) { message.error(e.message); }
    setSyncingAll(false);
  };

  const groups = useMemo(() => {
    const out = [];
    entries.forEach((c) => {
      const last = out[out.length - 1];
      if (last && last.day === c.day) last.items.push(c);
      else out.push({ day: c.day, items: [c] });
    });
    return out;
  }, [entries]);

  const hasFilter = !!repo || !!author || !!(q && q.trim()) || !!(range && range[0]);
  const activeName = projects?.find((p) => p.id === repo)?.name;

  return (
    <div className="page-screen git-screen">
      <div className="fit-none page-bar">
        <span className="page-title" style={{ margin: 0 }}>
          Git 项目
          <span className="sub">滚动加载 · 无分页</span>
        </span>
        <span style={{ flex: 1 }} />
        <Button icon={<SyncOutlined spin={syncingAll} />} loading={syncingAll}
          disabled={!projects?.length} onClick={syncAll}>
          全部同步
        </Button>
      </div>

      <ProjectStrip
        projects={projects}
        activeId={repo}
        onSelect={setRepo}
        onChanged={setProjects}
        onRefresh={() => setReloadKey((k) => k + 1)}
      />

      <div className="fit-none git-stat-strip">
        <div className="git-stat"><b>{stats?.total ?? '—'}</b><span>总提交</span></div>
        <div className="git-stat"><b>{stats?.today ?? '—'}</b><span>今日</span></div>
        <div className="git-stat"><b>{stats?.active ?? '—'}</b><span>活跃仓库</span></div>
        <div className="git-stat"><b>{stats?.projects ?? '—'}</b><span>监听项目</span></div>
      </div>

      <div className="card commits-card">
        <div className="commits-toolbar">
          <span className="commits-toolbar-title">
            提交记录
            {activeName && <span className="tag-soft blue" style={{ marginLeft: 8 }}>{activeName}</span>}
          </span>
          <Select
            allowClear
            style={{ minWidth: 140 }}
            placeholder="全部仓库"
            value={repo}
            onChange={setRepo}
            options={(projects ?? []).map((p) => ({ value: p.id, label: p.name }))}
          />
          <Select
            allowClear
            style={{ minWidth: 140 }}
            placeholder="全部上传人"
            value={author}
            onChange={setAuthor}
            showSearch
            optionFilterProp="label"
            options={authors.map((a) => ({ value: a.author, label: `${a.author}（${a.n}）` }))}
          />
          <DatePicker.RangePicker
            value={range}
            onChange={setRange}
            style={{ minWidth: 220 }}
          />
          <Input
            allowClear
            style={{ width: 180 }}
            prefix={<SearchOutlined style={{ color: 'var(--text3)' }} />}
            placeholder="搜索提交"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          {hasFilter && (
            <Button type="link" size="small" onClick={() => { setRepo(null); setAuthor(null); setQ(''); setRange(null); }}>
              清除筛选
            </Button>
          )}
          <span style={{ marginLeft: 'auto', fontSize: 12, color: 'var(--text3)' }}>
            已加载 <b style={{ color: 'var(--text)' }}>{entries.length}</b> / {total}
            {author && <span className="tag-soft blue" style={{ marginLeft: 8 }}>{author}</span>}
          </span>
        </div>

        <div className="commit-list git-scroll" ref={listRef}>
          {entries.length === 0 && loadErr ? (
            <PageError onRetry={() => fetchPage(1, { append: false })} />
          ) : entries.length === 0 && loading ? (
            <PageLoading minHeight={120} />
          ) : entries.length === 0 ? (
            <PageEmpty description={hasFilter ? '没有符合条件的提交' : '还没有提交记录'} minHeight={40} />
          ) : (
            <>
              {groups.map((g) => {
                const d = dayjs(g.day);
                return (
                  <div key={g.day} className="commit-day">
                    <div className="entry-day-head">
                      <span>{g.day} {WEEKDAYS[d.day()]}</span>
                      <span className="day-count">{g.items.length} 条</span>
                    </div>
                    {g.items.map((c) => <CommitRow key={c.id} c={c} />)}
                  </div>
                );
              })}
              <div className="scroll-load-end">
                {loading && <span className="scroll-load-text">加载中…</span>}
                {!loading && !hasMore && entries.length > 0 && (
                  <span className="scroll-load-text">已加载全部 {total} 条</span>
                )}
              </div>
            </>
          )}
        </div>
        <BackToTop containerRef={listRef} />
      </div>
    </div>
  );
}
