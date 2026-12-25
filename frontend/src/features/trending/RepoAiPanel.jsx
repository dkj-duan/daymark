import React, { useEffect, useRef, useState } from 'react';
import { Alert, App as AntApp, Button, Drawer, Input, Space, Tooltip } from 'antd';
import {
  CheckOutlined, CloseOutlined, CopyOutlined, DownOutlined, FileTextOutlined,
  ReloadOutlined, RobotOutlined, SendOutlined, StopOutlined, TagOutlined, UpOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { writeClipboard } from '../../lib/clipboard.js';
import AiContextPicker from '../../components/AiContextPicker.jsx';
import PromptSnippetPicker from '../../components/PromptSnippetPicker.jsx';
import { RepoMarkdown } from './RepoWorkspaceParts.jsx';
import { buildRepoContext, formatContext, useRepo } from './repoWorkspace.js';

export const AI_PRESETS = [
  { key: 'overview', label: '项目近况', title: 'AI 项目近况洞察', note: '综合仓库状态、本地 Git、Issue/PR、最近提交与 README' },
  { key: 'commits', label: '总结提交', title: 'AI 总结近期提交', note: '归纳近期迭代亮点，可直接存笔记或生成发布草稿' },
  { key: 'description', label: '优化简介', title: 'AI 生成仓库简介', note: '提炼一句适合作为 GitHub Description 的简洁说明' },
  { key: 'readme', label: 'README 体检', title: 'AI README 体检与建议', note: '检查文档结构缺口并给出可直接补充的章节草稿' },
];

const FOLLOWUP_CHIPS = ['给出 3 条最优先待办', '有哪些潜在风险？', '整理成对外更新公告'];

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
    setState((prev) => ({ ...prev, active: false, status: 'idle', error: '' }));
  };

  const startStream = async ({ mode, title, context, question = '', isFollowup = false, confirmed = privateConfirmed }) => {
    stopTimers();
    const startedAt = Date.now();
    const nextFollowups = isFollowup
      ? [...stateRef.current.followups, { id: 'pending', q: question, a: '', reasoning: '', done: false }]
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
        setState((prev) => ({ ...prev, elapsed: (Date.now() - startedAt) / 1000 }));
      }, 200);

      let polling = false;
      pollRef.current = setInterval(async () => {
        if (polling || jobRef.current.id !== jobId) return;
        polling = true;
        try {
          const res = await api('GET', `/api/ai/chat/result?job_id=${encodeURIComponent(jobId)}`);
          if (jobRef.current.id !== jobId) return;
          setState((prev) => {
            const elapsed = (Date.now() - startedAt) / 1000;
            if (isFollowup) {
              const updated = prev.followups.map((f) => (
                f.id === jobId
                  ? { ...f, a: res.text || f.a, reasoning: res.reasoning || f.reasoning, done: !!res.done }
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

export function RepoAiSurface({ ai, repo, slug, writable, onSaveDescription, onCreateRelease, compact = false }) {
  const { message } = AntApp.useApp();
  const { state } = ai;
  const [collapsed, setCollapsed] = useState(false);
  const [copied, setCopied] = useState(false);
  const [savingNote, setSavingNote] = useState(false);
  const [savingDesc, setSavingDesc] = useState(false);
  const [followupText, setFollowupText] = useState('');

  if (!state.active) return null;

  const isStreaming = state.status === 'streaming';
  const isDescMode = state.mode === 'description';
  const cleanDesc = (state.text || '').replace(/^["'“”]+|["'“”]+$/g, '').replace(/\s+/g, ' ').trim();

  const handleCopy = async () => {
    const content = [
      state.text,
      ...state.followups.map((f) => `\n---\n**追问：${f.q}**\n\n${f.a}`),
    ].filter(Boolean).join('\n');
    if (await writeClipboard(content)) {
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
      message.success('已复制到剪贴板');
    }
  };

  const handleSaveNote = async () => {
    if (!state.text.trim() || savingNote) return;
    setSavingNote(true);
    try {
      const content = [
        `> 仓库：[${slug}](${repo.url})`,
        state.question ? `> 提问：${state.question}` : '',
        state.text,
        ...state.followups.map((f) => `### 追问：${f.q}\n\n${f.a}`),
      ].filter(Boolean).join('\n\n');
      await api('POST', '/api/notes', {
        title: `${repo.name} · ${state.title}`.slice(0, 120),
        body: content,
        tags: `github,${repo.name}`,
        folder: 'GitHub',
      });
      message.success('已保存到日迹笔记（GitHub 目录）');
    } catch (err) {
      message.error(err.message || '保存笔记失败');
    } finally {
      setSavingNote(false);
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

  const submitFollowup = () => {
    const q = followupText.trim();
    if (!q || isStreaming) return;
    setFollowupText('');
    ai.askFollowup(q);
  };

  return (
    <section className={`repo-work-section repo-work-ai-card trd-ai-card${isStreaming ? ' is-streaming' : ''}`}>
      <div className="repo-work-section-head">
        <h3>
          <RobotOutlined />
          <span>{state.title}</span>
          {state.model && <span className="repo-work-insight-model">{state.model}</span>}
          {state.elapsed > 0 && (
            <span className="repo-work-muted">
              {isStreaming ? `${state.elapsed.toFixed(1)}s` : `耗时 ${state.elapsed.toFixed(1)}s`}
            </span>
          )}
        </h3>
        <Space size={4}>
          {isStreaming ? (
            <Button size="small" danger type="text" icon={<StopOutlined />} onClick={ai.stop}>停止</Button>
          ) : (
            state.status !== 'confirm' && (
              <>
                {state.text && (
                  <>
                    <Button size="small" type="text" icon={copied ? <CheckOutlined /> : <CopyOutlined />} onClick={handleCopy}>
                      {copied ? '已复制' : '复制'}
                    </Button>
                    {!isDescMode && (
                      <Button size="small" type="text" icon={<FileTextOutlined />} loading={savingNote} onClick={handleSaveNote}>
                        存笔记
                      </Button>
                    )}
                    {state.mode === 'commits' && writable && onCreateRelease && (
                      <Button size="small" type="text" icon={<TagOutlined />}
                        onClick={() => onCreateRelease(state.text)}>
                        生成发布草稿
                      </Button>
                    )}
                  </>
                )}
                <Tooltip title="重新生成">
                  <Button size="small" type="text" icon={<ReloadOutlined />} onClick={ai.regenerate} aria-label="重新生成" />
                </Tooltip>
              </>
            )
          )}
          {!compact && (
            <Button size="small" type="text" icon={collapsed ? <DownOutlined /> : <UpOutlined />}
              onClick={() => setCollapsed((v) => !v)} aria-label={collapsed ? '展开' : '收起'} />
          )}
          <Button size="small" type="text" icon={<CloseOutlined />} onClick={ai.dismiss} aria-label="关闭 AI 助手" />
        </Space>
      </div>

      {!collapsed && (
        <div className="repo-work-ai-card-body">
          {state.error && <Alert showIcon type="error" message={state.error} style={{ marginBottom: 8 }} />}

          {state.status === 'confirm' ? (
            <div className="repo-work-ai-confirm">
              <div className="repo-work-ai-confirm-head">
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
          ) : (
            <>
              {state.question && <div className="repo-work-insight-q">提问：{state.question}</div>}

              {state.reasoning && (
                <details className="repo-work-ai-reasoning" style={{ marginBottom: 8 }}>
                  <summary>查看 AI 思考过程（{state.reasoning.length} 字）</summary>
                  <pre>{state.reasoning}</pre>
                </details>
              )}

              {isStreaming && !state.text && !state.followups.length && (
                <div className="trd-ai-skeleton" aria-label="正在生成内容">
                  <span /><span /><span />
                </div>
              )}

              {state.text && (
                isDescMode && !isStreaming ? (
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
                        <Button size="small" type="primary" disabled={!cleanDesc} onClick={handleCopy}>
                          复制简介
                        </Button>
                      )}
                    </div>
                  </div>
                ) : (
                  <div className="md-view ai-text">
                    <RepoMarkdown text={state.text} />
                  </div>
                )
              )}

              {state.followups.map((item, idx) => (
                <div className="trd-followup" key={`${item.id}-${idx}`} style={{ marginTop: 10 }}>
                  <div className="trd-followup-q">{item.q}</div>
                  {item.reasoning && (
                    <details className="repo-work-ai-reasoning">
                      <summary>查看思考过程（{item.reasoning.length} 字）</summary>
                      <pre>{item.reasoning}</pre>
                    </details>
                  )}
                  {item.a ? (
                    <div className="md-view ai-text">
                      <RepoMarkdown text={item.a} />
                    </div>
                  ) : (
                    <div className="trd-ai-skeleton"><span /><span /><span /></div>
                  )}
                </div>
              ))}

              {!isDescMode && (state.status === 'done' || state.followups.length > 0) && (
                <div className="trd-ask-wrap" style={{ marginTop: 12 }}>
                  {!isStreaming && state.followups.length === 0 && (
                    <div className="trd-quick-chips">
                      {FOLLOWUP_CHIPS.map((chip) => (
                        <button type="button" key={chip} className="trd-quick-chip"
                          onClick={() => ai.askFollowup(chip)}>
                          {chip}
                        </button>
                      ))}
                    </div>
                  )}
                  <div className={`trd-ask-box${isStreaming ? ' is-disabled' : ''}`}>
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
                    <button type="button" className="trd-send-btn" onClick={submitFollowup}
                      disabled={isStreaming || !followupText.trim()} aria-label="发送追问">
                      <SendOutlined />
                    </button>
                  </div>
                </div>
              )}
            </>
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
  const isStreaming = ai.state.status === 'streaming';

  const submitAsk = () => {
    const q = askText.trim();
    if (!q || isStreaming) return;
    setAskText('');
    onPickPreset('ask', q);
  };

  return (
    <Drawer
      open={open}
      onClose={onClose}
      width={540}
      title={<span><RobotOutlined style={{ color: 'var(--primary)', marginRight: 7 }} />AI 仓库助手 · {repo.name}</span>}
      destroyOnClose={false}
    >
      <div className="repo-work-stack">
        <div className="repo-work-ai-drawer-presets">
          {AI_PRESETS.map((p) => (
            <Button key={p.key} size="small"
              type={ai.state.active && ai.state.mode === p.key ? 'primary' : 'default'}
              ghost={ai.state.active && ai.state.mode === p.key}
              loading={loadingOverview}
              disabled={isStreaming}
              onClick={() => onPickPreset(p.key)}>
              {p.label}
            </Button>
          ))}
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
        <div className="trd-ask-box">
          <Input
            bordered={false}
            size="small"
            placeholder="针对此仓库直接提问（回车发送）…"
            value={askText}
            disabled={isStreaming || loadingOverview}
            maxLength={2000}
            onChange={(e) => setAskText(e.target.value)}
            onPressEnter={submitAsk}
          />
          <button type="button" className="trd-send-btn" onClick={submitAsk}
            disabled={isStreaming || loadingOverview || !askText.trim()} aria-label="发送问题">
            <SendOutlined />
          </button>
        </div>

        {ai.state.active ? (
          <RepoAiSurface
            ai={ai}
            repo={repo}
            slug={slug}
            writable={writable}
            onSaveDescription={onSaveDescription}
            onCreateRelease={onCreateRelease}
            compact
          />
        ) : (
          <div className="repo-work-ai-drawer-empty">
            <RobotOutlined />
            <p>选择一个快捷分析或输入问题，AI 将基于当前仓库的提交记录、Issue/PR、本地 Git 状态与 README 实时作答。</p>
          </div>
        )}
      </div>
    </Drawer>
  );
}
