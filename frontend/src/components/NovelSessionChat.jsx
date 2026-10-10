/* 小说会话：可持续对话的写作搭档（流式打字机，对齐 SSH AI 助手）。
   用户右 / 搭档左；回复边生成边刷；命令条输入（与 SSH 同套）。 */
import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp } from 'antd';
import {
  LoadingOutlined, MessageOutlined, PlusOutlined, RightOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import CommandBar from './CommandBar.jsx';
import AiTurns, { toolLabel } from './AiTimeline.jsx';

const QUICK = [
  '帮我搭整书框架：分阶段来，每步给我过目（先出总纲）',
  '写第一章，强钩子开场',
  '评审最新一章，列出问题',
];
const POLL_MS = 250;

/** 超长正文才折叠；对话回复默认全文（流式时始终展开）。 */
function ReplyBody({ text, streaming }) {
  const t = String(text || '');
  const [open, setOpen] = useState(false);
  if (streaming || t.length <= 1200) {
    return <div className="nws-bubble-text">{t}</div>;
  }
  return (
    <div className="nws-fold">
      {!open ? (
        <>
          <div className="nws-bubble-text">{t.slice(0, 400).trimEnd()}…</div>
          <button type="button" className="nws-fold-btn"
                  onClick={() => setOpen(true)}>展开全文（{t.length} 字）</button>
        </>
      ) : (
        <>
          <div className="nws-bubble-text">{t}</div>
          <button type="button" className="nws-fold-btn"
                  onClick={() => setOpen(false)}>收起</button>
        </>
      )}
    </div>
  );
}

/** 操作摘要行（· xxx）与正文拆开。 */
function splitReply(content) {
  const lines = String(content || '').split('\n');
  const logs = [];
  const rest = [];
  for (const ln of lines) {
    if (/^· /.test(ln) && logs.length < 12) logs.push(ln.slice(2));
    else rest.push(ln);
  }
  return { text: rest.join('\n').trim(), logs };
}

function Bubble({ m }) {
  const streaming = !!m.streaming;
  const { text, logs } = splitReply(m.content);
  // 兼容旧消息：历史数据只有 reasoning 字符串，没有按轮 thinking
  const rounds = (m.thinking && m.thinking.length)
    ? m.thinking
    : (m.reasoning ? [{ turn: 1, text: m.reasoning }] : []);
  return (
    <div className={`nws-row them${m.error ? ' err' : ''}`}>
      <div className="nws-ava">{m.error ? '!' : '搭'}</div>
      <div className="nws-col">
        <div className="nws-bubble">
          <AiTurns thinking={rounds} events={m.events || []}
                   activity={streaming ? m.activity : null}
                   streaming={streaming} />
          {logs.length > 0 && (
            <div className="nws-logs">
              {logs.map((x, i) => <div key={i} className="nws-log">· {x}</div>)}
            </div>
          )}
          <ReplyBody text={text} streaming={streaming} />
          {streaming && !m.activity && <span className="nws-cursor">▍</span>}
        </div>
      </div>
    </div>
  );
}

export default function NovelSessionChat({
  uid, onGoWorkspace, onChanged, mode = 'full', onClose,
  quickActions = [], command = null, onCommandUsed, onStatus,
  focusSignal = 0, placeholder = '', moreActions = [],
}) {
  const { message } = AntApp.useApp();
  const [sessions, setSessions] = useState([]);
  const [sid, setSid] = useState(null);
  const [msgs, setMsgs] = useState([]);
  const [input, setInput] = useState('');
  const [job, setJob] = useState(null);
  const [showMore, setShowMore] = useState(false);   // 「更多指令」折叠组
  const [live, setLive] = useState({ think: '', tools: [], text: '' });
  const streamRef = useRef(null);
  const pollRef = useRef(null);
  const busyRef = useRef(false);      // 同步双发守卫（比 job state 快一拍）
  const unmountedRef = useRef(false);
  const pendingCmdRef = useRef(null); // 外部指令：sid/空闲就绪前先挂起
  const cmdSeqRef = useRef(0);
  const statusKeyRef = useRef('');    // 状态气泡去重（别每 250ms 刷一次）
  const stickRef = useRef(true);

  /* 任务状态上报（右下想象气泡显示当前进度） */
  const reportStatus = (st) => {
    const key = st ? `${st.text}|${st.detail || ''}` : '';
    if (statusKeyRef.current === key) return;
    statusKeyRef.current = key;
    try { onStatus?.(st); } catch { /* noop */ }
  };
  const inputRef = useRef(null);
  const [atBottom, setAtBottom] = useState(true);

  // 外部「点我」信号（工作台搭档卡）：聚焦输入框
  useEffect(() => {
    if (focusSignal) inputRef.current?.focus();
  }, [focusSignal]);

  useEffect(() => {
    const el = streamRef.current;
    if (el && stickRef.current) el.scrollTop = el.scrollHeight;
  }, [msgs, live, job]);

  const onScroll = () => {
    const el = streamRef.current;
    if (!el) return;
    const near = el.scrollHeight - el.scrollTop - el.clientHeight < 48;
    stickRef.current = near;
    setAtBottom(near);
  };
  const jumpBottom = () => {
    const el = streamRef.current;
    stickRef.current = true;
    setAtBottom(true);
    if (el) el.scrollTop = el.scrollHeight;
  };

  const loadSessions = async () => {
    try {
      const d = await api('GET', `/api/novels/${uid}/sessions`);
      setSessions(d.sessions || []);
      // 函数式更新：加载返回前用户点了某会话时，不覆盖他的选择
      setSid((cur) => cur ?? d.sessions?.[0]?.id ?? null);
    } catch (e) { message.error(e.message); }
  };
  const loadMsgs = async (id) => {
    if (!id) return;
    try {
      const d = await api('GET', `/api/novels/sessions/${id}/messages`);
      setMsgs(d.messages || []);
    } catch (e) { message.error(e.message); }
  };
  useEffect(() => {
    loadSessions();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [uid]);
  useEffect(() => {
    loadMsgs(sid);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sid]);
  useEffect(() => () => {
    unmountedRef.current = true;
    clearInterval(pollRef.current);
  }, []);

  const newSession = async () => {
    try {
      const d = await api('POST', `/api/novels/${uid}/sessions`, {});
      setSessions((s) => [d.session, ...s]);
      setSid(d.session.id);
      setMsgs([]);
    } catch (e) { message.error(e.message); }
  };

  const say = async (text) => {
    const t = String(text || '').trim();
    if (!t) return;
    if (busyRef.current) return;        // 同步守卫：快速回车/双击不会双发
    if (!sid) { message.warning('会话还在加载，稍候再发'); return; }
    busyRef.current = true;
    setInput('');
    stickRef.current = true;
    // 立刻上屏：用户气泡 + 空的流式搭档气泡（对齐 SSH 助手）
    const localId = `u${Date.now()}`;
    const aid = `a${Date.now()}`;
    setMsgs((m) => [...m,
      { id: localId, role: 'user', content: t },
      { id: aid, role: 'assistant', content: '', streaming: true,
        reasoning: '', events: [] }]);
    setLive({ think: '', tools: [], text: '' });
    try {
      const r0 = await api('POST', `/api/novels/sessions/${sid}/messages`,
        { text: t });
      setJob({ id: r0.job_id });
      reportStatus({ text: '已发出指令' });
      if (unmountedRef.current) return;
      clearInterval(pollRef.current);   // 旧轮询先清掉（双发/重入防泄漏）
      let fails = 0;
      pollRef.current = setInterval(async () => {
        let r;
        try {
          r = await api('GET',
            `/api/ai/chat/result?job_id=${encodeURIComponent(r0.job_id)}`);
          fails = 0;
        } catch (e) {
          // 瞬时抖动容忍连续 3 次：别一次断链把还在跑的任务丢了
          fails += 1;
          if (fails < 3) return;
          clearInterval(pollRef.current);
          busyRef.current = false;
          setJob(null);
          reportStatus(null);
          setMsgs((prev) => prev.map((m) => (m.id === aid && m.streaming
            ? { ...m, streaming: false, error: true,
                content: '连接中断（服务端可能仍在生成，稍后刷新看结果）' }
            : m)));
          return;
        }
        const preview = r.text || '';
        setLive({ think: r.reasoning || '', tools: r.events || [], text: preview });
        // 流式增量按消息 id 刷（不用数组下标，防气泡互相串）
        setMsgs((prev) => prev.map((m) => (m.id === aid && m.streaming
          ? { ...m, content: preview, reasoning: r.reasoning || '',
              events: r.events || [], thinking: r.thinking || [],
              activity: r.activity || null }
          : m)));
        if (r.done) {
          clearInterval(pollRef.current);
          busyRef.current = false;
          setJob(null);
          reportStatus(null);
          setLive({ think: '', tools: [], text: '' });
          if (r.error) {
            setMsgs((prev) => prev.map((m) => (m.id === aid
              ? { ...m, streaming: false, error: true,
                  content: `出错了：${r.error}` } : m)));
          } else {
            setMsgs((prev) => prev.map((m) => (m.id === aid
              ? { ...m, streaming: false } : m)));
          }
          // 落库版替换本地气泡（含动作摘要）
          await loadMsgs(sid);
          onChanged && onChanged();
          loadSessions();
          inputRef.current?.focus();
        } else {
          // 状态气泡：实时显示智能体在干什么（思考第N轮 / 调用某工具 / 回复中）
          reportStatus(r.activity
            ? (r.activity.kind === 'think'
                ? { text: '思考中', detail: `第 ${r.activity.turn || 1} 轮` }
                : { text: '正在调用', detail: toolLabel(r.activity.name) })
            : (preview ? { text: '正在回复' } : { text: '连接中' }));
        }
      }, POLL_MS);
    } catch (e) {
      busyRef.current = false;
      reportStatus(null);
      message.error(e.message);
      setMsgs((prev) => prev.map((m) => (m.id === aid && m.streaming
        ? { ...m, streaming: false, error: true, content: e.message } : m)));
    }
  };

  /* 外部指令（顶栏按钮/结果卡）：就绪后自动发进本对话框——一切都在这里执行 */
  const trySendPending = () => {
    const t = pendingCmdRef.current;
    if (!t || !sid || busyRef.current || unmountedRef.current) return;
    pendingCmdRef.current = null;
    say(t);
    onCommandUsed?.();
  };
  useEffect(() => {
    if (!command || command.seq === cmdSeqRef.current) return;
    cmdSeqRef.current = command.seq;
    pendingCmdRef.current = command.text || '';
    trySendPending();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [command?.seq]);
  useEffect(() => {
    trySendPending();   // sid 就绪 / 上一轮结束时补发挂起的指令
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sid, job]);

  return (
    <div className={`nws nws-${mode}`}>
      {mode === 'full' && (
        <aside className="nws-side">
          <button type="button" className="nws-new" onClick={newSession}>
            <PlusOutlined /> 新会话
          </button>
          <div className="nws-list">
            {sessions.map((s) => (
              <button type="button" key={s.id}
                      className={`nws-item${s.id === sid ? ' on' : ''}`}
                      onClick={() => { if (!job) setSid(s.id); }}>
                <MessageOutlined />
                <span>{s.title || '会话'}</span>
              </button>
            ))}
          </div>
        </aside>
      )}
      {mode === 'panel' && (
        <div className="nws-head">
          <select className="nws-sel" value={sid || ''}
                  disabled={!!job}
                  onChange={(e) => setSid(Number(e.target.value))}>
            {sessions.map((s) => (
              <option key={s.id} value={s.id}>{s.title || '会话'}</option>
            ))}
          </select>
          <button type="button" className="nws-new mini" title="新会话"
                  disabled={!!job} onClick={newSession}>
            <PlusOutlined />
          </button>
          {onClose && (
            <button type="button" className="nws-close" title="收起"
                    onClick={onClose}>✕</button>
          )}
        </div>
      )}
      {mode === 'dock' && (
        <div className="nws-dock-bar">
          <select className="nws-sel" value={sid || ''}
                  disabled={!!job}
                  onChange={(e) => setSid(Number(e.target.value))}>
            {sessions.map((s) => (
              <option key={s.id} value={s.id}>{s.title || '会话'}</option>
            ))}
          </select>
          <button type="button" className="nws-new mini" title="新会话"
                  disabled={!!job} onClick={newSession}>
            <PlusOutlined />
          </button>
        </div>
      )}

      <div className="nws-main">
        <div className="nws-stream" ref={streamRef} onScroll={onScroll}>
          {msgs.length === 0 && !job && (
            <div className="nws-hero">
              <div className="nws-hero-title">你好，我是你的 AI 写作搭档</div>
              <div className="nws-hero-sub">
                你可以告诉我你想要的修改方向，或者直接选择下面的功能。
                我自己找章节、自己动手；改一句不用整章重写。
              </div>
              <div className="nws-quick">
                {QUICK.map((q) => (
                  <button key={q} type="button" className="nws-chip"
                          onClick={() => say(q)}>{q}</button>
                ))}
              </div>
            </div>
          )}
          {msgs.map((m) => (
            m.role === 'user' ? (
              <div className="nws-row me" key={m.id}>
                <div className="nws-bubble me">{m.content}</div>
              </div>
            ) : <Bubble m={m} key={m.id} />
          ))}
          {/* 流式中但气泡尚未刷到工具/思考时的底噪（已有流式气泡就别叠头像） */}
          {job && !msgs.some((m) => m.streaming)
            && !live.text && !live.think && !live.tools.length && (
            <div className="nws-row them" key="typing">
              <div className="nws-ava spin"><LoadingOutlined /></div>
              <div className="nws-col">
                <div className="nws-bubble">
                  <div className="nws-typing"><i /><i /><i /></div>
                </div>
              </div>
            </div>
          )}
          {!atBottom && (
            <button type="button" className="nws-jump" onClick={jumpBottom}>
              回到最新
            </button>
          )}
        </div>

        <div className="nws-inputbar">
          {/* 快捷指令：顶栏按钮的全部功能都在这个对话框里 */}
          {quickActions.length > 0 && (
            <div className="nws-quickbar">
              {quickActions.map((a) => (
                <button key={a.key} type="button"
                        className={`nws-chip${a.primary ? ' primary' : ''}${a.desc ? ' card' : ''}`}
                        disabled={!!job || !sid}
                        onClick={() => say(a.command)}>
                  <b>{a.label}</b>
                  {a.desc ? <i>{a.desc}</i> : null}
                </button>
              ))}
            </div>
          )}
          {moreActions.length > 0 && (
            <>
              <button type="button" className="nws-more-toggle"
                      onClick={() => setShowMore((v) => !v)}>
                {showMore ? '收起更多指令 ⌃' : '更多指令 ⌄'}
              </button>
              {showMore && (
                <div className="nws-quickbar">
                  {moreActions.map((a) => (
                    <button key={a.key} type="button"
                            className={`nws-chip${a.desc ? ' card' : ''}`}
                            disabled={!!job || !sid}
                            onClick={() => say(a.command)}>
                      <b>{a.label}</b>
                      {a.desc ? <i>{a.desc}</i> : null}
                    </button>
                  ))}
                </div>
              )}
            </>
          )}
          <CommandBar
            value={input}
            onChange={setInput}
            onSend={() => say(input)}
            busy={!!job}
            inputRef={inputRef}
            placeholder={placeholder || '说你想写什么、改哪里，或随便聊聊……'}
          />
          {onGoWorkspace && (
            <button type="button" className="nws-skip" onClick={onGoWorkspace}>
              <RightOutlined /> 返回工作台
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
