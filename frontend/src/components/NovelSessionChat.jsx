/* 小说会话智能体（MiMoCode 式 REPL）：一本书多个持久会话。
   自然语言下指令 → AI 自己定位章节/动作 → 执行（写/改/评/档）→ 回复。
   布局：左侧会话列表 + 中间消息流 + 底部胶囊输入（与搭建向导同视觉语言）。 */
import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp } from 'antd';
import {
  CheckOutlined, LoadingOutlined, MessageOutlined, PlusOutlined,
  RightOutlined, SendOutlined, StopOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import { ToolRows, ThinkBlock } from './NovelChatGenesis.jsx';

const QUICK = [
  '帮我搭整书框架（总纲→设定→卷纲→细纲）',
  '写第一章，强钩子开场',
  '评审最新一章，列出问题',
];

export default function NovelSessionChat({
  uid, onGoWorkspace, onChanged, mode = 'full', onClose,
}) {
  const { message } = AntApp.useApp();
  const [sessions, setSessions] = useState([]);
  const [sid, setSid] = useState(null);
  const [msgs, setMsgs] = useState([]);
  const [input, setInput] = useState('');
  const [job, setJob] = useState(null);        // 轮询中的 job
  const [live, setLive] = useState({ think: '', tools: [] });
  const streamRef = useRef(null);
  const pollRef = useRef(null);
  const stopRef = useRef(false);

  useEffect(() => {
    const el = streamRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [msgs, job, live]);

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
    if (!t || job) return;
    stopRef.current = false;
    setInput('');
    setMsgs((m) => [...m, { id: `u${Date.now()}`, role: 'user', content: t }]);
    try {
      const r0 = await api('POST', `/api/novels/sessions/${sid}/messages`,
        { text: t });
      setJob({ id: r0.job_id });
      pollRef.current = setInterval(async () => {
        try {
          const r = await api('GET',
            `/api/ai/chat/result?job_id=${encodeURIComponent(r0.job_id)}`);
          setLive({ think: r.reasoning || '', tools: r.events || [] });
          if (r.done) {
            clearInterval(pollRef.current);
            setJob(null);
            setLive({ think: '', tools: [] });
            if (r.error) message.error(r.error);
            await loadMsgs(sid);
            onChanged && onChanged();   // 章节/设定可能变了，刷新壳
            loadSessions();
          }
        } catch {
          clearInterval(pollRef.current);
          setJob(null);
        }
      }, 400);
    } catch (e) {
      message.error(e.message);
    }
  };

  return (
    <div className={`nws nws-${mode}`}>
      {/* 会话列表（full=侧栏；panel=顶部切换） */}
      {mode === 'full' ? (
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
      ) : (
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

      {/* 消息流 */}
      <div className="nws-main">
        <div className="nwc-stream" ref={streamRef}>
          {msgs.length === 0 && !job && (
            <div className="nws-hero">
              <div className="nwc-hero-title">写作会话</div>
              <div className="nwc-hero-sub">
                像聊天一样指挥我：说你想写哪一章、想改哪里、要搭什么框架——
                我自己定位章节和动作。可以随时开新会话分开不同的任务。
              </div>
              <div className="nws-quick">
                {QUICK.map((q) => (
                  <button key={q} type="button" className="nwc-chip"
                          onClick={() => say(q)}>{q}</button>
                ))}
              </div>
            </div>
          )}
          {msgs.map((m) => {
            if (m.role === 'user') {
              return <div className="nwc-me" key={m.id}>{m.content}</div>;
            }
            return (
              <div className="nwc-turn" key={m.id}>
                <div className="nwc-turn-head">
                  <span className="nwc-ava">✦</span>
                  <b>AI</b>
                </div>
                <ToolRows events={m.events} />
                <div className="nwc-turn-text">{m.content}</div>
              </div>
            );
          })}
          {job && (
            <div className="nwc-turn live">
              <div className="nwc-turn-head">
                <span className="nwc-ava spin"><LoadingOutlined /></span>
                <b>正在处理</b>
              </div>
              <ToolRows events={live.tools} />
              <ThinkBlock text={live.think} live={!!live.think} />
              {!live.think && !live.tools.length && (
                <div className="nwc-turn-text dim">思考中…</div>
              )}
            </div>
          )}
        </div>

        {/* 输入 */}
        <div className="nwc-inputbar">
          <div className="nwc-pill">
            <input className="nwc-in"
                   value={input}
                   disabled={!!job}
                   placeholder="告诉 AI 你要写什么、改哪里……"
                   onChange={(e) => setInput(e.target.value)}
                   onKeyDown={(e) => {
                     if (e.key === 'Enter' && !e.shiftKey) {
                       e.preventDefault();
                       say(input);
                     }
                   }} />
            {job ? (
              <button type="button" className="nwc-send stop" title="停止"
                      onClick={() => {
                        stopRef.current = true;
                        clearInterval(pollRef.current);
                        setJob(null);
                        message.info('已停止跟踪（服务端任务会跑完这一步）');
                      }}>
                <StopOutlined />
              </button>
            ) : (
              <button type="button" className="nwc-send" title="发送"
                      disabled={!input.trim()} onClick={() => say(input)}>
                <SendOutlined />
              </button>
            )}
          </div>
          {onGoWorkspace && (
            <button type="button" className="nwc-skip" onClick={onGoWorkspace}>
              <RightOutlined /> 返回工作台
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
