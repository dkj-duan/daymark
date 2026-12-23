import React, { useRef, useState } from 'react';
import { Alert, App as AntApp, Button, Checkbox, Input, Modal, Space, Tooltip } from 'antd';
import {
  AppstoreOutlined, BranchesOutlined, GithubOutlined, IssuesCloseOutlined, LockOutlined,
  PullRequestOutlined, SettingOutlined, StarFilled, StarOutlined, TagOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import AiModelControl from '../../components/AiModelControl.jsx';
import SegTabs from '../../components/SegTabs.jsx';
import RepoDiscussions from './RepoDiscussions.jsx';
import RepoOverview from './RepoOverview.jsx';
import RepoReleases from './RepoReleases.jsx';
import { RepoContext, WORKSPACE_API, formatContext, useRepo } from './repoWorkspace.js';

const TABS = [
  { value: 'overview', label: '概览', icon: <AppstoreOutlined /> },
  { value: 'issues', label: 'Issues', icon: <IssuesCloseOutlined /> },
  { value: 'pulls', label: 'PR', icon: <PullRequestOutlined /> },
  { value: 'releases', label: '发布', icon: <TagOutlined /> },
  { value: 'settings', label: '设置', icon: <SettingOutlined /> },
];

function RepoSettings({ repo, canWrite, onEdit, onArchive }) {
  return <section className="repo-work-section">
    <div className="repo-work-section-head"><h3><SettingOutlined />仓库设置</h3></div>
    <dl className="repo-work-setting-fields">
      <div><dt>描述</dt><dd>{repo.description || '未填写'}</dd></div>
      <div><dt>主页</dt><dd>{repo.homepage || '未设置'}</dd></div>
      <div><dt>状态</dt><dd>{repo.archived ? '已归档' : '正常'}</dd></div>
    </dl>
    <div className="repo-work-setting-actions">
      {repo.can_edit && canWrite ? <Space wrap>
        {!repo.archived && <Button size="small" onClick={() => onEdit(repo)}>编辑描述与主页</Button>}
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
  const { action, repo } = useRepo();
  const [confirmed, setConfirmed] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [output, setOutput] = useState(null);
  const generated = output !== null;
  const generate = async () => {
    setPending(true);
    setError('');
    try {
      const result = await action('ai', {
        mode: request.mode, context: request.context, confirm_private: confirmed,
      });
      setOutput(result.markdown);
    } catch (err) {
      setError(err.message || 'AI 生成失败');
    } finally {
      setPending(false);
    }
  };
  return <Modal open title={request.title} width={720} onCancel={close}
    closable={!pending} maskClosable={!pending} keyboard={!pending}
    cancelText={generated ? '关闭' : '取消'} confirmLoading={pending}
    cancelButtonProps={{ disabled: pending }}
    okText={generated ? request.applyLabel : '生成草稿'}
    okButtonProps={{ disabled: generated ? !output.trim() : repo.private && !confirmed }}
    onOk={generated ? () => { request.apply(output); close(); } : generate}>
    {error && <Alert showIcon type="error" message={error} />}
    {generated ? <Input.TextArea aria-label="可编辑的 AI 草稿" autoSize={{ minRows: 8, maxRows: 16 }}
      value={output} onChange={(e) => setOutput(e.target.value)} />
      : <div className="repo-work-stack">
        <div>以下内容将发送给 GitHub 场景所选的 AI 模型。</div>
        {request.note && <Alert showIcon type="info" message={request.note} />}
        <Input.TextArea readOnly aria-label="发送给 AI 的内容" autoSize={{ minRows: 6, maxRows: 12 }}
          value={request.context} />
        {repo.private && <Checkbox checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)}>
          我确认将上述私有仓库内容发送给所选模型
        </Checkbox>}
      </div>}
  </Modal>;
}

export default function RepoWorkspace({ repo, login, canWrite, pinned, togglePin, onEdit, onArchive, go }) {
  const { message } = AntApp.useApp();
  const [selection, setSelection] = useState({ key: 'overview', number: null });
  const [draft, setDraft] = useState(null);
  const pane = useRef(null);
  const navigate = (key, number = null) => {
    if (pane.current) pane.current.scrollTop = 0;
    setSelection({ key, number });
  };
  const identity = { login, name: repo.name, id: repo.id };
  const context = {
    repo, identity, slug: `${login}/${repo.name}`, writable: canWrite && !repo.archived,
    action: (name, fields) => api('POST', `${WORKSPACE_API}/${name}`, { ...fields, ...identity }),
    ask: (request) => {
      const material = formatContext(request.sections);
      if (!material.trim()) { message.warning('请先加载需要分析的内容'); return; }
      setDraft({ ...request, context: material });
    },
  };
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
                </div>
              </div>
            </div>
            <div className="repo-work-actions">
              <Tooltip title={pinned ? '取消置顶仓库' : '置顶仓库'}>
                <Button size="small" aria-label={pinned ? '取消置顶仓库' : '置顶仓库'} aria-pressed={pinned}
                  className={pinned ? 'repo-work-pin is-pinned' : 'repo-work-pin'} onClick={togglePin}
                  icon={pinned ? <StarFilled /> : <StarOutlined />} />
              </Tooltip>
              <AiModelControl scene="github" size="small" />
              <Button size="small" icon={<GithubOutlined />} href={repo.url} target="_blank" rel="noreferrer">在 GitHub 打开</Button>
            </div>
          </div>
          {repo.description && <p className="repo-work-description">{repo.description}</p>}
          <div className="repo-work-tab-strip">
            <SegTabs items={TABS} value={selection.key} onChange={navigate} size="sm" ariaLabel="仓库导航" />
          </div>
        </header>
        <div className="repo-work-pane" ref={pane} role="tabpanel" aria-label={TABS.find((tab) => tab.value === selection.key)?.label}>
          {selection.key === 'overview' && <RepoOverview navigate={navigate} go={go} />}
          {['issues', 'pulls'].includes(selection.key) && (
            <RepoDiscussions key={selection.key} kind={selection.key} number={selection.number}
              onSelect={(number) => navigate(selection.key, number)} go={go} />
          )}
          {selection.key === 'releases' && <RepoReleases />}
          {selection.key === 'settings' && <RepoSettings repo={repo} canWrite={canWrite} onEdit={onEdit} onArchive={onArchive} />}
        </div>
        {draft && <DraftDialog request={draft} close={() => setDraft(null)} />}
      </section>
    </RepoContext.Provider>
  );
}
