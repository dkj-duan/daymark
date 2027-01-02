import React, { useEffect, useRef, useState } from 'react';
import { Alert, App, Button, Empty, Input, Modal, Segmented, Select, Spin, Tag } from 'antd';
import {
  CommentOutlined, GithubOutlined, InboxOutlined, LinkOutlined,
  LikeOutlined, ReloadOutlined, RobotOutlined, SearchOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { Markdown } from '../../lib/markdown.jsx';
import { TrendSkeleton } from './TrendSkeleton.jsx';
import '../../styles/trending.css';
import './CommunityBoardsPanel.css';

const SOURCES = [
  { value: 'hn_top', label: 'Hacker News' },
  { value: 'hn_show', label: 'Show HN' },
  { value: 'hf_papers', label: 'HF 论文' },
  { value: 'hf_spaces', label: 'HF Spaces' },
];
const SORTS = [
  { value: 'rank', label: '默认热度' },
  { value: 'comments', label: '评论最多' },
  { value: 'recent', label: '最新' },
];

function CommunityCard({ item, rank, onOpenRepoDetail, onDigest, onNotify }) {
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const save = async () => {
    setSaving(true);
    try {
      await api('POST', '/api/community/to-inbox', item);
      setSaved(true);
      onNotify('success', '已存入收件箱');
    } catch (error) {
      onNotify('error', error.message || '存入收件箱失败');
    } finally {
      setSaving(false);
    }
  };

  return (
    <article className="trend-card card community-card">
      <span className={`trend-rank${rank <= 3 ? ' top' : ''}`} aria-label={`榜单第 ${rank} 名`}>{rank}</span>
      <div className="trend-main">
        <a className="trend-name community-title" href={item.url} target="_blank" rel="noreferrer">
          {item.title}
        </a>
        {item.summary && <div className="trend-desc">{item.summary}</div>}
        <div className="trend-meta">
          {item.author && <span className="trend-created">{item.author}</span>}
          {item.github_repo && (
            <Button
              size="small"
              type="link"
              className="community-repo"
              icon={<GithubOutlined />}
              onClick={onOpenRepoDetail ? () => onOpenRepoDetail(item.github_repo) : undefined}
              href={onOpenRepoDetail ? undefined : `https://github.com/${item.github_repo}`}
              target={onOpenRepoDetail ? undefined : '_blank'}
              rel="noreferrer"
            >
              {item.github_repo}
            </Button>
          )}
          {item.tags.map((tag) => <Tag className="trend-topic" key={tag}>{tag}</Tag>)}
        </div>
      </div>
      <div className="community-side">
        <div className="trend-stats">
          <span className="trend-stars" aria-label={`热度 ${item.score}`} title="热度">
            <LikeOutlined /> {item.score.toLocaleString()}
          </span>
          <span className="trend-stars" aria-label={`${item.comments_count} 条评论`} title="评论数">
            <CommentOutlined /> {item.comments_count.toLocaleString()}
          </span>
        </div>
        <div className="community-actions">
          <Button size="small" icon={<RobotOutlined />} onClick={() => onDigest(item)}>AI 口碑提炼</Button>
          <Button size="small" type="text" icon={<InboxOutlined />} loading={saving} disabled={saved} onClick={save}>
            {saved ? '已存入' : '存收件箱'}
          </Button>
          {item.discuss_url && (
            <Button size="small" type="text" icon={<LinkOutlined />} href={item.discuss_url} target="_blank" rel="noreferrer">
              原帖讨论
            </Button>
          )}
        </div>
      </div>
    </article>
  );
}

function DiscussionModal({ digest, onClose, onRetry }) {
  const { item, loading, result, error } = digest || {};
  const discussion = result?.discuss_url || item?.discuss_url;
  const comments = result?.raw_comments || [];
  return (
    <Modal
      open={Boolean(item)}
      onCancel={onClose}
      footer={null}
      title="AI 口碑提炼"
      width={700}
    >
      {item && (
        <div className="community-digest">
          <div className="community-digest-heading">
            <strong>{item.title}</strong>
            {discussion && <a href={discussion} target="_blank" rel="noreferrer">原帖讨论 <LinkOutlined /></a>}
          </div>
          {loading && <div className="community-digest-loading" role="status"><Spin size="small" /> 正在读取讨论并提炼口碑…</div>}
          {error && <Alert type="error" showIcon message={error} action={<Button size="small" onClick={onRetry}>重试</Button>} />}
          {result?.warning && (
            <Alert type="warning" showIcon message={result.warning}
              action={!result.no_ai_key && (!result.summary || result.partial)
                ? <Button size="small" onClick={onRetry}>重试</Button> : undefined} />
          )}
          {result?.summary && (
            <>
              <div className="trend-created">参考 {result.comments_used} 条讨论{result.cached && ' · 已缓存'}</div>
              <Markdown text={result.summary} />
            </>
          )}
          {!result?.summary && result?.context && (
            <details className="community-preview">
              <summary>条目资料</summary>
              <p>{result.context}</p>
            </details>
          )}
          {comments.length > 0 && (
            <details className="community-preview">
              <summary>原始讨论（{comments.length} 条）</summary>
              <ol className="community-comments">
                {comments.map((entry, index) => (
                  <li key={`${entry.source}-${entry.id}`} className={entry.depth ? 'is-reply' : undefined}>
                    <div className="community-comment-meta">
                      {entry.url ? (
                        <a href={entry.url} target="_blank" rel="noreferrer">#{index + 1} {entry.author}</a>
                      ) : <span>#{index + 1} {entry.author}</span>}
                      {entry.source === 'github' && <span>GitHub {entry.depth ? '回复' : 'Issue'}</span>}
                      {Number.isInteger(entry.score) && <span><LikeOutlined /> {entry.score}</span>}
                      {Number.isInteger(entry.replies) && <span><CommentOutlined /> {entry.replies}</span>}
                    </div>
                    {entry.title && <strong>{entry.title}</strong>}
                    {entry.text && <p>{entry.text}</p>}
                  </li>
                ))}
              </ol>
            </details>
          )}
        </div>
      )}
    </Modal>
  );
}

export default function CommunityBoardsPanel({ onOpenRepoDetail, onNotify }) {
  const { message } = App.useApp();
  const [request, setRequest] = useState({ source: 'hn_top', refresh: false });
  const [board, setBoard] = useState(null);
  const [boardError, setBoardError] = useState('');
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState('');
  const [sort, setSort] = useState('rank');
  const [digest, setDigest] = useState(null);
  const digestRequest = useRef(null);
  const { source, refresh } = request;
  const current = board?.source === source ? board : null;

  useEffect(() => {
    const controller = new AbortController();
    setBoardError('');
    setLoading(true);
    const query = new URLSearchParams({ source, refresh: refresh ? '1' : '0' });
    api('GET', `/api/community/boards?${query}`, undefined, { signal: controller.signal })
      .then((data) => {
        if (controller.signal.aborted) return;
        if (!data.ok) throw new Error(data.error || '社区榜单加载失败');
        setBoard(data);
      })
      .catch((error) => {
        if (!controller.signal.aborted) setBoardError(error.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [request, source, refresh]);

  useEffect(() => () => digestRequest.current?.abort(), []);

  const closeDigest = () => {
    digestRequest.current?.abort();
    setDigest(null);
  };
  const openDigest = async (item, refreshDigest = false) => {
    digestRequest.current?.abort();
    const controller = new AbortController();
    digestRequest.current = controller;
    setDigest({ item, loading: true });
    try {
      const result = await api('POST', '/api/community/discuss-summary', {
        source: item.source, item_id: item.id, repo: item.github_repo,
        title: item.title, url: item.url, discuss_url: item.discuss_url, refresh: refreshDigest,
      }, { signal: controller.signal });
      if (!result.ok) throw new Error(result.error || '讨论提炼失败');
      if (!controller.signal.aborted) setDigest({ item, result });
    } catch (error) {
      if (!controller.signal.aborted) setDigest({ item, error: error.message });
    }
  };
  const notify = (type, text) => {
    if (onNotify) onNotify(type, text);
    else message[type](text);
  };
  const search = filter.trim().toLowerCase();
  const items = (current?.items || []).map((item, index) => ({ item, rank: index + 1 }))
    .filter(({ item }) => [item.title, item.author, item.summary, item.github_repo, ...item.tags]
      .some((text) => text.toLowerCase().includes(search)));
  if (sort === 'comments') items.sort((a, b) => b.item.comments_count - a.item.comments_count);
  if (sort === 'recent') items.sort((a, b) => (Date.parse(b.item.created_at) || 0) - (Date.parse(a.item.created_at) || 0));

  return (
    <div className="community-boards">
      <div className="trend-toolbar card community-toolbar">
        <Segmented aria-label="社区榜单" options={SOURCES} value={source} onChange={(value) => {
          setRequest({ source: value, refresh: false });
        }} />
        <div className="community-controls">
          <Input aria-label="筛选社区条目" placeholder="筛选标题、作者或标签" prefix={<SearchOutlined />}
            size="small" value={filter} allowClear onChange={(event) => setFilter(event.target.value)} />
          <Select aria-label="社区榜单排序" size="small" options={SORTS} value={sort} onChange={setSort} />
          <Button size="small" icon={<ReloadOutlined />} loading={loading}
            onClick={() => setRequest({ source, refresh: true })}>刷新</Button>
        </div>
      </div>
      <div className="community-board-body" aria-busy={loading}>
        {boardError && <Alert type="error" showIcon message={boardError} />}
        {current?.stale && (
          <Alert type="warning" showIcon message={`正在显示 ${current.stale_date} 的缓存榜单`}
            description={current.stale_error} />
        )}
        {!current && loading && <TrendSkeleton />}
        {current && (
          <section className="trend-list" aria-label="社区热榜条目">
            {items.map(({ item, rank }) => (
              <CommunityCard key={`${item.source}|${item.id}`} item={item} rank={rank}
                onOpenRepoDetail={onOpenRepoDetail} onDigest={openDigest} onNotify={notify} />
            ))}
            {!items.length && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={search ? '没有匹配的条目' : '暂无上榜条目'} />}
          </section>
        )}
      </div>
      <DiscussionModal digest={digest} onClose={closeDigest} onRetry={() => openDigest(digest.item, true)} />
    </div>
  );
}
