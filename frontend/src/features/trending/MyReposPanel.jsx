import React, { useEffect, useMemo, useState } from 'react';
import { usePagePending } from '../../components/PagePreparation.jsx';
import {
  Alert, App as AntApp, Button, Checkbox, Empty, Form, Input, Modal, Radio, Segmented, Select, Spin, Tooltip,
} from 'antd';
import {
  BranchesOutlined, DashboardOutlined, FolderOutlined, GithubOutlined, LockOutlined,
  PlusOutlined, ReloadOutlined, RobotOutlined, StarFilled, StarOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../../lib/api.js';
import SearchInput from '../../components/SearchInput.jsx';
import RepoDashboard from './RepoDashboard.jsx';
import RepoWorkspace from './RepoWorkspace.jsx';
import { RepoRailSkeleton, RepoWorkspaceShellSkeleton } from './RepoWorkspaceParts.jsx';
import { REPOS_API, WORKSPACE_API, buildRepoContext, formatContext, readRepo } from './repoWorkspace.js';
import '../../styles/repo-workspace.css';

const GITIGNORE_OPTIONS = ['Python', 'Node', 'Go', 'Rust', 'Java', 'C++', 'VisualStudio', 'macOS', 'Windows']
  .map((v) => ({ value: v, label: v }));
const LICENSE_OPTIONS = [
  { value: 'mit', label: 'MIT' },
  { value: 'apache-2.0', label: 'Apache 2.0' },
  { value: 'gpl-3.0', label: 'GPL 3.0' },
  { value: 'bsd-3-clause', label: 'BSD 3-Clause' },
  { value: 'mpl-2.0', label: 'MPL 2.0' },
];

function preferenceKey(login, key) {
  return `vigil:github-workspace:${login}:${key}`;
}

function storedPins(login) {
  try {
    const ids = JSON.parse(localStorage.getItem(preferenceKey(login, 'pinned')) || '[]');
    return Array.isArray(ids) ? ids : [];
  } catch {
    return [];
  }
}

function formatCompactCount(n) {
  if (!n) return '0';
  if (n >= 1000) return `${(n / 1000).toFixed(1).replace(/\.0$/, '')}k`;
  return String(n);
}

function RateLimitBar({ info, onRefresh }) {
  if (!info?.limit) return null;
  const pct = Math.max(0, Math.min(100, Math.round((info.remaining / info.limit) * 100)));
  const low = pct < 15;
  const resetText = info.reset ? dayjs(info.reset * 1000).format('HH:mm') : '';
  return (
    <div className={`repo-work-rate-bar${low ? ' is-low' : ''}`}>
      <Tooltip title={`GitHub API 配额：剩余 ${info.remaining} / ${info.limit}${resetText ? `（${resetText} 重置）` : ''}，点击刷新`}>
        <button type="button" className="repo-work-rate-btn" onClick={onRefresh}>
          <span>API 配额 {info.remaining}/{info.limit}</span>
          {resetText && <span className="repo-work-rate-reset">{resetText} 重置</span>}
          <span className="repo-work-rate-track"><i style={{ width: `${pct}%` }} /></span>
        </button>
      </Tooltip>
    </div>
  );
}

function RepositoryRail({
  login, count, items, pinned, active, dashboardActive, onOpenDashboard,
  filter, setFilter, visFilter, setVisFilter, sortBy, setSortBy,
  affiliation, setAffiliation, rateLimit, onRefreshRate,
  select, create, refresh, canWrite, loading,
}) {
  const groups = [
    { label: '已置顶', repos: items.filter((repo) => pinned.includes(String(repo.id))), pinned: true },
    { label: '仓库', repos: items.filter((repo) => !pinned.includes(String(repo.id))), pinned: false },
  ];
  return (
    <aside className="repo-work-rail card" aria-label="个人仓库列表">
      <div className="repo-work-rail-head">
        <div className="repo-work-account">
          <span className="repo-work-account-icon"><GithubOutlined /></span>
          <div className="repo-work-account-name">
            <strong title={login}>{login}</strong>
            <span>{count} 个{affiliation === 'all' ? '可见仓库' : '个人仓库'}</span>
          </div>
          <Tooltip title="刷新仓库">
            <Button size="small" type="text" icon={<ReloadOutlined spin={loading} />}
              aria-label="刷新仓库" disabled={loading} onClick={refresh} />
          </Tooltip>
        </div>
        <div className="repo-work-rail-tools">
          <SearchInput size="small" aria-label="搜索个人仓库" placeholder="搜索仓库"
            value={filter} onChange={(e) => setFilter(e.target.value)} />
          <Tooltip title="新建仓库">
            <Button size="small" type="primary" icon={<PlusOutlined />}
              aria-label="新建仓库" disabled={!canWrite} onClick={create} />
          </Tooltip>
        </div>
        <div className="repo-work-rail-filters">
          <Segmented
            size="small"
            value={visFilter}
            onChange={setVisFilter}
            options={[
              { value: 'all', label: '全部' },
              { value: 'public', label: '公开' },
              { value: 'private', label: '私有' },
            ]}
          />
          <Select
            size="small"
            aria-label="仓库排序"
            value={sortBy}
            onChange={setSortBy}
            popupMatchSelectWidth={false}
            options={[
              { value: 'updated', label: '最近更新' },
              { value: 'stars', label: '星标' },
              { value: 'name', label: '名称' },
            ]}
          />
        </div>
        <Segmented
          size="small"
          block
          value={affiliation}
          onChange={setAffiliation}
          options={[
            { value: 'owner', label: '仅我拥有' },
            { value: 'all', label: '含协作与组织' },
          ]}
        />
      </div>
      <div className="repo-work-rail-list">
        <button
          type="button"
          className={`repo-work-rail-item repo-work-rail-dash${dashboardActive ? ' is-active' : ''}`}
          onClick={onOpenDashboard}
        >
          <span className="repo-work-rail-icon"><DashboardOutlined /></span>
          <span className="repo-work-rail-copy">
            <span className="repo-work-rail-title-row">
              <strong>跨仓库待办</strong>
            </span>
            <small><span className="repo-work-rail-meta-left">汇总所有开放 Issues 与 PR</span></small>
          </span>
        </button>
        {groups.filter((group) => group.repos.length).map((group) => (
          <div className="repo-work-rail-group" key={group.label}>
            <div className="repo-work-rail-label">{group.label}</div>
            {group.repos.map((repo) => {
              const selected = !dashboardActive && repo.id === active?.id;
              const meta = [repo.is_owner === false ? repo.owner : repo.default_branch, repo.language].filter(Boolean);
              const pushed = repo.pushed_at || repo.updated_at;
              const dateText = pushed && dayjs(pushed).isValid() ? dayjs(pushed).format('MM-DD') : '';
              return (
                <button type="button" key={repo.id}
                  className={`repo-work-rail-item${selected ? ' is-active' : ''}`}
                  aria-current={selected ? 'true' : undefined} onClick={() => select(repo, login)}>
                  <span className="repo-work-rail-icon">{group.pinned ? <StarFilled /> : <FolderOutlined />}</span>
                  <span className="repo-work-rail-copy">
                    <span className="repo-work-rail-title-row">
                      <strong title={repo.full_name || repo.name}>{repo.name}</strong>
                      {repo.archived ? <span className="repo-work-rail-flag">归档</span>
                        : repo.private ? <LockOutlined className="repo-work-rail-lock" aria-label="私有" /> : null}
                    </span>
                    <small>
                      <span className="repo-work-rail-meta-left">
                        {meta.length ? <><BranchesOutlined /> {meta.join(' · ')}</> : '默认分支'}
                      </span>
                      <span className="repo-work-rail-meta-right">
                        {repo.stars > 0 && <span className="repo-work-rail-stars"><StarOutlined /> {formatCompactCount(repo.stars)}</span>}
                        {dateText && <span>{dateText}</span>}
                      </span>
                    </small>
                  </span>
                </button>
              );
            })}
          </div>
        ))}
        {!items.length && !loading && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={filter || visFilter !== 'all' ? '没有匹配的仓库' : '暂无可见仓库'} />}
        {loading && <div className="repo-work-state"><Spin size="small" /></div>}
      </div>
      <RateLimitBar info={rateLimit} onRefresh={onRefreshRate} />
    </aside>
  );
}

export default function MyReposPanel({ onAuth, authRevision, initialRepo = null, initialRepoSection = null, go }) {
  const { message, modal } = AntApp.useApp();
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState(null);
  const [selected, setSelected] = useState(null);
  const [dashboardMode, setDashboardMode] = useState(false);
  const [initialNav, setInitialNav] = useState(null);
  const [consumedRepo, setConsumedRepo] = useState('');
  const [pins, setPins] = useState(null);
  const [filter, setFilter] = useState('');
  const [visFilter, setVisFilter] = useState('all');
  const [sortBy, setSortBy] = useState('updated');
  const [affiliation, setAffiliation] = useState('owner');
  const [dialog, setDialog] = useState(null);
  const [editError, setEditError] = useState('');
  const [saving, setSaving] = useState(false);
  const [aiDescBusy, setAiDescBusy] = useState(false);
  const [aiTopicsBusy, setAiTopicsBusy] = useState(false);
  const [rateLimit, setRateLimit] = useState(null);
  const [form] = Form.useForm();

  const requestKey = `${revision}:${authRevision}:${affiliation}`;
  const current = result?.key === requestKey ? result : null;
  const data = current?.data;
  usePagePending(!data && !current?.error);
  const linkedRepo = String(initialRepo || '').trim().toLowerCase();
  const linkedSection = ['issues', 'pulls'].includes(initialRepoSection) ? initialRepoSection : null;
  const linkedKey = linkedRepo ? `${linkedRepo}:${linkedSection || ''}` : '';
  const resolvingLink = Boolean(linkedKey && consumedRepo !== linkedKey);
  const linkedMissing = resolvingLink && affiliation === 'all' && data && !current?.loading && !current?.error
    && !data.items.some((it) => (it.full_name || `${it.owner || data.login}/${it.name}`).toLowerCase() === linkedRepo);
  const externalRepo = /^[\w.-]+\/[\w.-]+$/.test(linkedRepo)
    ? `https://github.com/${linkedRepo}${linkedSection ? `/${linkedSection === 'pulls' ? 'pulls' : 'issues'}` : ''}` : null;
  const canWrite = Boolean(data && data.repo_access !== 'read_only');
  const publicOnly = data?.repo_access === 'public';
  const pinned = data ? (pins?.login === data.login ? pins.ids : storedPins(data.login)) : [];
  const selectedId = data && (selected?.login === data.login
    ? selected.id : localStorage.getItem(preferenceKey(data.login, 'last')));
  const matching = data?.items.find((item) => String(item.id) === selectedId);
  const active = matching || ((!selectedId || !current?.loading) && data?.items[0]);

  const listed = useMemo(() => {
    const needle = filter.trim().toLocaleLowerCase();
    const filtered = (data?.items || []).filter((item) => {
      if (visFilter === 'public' && item.private) return false;
      if (visFilter === 'private' && !item.private) return false;
      if (!needle) return true;
      return `${item.name} ${item.owner || ''} ${item.description} ${item.language}`.toLocaleLowerCase().includes(needle);
    });
    if (sortBy === 'stars') {
      return [...filtered].sort((a, b) => (b.stars || 0) - (a.stars || 0)
        || String(b.pushed_at || b.updated_at || '').localeCompare(String(a.pushed_at || a.updated_at || '')));
    }
    if (sortBy === 'name') {
      return [...filtered].sort((a, b) => a.name.localeCompare(b.name));
    }
    return [...filtered].sort((a, b) =>
      String(b.pushed_at || b.updated_at || '').localeCompare(String(a.pushed_at || a.updated_at || '')));
  }, [data?.items, filter, sortBy, visFilter]);

  useEffect(() => {
    const controller = new AbortController();
    const items = new Map();
    const load = async () => {
      let login = '';
      try {
        let page = 1;
        let next;
        do {
          next = await readRepo(`${REPOS_API}?page=${page}&page_size=100&affiliation=${affiliation}`, controller.signal);
          if (controller.signal.aborted) return;
          if (login && next.login !== login) {
            setResult({ key: requestKey, error: 'GitHub 账号已变更，请重新刷新。' });
            return;
          }
          login = next.login;
          next.items.forEach((item) => items.set(item.id, item));
          if (next.rate_limit?.limit) setRateLimit(next.rate_limit);
          setResult({ key: requestKey, loading: next.has_next, data: { ...next, items: [...items.values()] } });
          page += 1;
        } while (next.has_next);
      } catch (error) {
        if (!controller.signal.aborted) setResult((prev) => ({
          key: requestKey, loading: false, error: error.message, data: prev?.key === requestKey ? prev.data : null,
        }));
      }
    };
    load();
    return () => controller.abort();
  }, [requestKey, affiliation]);

  const select = (repo, login, nav = null) => {
    const id = String(repo.id);
    localStorage.setItem(preferenceKey(login, 'last'), id);
    setDashboardMode(false);
    setInitialNav(nav);
    setSelected({ login, id });
  };

  useEffect(() => {
    if (!linkedKey) {
      if (consumedRepo) setConsumedRepo('');
      return;
    }
    if (!resolvingLink || !data) return;
    const hit = data.items.find((it) => (it.full_name || `${it.owner || data.login}/${it.name}`).toLowerCase() === linkedRepo);
    if (hit) {
      setConsumedRepo(linkedKey);
      select(hit, data.login, linkedSection ? { tab: linkedSection, nonce: linkedKey } : null);
    } else if (!current?.loading && !current?.error && affiliation === 'owner') {
      setAffiliation('all');
    }
  }, [linkedKey, linkedRepo, linkedSection, consumedRepo, resolvingLink, data, current?.loading, current?.error, affiliation]);

  const openFromDashboard = (owner, repoName, tab, number, fallbackUrl) => {
    const target = (data?.items || []).find(
      (item) => (item.owner || data?.login || '').toLowerCase() === String(owner || '').toLowerCase()
        && item.name.toLowerCase() === String(repoName || '').toLowerCase(),
    );
    if (!target) {
      if (affiliation === 'owner') {
        setAffiliation('all');
        message.info('已切换至「含协作与组织」，如仍未找到请在 GitHub 查看');
      } else if (fallbackUrl) {
        window.open(fallbackUrl, '_blank', 'noreferrer');
      }
      return;
    }
    const id = String(target.id);
    localStorage.setItem(preferenceKey(data.login, 'last'), id);
    setDashboardMode(false);
    setInitialNav({ tab, number, nonce: Date.now() });
    setSelected({ login: data.login, id });
  };

  const togglePin = (repo) => {
    const id = String(repo.id);
    const ids = pinned.includes(id) ? pinned.filter((value) => value !== id) : [...pinned, id];
    localStorage.setItem(preferenceKey(data.login, 'pinned'), JSON.stringify(ids));
    setPins({ login: data.login, ids });
  };

  const applySavedRepo = (saved) => {
    setResult((prev) => prev?.key === requestKey ? {
      ...prev,
      data: { ...prev.data, items: prev.data.items.map((item) => item.id === saved.id ? saved : item) },
    } : prev);
  };

  const openDialog = (kind, repo, initialValues = {}) => {
    form.resetFields();
    form.setFieldsValue(kind === 'create'
      ? {
        private: !publicOnly, name: '', description: '',
        auto_init: true, gitignore_template: undefined, license_template: undefined, ...initialValues,
      }
      : {
        description: repo.description,
        homepage: repo.homepage,
        private: repo.private,
        topics: repo.topics || [],
        default_branch: repo.default_branch || '',
        has_issues: repo.has_issues !== false,
        has_wiki: Boolean(repo.has_wiki),
        has_discussions: Boolean(repo.has_discussions),
        ...initialValues,
      });
    setEditError('');
    setDialog({ kind, repo, login: data.login });
  };

  const runRepoAiField = async (mode, onResult) => {
    if (!dialog?.repo) return;
    const { repo, login } = dialog;
    const setBusy = mode === 'topics' ? setAiTopicsBusy : setAiDescBusy;
    const run = async (confirmPrivate) => {
      setBusy(true);
      setEditError('');
      try {
        const identity = { login, owner: repo.owner || login, name: repo.name, id: repo.id };
        const query = new URLSearchParams(identity).toString();
        const ov = await readRepo(`${WORKSPACE_API}/overview?${query}`);
        const ctx = formatContext(buildRepoContext(ov, { includeDiscussions: false, maxReadme: 8000 }));
        const res = await api('POST', `${WORKSPACE_API}/ai`, {
          ...identity,
          mode,
          context: ctx,
          confirm_private: confirmPrivate,
        });
        onResult(res.markdown || '');
      } catch (err) {
        setEditError(err.message || 'AI 生成失败');
      } finally {
        setBusy(false);
      }
    };
    if (repo.private) {
      modal.confirm({
        title: '私有仓库确认',
        content: `将读取 ${repo.full_name || `${login}/${repo.name}`} 的近期提交与 README 发送给 GitHub 场景 AI 模型，确认继续？`,
        okText: '确认生成',
        cancelText: '取消',
        onOk: () => run(true),
      });
    } else {
      await run(false);
    }
  };

  const generateEditDescription = () => runRepoAiField('description', (raw) => {
    const text = raw.replace(/^["'“”]+|["'“”]+$/g, '').replace(/\s+/g, ' ').trim().slice(0, 350);
    if (text) {
      form.setFieldValue('description', text);
      message.success('已生成仓库描述，可微调后保存');
    }
  });

  const generateEditTopics = () => runRepoAiField('topics', (raw) => {
    const list = raw
      .split(/[,，\s]+/)
      .map((t) => t.toLowerCase().replace(/[^a-z0-9-]/g, '').replace(/^-+|-+$/g, ''))
      .filter(Boolean)
      .slice(0, 10);
    if (list.length) {
      form.setFieldValue('topics', [...new Set(list)]);
      message.success('已推荐 Topics，确认后点击保存');
    }
  });

  const save = async (values) => {
    if (saving || !dialog) return;
    const { kind, repo, login } = dialog;
    const creating = kind === 'create';
    const changes = kind === 'archive' ? { archived: !repo.archived } : values;
    const fields = creating
      ? changes
      : { ...changes, name: repo.name, id: repo.id, owner: repo.owner || login };
    setSaving(true);
    setEditError('');
    try {
      const saved = await api('POST', creating ? REPOS_API : `${REPOS_API}/update`, { ...fields, login });
      setDialog(null);
      if (creating) {
        setFilter('');
        select(saved, login);
        setRevision((n) => n + 1);
        message.success(`已新建 ${saved.full_name || `${login}/${saved.name}`}`);
      } else {
        applySavedRepo(saved);
        message.success(kind === 'archive' ? (saved.archived ? '仓库已归档' : '仓库已恢复') : '仓库信息已保存');
      }
    } catch (error) {
      setEditError(error.message || '保存失败');
    } finally {
      setSaving(false);
    }
  };

  const archiving = dialog?.kind === 'archive';
  const creating = dialog?.kind === 'create';
  const action = dialog?.repo?.archived ? '恢复' : '归档';
  const subject = dialog?.repo && (dialog.repo.full_name || `${dialog.login}/${dialog.repo.name}`);
  const refreshRateLimit = async () => {
    try {
      const info = await readRepo(`${REPOS_API}/rate-limit?refresh=1`);
      if (info?.limit) setRateLimit(info);
    } catch (e) {
      message.warning(e.message || '刷新配额失败');
    }
  };

  const refresh = () => setRevision((n) => n + 1);
  const anyAiBusy = aiDescBusy || aiTopicsBusy;

  return (
    <section className="trend-my-repos" aria-label="我的 GitHub 仓库" aria-busy={!current}>
      {current?.error && (
        <Alert type="warning" showIcon message={current.error}
          action={<div className="repo-work-actions">
            <Button size="small" onClick={refresh}>重试</Button>
            <Button size="small" onClick={onAuth}>授权设置</Button>
          </div>} />
      )}
      {data && (!canWrite || publicOnly) && (
        <Alert type="info" showIcon
          message={publicOnly ? '当前 Token 只能管理公开仓库。' : '当前 Token 仅有读取权限。'}
          action={<Button size="small" onClick={onAuth}>重新授权</Button>} />
      )}
      {!current && (
        <div className="repo-work-layout" aria-label="正在读取仓库">
          <RepoRailSkeleton />
          <RepoWorkspaceShellSkeleton />
        </div>
      )}
      {data && (
        <div className="repo-work-layout">
          <RepositoryRail login={data.login} count={data.items.length} items={listed} active={resolvingLink ? null : active}
            dashboardActive={!resolvingLink && dashboardMode} onOpenDashboard={() => { setConsumedRepo(linkedKey); setDashboardMode(true); }}
            pinned={pinned} filter={filter} setFilter={setFilter} visFilter={visFilter} setVisFilter={setVisFilter}
            sortBy={sortBy} setSortBy={setSortBy} affiliation={affiliation} setAffiliation={setAffiliation}
            rateLimit={rateLimit} onRefreshRate={refreshRateLimit}
            select={(repo, login) => { setConsumedRepo(linkedKey); select(repo, login); }} create={() => openDialog('create')}
            refresh={refresh} canWrite={canWrite} loading={current.loading} />
          {resolvingLink ? (
            linkedMissing ? <div className="repo-work-placeholder card">
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={`当前授权未找到 ${linkedRepo}`}>
                {externalRepo && <Button href={externalRepo} target="_blank" rel="noreferrer">在 GitHub 查看</Button>}
                <Button type="link" onClick={onAuth}>授权设置</Button>
              </Empty>
            </div> : <RepoWorkspaceShellSkeleton />
          ) : dashboardMode ? (
            <RepoDashboard repoCount={data.items.length} onOpenRepo={openFromDashboard} />
          ) : active ? (
            <RepoWorkspace key={`${data.login}:${active.id}`} repo={active} login={data.login}
              canWrite={canWrite && !(publicOnly && active.private)}
              pinned={pinned.includes(String(active.id))} togglePin={() => togglePin(active)}
              onEdit={(repo, init) => openDialog('edit', repo, init)} onArchive={(repo) => openDialog('archive', repo)}
              onRepoUpdated={applySavedRepo} initialNav={initialNav} go={go} />
          ) : (
            <div className="repo-work-placeholder card">
              {current.loading ? <RepoWorkspaceShellSkeleton /> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="请选择仓库" />}
            </div>
          )}
        </div>
      )}
      <Modal open={Boolean(dialog)} forceRender width={580}
        title={archiving ? `${action} ${subject}` : creating ? `为 ${dialog.login} 新建仓库` : `编辑 ${subject || ''}`}
        okText={archiving ? action : creating ? '创建' : '保存'} cancelText="取消"
        okButtonProps={{ danger: archiving && !dialog?.repo?.archived }}
        confirmLoading={saving} closable={!saving && !anyAiBusy} maskClosable={!saving && !anyAiBusy} keyboard={!saving}
        onCancel={() => { if (!saving && !anyAiBusy) setDialog(null); }}
        onOk={() => { if (archiving) save({}); else form.submit(); }}
      >
        {editError && <Alert className="trend-my-repo-form-error" type="error" showIcon message={editError} />}
        {archiving && <p>{dialog.repo.archived ? '恢复后，仓库将重新允许写入。' : '归档后，仓库将变为只读。可以在此恢复。'}</p>}
        <Form hidden={archiving} form={form} layout="vertical" onFinish={save}>
          {creating && (
            <>
              <Form.Item name="name" label="仓库名" rules={[{
                required: true, pattern: /^(?!\.{1,2}$)[A-Za-z0-9._-]{1,100}$/,
                message: '请输入字母、数字、点、下划线或连字符',
              }]}>
                <Input maxLength={100} />
              </Form.Item>
              <Form.Item name="private" label="可见性">
                <Radio.Group options={[
                  { value: true, label: '私有', disabled: publicOnly },
                  { value: false, label: '公开' },
                ]} />
              </Form.Item>
            </>
          )}
          <Form.Item
            name="description"
            label={(
              <span className="repo-work-form-label-row">
                <span>描述</span>
                {!creating && !archiving && (
                  <Button size="small" type="link" icon={<RobotOutlined />} loading={aiDescBusy}
                    style={{ height: 'auto', padding: 0 }} onClick={generateEditDescription}>
                    AI 生成描述
                  </Button>
                )}
              </span>
            )}
          >
            <Input.TextArea rows={3} maxLength={350} showCount />
          </Form.Item>
          {creating && (
            <>
              <div className="repo-work-form-grid">
                <Form.Item name="gitignore_template" label=".gitignore 模板">
                  <Select allowClear showSearch placeholder="可选" options={GITIGNORE_OPTIONS} />
                </Form.Item>
                <Form.Item name="license_template" label="开源协议">
                  <Select allowClear placeholder="可选" options={LICENSE_OPTIONS} />
                </Form.Item>
              </div>
              <Form.Item name="auto_init" valuePropName="checked">
                <Checkbox>自动初始化 README.md（推荐）</Checkbox>
              </Form.Item>
            </>
          )}
          {!creating && (
            <>
              <div className="repo-work-form-grid">
                <Form.Item name="homepage" label="主页链接">
                  <Input maxLength={255} placeholder="https://example.com" />
                </Form.Item>
                <Form.Item name="default_branch" label="默认分支">
                  <Input maxLength={120} placeholder="main" />
                </Form.Item>
              </div>
              <Form.Item
                name="topics"
                label={(
                  <span className="repo-work-form-label-row">
                    <span>Topics 话题标签</span>
                    <Button size="small" type="link" icon={<RobotOutlined />} loading={aiTopicsBusy}
                      style={{ height: 'auto', padding: 0 }} onClick={generateEditTopics}>
                      AI 推荐标签
                    </Button>
                  </span>
                )}
              >
                <Select mode="tags" tokenSeparators={[',', '，', ' ']} placeholder="小写字母、数字与连字符" />
              </Form.Item>
              <Form.Item name="private" label="仓库可见性">
                <Radio.Group options={[
                  { value: true, label: '私有', disabled: publicOnly },
                  { value: false, label: '公开' },
                ]} />
              </Form.Item>
              <div className="repo-work-check-group">
                <Form.Item name="has_issues" valuePropName="checked" style={{ marginBottom: 0 }}>
                  <Checkbox>开启 Issues</Checkbox>
                </Form.Item>
                <Form.Item name="has_wiki" valuePropName="checked" style={{ marginBottom: 0 }}>
                  <Checkbox>开启 Wiki</Checkbox>
                </Form.Item>
                <Form.Item name="has_discussions" valuePropName="checked" style={{ marginBottom: 0 }}>
                  <Checkbox>开启 Discussions</Checkbox>
                </Form.Item>
              </div>
            </>
          )}
        </Form>
      </Modal>
    </section>
  );
}
