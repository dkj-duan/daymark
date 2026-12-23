import React from 'react';
import { Alert, Button, Space, Spin } from 'antd';
import GithubReadme from './GithubReadme.jsx';
import { useRepo } from './repoWorkspace.js';

export function WorkspaceState({ request, children }) {
  if (request.pending) return <div className="repo-work-state"><Spin /></div>;
  if (request.error) return <Alert showIcon type="error" message={request.error}
    action={<Button size="small" onClick={request.reload}>重试</Button>} />;
  return request.data ? children(request.data) : null;
}

export function RepoMarkdown({ text }) {
  const { slug, repo } = useRepo();
  return text ? <GithubReadme text={text} repo={slug} branch={repo.default_branch || 'HEAD'} /> : null;
}

export function WorkspacePages({ page, next, change }) {
  if (page === 1 && !next) return null;
  return <Space className="repo-work-pager">
    <Button size="small" disabled={page === 1} onClick={() => change(page - 1)}>上一页</Button>
    <span>第 {page} 页</span>
    <Button size="small" disabled={!next} onClick={() => change(page + 1)}>下一页</Button>
  </Space>;
}
