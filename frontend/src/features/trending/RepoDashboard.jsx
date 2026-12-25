import React, { useEffect, useState } from 'react';
import { Alert, Button, Empty, Segmented, Space, Tag } from 'antd';
import {
  ArrowRightOutlined, GithubOutlined, IssuesCloseOutlined,
  PullRequestOutlined, ReloadOutlined, FolderOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../../lib/api.js';
import { REPOS_API } from './repoWorkspace.js';
import { RepoListSkeleton } from './RepoWorkspaceParts.jsx';

export default function RepoDashboard({ repoCount, onOpenRepo }) {
  const [scope, setScope] = useState('owned');
  const [tab, setTab] = useState('issues');
  const [revision, setRevision] = useState(0);
  const [state, setState] = useState({ pending: true, data: null, error: '' });

  useEffect(() => {
    const controller = new AbortController();
    setState((prev) => ({ ...prev, pending: true, error: '' }));
    api('GET', `${REPOS_API}/dashboard?scope=${scope}`, undefined, { signal: controller.signal }).then(
      (data) => { if (!controller.signal.aborted) setState({ pending: false, data, error: '' }); },
      (err) => { if (!controller.signal.aborted) setState({ pending: false, data: null, error: err.message || '读取跨仓库总览失败' }); },
    );
    return () => controller.abort();
  }, [scope, revision]);

  const data = state.data;
  const rows = tab === 'issues' ? (data?.issues || []) : (data?.pulls || []);

  return (
    <section className="repo-work-detail card" aria-label="跨仓库待办总览">
      <header className="repo-work-header">
        <div className="repo-work-heading">
          <div className="repo-work-identity">
            <span className="repo-work-repo-icon"><GithubOutlined /></span>
            <div className="repo-work-identity-copy">
              <div className="repo-work-title">
                <h2>跨仓库待办总览</h2>
                <span className="repo-work-badge">实时聚合</span>
              </div>
              <div className="repo-work-repo-meta">
                <span>集中处理所有仓库中待跟进的 Issues 与 PR</span>
              </div>
            </div>
          </div>
          <Space size={8} wrap>
            <Segmented
              size="small"
              value={scope}
              onChange={setScope}
              options={[
                { value: 'owned', label: '我拥有的' },
                { value: 'all', label: '我参与的' },
              ]}
            />
            <Button size="small" icon={<ReloadOutlined spin={state.pending} />}
              onClick={() => setRevision((n) => n + 1)}>刷新</Button>
          </Space>
        </div>
        <div className="repo-work-dash-spacer" />
      </header>

      <div className="repo-work-pane">
        <div className="repo-work-overview">
          {state.error && (
            <Alert type="error" showIcon message={state.error}
              action={<Button size="small" onClick={() => setRevision((n) => n + 1)}>重试</Button>} />
          )}

          {data?.errors && Object.keys(data.errors).length > 0 && (
            <Alert type="warning" showIcon message="部分搜索结果暂不可用"
              description={Object.values(data.errors).join(' ')} />
          )}

          <div className="repo-work-summary-grid is-3">
            <button type="button" className="repo-work-summary" onClick={() => setTab('issues')}>
              <span className="repo-work-summary-label">
                <span className="repo-work-summary-icon ico-orange"><IssuesCloseOutlined /></span>
                开放 Issues
                <ArrowRightOutlined className="repo-work-summary-arrow" />
              </span>
              <strong>{state.pending ? '—' : (data?.open_issues_total ?? 0)}</strong>
              <span className="repo-work-summary-note">点击下方列表直达对应仓库</span>
            </button>
            <button type="button" className="repo-work-summary" onClick={() => setTab('pulls')}>
              <span className="repo-work-summary-label">
                <span className="repo-work-summary-icon ico-purple"><PullRequestOutlined /></span>
                开放 PR
                <ArrowRightOutlined className="repo-work-summary-arrow" />
              </span>
              <strong>{state.pending ? '—' : (data?.open_prs_total ?? 0)}</strong>
              <span className="repo-work-summary-note">审阅、评论与合并一键直达</span>
            </button>
            <div className="repo-work-summary is-static">
              <span className="repo-work-summary-label">
                <span className="repo-work-summary-icon ico-blue"><FolderOutlined /></span>
                当前可见仓库
              </span>
              <strong>{repoCount}</strong>
              <span className="repo-work-summary-note">左栏支持切换「仅我拥有 / 含协作」</span>
            </div>
          </div>

          <section className="repo-work-section">
            <div className="repo-work-section-head">
              <Segmented
                size="small"
                value={tab}
                onChange={setTab}
                options={[
                  { value: 'issues', label: `待处理 Issues (${data?.issues?.length ?? 0})` },
                  { value: 'pulls', label: `开放 PR (${data?.pulls?.length ?? 0})` },
                ]}
              />
              <span className="repo-work-muted">按最近更新排序 · 最多显示 25 条</span>
            </div>
            {state.pending ? (
              <RepoListSkeleton rows={6} />
            ) : rows.length ? (
              <div className="repo-work-list is-borderless">
                {rows.map((item) => (
                  <button
                    type="button"
                    key={`${item.full_name}:${item.number}`}
                    className="repo-work-link-row"
                    onClick={() => onOpenRepo(item.owner, item.repo, item.is_pr ? 'pulls' : 'issues', item.number, item.html_url)}
                  >
                    <span className="repo-work-record-main">
                      <span className="repo-work-record-title">
                        <span className="repo-work-dash-repo">{item.full_name}</span>
                        <span className="repo-work-record-ref">#{item.number}</span>
                        <strong>{item.title}</strong>
                      </span>
                      <span className="repo-work-record-meta">
                        {[
                          item.author,
                          item.updated_at ? dayjs(item.updated_at).format('MM-DD HH:mm') : '',
                          item.comments ? `${item.comments} 条评论` : '',
                        ].filter(Boolean).join(' · ')}
                      </span>
                    </span>
                    <span className="repo-work-record-end">
                      {item.draft && <Tag>草稿</Tag>}
                      {item.labels?.slice(0, 2).map((lb) => <Tag key={lb}>{lb}</Tag>)}
                      <ArrowRightOutlined aria-hidden="true" />
                    </span>
                  </button>
                ))}
              </div>
            ) : (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
                description={tab === 'issues' ? '太棒了，暂时没有待处理的 Issue' : '暂时没有开放中的 PR'} />
            )}
          </section>
        </div>
      </div>
    </section>
  );
}
