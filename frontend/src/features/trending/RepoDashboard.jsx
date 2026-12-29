import React, { useEffect, useState } from 'react';
import { Alert, App as AntApp, Button, Empty, Segmented, Space, Tag } from 'antd';
import {
  ArrowRightOutlined, BellOutlined, CheckOutlined, FolderOutlined, GithubOutlined,
  IssuesCloseOutlined, PullRequestOutlined, ReloadOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../../lib/api.js';
import { REPOS_API } from './repoWorkspace.js';
import { RepoListSkeleton } from './RepoWorkspaceParts.jsx';

const REASON_LABELS = {
  assign: '分配给我',
  author: '我发起的',
  comment: '新评论',
  ci_activity: 'CI 动作',
  invitation: '协作邀请',
  manual: '手动关注',
  mention: '提及我',
  review_requested: '请求评审',
  security_alert: '安全告警',
  state_change: '状态变更',
  subscribed: '仓库动态',
  team_mention: '团队提及',
};

export default function RepoDashboard({ repoCount, onOpenRepo }) {
  const { message } = AntApp.useApp();
  const [scope, setScope] = useState('owned');
  const [tab, setTab] = useState('issues');
  const [revision, setRevision] = useState(0);
  const [state, setState] = useState({ pending: true, data: null, error: '' });
  const [notifs, setNotifs] = useState({ pending: true, items: [], unread_count: 0, scope_error: '', error: '' });
  const [readingId, setReadingId] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    setState((prev) => ({ ...prev, pending: true, error: '' }));
    setNotifs((prev) => ({ ...prev, pending: true, error: '' }));
    api('GET', `${REPOS_API}/dashboard?scope=${scope}`, undefined, { signal: controller.signal }).then(
      (data) => { if (!controller.signal.aborted) setState({ pending: false, data, error: '' }); },
      (err) => { if (!controller.signal.aborted) setState({ pending: false, data: null, error: err.message || '读取跨仓库总览失败' }); },
    );
    api('GET', `${REPOS_API}/notifications`, undefined, { signal: controller.signal }).then(
      (res) => {
        if (!controller.signal.aborted) {
          setNotifs({
            pending: false,
            items: Array.isArray(res?.items) ? res.items : [],
            unread_count: Number(res?.unread_count || 0),
            scope_error: res?.scope_error || '',
            error: '',
          });
        }
      },
      (err) => {
        if (!controller.signal.aborted) {
          setNotifs((prev) => ({ ...prev, pending: false, error: err.message || '读取通知失败' }));
        }
      },
    );
    return () => controller.abort();
  }, [scope, revision]);

  const markRead = async (threadId = '') => {
    setReadingId(threadId || '__all__');
    try {
      await api('POST', `${REPOS_API}/notifications/read`, threadId ? { thread_id: threadId } : {});
      if (threadId) {
        setNotifs((prev) => {
          const next = prev.items.filter((x) => x.id !== threadId);
          return { ...prev, items: next, unread_count: next.filter((x) => x.unread).length };
        });
      } else {
        setNotifs((prev) => ({ ...prev, items: [], unread_count: 0 }));
        message.success('已全部标为已读');
      }
    } catch (e) {
      message.error(e.message || '标记已读失败');
    } finally {
      setReadingId('');
    }
  };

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

          <div className="repo-work-summary-grid is-4">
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
            <button type="button" className="repo-work-summary" onClick={() => setTab('notifications')}>
              <span className="repo-work-summary-label">
                <span className="repo-work-summary-icon ico-green"><BellOutlined /></span>
                未读通知
                <ArrowRightOutlined className="repo-work-summary-arrow" />
              </span>
              <strong>{notifs.pending ? '—' : notifs.unread_count}</strong>
              <span className="repo-work-summary-note">提及、评审请求与仓库动态</span>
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
                  { value: 'notifications', label: `未读通知 (${notifs.unread_count})` },
                ]}
              />
              {tab === 'notifications' ? (
                <Space size={8}>
                  {notifs.items.length > 0 && (
                    <Button
                      size="small"
                      type="text"
                      icon={<CheckOutlined />}
                      loading={readingId === '__all__'}
                      onClick={() => markRead('')}
                    >
                      全部标为已读
                    </Button>
                  )}
                  <span className="repo-work-muted">开启设置中「个人仓库动态巡检」后，新 Star / Issue / PR 将自动弹桌面喜报</span>
                </Space>
              ) : (
                <span className="repo-work-muted">按最近更新排序 · 最多显示 25 条</span>
              )}
            </div>
            {tab === 'notifications' ? (
              notifs.pending ? (
                <RepoListSkeleton rows={5} />
              ) : notifs.scope_error ? (
                <div className="repo-work-insight-pad">
                  <Alert type="info" showIcon message={notifs.scope_error} />
                </div>
              ) : notifs.error ? (
                <div className="repo-work-insight-pad">
                  <Alert type="error" showIcon message={notifs.error} />
                </div>
              ) : notifs.items.length ? (
                <div className="repo-work-list is-borderless">
                  {notifs.items.map((n) => (
                    <div key={n.id} className="repo-work-notif-row">
                      <button
                        type="button"
                        className="repo-work-link-row"
                        onClick={() => {
                          if (n.owner && n.repo && (n.subject_type === 'Issue' || n.subject_type === 'PullRequest') && n.subject_number) {
                            onOpenRepo(n.owner, n.repo, n.subject_type === 'PullRequest' ? 'pulls' : 'issues', n.subject_number, n.html_url);
                          } else if (n.html_url) {
                            window.open(n.html_url, '_blank', 'noopener,noreferrer');
                          }
                        }}
                      >
                        <span className="repo-work-record-main">
                          <span className="repo-work-record-title">
                            <span className="repo-work-dash-repo">{n.full_name}</span>
                            {n.subject_number ? <span className="repo-work-record-ref">#{n.subject_number}</span> : null}
                            <strong>{n.subject_title}</strong>
                          </span>
                          <span className="repo-work-record-meta">
                            {[
                              n.subject_type || '通知',
                              REASON_LABELS[n.reason] || n.reason,
                              n.updated_at ? dayjs(n.updated_at).format('MM-DD HH:mm') : '',
                            ].filter(Boolean).join(' · ')}
                          </span>
                        </span>
                        <span className="repo-work-record-end">
                          <Tag color="blue">{REASON_LABELS[n.reason] || n.reason || '未读'}</Tag>
                          <ArrowRightOutlined aria-hidden="true" />
                        </span>
                      </button>
                      <Button
                        size="small"
                        type="text"
                        icon={<CheckOutlined />}
                        title="标为已读"
                        loading={readingId === n.id}
                        onClick={() => markRead(n.id)}
                      />
                    </div>
                  ))}
                </div>
              ) : (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无未读 GitHub 通知" />
              )
            ) : state.pending ? (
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
