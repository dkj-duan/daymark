import React from 'react';
import { Alert, Button, Space } from 'antd';
import { RightOutlined } from '@ant-design/icons';
import GithubReadme from './GithubReadme.jsx';
import { useRepo } from './repoWorkspace.js';
export { RepoRailSkeleton, RepoOverviewSkeleton, RepoWorkspaceShellSkeleton } from './RepoWorkspaceSkeleton.jsx';

export function RepoListSkeleton({ rows = 5 }) {
  return (
    <div className="repo-work-list" aria-label="正在加载列表">
      {Array.from({ length: rows }).map((_, idx) => (
        <div className="repo-work-skel-row" key={idx}>
          <div style={{ flex: 1, display: 'grid', gap: 7 }}>
            <span className="repo-work-skl" style={{ width: `${64 - (idx % 3) * 11}%`, height: 13 }} />
            <span className="repo-work-skl" style={{ width: `${42 - (idx % 2) * 8}%`, height: 10 }} />
          </div>
          <span className="repo-work-skl" style={{ width: 46, height: 20, borderRadius: 6 }} />
        </div>
      ))}
    </div>
  );
}

export function RepoDetailSkeleton() {
  return (
    <div className="repo-work-stack" aria-label="正在加载详情">
      <div className="repo-work-box repo-work-stack">
        <span className="repo-work-skl" style={{ width: '58%', height: 18 }} />
        <span className="repo-work-skl" style={{ width: '32%', height: 11 }} />
        <span className="repo-work-skl" style={{ width: '94%', height: 12, marginTop: 6 }} />
        <span className="repo-work-skl" style={{ width: '82%', height: 12 }} />
        <span className="repo-work-skl" style={{ width: '68%', height: 12 }} />
      </div>
      {[0, 1].map((idx) => (
        <div className="repo-work-box repo-work-stack" key={idx}>
          <span className="repo-work-skl" style={{ width: '26%', height: 12 }} />
          <span className="repo-work-skl" style={{ width: '88%', height: 11 }} />
          <span className="repo-work-skl" style={{ width: '60%', height: 11 }} />
        </div>
      ))}
    </div>
  );
}

export function WorkspaceState({ request, skeleton, children }) {
  if (request.pending) return skeleton || <RepoListSkeleton />;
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

export function WorkspaceRecord({ reference, title, meta, status, onClick }) {
  return (
    <button type="button" className="repo-work-link-row" onClick={onClick}>
      <span className="repo-work-record-main">
        <span className="repo-work-record-title">
          {reference && <span className="repo-work-record-ref">{reference}</span>}
          <strong>{title}</strong>
        </span>
        {meta && <span className="repo-work-record-meta">{meta}</span>}
      </span>
      <span className="repo-work-record-end">{status}<RightOutlined aria-hidden="true" /></span>
    </button>
  );
}
