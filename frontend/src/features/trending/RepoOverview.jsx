import React, { useState } from 'react';
import { Alert, Button } from 'antd';
import {
  ArrowRightOutlined, BookOutlined, BranchesOutlined, ClockCircleOutlined, CodeOutlined,
  DownOutlined, FieldTimeOutlined, IssuesCloseOutlined, PullRequestOutlined, ReloadOutlined, TagOutlined, UpOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { RepoMarkdown, WorkspaceState } from './RepoWorkspaceParts.jsx';
import { useRepoData } from './repoWorkspace.js';

function SummaryTile({ label, icon, tone, value, detail, onClick }) {
  return (
    <button type="button" className="repo-work-summary" onClick={onClick}>
      <span className="repo-work-summary-label">
        <span className={`repo-work-summary-icon ico-${tone}`}>{icon}</span>
        {label}
        <ArrowRightOutlined className="repo-work-summary-arrow" />
      </span>
      <strong title={value}>{value}</strong>
      {detail && <span className="repo-work-summary-note" title={detail}>{detail}</span>}
    </button>
  );
}

function OverviewSection({ title, icon, action, children }) {
  return (
    <section className="repo-work-section">
      <div className="repo-work-section-head">
        <h3>{icon}{title}</h3>
        {action}
      </div>
      {children}
    </section>
  );
}

function CommitList({ items }) {
  const [expanded, setExpanded] = useState(false);
  const shown = expanded ? items : items.slice(0, 5);
  return (
    <OverviewSection title="最近提交" icon={<FieldTimeOutlined />}
      action={items.length > 5 && (
        <Button size="small" type="text" icon={expanded ? <UpOutlined /> : <DownOutlined />}
          aria-expanded={expanded} onClick={() => setExpanded((value) => !value)}>
          {expanded ? '收起' : `查看全部 ${items.length} 条`}
        </Button>
      )}>
      {shown.length ? (
        <ul className="repo-work-commits">
          {shown.map((commit) => {
            const subject = commit.message.split('\n')[0];
            const date = commit.date && dayjs(commit.date);
            return (
              <li key={commit.sha}>
                <span className="repo-work-commit-marker" aria-hidden="true" />
                <span className="repo-work-commit-title" title={subject}>{subject}</span>
                <span className="repo-work-commit-author" title={commit.author}>{commit.author}</span>
                <code className="repo-work-commit-sha" title={commit.sha}>{commit.sha.slice(0, 7)}</code>
                {date && date.isValid() && <time dateTime={commit.date}>{date.format('MM-DD')}</time>}
              </li>
            );
          })}
        </ul>
      ) : <p className="repo-work-section-empty">暂无提交</p>}
    </OverviewSection>
  );
}

function DiscussionsPreview({ issues, pulls, navigate }) {
  const sections = [
    { kind: 'issues', items: issues, label: 'Issues', icon: <IssuesCloseOutlined /> },
    { kind: 'pulls', items: pulls, label: 'PR', icon: <PullRequestOutlined /> },
  ].filter((section) => section.items?.length);
  if (!sections.length) return null;
  return (
    <OverviewSection title="待处理" icon={<ClockCircleOutlined />}>
      <div className="repo-work-queue">
        {sections.map(({ kind, items, label, icon }) => (
          <div className="repo-work-queue-group" key={kind}>
            <div className="repo-work-queue-label">{icon} {label}</div>
            {items.slice(0, 3).map((item) => (
              <button type="button" className="repo-work-link-row" key={item.number}
                onClick={() => navigate(kind, item.number)} title={item.title}>
                <span>#{item.number}</span><strong>{item.title}</strong><ArrowRightOutlined />
              </button>
            ))}
          </div>
        ))}
      </div>
    </OverviewSection>
  );
}

function LocalProjects({ projects, go }) {
  return (
    <OverviewSection title="本地 Git 项目" icon={<CodeOutlined />}>
      {projects.map(({ id, name, status }) => (
        <div className="repo-work-local-row" key={id}>
          <div><strong>{name}</strong><div className="repo-work-muted">{status.ok
            ? `${status.branch} · ${status.dirty} 项改动 · 领先 ${status.ahead} / 落后 ${status.behind}`
            : status.error}</div></div>
          <Button size="small" onClick={() => go(`#/git?project_id=${id}`)}>打开本地项目</Button>
        </div>
      ))}
    </OverviewSection>
  );
}

export default function RepoOverview({ navigate, go }) {
  const overview = useRepoData('overview');
  const [showLocal, setShowLocal] = useState(false);
  return <WorkspaceState request={overview}>{(data) => {
    const { local = [], issues = [], pulls = [], commits = [], errors = {}, release, readme } = data;
    const status = local[0]?.status;
    const localValue = errors.local ? '暂不可用' : local.length > 1 ? `${local.length} 个本地项目`
      : !status ? '未关联' : !status.ok ? '读取失败' : status.dirty ? `${status.dirty} 项改动` : '工作区干净';
    const localDetail = local.length > 1 ? '选择要打开的项目' : status?.ok
      ? `${status.branch} · 领先 ${status.ahead} / 落后 ${status.behind}` : status?.error || '打开本地 Git 项目';
    const openLocal = () => {
      if (local.length > 1) setShowLocal((value) => !value);
      else go(local.length ? `#/git?project_id=${local[0].id}` : '#/git');
    };
    const releaseDate = release?.published_at && dayjs(release.published_at);
    return (
      <div className="repo-work-overview">
        <div className="repo-work-overview-head">
          <h2>仓库概况</h2>
          <Button size="small" type="text" icon={<ReloadOutlined />} onClick={overview.reload}>刷新概览</Button>
        </div>
        {Object.keys(errors).length > 0 && (
          <Alert showIcon type="warning" message="部分仓库信息暂时无法读取" description={Object.values(errors).join(' ')} />
        )}
        <div className="repo-work-summary-grid">
          <SummaryTile label="本地 Git" icon={<BranchesOutlined />} tone="blue" value={localValue}
            detail={localDetail} onClick={openLocal} />
          <SummaryTile label="待处理 Issues" icon={<IssuesCloseOutlined />} tone="orange"
            value={errors.issues ? '暂不可用' : issues.length ? '有待处理' : '暂无待处理'}
            detail={issues[0]?.title} onClick={() => navigate('issues')} />
          <SummaryTile label="开放 PR" icon={<PullRequestOutlined />} tone="purple"
            value={errors.pulls ? '暂不可用' : pulls.length ? '有开放 PR' : '暂无开放 PR'}
            detail={pulls[0]?.title} onClick={() => navigate('pulls')} />
          <SummaryTile label="最新发布" icon={<TagOutlined />} tone="green"
            value={errors.release ? '暂不可用' : release?.tag || '暂无正式发布'}
            detail={releaseDate && releaseDate.isValid() ? releaseDate.format('YYYY-MM-DD') : undefined}
            onClick={() => navigate('releases')} />
        </div>
        {showLocal && local.length > 1 && <LocalProjects projects={local} go={go} />}
        <DiscussionsPreview issues={issues} pulls={pulls} navigate={navigate} />
        <CommitList items={commits} />
        <OverviewSection title="README" icon={<BookOutlined />}>
          <div className="repo-work-readme">
            {readme?.text ? <RepoMarkdown text={readme.text} /> : <span className="repo-work-muted">暂无 README</span>}
            {readme?.truncated && <div className="repo-work-muted">只显示 README 的前 64,000 个字符。</div>}
          </div>
        </OverviewSection>
      </div>
    );
  }}</WorkspaceState>;
}
