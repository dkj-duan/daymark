import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, App, Button, Empty, Input, Modal, Segmented, Select, Spin, Tag } from 'antd';
import {
  CommentOutlined, GithubOutlined, InboxOutlined, LinkOutlined,
  LikeOutlined, ReloadOutlined, RobotOutlined, SearchOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { Markdown } from '../../lib/markdown.jsx';
import { fmtAgo } from '../../lib/util.js';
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

function CommunityCard({ item, rank, onOpenRepoDetail, onOpenDiscussion, onNotify }) {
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
          <Button size="small" icon={<CommentOutlined />} onClick={() => onOpenDiscussion(item)}>查看讨论</Button>
          <Button size="small" type="text" icon={<RobotOutlined />} onClick={() => onOpenDiscussion(item, true)}>
            AI 口碑提炼
          </Button>
          <Button size="small" type="text" icon={<InboxOutlined />} loading={saving} disabled={saved} onClick={save}>
            {saved ? '已存入' : '存收件箱'}
          </Button>
        </div>
      </div>
    </article>
  );
}

function DiscussionTime({ value }) {
  const timestamp = Date.parse(value);
  if (!Number.isFinite(timestamp)) return null;
  return <time dateTime={value} title={new Date(timestamp).toLocaleString('zh-CN')}>{fmtAgo(timestamp)}</time>;
}

function DiscussionComments({ comments, storyAuthor, numbered = false }) {
  return (
    <ol className="community-comments">
      {comments.map((entry, index) => {
        const depth = Math.min(3, Math.max(0, entry.depth || 0));
        const isAuthor = Boolean(storyAuthor && entry.author === storyAuthor);
        return (
          <li key={`${entry.source}-${entry.id}`} className={depth ? 'is-reply' : undefined}
            style={{ '--community-depth': depth }}>
            <div className="community-comment-meta">
              {numbered && <span>#{index + 1}</span>}
              {entry.url ? (
                <a className="community-comment-author" href={entry.url} target="_blank" rel="noreferrer">
                  {entry.author || '匿名'}
                </a>
              ) : <strong className="community-comment-author">{entry.author || '匿名'}</strong>}
              {isAuthor && <span className="community-op">楼主</span>}
              <DiscussionTime value={entry.created_at} />
              {entry.source === 'github' && <span>GitHub {depth ? '回复' : 'Issue'}</span>}
              {Number.isInteger(entry.score) && <span title="热度"><LikeOutlined /> {entry.score}</span>}
              {entry.replies > 0 && <span title="回复数"><CommentOutlined /> {entry.replies}</span>}
            </div>
            {entry.title && <strong className="community-comment-title">{entry.title}</strong>}
            {entry.text && <p>{entry.text}</p>}
          </li>
        );
      })}
    </ol>
  );
}

function DiscussionModal({ item, startWithAi, onClose }) {
  const [thread, setThread] = useState({ pending: true });
  const [digest, setDigest] = useState({ pending: startWithAi });
  const requests = useRef({});
  const load = useCallback(async (kind, refresh = false) => {
    const isDigest = kind === 'digest';
    const setState = isDigest ? setDigest : setThread;
    requests.current[kind]?.abort();
    const controller = new AbortController();
    requests.current[kind] = controller;
    setState((previous) => ({ ...previous, pending: true, error: '' }));
    const fields = {
      source: item.source, item_id: item.id, repo: item.github_repo || '',
      title: item.title, url: item.url || '', discuss_url: item.discuss_url || '',
    };
    const fallback = isDigest ? '口碑提炼失败' : '讨论加载失败';
    try {
      const result = isDigest
        ? await api('POST', '/api/community/discuss-summary', { ...fields, refresh }, { signal: controller.signal })
        : await api('GET', `/api/community/discussion?${new URLSearchParams({ ...fields, refresh: refresh ? '1' : '0' })}`,
          undefined, { signal: controller.signal });
      if (controller.signal.aborted) return;
      if (result.ok) setState({ result });
      else setState((previous) => ({ result: previous.result || result, error: result.warning || result.error || fallback }));
    } catch (error) {
      if (!controller.signal.aborted) {
        setState((previous) => ({ ...previous, pending: false, error: error.message || fallback }));
      }
    }
  }, [item]);

  useEffect(() => {
    load('thread');
    if (startWithAi) load('digest');
    return () => Object.values(requests.current).forEach((controller) => controller.abort());
  }, [load, startWithAi]);

  const story = thread.result || {};
  const insight = digest.result;
  const title = story.title || item.title;
  const author = story.author || item.author;
  const score = story.score ?? item.score;
  const total = story.comments_count ?? item.comments_count;
  const discussion = story.discuss_url || item.discuss_url;
  const comments = story.comments || [];
  const context = story.context || item.summary;
  const retryThread = () => load('thread', true);
  const retryDigest = () => load('digest', true);
  return (
    <Modal
      open
      onCancel={onClose}
      footer={null}
      title={<span className="community-reader-title">{title}</span>}
      width={760}
    >
      <div className="community-reader-meta">
        {author && <strong>{author}</strong>}
        {Number.isInteger(score) && <span title="热度"><LikeOutlined /> {score.toLocaleString()}</span>}
        {Number.isInteger(total) && <span><CommentOutlined /> {total.toLocaleString()} 条讨论</span>}
        <DiscussionTime value={story.created_at || item.created_at} />
      </div>
      <div className="community-reader-actions">
        {!insight?.summary && (
          <Button size="small" icon={<RobotOutlined />} loading={digest.pending} onClick={() => load('digest')}>
            AI 口碑提炼
          </Button>
        )}
        <Button size="small" icon={<ReloadOutlined />} loading={thread.pending} onClick={retryThread}>刷新讨论</Button>
        {discussion && <Button size="small" type="link" href={discussion} icon={<LinkOutlined />}
          target="_blank" rel="noreferrer">浏览器打开原帖</Button>}
      </div>
      <div className="community-reader-body">
        {thread.pending && <div className="community-reader-loading" role="status"><Spin size="small" /> 正在读取讨论…</div>}
        {thread.error && <Alert type="error" showIcon message={thread.error}
          action={<Button size="small" loading={thread.pending} onClick={retryThread}>重试读取</Button>} />}
        {story.ok && story.warning && <Alert type="info" showIcon message={story.warning} />}
        {context && <details className="community-preview"><summary>条目资料</summary><p>{context}</p></details>}
        {(digest.pending || digest.error || insight) && (
          <section className="community-insight" aria-label="AI 口碑提炼">
            <div className="community-insight-heading">
              <strong><RobotOutlined /> AI 口碑提炼</strong>
              {insight?.summary && <span>参考 {insight.comments_used} 条讨论{insight.cached && ' · 已缓存'}</span>}
            </div>
            {digest.pending && <div className="community-reader-loading" role="status"><Spin size="small" /> 正在提炼口碑…</div>}
            {digest.error && <Alert type="error" showIcon message={digest.error}
              action={<Button size="small" onClick={retryDigest}>重试提炼</Button>} />}
            {insight?.warning && <Alert type="warning" showIcon message={insight.warning}
              action={!insight.no_ai_key && (!insight.summary || insight.partial)
                ? <Button size="small" loading={digest.pending} onClick={retryDigest}>重试提炼</Button> : undefined} />}
            {insight?.summary && <Markdown text={insight.summary} />}
            {insight?.raw_comments?.length > 0 && (
              <details className="community-preview">
                <summary>提炼依据（{insight.raw_comments.length} 条讨论）</summary>
                <DiscussionComments comments={insight.raw_comments} storyAuthor={author} numbered />
              </details>
            )}
          </section>
        )}
        {comments.length > 0 && (
          <section aria-label="原帖讨论">
            <div className="community-comments-heading">已载入 {comments.length} 条讨论</div>
            <DiscussionComments comments={comments} storyAuthor={author} />
          </section>
        )}
        {!thread.pending && !thread.error && comments.length === 0 && (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无可在应用内查看的讨论">
            {discussion && <a href={discussion} target="_blank" rel="noreferrer">浏览器打开原帖</a>}
          </Empty>
        )}
      </div>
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
  const [reader, setReader] = useState(null);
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

  const openDiscussion = (item, startWithAi = false) => setReader({ item, startWithAi });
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
                onOpenRepoDetail={onOpenRepoDetail} onOpenDiscussion={openDiscussion} onNotify={notify} />
            ))}
            {!items.length && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={search ? '没有匹配的条目' : '暂无上榜条目'} />}
          </section>
        )}
      </div>
      {reader && <DiscussionModal item={reader.item} startWithAi={reader.startWithAi} onClose={() => setReader(null)} />}
    </div>
  );
}
