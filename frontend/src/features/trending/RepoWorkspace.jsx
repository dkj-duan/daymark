import React, { useState } from 'react';
import { Alert, App as AntApp, Button, Checkbox, Empty, Input, Modal, Space, Tabs, Tag } from 'antd';
import { GithubOutlined, StarFilled, StarOutlined } from '@ant-design/icons';
import { api } from '../../lib/api.js';
import AiModelControl from '../../components/AiModelControl.jsx';
import RepoDiscussions from './RepoDiscussions.jsx';
import RepoReleases from './RepoReleases.jsx';
import { RepoMarkdown, WorkspaceState } from './RepoWorkspaceParts.jsx';
import { RepoContext, WORKSPACE_API, formatContext, useRepo, useRepoData } from './repoWorkspace.js';

const TABS = [
  { key: 'overview', label: '概览' }, { key: 'issues', label: 'Issues' },
  { key: 'pulls', label: 'PR' }, { key: 'releases', label: '发布' }, { key: 'settings', label: '设置' },
];

function Overview({ navigate, go }) {
  const overview = useRepoData('overview');
  return <WorkspaceState request={overview}>{(data) => (
    <div className="repo-work-stack">
      {Object.keys(data.errors || {}).length > 0 && (
        <Alert showIcon type="warning" message="部分仓库信息暂时无法读取"
          description={Object.values(data.errors).join(' ')}
          action={<Button size="small" onClick={overview.reload}>重试</Button>} />
      )}
      <div className="repo-work-overview-grid">
        <section className="repo-work-box">
          <div className="repo-work-box-head"><h3>本地 Git</h3><Button size="small" type="text" onClick={overview.reload}>刷新状态</Button></div>
          {data.local?.length ? data.local.map(({ id, name, status }) => (
            <div className="repo-work-row" key={id}>
              <div><strong>{name}</strong><div className="repo-work-muted">{status.ok
                ? `${status.branch} · ${status.dirty} 项未提交 · 领先 ${status.ahead} / 落后 ${status.behind}`
                : status.error}</div></div>
              <Button size="small" onClick={() => go(`#/git?project_id=${id}`)}>打开本地项目</Button>
            </div>
          )) : <div className="repo-work-muted">
            未匹配到本地项目。<Button type="link" size="small" onClick={() => go('#/git')}>前往 Git 项目导入</Button>
          </div>}
        </section>
        <section className="repo-work-box">
          <div className="repo-work-box-head"><h3>最新发布</h3><Button size="small" onClick={() => navigate('releases')}>查看发布</Button></div>
          {data.release ? <div><Tag>{data.release.tag}</Tag>{data.release.name}</div> : <span className="repo-work-muted">暂无正式发布</span>}
        </section>
        {[['待处理 Issues', 'issues', data.issues], ['开放 PR', 'pulls', data.pulls]].map(([label, key, items]) => (
          <section className="repo-work-box" key={key}>
            <div className="repo-work-box-head"><h3>{label}</h3><Button size="small" onClick={() => navigate(key)}>查看列表</Button></div>
            {items?.length ? items.map((item) => (
              <button type="button" className="repo-work-link-row" key={item.number} onClick={() => navigate(key, item.number)}>
                <span>#{item.number}</span>{item.title}
              </button>
            )) : <span className="repo-work-muted">暂无待处理条目</span>}
          </section>
        ))}
      </div>
      <section className="repo-work-box">
        <h3>最近提交</h3>
        {data.commits?.length ? data.commits.map((commit) => (
          <div className="repo-work-row" key={commit.sha}>
            <span>{commit.message.split('\n')[0]}</span>
            <span className="repo-work-muted"><code>{commit.sha.slice(0, 7)}</code> {commit.author}</span>
          </div>
        )) : <span className="repo-work-muted">暂无提交</span>}
      </section>
      <section className="repo-work-box">
        <h3>README</h3>
        {data.readme?.text ? <RepoMarkdown text={data.readme.text} /> : <span className="repo-work-muted">暂无 README</span>}
        {data.readme?.truncated && <div className="repo-work-muted">只显示 README 的前 64,000 个字符。</div>}
      </section>
    </div>
  )}</WorkspaceState>;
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
  const navigate = (key, number = null) => setSelection({ key, number });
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
      <div className="repo-work-detail card">
        <div className="repo-work-heading">
          <div>
            <h2>{repo.name}</h2>
            <Space wrap size={5}>
              <Tag>{repo.private ? '私有' : '公开'}</Tag>
              {repo.archived && <Tag color="orange">已归档</Tag>}
              {repo.fork && <Tag>Fork</Tag>}
              <span className="repo-work-muted">{repo.default_branch && `默认分支 ${repo.default_branch}`}</span>
            </Space>
          </div>
          <Space wrap>
            <Button aria-label={pinned ? '取消置顶仓库' : '置顶仓库'}
              title={pinned ? '取消置顶' : '置顶仓库'} onClick={togglePin}
              icon={pinned ? <StarFilled /> : <StarOutlined />} />
            <AiModelControl scene="github" />
            <Button icon={<GithubOutlined />} href={repo.url} target="_blank" rel="noreferrer">在 GitHub 打开</Button>
          </Space>
        </div>
        {repo.description && <p className="repo-work-description">{repo.description}</p>}
        <Tabs activeKey={selection.key} items={TABS} onChange={(key) => navigate(key)} />
        {selection.key === 'overview' && <Overview navigate={navigate} go={go} />}
        {['issues', 'pulls'].includes(selection.key) && (
          <RepoDiscussions key={selection.key} kind={selection.key} number={selection.number}
            onSelect={(number) => navigate(selection.key, number)} go={go} />
        )}
        {selection.key === 'releases' && <RepoReleases />}
        {selection.key === 'settings' && <section className="repo-work-box">
          <h3>仓库设置</h3>
          <p>{repo.homepage || '尚未设置仓库主页'}</p>
          {repo.can_edit && canWrite ? <Space>
            {!repo.archived && <Button onClick={() => onEdit(repo)}>编辑描述与主页</Button>}
            <Button danger={!repo.archived} onClick={() => onArchive(repo)}>{repo.archived ? '恢复仓库' : '归档仓库'}</Button>
          </Space> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当前 Token 仅可查看设置" />}
          {repo.can_edit && <Button type="link" href={`${repo.url}/settings`} target="_blank" rel="noreferrer">在 GitHub 打开高级设置</Button>}
        </section>}
        {draft && <DraftDialog request={draft} close={() => setDraft(null)} />}
      </div>
    </RepoContext.Provider>
  );
}
