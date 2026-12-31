import React, { useEffect, useRef, useState } from 'react';
import {
  Alert, App as AntApp, Button, Checkbox, Input, Modal, Segmented, Space, Tooltip,
} from 'antd';
import {
  AppstoreOutlined, BarChartOutlined, BranchesOutlined, CheckOutlined, CopyOutlined, FileTextOutlined,
  FolderOpenOutlined, ForkOutlined, GithubOutlined, HistoryOutlined, IssuesCloseOutlined,
  LockOutlined, PullRequestOutlined, ReloadOutlined, RobotOutlined, SettingOutlined,
  StarFilled, StarOutlined, StopOutlined, SyncOutlined, TagOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../../lib/api.js';
import { writeClipboard } from '../../lib/clipboard.js';
import AiModelControl from '../../components/AiModelControl.jsx';
import SegTabs from '../../components/SegTabs.jsx';
import RepoActions from './RepoActions.jsx';
import { RepoAiDrawer, useRepoAiStream } from './RepoAiPanel.jsx';
import RepoCommits from './RepoCommits.jsx';
import RepoDiscussions from './RepoDiscussions.jsx';
import RepoFiles from './RepoFiles.jsx';
import RepoInsights from './RepoInsights.jsx';
import RepoOverview from './RepoOverview.jsx';
import RepoReleases from './RepoReleases.jsx';
import { RepoMarkdown } from './RepoWorkspaceParts.jsx';
import {
  REPOS_API, RepoContext, WORKSPACE_API, formatContext, readRepo, useRepo,
} from './repoWorkspace.js';

const TABS = [
  { value: 'overview', label: '概览', icon: <AppstoreOutlined /> },
  { value: 'files', label: '文件', icon: <FolderOpenOutlined /> },
  { value: 'commits', label: '提交', icon: <HistoryOutlined /> },
  { value: 'issues', label: 'Issues', icon: <IssuesCloseOutlined /> },
  { value: 'pulls', label: 'PR', icon: <PullRequestOutlined /> },
  { value: 'releases', label: '发布', icon: <TagOutlined /> },
  { value: 'actions', label: 'Actions', icon: <ThunderboltOutlined /> },
  { value: 'insights', label: '洞察', icon: <BarChartOutlined /> },
  { value: 'settings', label: '设置', icon: <SettingOutlined /> },
];

function RepoSettings({ repo, canWrite, onEdit, onArchive, onAskDesc }) {
  return <section className="repo-work-section">
    <div className="repo-work-section-head">
      <h3><SettingOutlined />仓库设置</h3>
      <Button size="small" type="text" className="repo-work-head-ai-btn" icon={<RobotOutlined />} onClick={onAskDesc}>
        AI 生成描述
      </Button>
    </div>
    <dl className="repo-work-setting-fields">
      <div><dt>描述</dt><dd>{repo.description || '未填写'}</dd></div>
      <div><dt>主页</dt><dd>{repo.homepage || '未设置'}</dd></div>
      <div><dt>可见性</dt><dd>{repo.private ? '私有仓库' : '公开仓库'}{repo.license ? ` · ${repo.license}` : ''}</dd></div>
      <div><dt>默认分支</dt><dd><code>{repo.default_branch || 'main'}</code></dd></div>
      <div><dt>Topics</dt><dd>{repo.topics?.length ? repo.topics.join(', ') : '未设置'}</dd></div>
      <div><dt>功能开关</dt><dd>{[
        repo.has_issues !== false ? 'Issues' : '',
        repo.has_wiki ? 'Wiki' : '',
        repo.has_discussions ? 'Discussions' : '',
      ].filter(Boolean).join(' · ') || '全部关闭'}</dd></div>
      <div><dt>状态</dt><dd>{repo.archived ? '已归档' : '正常'}</dd></div>
    </dl>
    <div className="repo-work-setting-actions">
      {repo.can_edit && canWrite ? <Space wrap>
        {!repo.archived && <Button size="small" onClick={() => onEdit(repo)}>编辑仓库设置（描述 / Topics / 可见性）</Button>}
        <Button size="small" danger={!repo.archived} onClick={() => onArchive(repo)}>
          {repo.archived ? '恢复仓库' : '归档仓库'}
        </Button>
      </Space> : <span className="repo-work-muted">当前 Token 仅可查看设置</span>}
      {repo.can_edit && <Button size="small" type="link" href={`${repo.url}/settings`}
        target="_blank" rel="noreferrer">在 GitHub 打开高级设置</Button>}
    </div>
  </section>;
}

function DraftDialog({ request, close }) {
  const { message } = AntApp.useApp();
  const { action, repo, slug } = useRepo();
  const [confirmed, setConfirmed] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [output, setOutput] = useState(null);
  const [reasoning, setReasoning] = useState('');
  const [modelName, setModelName] = useState('');
  const [elapsed, setElapsed] = useState(0);
  const [viewMode, setViewMode] = useState('preview');
  const [applying, setApplying] = useState(false);
  const [savingNote, setSavingNote] = useState(false);
  const [copied, setCopied] = useState(false);

  const jobRef = useRef({ id: '' });
  const pollRef = useRef(null);
  const tickRef = useRef(null);
  const outputRef = useRef(null);
  outputRef.current = output;

  const stopTimers = () => {
    if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null; }
    if (tickRef.current) { clearInterval(tickRef.current); tickRef.current = null; }
  };

  useEffect(() => () => {
    stopTimers();
    const jid = jobRef.current.id;
    if (jid) api('POST', '/api/ai/chat/stop', { job_id: jid }).catch(() => {});
  }, []);

  const generated = output !== null;

  const stopGenerate = async () => {
    const jid = jobRef.current.id;
    stopTimers();
    setPending(false);
    if (jid) {
      try { await api('POST', '/api/ai/chat/stop', { job_id: jid }); } catch { /* ignore */ }
    }
  };

  const generate = async () => {
    if (pending) return;
    stopTimers();
    const startedAt = Date.now();
    setPending(true);
    setError('');
    setReasoning('');
    setElapsed(0);
    setOutput('');
    setViewMode('preview');

    try {
      const startRes = await action('ai-stream', {
        mode: request.mode,
        context: request.context,
        confirm_private: confirmed,
      });
      const jobId = startRes.job_id;
      jobRef.current = { id: jobId };
      setModelName(startRes.model || '');

      tickRef.current = setInterval(() => {
        setElapsed((Date.now() - startedAt) / 1000);
      }, 200);

      let polling = false;
      pollRef.current = setInterval(async () => {
        if (polling || jobRef.current.id !== jobId) return;
        polling = true;
        try {
          const res = await api('GET', `/api/ai/chat/result?job_id=${encodeURIComponent(jobId)}`);
          if (jobRef.current.id !== jobId) return;
          setElapsed((Date.now() - startedAt) / 1000);
          setReasoning(res.reasoning || '');
          if (res.text) setOutput(res.text);
          if (res.error && !res.text) setError(res.error);
          if (res.done) {
            stopTimers();
            jobRef.current.id = '';
            setPending(false);
            const finalText = (res.text || outputRef.current || '').trim();
            if (!finalText && !res.error) setOutput(null);
          }
        } catch (err) {
          stopTimers();
          jobRef.current.id = '';
          setPending(false);
          setError(err.message || '拉取 AI 输出失败');
        } finally {
          polling = false;
        }
      }, 220);
    } catch (err) {
      stopTimers();
      setPending(false);
      setOutput(null);
      setError(err.message || 'AI 生成失败');
    }
  };

  const autoFiredRef = useRef(false);
  useEffect(() => {
    if (request.autoStart && !repo.private && !autoFiredRef.current) {
      autoFiredRef.current = true;
      generate();
    }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const handleCopy = async () => {
    const text = (output || '').trim();
    if (!text) return;
    if (await writeClipboard(text)) {
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
      message.success('已复制到剪贴板');
    }
  };

  const handleSaveNote = async () => {
    const text = (output || '').trim();
    if (!text || savingNote) return;
    setSavingNote(true);
    try {
      await api('POST', '/api/notes', {
        title: `${repo.name} · ${request.title}`.slice(0, 120),
        body: `> 仓库：[${slug}](${repo.url})\n\n${text}`,
        tags: `github,${repo.name}`,
        folder: 'GitHub',
      });
      message.success('已保存到日迹笔记（GitHub 目录）');
    } catch (err) {
      message.error(err.message || '保存笔记失败');
    } finally {
      setSavingNote(false);
    }
  };

  const handleApply = async () => {
    const text = (output || '').trim();
    if (!text || !request.apply || applying) return;
    setApplying(true);
    try {
      await request.apply(text);
      close();
    } catch (err) {
      setError(err.message || '应用结果失败');
    } finally {
      setApplying(false);
    }
  };

  const hasText = Boolean((output || '').trim());

  const footer = (
    <div className="repo-work-ai-footer">
      <div className="repo-work-ai-footer-left">
        {generated && hasText && (
          <>
            <Button size="small" icon={copied ? <CheckOutlined /> : <CopyOutlined />} onClick={handleCopy}>
              {copied ? '已复制' : '复制'}
            </Button>
            <Button size="small" icon={<FileTextOutlined />} loading={savingNote} disabled={pending} onClick={handleSaveNote}>
              存为笔记
            </Button>
          </>
        )}
      </div>
      <Space size={8}>
        {pending ? (
          <Button danger icon={<StopOutlined />} onClick={stopGenerate}>停止生成</Button>
        ) : (
          <>
            {generated && (
              <Button icon={<ReloadOutlined />} disabled={repo.private && !confirmed} onClick={generate}>
                重新生成
              </Button>
            )}
            <Button onClick={close}>{generated ? '关闭' : '取消'}</Button>
            {!generated ? (
              <Button type="primary" icon={<RobotOutlined />} disabled={repo.private && !confirmed} onClick={generate}>
                开始生成
              </Button>
            ) : (
              request.apply && (
                <Button type="primary" loading={applying} disabled={!hasText} onClick={handleApply}>
                  {request.applyLabel}
                </Button>
              )
            )}
          </>
        )}
      </Space>
    </div>
  );

  return (
    <Modal open title={<span><RobotOutlined style={{ color: 'var(--primary)', marginRight: 6 }} />{request.title}</span>}
      width={720} onCancel={() => { if (!pending) close(); }}
      closable={!pending} maskClosable={!pending} keyboard={!pending} footer={footer}>
      <div className="repo-work-stack">
        {error && <Alert showIcon type="error" message={error} />}
        {generated ? (
          <>
            <div className="repo-work-ai-status-bar">
              <span className="repo-work-muted">
                {pending
                  ? `正在生成${modelName ? `（${modelName}）` : ''} · ${elapsed.toFixed(1)}s`
                  : `已完成${modelName ? `（${modelName}）` : ''}${elapsed > 0 ? ` · ${elapsed.toFixed(1)}s` : ''}`}
              </span>
              <Segmented size="small" value={viewMode} onChange={setViewMode}
                options={[{ value: 'preview', label: '阅读预览' }, { value: 'edit', label: '编辑草稿' }]} />
            </div>
            {reasoning && (
              <details className="repo-work-ai-reasoning">
                <summary>查看 AI 思考过程（{reasoning.length} 字）</summary>
                <pre>{reasoning}</pre>
              </details>
            )}
            {viewMode === 'preview' ? (
              <div className="repo-work-ai-preview">
                {output ? <RepoMarkdown text={output} /> : (
                  <div className="trd-ai-skeleton"><span /><span /><span /></div>
                )}
              </div>
            ) : (
              <Input.TextArea aria-label="可编辑的 AI 草稿" autoSize={{ minRows: 8, maxRows: 16 }}
                value={output} onChange={(e) => setOutput(e.target.value)} />
            )}
          </>
        ) : (
          <div className="repo-work-stack">
            <div className="repo-work-muted">以下内容将发送给 GitHub 场景所选的 AI 模型：</div>
            {request.note && <Alert showIcon type="info" message={request.note} />}
            <Input.TextArea readOnly aria-label="发送给 AI 的内容" autoSize={{ minRows: 5, maxRows: 11 }}
              value={request.context} />
            {repo.private && (
              <Checkbox checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)}>
                我确认将上述私有仓库内容发送给所选模型
              </Checkbox>
            )}
          </div>
        )}
      </div>
    </Modal>
  );
}

export default function RepoWorkspace({
  repo, login, canWrite, pinned, togglePin, onEdit, onArchive, onRepoUpdated, initialNav, go,
}) {
  const { message } = AntApp.useApp();
  const [selection, setSelection] = useState({
    key: initialNav?.tab || 'overview',
    number: initialNav?.number || null,
    draftBody: '',
    filePath: '',
    newPrHead: '',
  });
  const [draft, setDraft] = useState(null);
  const [overviewData, setOverviewData] = useState(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [loadingOverview, setLoadingOverview] = useState(false);
  const [syncingFork, setSyncingFork] = useState(false);
  const pane = useRef(null);

  useEffect(() => {
    if (initialNav?.tab) {
      setSelection({ key: initialNav.tab, number: initialNav.number || null, draftBody: '', filePath: '', newPrHead: '' });
    }
  }, [initialNav?.nonce]); // eslint-disable-line react-hooks/exhaustive-deps

  const owner = repo.owner || login;
  const identity = { login, owner, name: repo.name, id: repo.id };
  const slug = `${owner}/${repo.name}`;
  const writable = canWrite && !repo.archived;
  const action = (name, fields) => api('POST', `${WORKSPACE_API}/${name}`, { ...fields, ...identity });

  const ai = useRepoAiStream({ action, repo });

  const navigate = (key, number = null, draftBody = '', extra = {}) => {
    if (pane.current) pane.current.scrollTop = 0;
    setSelection({ key, number, draftBody, filePath: extra.filePath || '', newPrHead: extra.newPrHead || '' });
  };

  const ask = (request) => {
    const material = formatContext(request.sections);
    if (!material.trim()) {
      message.warning('请先加载需要分析的内容');
      return;
    }
    setDraft({ ...request, context: material });
  };

  const saveDescription = async (desc) => {
    const saved = await api('POST', `${REPOS_API}/update`, {
      login, owner, name: repo.name, id: repo.id,
      description: desc, homepage: repo.homepage || '',
    });
    onRepoUpdated?.(saved);
    message.success('已更新 GitHub 仓库简介');
  };

  const ensureOverview = async () => {
    if (overviewData) return overviewData;
    setLoadingOverview(true);
    try {
      const query = new URLSearchParams(identity).toString();
      const loaded = await readRepo(`${WORKSPACE_API}/overview?${query}`);
      setOverviewData(loaded);
      return loaded;
    } finally {
      setLoadingOverview(false);
    }
  };

  const triggerAi = async (preset = 'overview', customQuestion = '', { openDrawer = false } = {}) => {
    if (openDrawer) setDrawerOpen(true);
    let ov = overviewData;
    if (!ov) {
      try {
        ov = await ensureOverview();
      } catch (err) {
        message.error(err.message || '读取仓库概览失败');
        return;
      }
    }
    ai.runPreset(preset, ov, customQuestion);
  };

  const openReleaseFromAi = (body) => {
    setDrawerOpen(false);
    navigate('releases', null, body);
  };

  const syncFork = async () => {
    if (syncingFork) return;
    setSyncingFork(true);
    try {
      const res = await action('fork-sync', { branch: repo.default_branch || 'main' });
      message.success(res.message || '已同步上游仓库');
    } catch (err) {
      message.error(err.message || '同步上游失败');
    } finally {
      setSyncingFork(false);
    }
  };

  const context = {
    repo, identity, slug, writable, action, ask,
    ai,
    triggerAi,
    onOverviewLoaded: setOverviewData,
    saveDescription,
    openReleaseFromAi,
  };

  const pushedAt = repo.pushed_at || repo.updated_at;
  const pushedLabel = pushedAt && dayjs(pushedAt).isValid() ? dayjs(pushedAt).format('MM-DD HH:mm') : '';

  return (
    <RepoContext.Provider value={context}>
      <section className="repo-work-detail card" aria-label={`${repo.name} 仓库详情`}>
        <header className="repo-work-header">
          <div className="repo-work-heading">
            <div className="repo-work-identity">
              <span className="repo-work-repo-icon"><GithubOutlined /></span>
              <div className="repo-work-identity-copy">
                <div className="repo-work-title">
                  <h2 title={repo.name}>{repo.name}</h2>
                  <span className={`repo-work-badge${repo.private ? ' is-private' : ''}`}>
                    {repo.private ? <><LockOutlined /> 私有</> : '公开'}
                  </span>
                  {repo.archived && <span className="repo-work-badge is-archived">已归档</span>}
                  {repo.fork && <span className="repo-work-badge">Fork</span>}
                </div>
                <div className="repo-work-repo-meta">
                  <span>{login}</span>
                  {repo.default_branch && <span><BranchesOutlined /> {repo.default_branch}</span>}
                  {repo.language && <span>{repo.language}</span>}
                  <span><StarOutlined /> {repo.stars ?? 0}</span>
                  <span><ForkOutlined /> {repo.forks ?? 0}</span>
                  {pushedLabel && <span>更新 {pushedLabel}</span>}
                </div>
              </div>
            </div>
            <div className="repo-work-actions">
              <Tooltip title={pinned ? '取消置顶仓库' : '置顶仓库'}>
                <Button size="small" aria-label={pinned ? '取消置顶仓库' : '置顶仓库'} aria-pressed={pinned}
                  className={pinned ? 'repo-work-pin is-pinned' : 'repo-work-pin'} onClick={togglePin}
                  icon={pinned ? <StarFilled /> : <StarOutlined />} />
              </Tooltip>
              {repo.fork && writable && (
                <Tooltip title={`同步上游仓库最新提交到 ${repo.default_branch || 'main'}`}>
                  <Button size="small" icon={<SyncOutlined spin={syncingFork} />} loading={syncingFork} onClick={syncFork}>
                    同步上游
                  </Button>
                </Tooltip>
              )}
              <Button size="small" type="primary" ghost icon={<RobotOutlined />}
                loading={loadingOverview} onClick={() => setDrawerOpen(true)}>
                AI 仓库助手
              </Button>
              <AiModelControl scene="github" size="small" />
              <Button size="small" icon={<GithubOutlined />} href={repo.url} target="_blank" rel="noreferrer">GitHub</Button>
            </div>
          </div>
          {repo.description ? (
            <p className="repo-work-description" title={repo.description}>{repo.description}</p>
          ) : writable && repo.can_edit ? (
            <div className="repo-work-description-empty">
              <span>暂无仓库简介</span>
              <button type="button" className="repo-work-inline-ai"
                onClick={() => triggerAi('description', '', { openDrawer: selection.key !== 'overview' })}>
                <RobotOutlined /> AI 一键生成
              </button>
            </div>
          ) : null}
          <div className="repo-work-tab-strip">
            <SegTabs items={TABS} value={selection.key} onChange={(k) => navigate(k)} size="sm" ariaLabel="仓库导航" />
          </div>
        </header>
        <div className="repo-work-pane" ref={pane} role="tabpanel"
          aria-label={TABS.find((tab) => tab.value === selection.key)?.label}>
          {selection.key === 'overview' && <RepoOverview navigate={navigate} go={go} />}
          {selection.key === 'files' && (
            <RepoFiles initialPath={selection.filePath}
              onConsumedPath={() => setSelection((s) => (s.filePath ? { ...s, filePath: '' } : s))} />
          )}
          {selection.key === 'commits' && (
            <RepoCommits onOpenNewPr={(head) => navigate('pulls', null, '', { newPrHead: head })} />
          )}
          {['issues', 'pulls'].includes(selection.key) && (
            <RepoDiscussions key={selection.key} kind={selection.key} number={selection.number}
              initialNewPrHead={selection.newPrHead}
              onConsumedNewPr={() => setSelection((s) => (s.newPrHead ? { ...s, newPrHead: '' } : s))}
              onSelect={(number) => navigate(selection.key, number)} go={go} />
          )}
          {selection.key === 'releases' && (
            <RepoReleases initialDraftBody={selection.draftBody}
              onConsumedDraft={() => setSelection((s) => (s.draftBody ? { ...s, draftBody: '' } : s))} />
          )}
          {selection.key === 'actions' && <RepoActions />}
          {selection.key === 'insights' && <RepoInsights />}
          {selection.key === 'settings' && (
            <RepoSettings repo={repo} canWrite={canWrite} onEdit={onEdit} onArchive={onArchive}
              onAskDesc={() => triggerAi('description', '', { openDrawer: true })} />
          )}
        </div>
        {draft && <DraftDialog request={draft} close={() => setDraft(null)} />}
        <RepoAiDrawer
          open={drawerOpen}
          onClose={() => setDrawerOpen(false)}
          ai={ai}
          repo={repo}
          slug={slug}
          writable={writable}
          loadingOverview={loadingOverview}
          onPickPreset={(preset, q = '') => triggerAi(preset, q, { openDrawer: true })}
          onSaveDescription={saveDescription}
          onCreateRelease={openReleaseFromAi}
        />
      </section>
    </RepoContext.Provider>
  );
}
