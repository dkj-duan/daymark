/* 小说会话：可持续对话的写作搭档（流式打字机，对齐 SSH AI 助手）。
   用户右 / 搭档左；回复边生成边刷；命令条输入（与 SSH 同套）。 */
import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp } from 'antd';
import {
  LoadingOutlined, MessageOutlined, PlusOutlined, RightOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import CommandBar from './CommandBar.jsx';
import { ToolRows, ThinkBlock } from './NovelChatGenesis.jsx';

const QUICK = [
  '帮我搭整书框架（总纲→设定→卷纲→细纲）',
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
  return (
    <div className={`nws-row them${m.error ? ' err' : ''}`}>
      <div className="nws-ava">{m.error ? '!' : '搭'}</div>
      <div className="nws-col">
        <div className="nws-bubble">
          <ToolRows events={m.events} />
          <ThinkBlock text={m.reasoning} live={streaming && !!m.reasoning} />
          {logs.length > 0 && (
            <div className="nws-logs">
              {logs.map((x, i) => <div key={i} className="nws-log">· {x}</div>)}
            </div>
          )}
          <ReplyBody text={text} streaming={streaming} />
          {streaming && <span className="nws-cursor">▍</span>}
        </div>
      </div>
    </div>
  );
}

export default function NovelSessionChat({
  uid, onGoWorkspace, onChanged, mode = 'full', onClose,
}) {
  const { message } = AntApp.useApp();
  const [sessions, setSessions] = useState([]);
  const [sid, setSid] = useState(null);
  const [msgs, setMsgs] = useState([]);
  const [input, setInput] = useState('');
  const [job, setJob] = useState(null);
  const [live, setLive] = useState({ think: '', tools: [], text: '' });
  const streamRef = useRef(null);
  const pollRef = useRef(null);
  const stickRef = useRef(true);
  const inputRef = useRef(null);
  const [atBottom, setAtBottom] = useState(true);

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
      if (!sid && d.sessions?.length) setSid(d.sessions[0].id);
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
  useEffect(() => () => clearInterval(pollRef.current), []);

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
    if (!t || job || !sid) return;
    setInput('');
    stickRef.current = true;
    // 立刻上屏：用户气泡 + 空的流式搭档气泡（对齐 SSH 助手）
    const localId = `u${Date.now()}`;
    setMsgs((m) => [...m,
      { id: localId, role: 'user', content: t },
      { id: `a${Date.now()}`, role: 'assistant', content: '', streaming: true,
        reasoning: '', events: [] }]);
    setLive({ think: '', tools: [], text: '' });
    try {
      const r0 = await api('POST', `/api/novels/sessions/${sid}/messages`,
        { text: t });
      setJob({ id: r0.job_id });
      pollRef.current = setInterval(async () => {
        try {
          const r = await api('GET',
            `/api/ai/chat/result?job_id=${encodeURIComponent(r0.job_id)}`);
          const preview = r.text || '';
          setLive({ think: r.reasoning || '', tools: r.events || [], text: preview });
          // 流式增量刷最后一条 assistant
          setMsgs((prev) => prev.map((m, i) => (
            i === prev.length - 1 && m.role === 'assistant' && m.streaming
              ? {
                ...m,
                content: preview,
                reasoning: r.reasoning || '',
                events: r.events || [],
              }
              : m)));
          if (r.done) {
            clearInterval(pollRef.current);
            setJob(null);
            setLive({ think: '', tools: [], text: '' });
            if (r.error) {
              setMsgs((prev) => prev.map((m, i) => (
                i === prev.length - 1
                  ? { ...m, streaming: false, error: true,
                      content: `出错了：${r.error}` }
                  : m)));
            } else {
              setMsgs((prev) => prev.map((m, i) => (
                i === prev.length - 1 ? { ...m, streaming: false } : m)));
            }
            // 落库版替换本地气泡（含动作摘要）
            await loadMsgs(sid);
            onChanged && onChanged();
            loadSessions();
            inputRef.current?.focus();
          }
        } catch {
          clearInterval(pollRef.current);
          setJob(null);
          setMsgs((prev) => prev.map((m, i) => (
            i === prev.length - 1 && m.streaming
              ? { ...m, streaming: false, error: true, content: '连接中断' }
              : m)));
        }
      }, POLL_MS);
    } catch (e) {
      message.error(e.message);
      setMsgs((prev) => prev.map((m, i) => (
        i === prev.length - 1 && m.streaming
          ? { ...m, streaming: false, error: true, content: e.message }
          : m)));
    }
  };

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
              <div className="nws-hero-title">聊着写</div>
              <div className="nws-hero-sub">
                直接说你想干什么——写哪一章、改哪一句、问问设定都行。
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
          {/* 流式中但气泡尚未刷到工具/思考时的底噪 */}
          {job && !live.text && !live.think && !live.tools.length && (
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
          <CommandBar
            value={input}
            onChange={setInput}
            onSend={() => say(input)}
            busy={!!job}
            inputRef={inputRef}
            placeholder="说你想写什么、改哪里，或随便聊聊……"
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
