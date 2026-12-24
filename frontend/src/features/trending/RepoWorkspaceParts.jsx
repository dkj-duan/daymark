import React from 'react';
import { Alert, Button, Space } from 'antd';
import { RightOutlined } from '@ant-design/icons';
import GithubReadme from './GithubReadme.jsx';
import { useRepo } from './repoWorkspace.js';

export function RepoRailSkeleton() {
  return (
    <aside className="repo-work-rail card" aria-label="正在加载个人仓库">
      <div className="repo-work-rail-head">
        <div className="repo-work-account">
          <span className="repo-work-skl repo-work-skl-avatar" />
          <div className="repo-work-account-name">
            <span className="repo-work-skl" style={{ width: '54%', height: 13 }} />
            <span className="repo-work-skl" style={{ width: '38%', height: 10, marginTop: 4 }} />
          </div>
        </div>
        <div className="repo-work-rail-tools">
          <span className="repo-work-skl" style={{ flex: 1, height: 28, borderRadius: 8 }} />
          <span className="repo-work-skl" style={{ width: 28, height: 28, borderRadius: 8 }} />
        </div>
        <div className="repo-work-rail-filters">
          <span className="repo-work-skl" style={{ flex: 1, height: 24, borderRadius: 7 }} />
          <span className="repo-work-skl" style={{ width: 78, height: 24, borderRadius: 7 }} />
        </div>
      </div>
      <div className="repo-work-rail-list">
        {[76, 62, 84, 54, 70, 66].map((w, idx) => (
          <div className="repo-work-skel-rail-item" key={idx}>
            <span className="repo-work-skl" style={{ width: 15, height: 15, borderRadius: 4, flex: 'none' }} />
            <div style={{ flex: 1, display: 'grid', gap: 6 }}>
              <span className="repo-work-skl" style={{ width: `${w}%`, height: 12 }} />
              <span className="repo-work-skl" style={{ width: `${Math.max(36, w - 20)}%`, height: 10 }} />
            </div>
          </div>
        ))}
      </div>
    </aside>
  );
}

export function RepoOverviewSkeleton() {
  return (
    <div className="repo-work-overview" aria-label="正在加载仓库概览">
      <div className="repo-work-skel-aibar">
        <div className="repo-work-skel-chips">
          <span className="repo-work-skl" style={{ width: 64, height: 22, borderRadius: 999 }} />
          <span className="repo-work-skl" style={{ width: 84, height: 24, borderRadius: 8 }} />
          <span className="repo-work-skl" style={{ width: 84, height: 24, borderRadius: 8 }} />
          <span className="repo-work-skl" style={{ width: 84, height: 24, borderRadius: 8 }} />
        </div>
        <span className="repo-work-skl" style={{ width: 220, maxWidth: '100%', height: 24, borderRadius: 8 }} />
      </div>
      <div className="repo-work-summary-grid">
        {[0, 1, 2, 3].map((idx) => (
          <div className="repo-work-skel-tile" key={idx}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span className="repo-work-skl" style={{ width: 24, height: 24, borderRadius: 7 }} />
              <span className="repo-work-skl" style={{ width: '48%', height: 11 }} />
            </div>
            <span className="repo-work-skl" style={{ width: '62%', height: 16, marginTop: 4 }} />
            <span className="repo-work-skl" style={{ width: '78%', height: 10 }} />
          </div>
        ))}
      </div>
      <div className="repo-work-section">
        <div className="repo-work-section-head">
          <span className="repo-work-skl" style={{ width: 92, height: 13 }} />
          <span className="repo-work-skl" style={{ width: 76, height: 20, borderRadius: 6 }} />
        </div>
        {[72, 85, 64, 78, 58].map((w, idx) => (
          <div className="repo-work-skel-commit" key={idx}>
            <span className="repo-work-skl" style={{ width: 7, height: 7, borderRadius: '50%' }} />
            <span className="repo-work-skl" style={{ width: `${w}%`, height: 12 }} />
            <span className="repo-work-skl" style={{ width: 52, height: 16, borderRadius: 5, marginLeft: 'auto' }} />
          </div>
        ))}
      </div>
      <div className="repo-work-section">
        <div className="repo-work-section-head">
          <span className="repo-work-skl" style={{ width: 76, height: 13 }} />
        </div>
        <div className="repo-work-skel-readme">
          <span className="repo-work-skl" style={{ width: '42%', height: 18 }} />
          <span className="repo-work-skl" style={{ width: '92%', height: 11 }} />
          <span className="repo-work-skl" style={{ width: '86%', height: 11 }} />
          <span className="repo-work-skl" style={{ width: '64%', height: 11 }} />
        </div>
      </div>
    </div>
  );
}

export function RepoWorkspaceShellSkeleton() {
  return (
    <section className="repo-work-detail card" aria-label="正在加载仓库工作台">
      <header className="repo-work-header">
        <div className="repo-work-heading">
          <div className="repo-work-identity">
            <span className="repo-work-skl" style={{ width: 38, height: 38, borderRadius: 11, flex: 'none' }} />
            <div className="repo-work-identity-copy" style={{ flex: 1 }}>
              <span className="repo-work-skl" style={{ width: 160, height: 19 }} />
              <span className="repo-work-skl" style={{ width: 230, height: 11, marginTop: 4 }} />
            </div>
          </div>
          <div className="repo-work-actions">
            <span className="repo-work-skl" style={{ width: 28, height: 24, borderRadius: 6 }} />
            <span className="repo-work-skl" style={{ width: 102, height: 24, borderRadius: 6 }} />
            <span className="repo-work-skl" style={{ width: 110, height: 24, borderRadius: 6 }} />
            <span className="repo-work-skl" style={{ width: 72, height: 24, borderRadius: 6 }} />
          </div>
        </div>
        <div className="repo-work-tab-strip">
          <div className="repo-work-skel-chips">
            {[56, 62, 48, 56, 56].map((w, idx) => (
              <span className="repo-work-skl" key={idx} style={{ width: w, height: 26, borderRadius: 8 }} />
            ))}
          </div>
        </div>
      </header>
      <div className="repo-work-pane">
        <RepoOverviewSkeleton />
      </div>
    </section>
  );
}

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
