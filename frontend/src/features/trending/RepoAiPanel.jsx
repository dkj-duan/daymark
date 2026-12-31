import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, App as AntApp, Button, Drawer, Input, Space, Tooltip } from 'antd';
import {
  ArrowDownOutlined, CheckOutlined, CloseOutlined, CopyOutlined, DownOutlined, FileTextOutlined,
  LoadingOutlined, ReloadOutlined, RightOutlined, RobotOutlined, SendOutlined, StopOutlined,
  TagOutlined, UpOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { writeClipboard } from '../../lib/clipboard.js';
import AiContextPicker from '../../components/AiContextPicker.jsx';
import PromptSnippetPicker from '../../components/PromptSnippetPicker.jsx';
import { RepoMarkdown } from './RepoWorkspaceParts.jsx';
import { buildRepoContext, formatContext } from './repoWorkspace.js';

export const AI_PRESETS = [
  { key: 'overview', label: '项目近况', title: 'AI 项目近况洞察', note: '综合仓库状态、本地 Git、Issue/PR、最近提交与 README' },
  { key: 'commits', label: '总结提交', title: 'AI 总结近期提交', note: '归纳近期迭代亮点，可直接存笔记或生成发布草稿' },
  { key: 'description', label: '优化简介', title: 'AI 生成仓库简介', note: '提炼一句适合作为 GitHub Description 的简洁说明' },
  { key: 'readme', label: 'README 体检', title: 'AI README 体检与建议', note: '检查文档结构缺口并给出可直接补充的章节草稿' },
];

const FOLLOWUP_CHIPS = ['给出 3 条最优先待办', '有哪些潜在风险？', '整理成对外更新公告'];

/* 流式输出时温和闭合尾部未配对的 ** 与行内反引号，避免渲染出裸符号 */
function softenStreamingMd(raw) {
  let s = String(raw || '');
  if (!s) return s;
  if (((s.match(/```/g) || []).length % 2) === 1) return s;
  if (((s.match(/\*\*/g) || []).length % 2) === 1) s += '**';
  if (((s.match(/`/g) || []).length % 2) === 1) s += '`';
  return s;
}

function getFirstUserPrompt(state, repoName) {
  if (state.question) return state.question;
  const label = repoName ? `「${repoName}」` : '当前仓库';
  if (state.mode === 'overview') return `分析${label}的项目近况`;
  if (state.mode === 'commits') return `总结${label}的近期提交`;
  if (state.mode === 'description') return `为${label}生成简洁的仓库简介`;
  if (state.mode === 'readme') return `对${label}的 README 做体检并给建议`;
  return state.title || `分析${label}`;
}

function buildPresetContext(preset, overview) {
  if (!overview) return '';
  const opts = {
    overview: { maxReadme: 7000 },
    commits: { includeReadme: false, maxReadme: 0 },
    description: { includeDiscussions: false, maxReadme: 8000 },
    readme: { includeDiscussions: false, maxReadme: 12000 },
    ask: { maxReadme: 8000 },
  }[preset] || { maxReadme: 8000 };
  return formatContext(buildRepoContext(overview, opts));
}

export function useRepoAiStream({ action, repo }) {
  const [state, setState] = useState({
    active: false,
    status: 'idle', // idle | confirm | streaming | done | error
    mode: 'overview',
    title: '',
    question: '',
    context: '',
    text: '',
    reasoning: '',
    model: '',
    elapsed: 0,
    firstElapsed: 0,
    error: '',
    followups: [],
  });
  const [privateConfirmed, setPrivateConfirmed] = useState(false);

  const jobRef = useRef({ id: '' });
  const pollRef = useRef(null);
  const tickRef = useRef(null);
  const stateRef = useRef(state);
  stateRef.current = state;

  const stopTimers = () => {
    if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null; }
    if (tickRef.current) { clearInterval(tickRef.current); tickRef.current = null; }
  };

  useEffect(() => () => {
    stopTimers();
    const jid = jobRef.current.id;
    if (jid) api('POST', '/api/ai/chat/stop', { job_id: jid }).catch(() => {});
  }, []);

  const stop = async () => {
    const jid = jobRef.current.id;
    stopTimers();
    jobRef.current.id = '';
    setState((prev) => ({
      ...prev,
      status: prev.text ? 'done' : 'idle',
      followups: prev.followups.map((f) => (f.done ? f : { ...f, done: true })),
    }));
    if (jid) {
      try { await api('POST', '/api/ai/chat/stop', { job_id: jid }); } catch { /* ignore */ }
    }
  };

  const dismiss = () => {
    stop();
    setState((prev) => ({ ...prev, active: false, status: 'idle', error: '', followups: [] }));
  };

  const startStream = async ({ mode, title, context, question = '', isFollowup = false, confirmed = privateConfirmed }) => {
    stopTimers();
    const startedAt = Date.now();
    const nextFollowups = isFollowup
      ? [...stateRef.current.followups, { id: `pending-${startedAt}`, q: question, a: '', reasoning: '', elapsed: 0, done: false }]
      : [];

    setState((prev) => ({
      ...prev,
      active: true,
      status: 'streaming',
      mode,
      title,
      question: isFollowup ? prev.question : question,
      context,
      text: isFollowup ? prev.text : '',
      reasoning: isFollowup ? prev.reasoning : '',
      elapsed: 0,
      firstElapsed: isFollowup ? prev.firstElapsed : 0,
      error: '',
      followups: nextFollowups,
    }));

    try {
      const startRes = await action('ai-stream', {
        mode: isFollowup ? 'ask' : mode,
        context,
        question,
        confirm_private: confirmed,
      });
      const jobId = startRes.job_id;
      jobRef.current = { id: jobId };
      setState((prev) => ({
        ...prev,
        model: startRes.model || prev.model,
        followups: isFollowup
          ? prev.followups.map((f, idx) => (idx === prev.followups.length - 1 ? { ...f, id: jobId } : f))
          : prev.followups,
      }));

      tickRef.current = setInterval(() => {
        const elapsed = (Date.now() - startedAt) / 1000;
        setState((prev) => ({
          ...prev,
          elapsed,
          firstElapsed: isFollowup ? prev.firstElapsed : elapsed,
          followups: isFollowup
            ? prev.followups.map((f) => (f.id === jobId ? { ...f, elapsed } : f))
            : prev.followups,
        }));
      }, 200);

      let polling = false;
      pollRef.current = setInterval(async () => {
        if (polling || jobRef.current.id !== jobId) return;
        polling = true;
        try {
          const res = await api('GET', `/api/ai/chat/result?job_id=${encodeURIComponent(jobId)}`);
          if (jobRef.current.id !== jobId) return;
          const elapsed = (Date.now() - startedAt) / 1000;
          setState((prev) => {
            if (isFollowup) {
              const updated = prev.followups.map((f) => (
                f.id === jobId
                  ? { ...f, a: res.text || f.a, reasoning: res.reasoning || f.reasoning, elapsed, done: !!res.done }
                  : f
              ));
              return {
                ...prev,
                elapsed,
                followups: updated,
                error: res.error && !res.text ? res.error : prev.error,
                status: res.done ? (res.error && !res.text ? 'error' : 'done') : 'streaming',
              };
            }
            return {
              ...prev,
              elapsed,
              firstElapsed: elapsed,
              text: res.text || prev.text,
              reasoning: res.reasoning || prev.reasoning,
              error: res.error && !res.text ? res.error : prev.error,
              status: res.done ? (res.error && !res.text ? 'error' : 'done') : 'streaming',
            };
          });
          if (res.done) {
            stopTimers();
            jobRef.current.id = '';
          }
        } catch (err) {
          stopTimers();
          jobRef.current.id = '';
          setState((prev) => ({
            ...prev,
            status: 'error',
            error: err.message || '拉取 AI 输出失败',
            followups: prev.followups.map((f) => ({ ...f, done: true })),
          }));
        } finally {
          polling = false;
        }
      }, 220);
    } catch (err) {
      stopTimers();
      setState((prev) => ({
        ...prev,
        status: 'error',
        error: err.message || '启动 AI 生成失败',
        followups: prev.followups.map((f) => ({ ...f, done: true })),
      }));
    }
  };

  const runPreset = (mode, overview, customQuestion = '') => {
    const preset = AI_PRESETS.find((p) => p.key === mode);
    const title = mode === 'ask' ? 'AI 仓库问答' : (preset?.title || 'AI 仓库助手');
    const context = buildPresetContext(mode, overview);
    if (!context) return false;
    if (repo.private && !privateConfirmed) {
      setState({
        active: true,
        status: 'confirm',
        mode,
        title,
        question: customQuestion,
        context,
        text: '',
        reasoning: '',
        model: '',
        elapsed: 0,
        firstElapsed: 0,
        error: '',
        followups: [],
      });
      return true;
    }
    startStream({ mode, title, context, question: customQuestion, confirmed: true });
    return true;
  };

  const confirmAndRun = () => {
    setPrivateConfirmed(true);
    startStream({
      mode: stateRef.current.mode,
      title: stateRef.current.title,
      context: stateRef.current.context,
      question: stateRef.current.question,
      confirmed: true,
    });
  };

  const askFollowup = (q) => {
    const text = q.trim();
    if (!text || stateRef.current.status === 'streaming') return;
    const prevTranscript = [
      stateRef.current.text ? `【此前分析】\n${stateRef.current.text}` : '',
      ...stateRef.current.followups.map((f) => `追问：${f.q}\n回答：${f.a}`),
    ].filter(Boolean).join('\n\n');
    const mergedContext = formatContext([stateRef.current.context, prevTranscript]);
    startStream({
      mode: 'ask',
      title: stateRef.current.title,
      context: mergedContext,
      question: text,
      isFollowup: true,
      confirmed: true,
    });
  };

  const regenerate = () => {
    if (!stateRef.current.context) return;
    startStream({
      mode: stateRef.current.mode,
      title: stateRef.current.title,
      context: stateRef.current.context,
      question: stateRef.current.question,
      confirmed: true,
    });
  };

  const setText = (nextText) => setState((prev) => ({ ...prev, text: nextText }));

  return {
    state,
    privateConfirmed,
    runPreset,
    confirmAndRun,
    askFollowup,
    regenerate,
    stop,
    dismiss,
    setText,
  };
}

function RepoChatTurn({
  userText,
  answer,
  reasoning,
  model,
  elapsed,
  busy,
  reasonOpen,
  onToggleReason,
  onStop,
  actions,
  customBody,
  children,
}) {
  const statusLabel = answer
    ? '生成中…'
    : reasoning
      ? '深度思考中…'
      : '正在连接模型…';

  return (
    <div className="rchat-turn">
      <div className="rchat-user-row">
        <div className="rchat-user-bubble">{userText}</div>
      </div>

      <div className="rchat-ai-row">
        <div className="rchat-ai-head">
          <span className="rchat-ai-avatar"><RobotOutlined /></span>
          {busy ? (
            <span className="rchat-ai-status is-busy">
              <LoadingOutlined spin />
              <span>{statusLabel}</span>
              {elapsed > 0 && <em className="rchat-ai-elapsed">{elapsed.toFixed(1)}s</em>}
            </span>
          ) : (
            <span className="rchat-ai-status">
              <span className="rchat-ai-model">{model || 'AI 助手'}</span>
              {elapsed > 0 && <em className="rchat-ai-elapsed">· {elapsed.toFixed(1)}s</em>}
            </span>
          )}
          {reasoning && (
            <button type="button" className="rchat-inline-btn" onClick={onToggleReason}>
              {reasonOpen ? <DownOutlined /> : <RightOutlined />}
              <span>思考过程</span>
            </button>
          )}
          {busy && onStop && (
            <button type="button" className="rchat-inline-btn is-stop" onClick={onStop}>
              <StopOutlined />
              <span>停止</span>
            </button>
          )}
        </div>

        {reasonOpen && reasoning && (
          <div className="rchat-reasoning">{reasoning}</div>
        )}

        <div className={`rchat-ai-content${busy ? ' is-streaming' : ''}`}>
          {customBody || (answer ? (
            <div className="md-view ai-text">
              <RepoMarkdown text={busy ? softenStreamingMd(answer) : answer} />
              {busy && <span className="ai-cursor">▍</span>}
            </div>
          ) : busy ? (
            <div className="rchat-skeleton" aria-label="正在生成内容">
              <span /><span /><span />
            </div>
          ) : null)}
        </div>

        {!busy && actions && <div className="rchat-ai-acts">{actions}</div>}
        {children}
      </div>
    </div>
  );
}

function RepoChatTurns({
  ai,
  repo,
  slug,
  writable,
  onSaveDescription,
  onCreateRelease,
}) {
  const { message } = AntApp.useApp();
  const { state } = ai;
  const [thinkOpen, setThinkOpen] = useState(false);
  const [openReasons, setOpenReasons] = useState({});
  const [copiedId, setCopiedId] = useState('');
  const [savingNoteId, setSavingNoteId] = useState('');
  const [savingDesc, setSavingDesc] = useState(false);

  // 新一轮重新生成时默认收起思考过程，对齐全局 AI 对话
  useEffect(() => {
    if (!state.active) {
      setThinkOpen(false);
      setOpenReasons({});
    }
  }, [state.active]);

  const isStreaming = state.status === 'streaming';
  const isDescMode = state.mode === 'description';
  const cleanDesc = (state.text || '').replace(/^["'“”]+|["'“”]+$/g, '').replace(/\s+/g, ' ').trim();
  const firstBusy = isStreaming && state.followups.length === 0;

  const copyContent = async (id, text) => {
    if (!text) return;
    if (await writeClipboard(text)) {
      setCopiedId(id);
      setTimeout(() => setCopiedId((cur) => (cur === id ? '' : cur)), 1800);
      message.success('已复制到剪贴板');
    }
  };

  const saveNote = async (id, title, body, q = '') => {
    if (!body?.trim() || savingNoteId) return;
    setSavingNoteId(id);
    try {
      const content = [
        `> 仓库：[${slug}](${repo.url})`,
        q ? `> 提问：${q}` : '',
        body,
      ].filter(Boolean).join('\n\n');
      await api('POST', '/api/notes', {
        title: `${repo.name} · ${title}`.slice(0, 120),
        body: content,
        tags: `github,${repo.name}`,
        folder: 'GitHub',
      });
      message.success('已保存到日迹笔记（GitHub 目录）');
    } catch (err) {
      message.error(err.message || '保存笔记失败');
    } finally {
      setSavingNoteId('');
    }
  };

  const handleSaveDesc = async () => {
    if (!cleanDesc || savingDesc) return;
    setSavingDesc(true);
    try {
      await onSaveDescription?.(cleanDesc);
    } finally {
      setSavingDesc(false);
    }
  };

  if (state.status === 'confirm') {
    return (
      <div className="rchat-confirm">
        <div className="rchat-confirm-head">
          <strong>私有仓库安全确认</strong>
          <span className="repo-work-muted">
            当前仓库为私有，发送所选上下文给 GitHub 场景模型前需确认（本仓库当前会话仅确认一次）。
          </span>
        </div>
        <details className="repo-work-ai-reasoning">
          <summary>查看将发送给模型的上下文（{state.context.length} 字）</summary>
          <pre>{state.context}</pre>
        </details>
        <Space>
          <Button size="small" type="primary" icon={<RobotOutlined />} onClick={ai.confirmAndRun}>
            确认并开始生成
          </Button>
          <Button size="small" onClick={ai.dismiss}>取消</Button>
        </Space>
      </div>
    );
  }

  const descEditor = isDescMode && !firstBusy && state.text ? (
    <div className="repo-work-desc-editor">
      <Input.TextArea
        aria-label="AI 生成的仓库简介"
        autoSize={{ minRows: 2, maxRows: 4 }}
        maxLength={350}
        showCount
        value={cleanDesc}
        onChange={(e) => ai.setText(e.target.value)}
      />
      <div className="repo-work-desc-editor-acts">
        {writable && repo.can_edit ? (
          <Button size="small" type="primary" loading={savingDesc} disabled={!cleanDesc} onClick={handleSaveDesc}>
            保存为 GitHub 仓库简介
          </Button>
        ) : (
          <Button size="small" type="primary" disabled={!cleanDesc} onClick={() => copyContent('desc', cleanDesc)}>
            复制简介
          </Button>
        )}
      </div>
    </div>
  ) : null;

  return (
    <div className="rchat-turns">
      {state.error && <Alert showIcon type="error" message={state.error} />}

      {(state.text || state.reasoning || firstBusy || state.status === 'done') && (
        <RepoChatTurn
          userText={getFirstUserPrompt(state, repo.name)}
          answer={state.text}
          reasoning={state.reasoning}
          model={state.model}
          elapsed={state.firstElapsed || (state.followups.length === 0 ? state.elapsed : 0)}
          busy={firstBusy}
          reasonOpen={thinkOpen}
          onToggleReason={() => setThinkOpen((v) => !v)}
          onStop={ai.stop}
          customBody={descEditor}
          actions={(state.text || state.error) ? (
            <>
              {state.text && (
                <>
                  <button
                    type="button"
                    className={`rchat-act-btn${copiedId === 'root' ? ' is-ok' : ''}`}
                    onClick={() => copyContent('root', state.text)}
                  >
                    {copiedId === 'root' ? <CheckOutlined /> : <CopyOutlined />}
                    <span>{copiedId === 'root' ? '已复制' : '复制'}</span>
                  </button>
                  {!isDescMode && (
                    <button
                      type="button"
                      className="rchat-act-btn"
                      disabled={savingNoteId === 'root'}
                      onClick={() => saveNote('root', state.title, state.text, state.question)}
                    >
                      <FileTextOutlined />
                      <span>{savingNoteId === 'root' ? '保存中…' : '存笔记'}</span>
                    </button>
                  )}
                  {state.mode === 'commits' && writable && onCreateRelease && (
                    <button type="button" className="rchat-act-btn" onClick={() => onCreateRelease(state.text)}>
                      <TagOutlined />
                      <span>生成发布草稿</span>
                    </button>
                  )}
                </>
              )}
              <button type="button" className="rchat-act-btn" onClick={ai.regenerate}>
                <ReloadOutlined />
                <span>重新生成</span>
              </button>
            </>
          ) : null}
        >
          {!isDescMode && !isStreaming && state.status === 'done' && state.followups.length === 0 && (
            <div className="rchat-followup-chips">
              {FOLLOWUP_CHIPS.map((chip) => (
                <button type="button" key={chip} className="rchat-chip" onClick={() => ai.askFollowup(chip)}>
                  {chip}
                </button>
              ))}
            </div>
          )}
        </RepoChatTurn>
      )}

      {state.followups.map((item, idx) => {
        const key = `${item.id}-${idx}`;
        const busy = !item.done && isStreaming;
        return (
          <RepoChatTurn
            key={key}
            userText={item.q}
            answer={item.a}
            reasoning={item.reasoning}
            model={state.model}
            elapsed={item.elapsed || 0}
            busy={busy}
            reasonOpen={!!openReasons[key]}
            onToggleReason={() => setOpenReasons((p) => ({ ...p, [key]: !p[key] }))}
            onStop={ai.stop}
            actions={item.a ? (
              <>
                <button
                  type="button"
                  className={`rchat-act-btn${copiedId === key ? ' is-ok' : ''}`}
                  onClick={() => copyContent(key, item.a)}
                >
                  {copiedId === key ? <CheckOutlined /> : <CopyOutlined />}
                  <span>{copiedId === key ? '已复制' : '复制'}</span>
                </button>
                <button
                  type="button"
                  className="rchat-act-btn"
                  disabled={savingNoteId === key}
                  onClick={() => saveNote(key, 'AI 仓库追问', item.a, item.q)}
                >
                  <FileTextOutlined />
                  <span>{savingNoteId === key ? '保存中…' : '存笔记'}</span>
                </button>
              </>
            ) : null}
          />
        );
      })}
    </div>
  );
}

export function RepoAiSurface({ ai, repo, slug, writable, onSaveDescription, onCreateRelease, compact = false }) {
  const { state } = ai;
  const [collapsed, setCollapsed] = useState(false);
  const [followupText, setFollowupText] = useState('');

  if (!state.active) return null;

  const isStreaming = state.status === 'streaming';
  const isDescMode = state.mode === 'description';

  const submitFollowup = () => {
    const q = followupText.trim();
    if (!q || isStreaming) return;
    setFollowupText('');
    ai.askFollowup(q);
  };

  return (
    <section className={`repo-work-section rchat-surface${isStreaming ? ' is-streaming' : ''}`}>
      <div className="rchat-surface-head">
        <div className="rchat-surface-title">
          <span className="rchat-ai-avatar"><RobotOutlined /></span>
          <strong>{state.title}</strong>
          {state.model && <span className="rchat-model-pill">{state.model}</span>}
          {isStreaming && <span className="rchat-live-tag"><LoadingOutlined spin /> 生成中</span>}
        </div>
        <div className="rchat-surface-ops">
          {!compact && (
            <Button size="small" type="text" icon={collapsed ? <DownOutlined /> : <UpOutlined />}
              onClick={() => setCollapsed((v) => !v)} aria-label={collapsed ? '展开' : '收起'} />
          )}
          <Button size="small" type="text" icon={<CloseOutlined />} onClick={ai.dismiss} aria-label="关闭 AI 助手" />
        </div>
      </div>

      {!collapsed && (
        <div className="rchat-surface-body">
          <RepoChatTurns
            ai={ai}
            repo={repo}
            slug={slug}
            writable={writable}
            onSaveDescription={onSaveDescription}
            onCreateRelease={onCreateRelease}
          />

          {!isDescMode && (state.status === 'done' || state.followups.length > 0) && (
            <div className={`rchat-inline-ask${isStreaming ? ' is-disabled' : ''}`}>
              <Input
                bordered={false}
                size="small"
                placeholder={isStreaming ? '正在回答中…' : '继续追问此仓库（回车发送）…'}
                value={followupText}
                disabled={isStreaming}
                maxLength={1000}
                onChange={(e) => setFollowupText(e.target.value)}
                onPressEnter={submitFollowup}
              />
              {isStreaming ? (
                <button type="button" className="rchat-send-btn is-stop" onClick={ai.stop} aria-label="停止生成">
                  <StopOutlined />
                </button>
              ) : (
                <button type="button" className="rchat-send-btn" onClick={submitFollowup}
                  disabled={!followupText.trim()} aria-label="发送追问">
                  <SendOutlined />
                </button>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  );
}

export function RepoAiDrawer({
  open, onClose, ai, repo, slug, writable, onPickPreset, onSaveDescription, onCreateRelease, loadingOverview,
}) {
  const [askText, setAskText] = useState('');
  const [showJumpBottom, setShowJumpBottom] = useState(false);

  const scrollRef = useRef(null);
  const stickToBottomRef = useRef(true);
  const autoScrollingRef = useRef(false);

  const { state } = ai;
  const isStreaming = state.status === 'streaming';
  const isDescMode = state.mode === 'description';
  const canFollowup = state.active && !isDescMode && state.status !== 'confirm' && Boolean(state.text);
  const lastFollow = state.followups[state.followups.length - 1];

  const scrollToLatest = useCallback((smooth = false) => {
    const el = scrollRef.current;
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

  const handleScroll = useCallback(() => {
    const el = scrollRef.current;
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

  const handleWheel = useCallback((e) => {
    if (e.deltaY < 0) {
      const el = scrollRef.current;
      if (el && el.scrollHeight > el.clientHeight + 24) {
        stickToBottomRef.current = false;
        setShowJumpBottom(true);
      }
    }
  }, []);

  useEffect(() => {
    if (!open || !state.active) {
      stickToBottomRef.current = true;
      setShowJumpBottom(false);
      return;
    }
    if (!stickToBottomRef.current) return;
    const raf = window.requestAnimationFrame(() => {
      const el = scrollRef.current;
      if (!el || !stickToBottomRef.current) return;
      autoScrollingRef.current = true;
      el.scrollTop = el.scrollHeight;
      window.requestAnimationFrame(() => { autoScrollingRef.current = false; });
    });
    return () => window.cancelAnimationFrame(raf);
  }, [
    open,
    state.active,
    state.status,
    state.text,
    state.reasoning,
    state.followups.length,
    lastFollow?.a,
    lastFollow?.reasoning,
    lastFollow?.done,
  ]);

  const submitAsk = () => {
    const q = askText.trim();
    if (!q || isStreaming || loadingOverview) return;
    setAskText('');
    stickToBottomRef.current = true;
    setShowJumpBottom(false);
    if (canFollowup) {
      ai.askFollowup(q);
    } else {
      onPickPreset('ask', q);
    }
  };

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submitAsk();
    }
  };

  const handlePreset = (key) => {
    stickToBottomRef.current = true;
    setShowJumpBottom(false);
    onPickPreset(key);
  };

  return (
    <Drawer
      open={open}
      onClose={onClose}
      width={540}
      className="rchat-drawer"
      destroyOnClose={false}
      title={(
        <span className="rchat-drawer-title">
          <RobotOutlined style={{ color: 'var(--primary)' }} />
          <span>AI 仓库助手 · {repo.name}</span>
        </span>
      )}
      extra={state.active ? (
        <div className="rchat-drawer-extra">
          {state.model && <span className="rchat-model-pill">{state.model}</span>}
          <Button size="small" type="text" onClick={ai.dismiss}>清空</Button>
        </div>
      ) : null}
      footer={(
        <div className="rchat-footer">
          {state.active && (
            <div className="rchat-preset-strip">
              {AI_PRESETS.map((p) => (
                <button
                  type="button"
                  key={p.key}
                  className={`rchat-chip${state.mode === p.key ? ' is-active' : ''}`}
                  disabled={isStreaming || loadingOverview}
                  onClick={() => handlePreset(p.key)}
                >
                  {p.label}
                </button>
              ))}
            </div>
          )}

          <div className={`rchat-composer${isStreaming ? ' is-disabled' : ''}`}>
            <Input.TextArea
              bordered={false}
              autoSize={{ minRows: 1, maxRows: 4 }}
              placeholder={
                isStreaming
                  ? '正在生成回复，可点击右侧停止…'
                  : canFollowup
                    ? '继续追问此仓库（Enter 发送，Shift+Enter 换行）…'
                    : '针对此仓库直接提问（Enter 发送，Shift+Enter 换行）…'
              }
              value={askText}
              disabled={isStreaming || loadingOverview}
              maxLength={2000}
              onChange={(e) => setAskText(e.target.value)}
              onKeyDown={handleKeyDown}
            />
            <div className="rchat-composer-bar">
              <div className="rchat-composer-tools">
                <AiContextPicker
                  size="small"
                  label="@ 本机上下文"
                  onInsert={(ctx) => setAskText((prev) => `${prev ? `${prev}\n` : ''}${ctx}`.slice(0, 1800))}
                />
                <PromptSnippetPicker
                  size="small"
                  label="模板"
                  onInsert={(txt) => setAskText((prev) => `${prev ? `${prev}\n` : ''}${txt}`.slice(0, 1800))}
                />
              </div>
              {isStreaming ? (
                <button type="button" className="rchat-send-btn is-stop" onClick={ai.stop} aria-label="停止生成">
                  <StopOutlined />
                </button>
              ) : (
                <button
                  type="button"
                  className="rchat-send-btn"
                  onClick={submitAsk}
                  disabled={loadingOverview || !askText.trim()}
                  aria-label="发送问题"
                >
                  <SendOutlined />
                </button>
              )}
            </div>
          </div>
        </div>
      )}
    >
      <div className="rchat-drawer-body">
        <div
          className="rchat-scroll"
          ref={scrollRef}
          onScroll={handleScroll}
          onWheel={handleWheel}
        >
          {state.active ? (
            <RepoChatTurns
              ai={ai}
              repo={repo}
              slug={slug}
              writable={writable}
              onSaveDescription={onSaveDescription}
              onCreateRelease={onCreateRelease}
            />
          ) : (
            <div className="rchat-empty">
              <span className="rchat-empty-icon"><RobotOutlined /></span>
              <h3>AI 仓库助手</h3>
              <p>基于当前仓库的提交记录、Issue/PR、本地 Git 状态与 README 实时对话分析。</p>
              <div className="rchat-empty-grid">
                {AI_PRESETS.map((p) => (
                  <button
                    type="button"
                    key={p.key}
                    className="rchat-empty-card"
                    disabled={loadingOverview}
                    onClick={() => handlePreset(p.key)}
                  >
                    <strong>{p.label}</strong>
                    <span>{p.note}</span>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>

        {showJumpBottom && state.active && (
          <button
            type="button"
            className={`rchat-jump-btn${isStreaming ? ' is-streaming' : ''}`}
            onClick={() => scrollToLatest(true)}
          >
            {isStreaming && <span className="rchat-jump-dot" />}
            <ArrowDownOutlined />
            <span>{isStreaming ? '正在生成 · 回到底部' : '返回最新消息'}</span>
          </button>
        )}
      </div>
    </Drawer>
  );
}
