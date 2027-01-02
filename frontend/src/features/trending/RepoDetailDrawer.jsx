import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Alert, Button, Drawer, Input, Spin, Tag, Tooltip, message,
} from 'antd';
import {
  ArrowDownOutlined, BranchesOutlined, CheckOutlined, CheckSquareOutlined, CopyOutlined, DiffOutlined,
  DownOutlined, ExperimentOutlined, EyeOutlined, FileTextOutlined, GithubOutlined, InboxOutlined, IssuesCloseOutlined,
  LeftOutlined, LineChartOutlined, LoadingOutlined, ReadOutlined, ReloadOutlined, RightOutlined,
  RobotOutlined, SafetyCertificateOutlined, SendOutlined, StarFilled, StarOutlined,
  StopOutlined, TagOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import GithubReadme from './GithubReadme.jsx';
import { AiText } from '../../components/AiText.jsx';
import { HistoryChart } from './Sparkline.jsx';
import { cloneCmd, fmtDelta, fmtStars, langColor } from './langColors.js';

const QUICK_ASKS = [
  '怎么快速安装与运行？',
  '核心亮点和适用场景？',
  '和同类开源方案对比？',
  '有什么局限或注意事项？',
];

/* 流式输出时温和闭合尾部未配对的 ** 与行内反引号，避免渲染出裸 ** 符号 */
function softenStreamingMd(raw) {
  let s = String(raw || '');
  if (!s) return s;
  // 跳过围栏代码块内部未闭合的星号
  const fences = (s.match(/```/g) || []).length;
  if (fences % 2 === 1) return s;
  const boldCount = (s.match(/\*\*/g) || []).length;
  if (boldCount % 2 === 1) {
    s += '**';
  }
  const tickCount = (s.match(/`/g) || []).length;
  if (tickCount % 2 === 1) {
    s += '`';
  }
  return s;
}

export default function RepoDetailDrawer({
  open,
  repo,
  initialItem,
  scope,
  lang,
  date,
  isFav,
  isStarred,
  inCompare,
  onClose,
  onPrev,
  onNext,
  hasPrev,
  hasNext,
  onToggleFav,
  onStarSynced,
  onToggleCompare,
  onBlockRepo,
  onMarkedRead,
  onAiSaved,
  onToNote,
  onToTodo,
  onEval,
}) {
  const [tab, setTab] = useState('readme');
  const [loading, setLoading] = useState(false);
  const [detail, setDetail] = useState(null);
  const [err, setErr] = useState('');
  const [ghBusy, setGhBusy] = useState(''); // '' | 'star' | 'fork' | 'watch'
  const [watched, setWatched] = useState(false);

  // 流式 AI 解读与追问状态
  const [aiText, setAiText] = useState('');
  const [aiReasoning, setAiReasoning] = useState('');
  const [aiLoading, setAiLoading] = useState(false);
  const [aiElapsed, setAiElapsed] = useState(0);
  const [aiError, setAiError] = useState('');
  const [aiModel, setAiModel] = useState('');
  const [thinkOpen, setThinkOpen] = useState(false);
  const [expandedFollowReason, setExpandedFollowReason] = useState({});
  const [showJumpBottom, setShowJumpBottom] = useState(false);
  const [question, setQuestion] = useState('');
  const [followups, setFollowups] = useState([]);
  const [copiedClone, setCopiedClone] = useState(false);
  const [copiedAi, setCopiedAi] = useState(false);

  const aiScrollRef = useRef(null);
  const stickToBottomRef = useRef(true);
  const autoScrollingRef = useRef(false);

  const scrollToLatest = useCallback((smooth = false) => {
    const el = aiScrollRef.current;
    if (!el) return;
    stickToBottomRef.current = true;
    setShowJumpBottom(false);
    autoScrollingRef.current = true;
    if (smooth) {
      el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
      window.setTimeout(() => { autoScrollingRef.current = false; }, 320);
    } else {
      el.scrollTop = el.scrollHeight;
      window.requestAnimationFrame(() => { autoScrollingRef.current = false; });
    }
  }, []);

  const handleAiScroll = useCallback(() => {
    const el = aiScrollRef.current;
    if (!el || autoScrollingRef.current) return;
    const dist = el.scrollHeight - el.scrollTop - el.clientHeight;
    if (dist <= 44) {
      stickToBottomRef.current = true;
      setShowJumpBottom(false);
    } else if (dist > 72) {
      stickToBottomRef.current = false;
      setShowJumpBottom(true);
    }
  }, []);

  const handleAiWheel = useCallback((e) => {
    if (e.deltaY < 0) {
      const el = aiScrollRef.current;
      if (el && el.scrollHeight > el.clientHeight + 24) {
        stickToBottomRef.current = false;
        setShowJumpBottom(true);
      }
    }
  }, []);

  const lastFollow = followups[followups.length - 1];
  useEffect(() => {
    if (tab !== 'ai' || !stickToBottomRef.current) return;
    const raf = window.requestAnimationFrame(() => {
      const el = aiScrollRef.current;
      if (!el || !stickToBottomRef.current) return;
      autoScrollingRef.current = true;
      el.scrollTop = el.scrollHeight;
      window.requestAnimationFrame(() => { autoScrollingRef.current = false; });
    });
    return () => window.cancelAnimationFrame(raf);
  }, [tab, aiText, aiReasoning, aiLoading, followups.length, lastFollow?.a, lastFollow?.reasoning, lastFollow?.done]);

  const activeRepoRef = useRef('');
  const detailAbortRef = useRef(null);
  const onMarkedReadRef = useRef(onMarkedRead);
  onMarkedReadRef.current = onMarkedRead;
  const jobRef = useRef({ id: '', startedAt: 0, isFollowup: false, q: '' });
  const pollRef = useRef(null);
  const tickRef = useRef(null);

  const stopTimers = () => {
    if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null; }
    if (tickRef.current) { clearInterval(tickRef.current); tickRef.current = null; }
    if (detailAbortRef.current) { detailAbortRef.current.abort(); detailAbortRef.current = null; }
  };

  useEffect(() => () => stopTimers(), []);

  const loadDetail = useCallback(async (targetRepo, forceRefresh = false) => {
    if (!targetRepo) return;
    if (detailAbortRef.current) detailAbortRef.current.abort();
    const ctrl = new AbortController();
    detailAbortRef.current = ctrl;
    const timer = setTimeout(() => ctrl.abort(), 15000);
    setLoading(true);
    setErr('');
    try {
      const qs = new URLSearchParams({ repo: targetRepo });
      if (forceRefresh) qs.set('refresh', '1');
      const res = await api('GET', `/api/trending/detail?${qs.toString()}`, undefined, { signal: ctrl.signal });
      if (activeRepoRef.current !== targetRepo) return;
      if (!res.ok) {
        setErr(res.error || '读取仓库详情失败');
      } else {
        setDetail(res);
        setAiText(res.ai || '');
        onMarkedReadRef.current?.(targetRepo);
      }
    } catch (e) {
      if (activeRepoRef.current !== targetRepo) return;
      if (e?.name === 'AbortError') {
        setErr('加载超时（15 秒未响应），请检查网络或代理设置后重试');
      } else {
        setErr(e.message || '读取仓库详情失败');
      }
    } finally {
      clearTimeout(timer);
      if (detailAbortRef.current === ctrl) detailAbortRef.current = null;
      if (activeRepoRef.current === targetRepo) setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!open || !repo) {
      stopTimers();
      return;
    }
    activeRepoRef.current = repo;
    stopTimers();
    setDetail(null);
    setAiText('');
    setAiReasoning('');
    setThinkOpen(false);
    setExpandedFollowReason({});
    setShowJumpBottom(false);
    stickToBottomRef.current = true;
    setAiError('');
    setAiLoading(false);
    setAiElapsed(0);
    setQuestion('');
    setFollowups([]);
    setWatched(false);
    setTab('readme');
    loadDetail(repo, false);
  }, [open, repo, loadDetail]);

  // 键盘 ← / → 切换上/下一个仓库（不关闭抽屉连刷）
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => {
      if (e.target && ['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName)) return;
      if (e.key === 'ArrowLeft' && hasPrev) { e.preventDefault(); onPrev?.(); }
      if (e.key === 'ArrowRight' && hasNext) { e.preventDefault(); onNext?.(); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, hasPrev, hasNext, onPrev, onNext]);

  const stopAi = async () => {
    const jid = jobRef.current.id;
    stopTimers();
    setAiLoading(false);
    if (jid) {
      try { await api('POST', '/api/ai/chat/stop', { job_id: jid }); } catch { /* ignore */ }
    }
  };

  const runAiStream = async ({ regen = false, askText = '' } = {}) => {
    if (!repo) return;
    if (!askText && aiText && !regen) {
      setTab('ai');
      return;
    }
    setTab('ai');
    stopTimers();
    const isFollowup = Boolean(askText);
    const startedAt = Date.now();
    setAiLoading(true);
    setAiError('');
    setAiReasoning('');
    setAiElapsed(0);
    if (!isFollowup) setAiText('');

    const curRepo = repo;
    try {
      const startRes = await api('POST', '/api/trending/ai-stream', {
        repo: curRepo,
        scope,
        lang,
        date,
        question: askText,
        prev_ai: isFollowup ? aiText : '',
        regen,
      });
      const jobId = startRes.job_id;
      jobRef.current = { id: jobId, startedAt, isFollowup, q: askText };
      setAiModel(startRes.model || '');
      stickToBottomRef.current = true;
      setShowJumpBottom(false);
      if (isFollowup) {
        setFollowups((prev) => [...prev, { id: jobId, q: askText, a: '', reasoning: '', done: false }]);
      }

      tickRef.current = setInterval(() => {
        setAiElapsed((Date.now() - startedAt) / 1000);
      }, 200);

      let polling = false;
      pollRef.current = setInterval(async () => {
        if (polling || jobRef.current.id !== jobId || activeRepoRef.current !== curRepo) return;
        polling = true;
        try {
          const res = await api('GET', `/api/ai/chat/result?job_id=${encodeURIComponent(jobId)}`);
          if (jobRef.current.id !== jobId || activeRepoRef.current !== curRepo) return;
          setAiElapsed((Date.now() - startedAt) / 1000);
          if (isFollowup) {
            setFollowups((prev) => {
              const idx = prev.findIndex((f) => f.id === jobId);
              const entry = {
                id: jobId,
                q: askText,
                a: res.text || '',
                reasoning: res.reasoning || '',
                done: !!res.done,
              };
              if (idx >= 0) {
                const next = [...prev];
                next[idx] = entry;
                return next;
              }
              return [...prev, entry];
            });
          } else {
            setAiReasoning(res.reasoning || '');
            setAiText(res.text || '');
          }
          if (res.error && !res.text) setAiError(res.error);
          if (res.done) {
            stopTimers();
            setAiLoading(false);
            if (!isFollowup && res.text) {
              onAiSaved?.(curRepo, res.text);
            }
          }
        } catch (e) {
          stopTimers();
          setAiLoading(false);
          setAiError(e.message || '拉取 AI 输出失败');
        } finally {
          polling = false;
        }
      }, 250);
    } catch (e) {
      stopTimers();
      setAiLoading(false);
      setAiError(e.message || '启动 AI 解读失败');
    }
  };

  const handleAsk = () => {
    const q = question.trim();
    if (!q || aiLoading) return;
    setQuestion('');
    runAiStream({ askText: q });
  };

  const meta = detail?.meta || (initialItem ? {
    full_name: initialItem.full_name || initialItem.repo || repo,
    desc: initialItem.desc || '',
    stars: initialItem.stars || 0,
    forks: initialItem.forks || 0,
    open_issues: initialItem.open_issues || 0,
    watchers: initialItem.watchers || 0,
    lang: initialItem.lang || '',
    topics: initialItem.topics || [],
    created_at: initialItem.created_at || '',
    url: initialItem.url || `https://github.com/${repo}`,
    default_branch: 'HEAD',
  } : {});
  const release = detail?.latest_release || (initialItem?.latest_release ? {
    tag: initialItem.latest_release,
    published_at: initialItem.release_at || '',
    url: initialItem.url || `https://github.com/${repo}`,
  } : null);
  const history = detail?.history || [];
  const repoName = meta.full_name || repo || '';
  const histDates = history.map((p) => p.date);
  const histSeries = history.length ? [{
    repo: repoName,
    latest_stars: history[history.length - 1]?.stars || meta.stars || 0,
    values: history.map((p) => p.stars),
  }] : [];

  const copyClone = async () => {
    try {
      await navigator.clipboard.writeText(cloneCmd(repoName));
      setCopiedClone(true);
      setTimeout(() => setCopiedClone(false), 1600);
      message.success('已复制 git clone 命令');
    } catch {
      message.error('复制失败');
    }
  };

  const copyAi = async () => {
    try {
      await navigator.clipboard.writeText(aiText);
      setCopiedAi(true);
      setTimeout(() => setCopiedAi(false), 1600);
      message.success('已复制 AI 解读');
    } catch {
      message.error('复制失败');
    }
  };

  const handleQuickAsk = (q) => {
    if (aiLoading) return;
    setQuestion('');
    runAiStream({ askText: q });
  };

  const switchTab = (v) => {
    setTab(v);
    if (v === 'ai' && !aiText && !aiLoading && !aiError) {
      runAiStream({ regen: false });
    }
  };

  const tabIndex = tab === 'readme' ? 0 : tab === 'ai' ? 1 : 2;
  const renderedAiText = aiLoading && !followups.length ? softenStreamingMd(aiText) : aiText;

  return (
    <Drawer
      open={open}
      onClose={onClose}
      width={Math.min(780, typeof window !== 'undefined' ? window.innerWidth - 48 : 780)}
      className="trd-drawer"
      title={(
        <div className="trd-title-row">
          {meta.avatar ? (
            <img src={meta.avatar} alt="" className="trd-avatar" referrerPolicy="no-referrer" />
          ) : (
            <span className="trd-avatar-fallback"><GithubOutlined /></span>
          )}
          <a href={meta.url || `https://github.com/${repoName}`} target="_blank" rel="noreferrer" className="trd-repo-link">
            {repoName}
          </a>
          {isStarred && <Tag color="gold" className="trd-head-tag">已 Star</Tag>}
          {meta.archived && <Tag color="default" className="trd-head-tag">已归档</Tag>}
          <div className="trd-nav-btns">
            <Tooltip title="上一个 (←)">
              <button type="button" className="trd-icon-nav" disabled={!hasPrev} onClick={onPrev} aria-label="上一个">
                <LeftOutlined />
              </button>
            </Tooltip>
            <Tooltip title="下一个 (→)">
              <button type="button" className="trd-icon-nav" disabled={!hasNext} onClick={onNext} aria-label="下一个">
                <RightOutlined />
              </button>
            </Tooltip>
          </div>
        </div>
      )}
      styles={{
        body: { padding: '14px 20px 0', display: 'flex', flexDirection: 'column', gap: 0, overflow: 'hidden', minHeight: 0 },
        footer: { padding: '10px 20px 14px', borderTop: '1px solid var(--soft-border)', background: 'var(--surface)' },
      }}
      footer={tab === 'ai' ? (
        <div className="trd-ask-wrap is-docked">
          {aiText && !aiLoading && followups.length < 3 && (
            <div className="trd-quick-chips">
              {QUICK_ASKS.map((q) => (
                <button key={q} type="button" className="trd-quick-chip" onClick={() => handleQuickAsk(q)}>
                  {q}
                </button>
              ))}
            </div>
          )}
          <div className={`trd-ask-box${aiLoading ? ' is-disabled' : ''}`}>
            <Input
              variant="borderless"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onPressEnter={handleAsk}
              placeholder={aiLoading ? '等待当前解读完成后可继续追问…' : '继续追问：部署方式、源码结构、竞品对比…'}
              disabled={aiLoading}
            />
            <button
              type="button"
              className="trd-send-btn"
              onClick={handleAsk}
              disabled={!question.trim() || aiLoading}
              aria-label="发送追问"
            >
              <SendOutlined />
            </button>
          </div>
        </div>
      ) : null}
    >
      <div className="trd-fixed-top">
      {err && (
        <Alert
          type="error"
          showIcon
          message={err}
          action={<Button size="small" onClick={() => loadDetail(repoName, true)}>重试</Button>}
        />
      )}
      {detail?.warning && <Alert type="warning" showIcon message={detail.warning} style={{ fontSize: 12 }} />}

      {/* 简介 + 语言 + 元数据胶囊 */}
      {meta.desc && <div className="trd-desc">{meta.desc}</div>}
      <div className="trd-meta-line">
        {meta.lang && (
          <span className="trd-meta-lang">
            <i className="trend-lang-dot" style={{ background: langColor(meta.lang) }} />
            <span>{meta.lang}</span>
          </span>
        )}
        {meta.license && (
          <span className="trd-chip"><SafetyCertificateOutlined /> {meta.license}</span>
        )}
        {meta.pushed_at && (
          <span className="trd-chip">推送 {meta.pushed_at}</span>
        )}
        {meta.created_at && (
          <span className="trd-chip">创建 {meta.created_at}</span>
        )}
        {release?.tag && (
          <a href={release.url || meta.url} target="_blank" rel="noreferrer" className="trd-release-chip">
            <TagOutlined /> {release.tag}{release.published_at ? ` · ${release.published_at}` : ''}
          </a>
        )}
      </div>

      {/* 核心指标卡 */}
      <div className="trd-kpis">
        <div className="trd-kpi is-star"><StarOutlined /> <b>{fmtStars(meta.stars || 0)}</b><span>Stars</span></div>
        <div className="trd-kpi is-fork"><BranchesOutlined /> <b>{fmtStars(meta.forks || 0)}</b><span>Forks</span></div>
        <div className="trd-kpi is-issue"><IssuesCloseOutlined /> <b>{fmtStars(meta.open_issues || 0)}</b><span>Issues</span></div>
        <div className="trd-kpi is-watch"><EyeOutlined /> <b>{fmtStars(meta.watchers || 0)}</b><span>Watchers</span></div>
      </div>

      {/* 分层操作栏：核心操作 + 轻量次要操作 + 右侧工具图标 */}
      <div className="trd-actions">
        <div className="trd-act-group">
          <button
            type="button"
            className={`trd-btn is-fav${isFav ? ' active' : ''}`}
            onClick={() => onToggleFav?.({ ...meta, full_name: repoName, ai: aiText })}
          >
            {isFav ? <StarFilled /> : <StarOutlined />}
            <span>{isFav ? '已收藏' : '收藏'}</span>
          </button>
          <Tooltip title={isStarred ? '从你的 GitHub 账号取消 Star' : '真实 Star 到你的 GitHub 账号'}>
            <button
              type="button"
              className={`trd-btn${isStarred ? ' is-primary-soft' : ''}`}
              disabled={ghBusy === 'star'}
              onClick={async () => {
                setGhBusy('star');
                try {
                  const res = await api('POST', '/api/trending/github/star', { repo: repoName, starred: !isStarred });
                  onStarSynced?.(res.starred_repos);
                  message.success(res.starred ? `已在 GitHub Star ${repoName}` : `已取消 Star ${repoName}`);
                } catch (e) {
                  message.error(e.message || 'GitHub Star 操作失败');
                } finally {
                  setGhBusy('');
                }
              }}
            >
              <GithubOutlined />
              <span>{isStarred ? '已 Star' : 'Star'}</span>
            </button>
          </Tooltip>
          <Tooltip title="Fork 到你的 GitHub 账号">
            <button
              type="button"
              className="trd-btn"
              disabled={ghBusy === 'fork'}
              onClick={async () => {
                setGhBusy('fork');
                try {
                  const res = await api('POST', '/api/trending/github/fork', { repo: repoName });
                  message.success(`已 Fork 到 ${res.full_name || '你的账号'}`);
                } catch (e) {
                  message.error(e.message || 'Fork 失败');
                } finally {
                  setGhBusy('');
                }
              }}
            >
              <BranchesOutlined />
              <span>Fork</span>
            </button>
          </Tooltip>
          <Tooltip title={watched ? '取消 Watch 通知' : '订阅 Watch 通知'}>
            <button
              type="button"
              className={`trd-btn is-ghost${watched ? ' is-primary-soft' : ''}`}
              disabled={ghBusy === 'watch'}
              onClick={async () => {
                setGhBusy('watch');
                try {
                  const res = await api('POST', '/api/trending/github/watch', { repo: repoName, subscribed: !watched });
                  setWatched(Boolean(res.subscribed));
                  message.success(res.subscribed ? '已订阅 GitHub Watch' : '已取消 Watch');
                } catch (e) {
                  message.error(e.message || 'Watch 操作失败');
                } finally {
                  setGhBusy('');
                }
              }}
            >
              <EyeOutlined />
              <span>{watched ? '已关注' : 'Watch'}</span>
            </button>
          </Tooltip>
          <button
            type="button"
            className={`trd-btn${copiedClone ? ' is-ok' : ''}`}
            onClick={copyClone}
          >
            {copiedClone ? <CheckOutlined /> : <CopyOutlined />}
            <span>{copiedClone ? '已复制' : 'Clone'}</span>
          </button>
          <button
            type="button"
            className={`trd-btn${inCompare ? ' is-primary-soft' : ''}`}
            onClick={() => onToggleCompare?.(repoName)}
          >
            <DiffOutlined />
            <span>{inCompare ? '已选对比' : '对比'}</span>
          </button>
        </div>

        <span className="trd-act-sep" />

        <div className="trd-act-group">
          {onEval && (
            <Tooltip title="配置关注点并用 Agent 自动评测（静态深查 / Docker / SSH 沙盒）">
              <button
                type="button"
                className="trd-btn is-primary-soft"
                onClick={() => onEval({ ...meta, full_name: repoName })}
              >
                <ExperimentOutlined />
                <span>Agent 评测</span>
              </button>
            </Tooltip>
          )}
          <button type="button" className="trd-btn is-ghost" onClick={() => onToTodo?.({ ...meta, full_name: repoName })}>
            <CheckSquareOutlined />
            <span>待办</span>
          </button>
          <button
            type="button"
            className="trd-btn is-ghost"
            onClick={() => onToNote?.({ ...meta, full_name: repoName, ai: aiText, readme: detail?.readme || '' })}
          >
            <FileTextOutlined />
            <span>笔记</span>
          </button>
          <button
            type="button"
            className="trd-btn is-ghost"
            onClick={async () => {
              try {
                await api('POST', '/api/inbox', {
                  source: 'trending',
                  title: `[热榜] ${repoName}`.slice(0, 100),
                  text: [
                    `https://github.com/${repoName}`,
                    meta?.description || meta?.desc || '',
                    meta?.stars ? `Stars: ${meta.stars}` : '',
                    aiText ? `\n### AI 解读\n${aiText.slice(0, 4000)}` : '',
                  ].filter(Boolean).join('\n'),
                  source_ref: `https://github.com/${repoName}`,
                });
                message.success('已存入统一收件箱');
              } catch (e) {
                message.error(e.message || '存入收件箱失败');
              }
            }}
          >
            <InboxOutlined />
            <span>收件箱</span>
          </button>
        </div>

        <div className="trd-act-tail">
          <Tooltip title="刷新详情与 README">
            <button
              type="button"
              className={`trd-icon-btn${loading ? ' is-spin' : ''}`}
              disabled={loading}
              onClick={() => loadDetail(repoName, true)}
              aria-label="刷新"
            >
              <ReloadOutlined />
            </button>
          </Tooltip>
          <Tooltip title="屏蔽此仓库（可在「订阅/屏蔽」中撤销）">
            <button
              type="button"
              className="trd-icon-btn is-danger"
              onClick={() => onBlockRepo?.(repoName)}
              aria-label="屏蔽"
            >
              <StopOutlined />
            </button>
          </Tooltip>
        </div>
      </div>

      {/* 滑动胶囊 Tab 栏 */}
      <div className="trd-tabs" role="tablist" style={{ '--trd-tab-i': tabIndex }}>
        <span className="trd-tab-ind" aria-hidden="true" />
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'readme'}
          className={`trd-tab${tab === 'readme' ? ' on' : ''}`}
          onClick={() => switchTab('readme')}
        >
          <ReadOutlined />
          <span>README</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'ai'}
          className={`trd-tab${tab === 'ai' ? ' on' : ''}`}
          onClick={() => switchTab('ai')}
        >
          <RobotOutlined />
          <span>AI 解读与追问</span>
          {aiLoading && <i className="trd-tab-dot is-live" />}
          {!aiLoading && aiText && <i className="trd-tab-dot is-done" />}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'trend'}
          className={`trd-tab${tab === 'trend' ? ' on' : ''}`}
          onClick={() => switchTab('trend')}
        >
          <LineChartOutlined />
          <span>星标趋势</span>
          <em className="trd-tab-badge">{history.length}</em>
        </button>
      </div>
      </div>

      {tab === 'readme' && (
        <div key="readme" className="trd-pane trd-panel-in">
          <div className="trd-scroll">
            {loading && !detail ? (
              <div className="trd-center"><Spin /></div>
            ) : detail?.readme ? (
              <>
                <div className="trd-md">
                  <GithubReadme text={detail.readme} repo={repoName} branch={meta.default_branch || 'HEAD'} />
                </div>
                {detail.readme_truncated && (
                  <div className="trd-note">README 超过 80KB，已截断预览；完整内容请前往 GitHub 查看。</div>
                )}
              </>
            ) : (
              <div className="trd-center" style={{ color: 'var(--text3)', fontSize: 13 }}>
                暂无可预览的 README（可能仓库未提供或网络受限）
              </div>
            )}
          </div>
        </div>
      )}

      {tab === 'ai' && (
        <div key="ai" className="trd-pane trd-panel-in">
          <div className={`trd-ai-bar${aiLoading ? ' is-loading' : ''}`}>
            <div className="trd-ai-status">
              <i className={`trd-ai-dot${aiLoading ? ' is-live' : aiText ? ' is-done' : ''}`} />
              <span className="trd-ai-status-text">
                {aiLoading
                  ? (aiText ? '正在输出解读' : aiReasoning ? '正在深度思考' : '正在连接模型')
                  : aiText
                    ? `解读完成 · ${aiText.length} 字`
                    : '基于完整 README 流式解读'}
              </span>
              {(aiLoading || aiText) && aiElapsed > 0 && (
                <span className="trd-ai-timer">{aiElapsed.toFixed(1)}s</span>
              )}
              {aiModel && <span className="trd-ai-model">{aiModel}</span>}
            </div>
            <div className="trd-ai-bar-acts">
              {aiLoading ? (
                <button type="button" className="trd-btn is-stop" onClick={stopAi}>
                  <StopOutlined />
                  <span>停止</span>
                </button>
              ) : (
                <>
                  {aiText && (
                    <button type="button" className={`trd-btn is-sm${copiedAi ? ' is-ok' : ''}`} onClick={copyAi}>
                      {copiedAi ? <CheckOutlined /> : <CopyOutlined />}
                      <span>{copiedAi ? '已复制' : '复制'}</span>
                    </button>
                  )}
                  <button type="button" className="trd-btn is-sm is-primary-soft" onClick={() => runAiStream({ regen: true })}>
                    <ReloadOutlined />
                    <span>{aiText ? '重新解读' : '开始解读'}</span>
                  </button>
                </>
              )}
            </div>
            {aiLoading && <span className="trd-ai-sweep" aria-hidden="true" />}
          </div>

          <div
            className="trd-scroll"
            ref={aiScrollRef}
            onScroll={handleAiScroll}
            onWheel={handleAiWheel}
          >
            <div className="trd-chat-turns">
              {aiError && <Alert type="error" showIcon message={aiError} />}

              {(aiText || aiReasoning || (aiLoading && !followups.length)) && (
                <div className="trd-chat-turn">
                  <div className="trd-user-row">
                    <div className="trd-user-bubble">解读这个仓库：{repo.full_name}</div>
                  </div>
                  <div className="trd-ai-row">
                    <div className="trd-ai-head">
                      <span className="trd-ai-avatar"><RobotOutlined /></span>
                      {aiLoading && !followups.length ? (
                        <span className="trd-ai-status-inline is-busy">
                          <LoadingOutlined spin />
                          <span>{aiText ? '生成中…' : aiReasoning ? '深度思考中…' : '正在连接模型…'}</span>
                        </span>
                      ) : (
                        <span className="trd-ai-status-inline">
                          {aiModel || 'AI 助手'}
                        </span>
                      )}
                      {aiReasoning && (
                        <button
                          type="button"
                          className="trd-inline-btn"
                          onClick={() => setThinkOpen((v) => !v)}
                        >
                          {thinkOpen ? <DownOutlined /> : <RightOutlined />}
                          <span>思考过程</span>
                        </button>
                      )}
                    </div>

                    {thinkOpen && aiReasoning && (
                      <div className="trd-reasoning">{aiReasoning}</div>
                    )}

                    <div className={`trd-ai-content${aiLoading && !followups.length ? ' is-streaming' : ''}`}>
                      {aiText ? (
                        <AiText text={renderedAiText} streaming={aiLoading && !followups.length} />
                      ) : (
                        <div className="trd-ai-skeleton" aria-hidden="true">
                          <span /><span /><span />
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              )}

              {followups.map((f) => {
                const showFollowReason = !!expandedFollowReason[f.id];
                const isFollowBusy = !f.done && aiLoading;
                return (
                  <div key={f.id} className="trd-chat-turn">
                    <div className="trd-user-row">
                      <div className="trd-user-bubble">{f.q}</div>
                    </div>
                    <div className="trd-ai-row">
                      <div className="trd-ai-head">
                        <span className="trd-ai-avatar"><RobotOutlined /></span>
                        {isFollowBusy ? (
                          <span className="trd-ai-status-inline is-busy">
                            <LoadingOutlined spin />
                            <span>{f.a ? '生成中…' : f.reasoning ? '深度思考中…' : '正在连接模型…'}</span>
                          </span>
                        ) : (
                          <span className="trd-ai-status-inline">{aiModel || 'AI 助手'}</span>
                        )}
                        {f.reasoning && (
                          <button
                            type="button"
                            className="trd-inline-btn"
                            onClick={() => setExpandedFollowReason((p) => ({ ...p, [f.id]: !p[f.id] }))}
                          >
                            {showFollowReason ? <DownOutlined /> : <RightOutlined />}
                            <span>思考过程</span>
                          </button>
                        )}
                      </div>
                      {showFollowReason && f.reasoning && (
                        <div className="trd-reasoning">{f.reasoning}</div>
                      )}
                      <div className={`trd-ai-content${isFollowBusy ? ' is-streaming' : ''}`}>
                        {f.a ? (
                          <AiText text={isFollowBusy ? softenStreamingMd(f.a) : f.a} streaming={isFollowBusy} />
                        ) : (
                          <div className="trd-ai-skeleton" aria-hidden="true">
                            <span /><span /><span />
                          </div>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {showJumpBottom && (aiText || followups.length > 0) && (
            <button
              type="button"
              className={`trd-jump-btn${aiLoading ? ' is-streaming' : ''}`}
              onClick={() => scrollToLatest(true)}
            >
              {aiLoading && <span className="trd-jump-dot" />}
              <ArrowDownOutlined />
              <span>{aiLoading ? '正在生成 · 回到底部' : '返回最新消息'}</span>
            </button>
          )}
        </div>
      )}

      {tab === 'trend' && (
        <div key="trend" className="trd-pane trd-panel-in">
          <div className="trd-scroll">
            <HistoryChart dates={histDates} series={histSeries} height={240} />
            {history.length >= 2 && (
              <div className="trd-hist-summary">
                记录区间：{history[0].date} → {history[history.length - 1].date}，
                累计变化 <b>{fmtDelta(history[history.length - 1].stars - history[0].stars)}</b> ★
              </div>
            )}
            {history.length > 0 && (
              <table className="trd-hist-table">
                <thead>
                  <tr><th>日期</th><th>星标</th><th>排名</th><th>口径</th></tr>
                </thead>
                <tbody>
                  {[...history].reverse().slice(0, 20).map((p) => (
                    <tr key={p.date}>
                      <td>{p.date}</td>
                      <td>{p.stars.toLocaleString()}</td>
                      <td>#{p.rank}</td>
                      <td>{p.scope}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}
    </Drawer>
  );
}
