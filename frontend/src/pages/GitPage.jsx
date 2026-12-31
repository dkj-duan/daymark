import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, Button, DatePicker, Select, Tooltip } from 'antd';
import {
  CheckSquareOutlined, CopyOutlined, EyeOutlined, FileTextOutlined,
  GithubOutlined, RobotOutlined, SyncOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../lib/api.js';
import PageHead from '../components/PageHead.jsx';
import AiModelControl from '../components/AiModelControl.jsx';
import SearchInput from '../components/SearchInput.jsx';
import { PageEmpty, PageError, BackToTop } from '../lib/ui.jsx';
import { useInfiniteScroll } from '../hooks/index.js';
import ProjectRail from '../features/git/ProjectRail.jsx';
import GitHeatmapStrip from '../features/git/GitHeatmapStrip.jsx';
import CommitDetailDrawer from '../features/git/CommitDetailDrawer.jsx';
import AiSummaryModal from '../features/git/AiSummaryModal.jsx';
import { projectWorkspaceHref } from '../features/git/projectWorkspace.js';
import {
  COMMIT_TYPES, QUICK_RANGES, WEEKDAYS, commitTone, defaultTodoDue, matchQuickRangeKey,
} from '../features/git/gitUtils.js';

function CommitListSkeleton() {
  const groups = [[68, 52, 78], [62, 74, 48], [66, 56]];
  return (
    <div className="gt-commit-skel" aria-label="正在加载提交记录">
      {groups.map((widths, g) => (
        <div className="gt-skel-day" key={g}>
          <div className="gt-skel-day-head">
            <span className="gt-skel-bar" style={{ width: 112, height: 13 }} />
            <span className="gt-skel-pill" style={{ width: 38, height: 18 }} />
          </div>
          {widths.map((w, idx) => (
            <div className="gt-skel-commit" key={idx}>
              <span className="gt-skel-dot" />
              <div className="gt-skel-commit-main">
                <span className="gt-skel-bar" style={{ width: `${w}%`, height: 14 }} />
                <div className="gt-skel-commit-sub">
                  <span className="gt-skel-pill" style={{ width: 72, height: 16 }} />
                  <span className="gt-skel-bar" style={{ width: 52, height: 12 }} />
                  <span className="gt-skel-pill" style={{ width: 54, height: 16 }} />
                </div>
              </div>
            </div>
          ))}
        </div>
      ))}
    </div>
  );
}

function GitPageSkeleton() {
  return (
    <div className="page-screen git-screen gt-full-skel" aria-label="正在加载 Git 项目">
      <div className="gt-skel-pagehead">
        <div className="gt-skel-ph-top">
          <div className="gt-skel-ph-title">
            <span className="gt-skel-bar" style={{ width: 36, height: 36, borderRadius: 10 }} />
            <div className="gt-skel-ph-txt">
              <span className="gt-skel-bar" style={{ width: 118, height: 22 }} />
              <span className="gt-skel-bar" style={{ width: 224, height: 12 }} />
            </div>
          </div>
          <div className="gt-skel-ph-acts">
            <span className="gt-skel-bar" style={{ width: 92, height: 32, borderRadius: 10 }} />
            <span className="gt-skel-bar" style={{ width: 116, height: 32, borderRadius: 10 }} />
            <span className="gt-skel-bar" style={{ width: 88, height: 32, borderRadius: 10 }} />
            <span className="gt-skel-bar" style={{ width: 96, height: 32, borderRadius: 10 }} />
          </div>
        </div>
        <div className="gt-skel-ph-stats">
          <span className="gt-skel-bar" style={{ width: 268, height: 13 }} />
        </div>
      </div>

      <div className="gt-body">
        <aside className="gt-rail">
          <div className="gt-rail-head">
            <div className="gt-rail-btns">
              <span className="gt-skel-bar" style={{ height: 31, borderRadius: 10 }} />
              <span className="gt-skel-bar" style={{ width: 82, height: 31, borderRadius: 10 }} />
              <span className="gt-skel-bar" style={{ width: 31, height: 31, borderRadius: 10 }} />
            </div>
            <span className="gt-skel-bar" style={{ width: '100%', height: 32, borderRadius: 10 }} />
          </div>
          <div className="gt-skel-rail">
            <div className="gt-skel-proj all">
              <span className="gt-skel-bar" style={{ width: 84, height: 14 }} />
              <span className="gt-skel-pill" style={{ width: 42, height: 17, marginLeft: 'auto' }} />
            </div>
            {[74, 58, 82, 64, 70, 56, 76, 62].map((w, idx) => (
              <div className="gt-skel-proj" key={idx}>
                <div className="gt-skel-proj-top">
                  <span className="gt-skel-dot" />
                  <span className="gt-skel-bar" style={{ width: `${w}%`, height: 13 }} />
                  <span className="gt-skel-pill" style={{ width: 26, height: 14, marginLeft: 'auto' }} />
                </div>
                <div className="gt-skel-proj-sub">
                  <span className="gt-skel-pill" style={{ width: 64, height: 16 }} />
                  <span className="gt-skel-pill" style={{ width: 34, height: 16 }} />
                </div>
              </div>
            ))}
          </div>
        </aside>

        <div className="gt-main-col">
          <section className="gt-heat-card">
            <div className="gt-heat-head">
              <div className="gt-heat-summary">
                <span className="gt-skel-bar" style={{ width: 102, height: 15 }} />
                <span className="gt-skel-bar" style={{ width: 152, height: 14 }} />
              </div>
              <div className="gt-type-dist">
                <span className="gt-skel-bar" style={{ flex: 1, minWidth: 84, maxWidth: 240, height: 7, borderRadius: 999 }} />
                <div className="gt-type-legend">
                  {[52, 46, 44, 44, 48].map((w, i) => (
                    <span key={i} className="gt-skel-pill" style={{ width: w, height: 18 }} />
                  ))}
                </div>
              </div>
              <span className="gt-skel-pill" style={{ width: 52, height: 22, marginLeft: 'auto' }} />
            </div>
            <div className="gt-heat-collapse">
              <div className="gt-heat-inner">
                <div className="gt-heat-grid-wrap">
                  <div className="gt-heat-weekdays" aria-hidden="true">
                    <span>一</span><span /><span>三</span><span /><span>五</span><span /><span>日</span>
                  </div>
                  <div className="gt-heat-scroll">
                    <div className="gt-heat-months" aria-hidden="true" />
                    <div className="gt-heat-grid">
                      {Array.from({ length: 53 }, (_, ci) => (
                        <div key={ci} className="gt-heat-col">
                          {Array.from({ length: 7 }, (__, ri) => (
                            <span key={ri} className="gt-heat-cell gt-skel-cell" />
                          ))}
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </section>

          <div className="gt-panel commits-card">
            <div className="gt-toolbar-stack">
              <div className="gt-toolbar-row">
                <span className="gt-skel-bar" style={{ width: 226, height: 28, borderRadius: 8 }} />
                <span className="gt-skel-bar" style={{ width: 210, height: 26, borderRadius: 8 }} />
                <span className="gt-skel-bar" style={{ width: 132, height: 26, borderRadius: 8 }} />
                <span className="gt-skel-bar" style={{ width: 176, height: 26, borderRadius: 8 }} />
                <span className="gt-skel-bar" style={{ width: 82, height: 26, borderRadius: 8 }} />
              </div>
              <div className="gt-toolbar-row sub">
                <div className="gt-type-pills">
                  {[48, 52, 48, 52, 52, 52].map((w, i) => (
                    <span key={i} className="gt-skel-pill" style={{ width: w, height: 22 }} />
                  ))}
                </div>
                <span className="gt-skel-bar" style={{ width: 92, height: 13 }} />
              </div>
            </div>
            <div className="commit-list">
              <CommitListSkeleton />
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

const PAGE_SIZE = 40;

function CommitRow({ c, selected, onOpen, onCreateTodo, onSaveNote }) {
  const { message } = AntApp.useApp();
  const hash = (c.ref || '').slice(0, 7);
  const time = c.detail ? c.detail.split(' · ')[0] : '';
  const author = (c.author || '').trim();
  const tone = commitTone(c.content);

  const copySha = async (e) => {
    e.stopPropagation();
    if (!c.ref) return;
    try {
      if (!navigator.clipboard?.writeText) throw new Error('clipboard unavailable');
      await navigator.clipboard.writeText(c.ref);
      message.success(`已复制完整 SHA ${hash}…`);
    } catch { message.warning('复制失败，请手动选择 SHA'); }
  };

  return (
    <div
      className={`commit-row${selected ? ' is-selected' : ''}`}
      role="button"
      tabIndex={0}
      onClick={() => onOpen(c)}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          onOpen(c);
        }
      }}
    >
      <span className={`commit-dot commit-dot-${tone}`} />
      <div className="commit-main">
        <div className="commit-msg">{c.content}</div>
        <div className="commit-sub">
          <span className="commit-repo"><GithubOutlined /> {c.project_name || '已删除项目'}</span>
          {author && (
            <Tooltip title={author}>
              <span className="commit-author">↑ {author}</span>
            </Tooltip>
          )}
          {time && <span className="commit-time">{time}</span>}
          {hash && (
            <code
              className="c-hash-pill"
              role="button"
              tabIndex={0}
              title="点击复制完整 SHA"
              onClick={copySha}
              onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') copySha(e); }}
            >
              {hash}
            </code>
          )}
        </div>
      </div>

      <div className="commit-quick" onClick={(e) => e.stopPropagation()}>
        <Tooltip title="查看提交详情与 Diff">
          <button type="button" className="gt-row-act" onClick={() => onOpen(c)} aria-label="查看 Diff">
            <EyeOutlined />
          </button>
        </Tooltip>
        <Tooltip title="转为待办">
          <button type="button" className="gt-row-act" onClick={() => onCreateTodo(c)} aria-label="转为待办">
            <CheckSquareOutlined />
          </button>
        </Tooltip>
        <Tooltip title="存入笔记">
          <button type="button" className="gt-row-act" onClick={() => onSaveNote(c)} aria-label="存入笔记">
            <FileTextOutlined />
          </button>
        </Tooltip>
        {hash && (
          <Tooltip title="复制完整 SHA">
            <button type="button" className="gt-row-act" onClick={copySha} aria-label="复制 SHA">
              <CopyOutlined />
            </button>
          </Tooltip>
        )}
      </div>
    </div>
  );
}

export default function GitPage({ initialQ, initialProjectId, go }) {
  const { message } = AntApp.useApp();
  const [projects, setProjects] = useState(null);
  const [statuses, setStatuses] = useState({});
  const [statusLoading, setStatusLoading] = useState(false);
  const [heatmap, setHeatmap] = useState(null);

  const [entries, setEntries] = useState([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [hasMore, setHasMore] = useState(true);
  const [loading, setLoading] = useState(false);
  const [loadErr, setLoadErr] = useState(false);

  const [repo, setRepo] = useState(initialProjectId || null);
  const [author, setAuthor] = useState(null);
  const [authors, setAuthors] = useState([]);
  const [q, setQ] = useState('');
  const [range, setRange] = useState(null);
  const [selectedDay, setSelectedDay] = useState(null);
  const [commitType, setCommitType] = useState('all');
  const [hideMerges, setHideMerges] = useState(false);

  const [reloadKey, setReloadKey] = useState(0);
  const [syncingAll, setSyncingAll] = useState(false);
  const [stats, setStats] = useState(null);
  const [activeCommit, setActiveCommit] = useState(null);
  const [aiOpen, setAiOpen] = useState(false);

  // 首屏整页骨架屏扫光至少停留 0.5s，且等首轮核心数据就绪后再一次性切入，避免逐块闪烁
  const [minHoldDone, setMinHoldDone] = useState(false);
  const [bootTimeout, setBootTimeout] = useState(false);
  const [bootRevealed, setBootRevealed] = useState(false);

  const listRef = useRef(null);
  const abortRef = useRef(0);

  useEffect(() => {
    const tHold = setTimeout(() => setMinHoldDone(true), 500);
    const tCap = setTimeout(() => setBootTimeout(true), 1800);
    return () => {
      clearTimeout(tHold);
      clearTimeout(tCap);
    };
  }, []);

  const initialDataReady = (projects !== null && (heatmap !== null || loadErr) && !loading) || bootTimeout;
  useEffect(() => {
    if (!bootRevealed && minHoldDone && initialDataReady) {
      setBootRevealed(true);
    }
  }, [bootRevealed, minHoldDone, initialDataReady]);

  useEffect(() => {
    if (initialQ) setQ(initialQ);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialQ]);

  useEffect(() => {
    if (initialProjectId) {
      setRepo(initialProjectId);
      setSelectedDay(null);
    }
  }, [initialProjectId]);

  const fetchStatuses = useCallback(async (projectId = null) => {
    setStatusLoading(true);
    try {
      const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : '';
      const d = await api('GET', `/api/git/status${qs}`);
      if (projectId) {
        setStatuses((prev) => ({ ...prev, ...(d.statuses || {}) }));
      } else {
        setStatuses(d.statuses || {});
      }
    } catch { /* ignore */ }
    setStatusLoading(false);
  }, []);

  useEffect(() => {
    if (projects && projects.length > 0) {
      fetchStatuses();
    } else if (projects && projects.length === 0) {
      setStatuses({});
    }
  }, [projects?.length, fetchStatuses]);

  const buildParams = useCallback((pageNum) => {
    const params = new URLSearchParams({
      source: 'git',
      order: 'desc',
      page: String(pageNum),
      page_size: String(PAGE_SIZE),
    });
    if (repo) params.set('project_id', String(repo));
    if (author) params.set('author', author);
    if (q && q.trim()) params.set('q', q.trim());
    if (commitType && commitType !== 'all') params.set('commit_type', commitType);
    if (hideMerges) params.set('hide_merges', '1');
    if (selectedDay) {
      params.set('day', selectedDay);
    } else {
      if (range?.[0]) params.set('start_day', range[0].format('YYYY-MM-DD'));
      if (range?.[1]) params.set('end_day', range[1].format('YYYY-MM-DD'));
    }
    return params;
  }, [repo, author, q, range, selectedDay, commitType, hideMerges]);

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
    let cancelled = false;
    (async () => {
      try {
        const params = new URLSearchParams({ source: 'git', page_size: '1' });
        if (author) params.set('author', author);
        if (repo) params.set('project_id', String(repo));
        if (hideMerges) params.set('hide_merges', '1');

        const hmParams = new URLSearchParams({ days: '364' });
        if (repo) hmParams.set('project_id', String(repo));
        if (author) hmParams.set('author', author);
        if (hideMerges) hmParams.set('hide_merges', '1');

        const [all, today, auth, hm] = await Promise.all([
          api('GET', `/api/report/entries?${params}`),
          api('GET', `/api/report/entries?${params}&day=${dayjs().format('YYYY-MM-DD')}`),
          api('GET', '/api/report/authors'),
          api('GET', `/api/git/heatmap?${hmParams}`),
        ]);
        if (cancelled) return;
        setStats({
          total: all.total,
          today: today.total,
          active: projects ? projects.filter((p) => p.active).length : null,
          projects: projects ? projects.length : null,
        });
        setAuthors(auth.authors || []);
        setHeatmap(hm);
      } catch { /* ignore */ }
    })();
    return () => { cancelled = true; };
  }, [projects, reloadKey, author, repo, hideMerges]);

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
      fetchStatuses();
    } catch (e) { message.error(e.message); }
    setSyncingAll(false);
  };

  const createTodoFromCommit = async (commit, detail = null) => {
    const repoName = detail?.project_name || commit.project_name || 'Git';
    const subject = detail?.subject || commit.content || '跟进提交';
    const sha = (detail?.short_ref || commit.ref || '').slice(0, 7);
    const due = defaultTodoDue();
    const notesLines = [
      `来源仓库：${repoName}${sha ? ` (${sha})` : ''}`,
      commit.author ? `提交人：${commit.author}` : '',
      detail?.body ? `\n${detail.body}` : '',
      detail?.files?.length ? `\n改动文件（${detail.files.length}）：\n${detail.files.slice(0, 12).map((f) => `- ${f.path}`).join('\n')}` : '',
    ].filter(Boolean);
    try {
      await api('POST', '/api/todos', {
        title: `[${repoName}] ${subject}`.slice(0, 180),
        notes: notesLines.join('\n').slice(0, 2000),
        due_at: due.valueOf(),
        remind_at: Math.max(Date.now(), due.subtract(2, 'hour').valueOf()),
        priority: 1,
      });
      message.success(`已转为待办 · 截止 ${due.format('M月D日 HH:mm')}`);
    } catch (e) { message.error(e.message); }
  };

  const saveNoteFromCommit = async (commit, detail = null) => {
    const repoName = detail?.project_name || commit.project_name || 'Git';
    const subject = detail?.subject || commit.content || 'Git 提交记录';
    const sha = (detail?.ref || commit.ref || '').slice(0, 7);
    const bodyLines = [
      `- **仓库**：${repoName}`,
      sha ? `- **提交**：\`${sha}\`` : '',
      (detail?.author || commit.author) ? `- **作者**：${detail?.author || commit.author}` : '',
      commit.day ? `- **日期**：${commit.day}` : '',
      detail?.body ? `\n### 说明\n\n${detail.body}` : '',
      detail?.files?.length
        ? `\n### 改动文件（+${detail.stats?.added ?? 0} / -${detail.stats?.deleted ?? 0}）\n\n${detail.files.map((f) => `- \`${f.path}\` (+${f.added} / -${f.deleted})`).join('\n')}`
        : '',
    ].filter(Boolean);
    try {
      await api('POST', '/api/notes', {
        title: `[${repoName}] ${subject}`.slice(0, 80),
        body: bodyLines.join('\n'),
        tags: `Git,${repoName}`,
        day: dayjs().format('YYYY-MM-DD'),
      });
      message.success('已存入笔记');
    } catch (e) { message.error(e.message); }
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

  const activeProject = projects?.find((p) => p.id === repo) || null;
  const activeName = activeProject?.name;
  const activeGithubSlug = activeProject?.github_slug || '';
  const quickKey = selectedDay ? 'custom' : matchQuickRangeKey(range);
  const hasFilter = !!repo || !!author || !!(q && q.trim()) || !!(range && range[0])
    || !!selectedDay || commitType !== 'all' || hideMerges;

  const clearAllFilters = () => {
    setRepo(null);
    setAuthor(null);
    setQ('');
    setRange(null);
    setSelectedDay(null);
    setCommitType('all');
    setHideMerges(false);
  };

  const dirtyRepos = Object.values(statuses).filter((s) => s?.ok && s.dirty > 0).length;

  return (
    <div className="gt-page-host">
      {!bootRevealed && <GitPageSkeleton />}
      <div className={`page-screen git-screen${bootRevealed ? ' gt-page-reveal' : ' is-booting'}`}>
      <PageHead
        icon={<GithubOutlined />}
        title="Git 项目"
        sub="实时工作区 · Diff 预览 · AI 总结 · 自动进日报"
        statsLabel="Git 统计"
        stats={(
          <>
            <b>{stats?.total ?? '—'}</b> 总提交
            {' · '}
            <b>{stats?.today ?? '—'}</b> 今日
            {' · '}
            <b>{stats?.active ?? '—'}</b>/{stats?.projects ?? '—'} 监听
            {dirtyRepos > 0 && (
              <>
                {' · '}
                <span className="gt-head-dirty">{dirtyRepos} 仓有未提交改动</span>
              </>
            )}
          </>
        )}
        acts={(
          <>
            <Button icon={<GithubOutlined />} disabled={!projects?.length}
              onClick={() => go(projectWorkspaceHref(activeProject?.id))}>项目视图</Button>
            {activeGithubSlug && (
              <Tooltip title={`在 GitHub 工作台打开 ${activeGithubSlug}`}>
                <Button
                  icon={<GithubOutlined />}
                  onClick={() => go?.(`#/trending?tab=my-repos&repo=${encodeURIComponent(activeGithubSlug)}`)}
                >
                  GitHub 工作台
                </Button>
              </Tooltip>
            )}
            <AiModelControl scene="git" />
            <Button
              type="primary"
              ghost
              icon={<RobotOutlined />}
              disabled={!projects?.length}
              onClick={() => setAiOpen(true)}
            >
              AI 总结
            </Button>
            <Button
              icon={<SyncOutlined spin={syncingAll} />}
              disabled={!projects?.length || syncingAll}
              onClick={syncAll}
            >
              全部同步
            </Button>
          </>
        )}
      />

      <div className="gt-body">
        <ProjectRail
          projects={projects}
          statuses={statuses}
          statusLoading={statusLoading}
          activeId={repo}
          onSelect={(id) => { setRepo(id); setSelectedDay(null); }}
          onChanged={setProjects}
          onRefresh={() => setReloadKey((k) => k + 1)}
          onRefreshStatus={fetchStatuses}
        />

        <div className="gt-main-col">
          <GitHeatmapStrip
            data={heatmap}
            selectedDay={selectedDay}
            activeType={commitType}
            onSelectDay={(d) => {
              setSelectedDay(d);
              if (d) setRange(null);
            }}
            onSelectType={setCommitType}
          />

          <div className={`gt-panel commits-card${loading ? ' is-loading' : ''}`}>
            <div className="gt-toolbar-stack">
              <div className="gt-toolbar-row">
                <div className="gt-seg-pills" role="tablist" aria-label="快捷时间范围">
                  {QUICK_RANGES.map((item) => (
                    <button
                      key={item.key}
                      type="button"
                      role="tab"
                      aria-selected={quickKey === item.key}
                      className={`gt-pill${quickKey === item.key ? ' on' : ''}`}
                      onClick={() => {
                        setSelectedDay(null);
                        setRange(item.get());
                      }}
                    >
                      {item.label}
                    </button>
                  ))}
                </div>

                <DatePicker.RangePicker
                  size="small"
                  value={range}
                  onChange={(v) => { setSelectedDay(null); setRange(v); }}
                  style={{ width: 210 }}
                />

                <Select
                  size="small"
                  allowClear
                  style={{ minWidth: 132 }}
                  placeholder="全部上传人"
                  value={author}
                  onChange={setAuthor}
                  showSearch
                  optionFilterProp="label"
                  options={authors.map((a) => ({ value: a.author, label: `${a.author}（${a.n}）` }))}
                />

                <SearchInput
                  size="small"
                  style={{ width: 176 }}
                  placeholder="搜索提交说明…"
                  value={q}
                  onChange={(e) => setQ(e.target.value)}
                />

                <button
                  type="button"
                  className={`gt-toggle-chip${hideMerges ? ' on' : ''}`}
                  onClick={() => setHideMerges((v) => !v)}
                  title="隐藏 Merge 合并提交"
                >
                  隐藏 Merge
                </button>
              </div>

              <div className="gt-toolbar-row sub">
                <div className="gt-type-pills" role="tablist" aria-label="提交类型筛选">
                  {COMMIT_TYPES.map((t) => (
                    <button
                      key={t.key}
                      type="button"
                      role="tab"
                      aria-selected={commitType === t.key}
                      className={`gt-type-pill${commitType === t.key ? ' on' : ''}`}
                      onClick={() => setCommitType(t.key)}
                    >
                      {t.key !== 'all' && <i className={`commit-dot commit-dot-${t.key}`} />}
                      <span>{t.label}</span>
                    </button>
                  ))}
                </div>

                <div className="gt-toolbar-meta">
                  {activeName && <span className="tag-soft blue">{activeName}</span>}
                  {selectedDay && (
                    <button
                      type="button"
                      className="gt-day-chip"
                      onClick={() => setSelectedDay(null)}
                      title="点击取消日期筛选"
                    >
                      {selectedDay} ×
                    </button>
                  )}
                  {hasFilter && (
                    <Button type="link" size="small" onClick={clearAllFilters} style={{ paddingInline: 4 }}>
                      清除筛选
                    </Button>
                  )}
                  <span className="gt-toolbar-count">
                    已加载 <b>{entries.length}</b> / {total}
                  </span>
                </div>
              </div>
            </div>

            <div className="commit-list git-scroll" ref={listRef}>
              {entries.length === 0 && loadErr ? (
                <PageError onRetry={() => fetchPage(1, { append: false })} />
              ) : entries.length === 0 && loading ? (
                <CommitListSkeleton />
              ) : entries.length === 0 ? (
                <PageEmpty description={hasFilter ? '没有符合条件的提交' : '还没有提交记录'} minHeight={40} />
              ) : (
                <>
                  {groups.map((g, gi) => {
                    const d = dayjs(g.day);
                    return (
                      <div
                        key={g.day}
                        className="commit-day"
                        style={{ '--d': `${Math.min(gi, 6) * 28}ms` }}
                      >
                        <div className="gt-day-head">
                          <span>{g.day} {WEEKDAYS[d.day()]}</span>
                          <span className="day-count">{g.items.length} 条</span>
                        </div>
                        {g.items.map((c) => (
                          <CommitRow
                            key={c.id}
                            c={c}
                            selected={activeCommit?.id === c.id}
                            onOpen={setActiveCommit}
                            onCreateTodo={createTodoFromCommit}
                            onSaveNote={saveNoteFromCommit}
                          />
                        ))}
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
      </div>

      <CommitDetailDrawer
        commit={activeCommit}
        onClose={() => setActiveCommit(null)}
        onCreateTodo={createTodoFromCommit}
        onSaveNote={saveNoteFromCommit}
      />

      <AiSummaryModal
        open={aiOpen}
        onClose={() => setAiOpen(false)}
        projects={projects}
        authors={authors}
        initialRepo={repo}
        initialAuthor={author}
        initialRange={range}
        initialDay={selectedDay}
        initialType={commitType}
        initialHideMerges={hideMerges}
        initialQ={q}
        go={go}
      />
      </div>
    </div>
  );
}
