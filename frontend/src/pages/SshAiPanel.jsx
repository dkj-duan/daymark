import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Checkbox, Popconfirm, Tooltip } from 'antd';
import {
  CloseOutlined, CopyOutlined, DeleteOutlined, HistoryOutlined,
  PlayCircleOutlined, PlusOutlined, RobotOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../api.js';
import { EyeTracker } from '../EyeTracker.jsx';
import CommandBar from '../components/CommandBar.jsx';
import { Markdown } from '../markdown.jsx';

/* SSH 页 AI 悬浮聊天窗：面板开合、拖拽、流式问答、快捷提问、会话历史。
   终端与页面容器经 props 注入（sessionId / sendToTerminal / containerRef）。 */
export default function SshAiPanel({
  open, onOpenChange, containerRef, sessionId, sessionLabel,
  hostKey, hostLabel, llmHasKey, sendToTerminal, go,
}) {
  const { message } = AntApp.useApp();
  const [chat, setChat] = useState([]);                // [{role, content, reasoning?, error?, streaming?}]
  const [aiInput, setAiInput] = useState('');
  const [aiBusy, setAiBusy] = useState(false);
  const [aiCtx, setAiCtx] = useState(true);            // 附终端输出
  const [aiPos, setAiPos] = useState(null);
  const [aiDrag, setAiDrag] = useState(false);
  const [view, setView] = useState('chat');     // 'chat' 聊天 | 'hist' 会话列表
  const [hist, setHist] = useState([]);         // 当前主机的会话列表
  const [histLoading, setHistLoading] = useState(false);
  const [chatSid, setChatSid] = useState(null); // 当前聊天对应的存档会话 id
  const panelRef = useRef(null);
  const listRef = useRef(null);
  const aiInputRef = useRef(null);
  const stickRef = useRef(true);                       // 贴底自动滚动
  const dragRef = useRef(null);
  const AI_CHIPS = ['磁盘满了怎么快速定位？', '服务起不来怎么排查？',
    '看下最近的报错日志', '端口被占用怎么查？'];

  // 贴底才自动滚（流式输出时持续跟底；用户上翻阅读则暂停，不抢滚动）
  useEffect(() => {
    if (!stickRef.current) return;
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [chat, aiBusy]);
  const onListScroll = () => {
    const el = listRef.current;
    if (!el) return;
    stickRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 56;
  };

  // 开窗后恢复贴底并聚焦输入框（等开窗动画 ~200ms）
  useEffect(() => {
    if (!open) return undefined;
    stickRef.current = true;
    const t = setTimeout(() => aiInputRef.current?.focus(), 200);
    return () => clearTimeout(t);
  }, [open]);

  /* 头部拖拽：面板可拖到页面任意位置（坐标相对 ssh-screen，pointer capture 防移出丢失） */
  const onDragStart = (e) => {
    if (e.target.closest('button, .ant-checkbox-wrapper, input, label')) return;
    const panel = panelRef.current;
    const host = containerRef.current;
    if (!panel || !host) return;
    const hr = host.getBoundingClientRect();
    const r = panel.getBoundingClientRect();
    dragRef.current = { dx: e.clientX - r.left, dy: e.clientY - r.top };
    setAiPos({ x: r.left - hr.left, y: r.top - hr.top });
    setAiDrag(true);
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const onDragMove = (e) => {
    const d = dragRef.current;
    if (!d || !aiDrag || !panelRef.current || !containerRef.current) return;
    const hr = containerRef.current.getBoundingClientRect();
    const pw = panelRef.current.offsetWidth;
    const ph = panelRef.current.offsetHeight;
    const x = Math.min(Math.max(8, e.clientX - d.dx - hr.left), Math.max(8, hr.width - pw - 8));
    const y = Math.min(Math.max(8, e.clientY - d.dy - hr.top), Math.max(8, hr.height - ph - 8));
    setAiPos({ x, y });
  };
  const onDragEnd = () => { dragRef.current = null; setAiDrag(false); };

  // 回复渲染：```bash 代码块 → 可一键发送到终端的命令卡
  const renderReply = (text) => {
    const parts = String(text).split(/```(?:bash|sh|shell)?\n?/);
    return parts.map((part, i) => {
      if (i % 2 === 1) {
        const cmd = part.trim();
        return (
          <div key={i} className="code-card">
            <div className="code-head">
              <span className="lang">bash</span>
              <div className="ops">
                <Button size="small" type="text" icon={<CopyOutlined />} title="复制"
                  onClick={() => {
                    navigator.clipboard.writeText(cmd).then(
                      () => message.success('已复制'),
                      () => message.warning('复制失败'));
                  }} />
                <Button size="small" type="text" icon={<PlayCircleOutlined />} title="发送到终端"
                  disabled={!sessionId}
                  onClick={() => {
                    sendToTerminal(cmd);
                    message.success('已发送到终端');
                  }} />
              </div>
            </div>
            <pre>{cmd}</pre>
          </div>
        );
      }
      if (!String(part).trim()) return null;
      return (
        <div key={i} className="ai-text">
          <Markdown text={part} />
        </div>
      );
    });
  };

  /* ---------- 会话记录 ---------- */
  const loadHist = async () => {
    setHistLoading(true);
    try {
      const d = await api('GET',
        `/api/ssh/ai/sessions?host=${encodeURIComponent(hostKey || '')}`);
      const list = d.sessions || [];
      setHist(list);
      return list;               // 调用方要用它做「默认载入最新一条」
    } catch (e) {
      message.warning(e.message || '历史加载失败');
      return [];
    } finally {
      setHistLoading(false);
    }
  };

  // 当前在用会话的镜像：自动载入只发生在「还没接上任何会话」时，
  // 免得面板一开一关就把用户正在聊的那段顶掉
  const chatSidRef = useRef(null);
  chatSidRef.current = chatSid;

  // 面板打开或切换终端主机时刷新列表
  useEffect(() => {
    if (open) loadHist();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, hostKey]);

  // 切换终端主机：旧主机的聊天上下文与存档归属不适用，重置为新会话
  useEffect(() => {
    setChat([]);
    setChatSid(null);
    chatSidRef.current = null;
  }, [hostKey]);

  // 面板打开 / 切主机：**默认载入最新一条存档会话**（列表按 updated_at DESC，
  // 第一条就是最新）——不再让面板打开是一片空白（真实反馈：希望默认接着上次聊）。
  useEffect(() => {
    if (!open) return undefined;
    let alive = true;
    (async () => {
      const list = await loadHist();
      if (!alive || !list.length || chatSidRef.current) return;
      await openSession(list[0].id);
    })();
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, hostKey]);

  const toggleHist = () => {
    if (view === 'hist') { setView('chat'); return; }
    setView('hist');
    loadHist();
  };

  const newChat = () => {
    if (aiBusy) { message.warning('回复生成中，请稍候再操作'); return; }
    setChat([]);
    setChatSid(null);
    setView('chat');
    stickRef.current = true;
    setTimeout(() => aiInputRef.current?.focus(), 60);
  };

  const openSession = async (id) => {
    if (aiBusy) { message.warning('回复生成中，请稍候再切换'); return; }
    try {
      const d = await api('GET',
        `/api/ssh/ai/session/messages?session_id=${id}`);
      setChat((d.messages || []).map((m) => ({
        role: m.role,
        content: m.content,
        reasoning: m.reasoning || '',
        error: !!m.error,
        streaming: false,
      })));
      setChatSid(id);
      setView('chat');
      stickRef.current = true;
    } catch (e) {
      message.warning(e.message || '会话载入失败');
    }
  };

  const removeSession = async (id) => {
    if (aiBusy && id === chatSid) {
      message.warning('回复生成中，请稍候再操作'); return;
    }
    try {
      await api('POST', '/api/ssh/ai/session/delete', { session_id: id });
      setHist((prev) => prev.filter((s) => s.id !== id));
      if (chatSid === id) { setChat([]); setChatSid(null); }
      message.success('已删除');
    } catch (e) {
      message.warning(e.message || '删除失败');
    }
  };

  // 存档一条消息：失败只提醒、绝不打断聊天。返回会话 id——
  // 不带 session_id 时后端建新会话并回传。会话已被修剪/删除（404）时
  // 回 null，让下一次存档自动建新会话，避免死会话 id 永久 404。
  const saveMsg = async (sid, msg) => {
    try {
      const d = await api('POST', '/api/ssh/ai/session/save', {
        session_id: sid || undefined,
        host_key: hostKey,
        host_label: hostLabel,
        ...msg,
      });
      return d.session_id;
    } catch (e) {
      message.warning('历史保存失败');
      return String(e.message || '').includes('不存在') ? null : sid;
    }
  };

  const sendAi = async (quick) => {
    const prompt = (typeof quick === 'string' ? quick : aiInput).trim();
    if (!prompt || aiBusy) return;
    if (llmHasKey === false) {
      message.warning('未配置 AI API Key，请到「设置 → AI 设置」填写'); return;
    }
    const history = chat.filter((m) => !m.error).slice(-12)
      .map((m) => ({ role: m.role, content: m.content }));
    setChat((prev) => [...prev,
      { role: 'user', content: prompt },
      { role: 'assistant', content: '', reasoning: '', streaming: true }]);
    setAiInput('');
    setAiBusy(true);
    stickRef.current = true;   // 主动提问后恢复贴底跟滚
    // 存档用户消息（首条消息会建会话拿回 session_id）；流式中间态不落库
    let sid = await saveMsg(chatSid, { role: 'user', content: prompt });
    setChatSid(sid);
    try {
      const d = await api('POST', '/api/ssh/ai', {
        prompt,
        history,
        session_id: sessionId,
        include_screen: aiCtx && !!sessionId,
      });
      // 流式轮询 job：增量刷新最后一条 assistant 消息（正文 + 思考过程）
      let finalText = ''; let finalReason = ''; let finalErr = false;
      for (;;) {
        const r = await api('GET',
          `/api/ssh/ai/result?job_id=${encodeURIComponent(d.job_id)}`);
        setChat((prev) => prev.map((m, i) => (
          i === prev.length - 1 && m.role === 'assistant'
            ? { ...m, content: r.text || m.content, reasoning: r.reasoning || '' }
            : m)));
        if (r.done) {
          finalText = r.error ? `AI 出错：${r.error}` : (r.text || '');
          finalReason = r.reasoning || '';
          finalErr = !!r.error;
          if (r.error) {
            setChat((prev) => prev.map((m, i) => (
              i === prev.length - 1
                ? { ...m, error: true, streaming: false,
                    content: `AI 出错：${r.error}` }
                : m)));
          } else {
            setChat((prev) => prev.map((m, i) => (
              i === prev.length - 1 ? { ...m, streaming: false } : m)));
          }
          break;
        }
        await new Promise((res) => setTimeout(res, 250));   // 250ms 轮询，流式更跟手
      }
      // 终态落库（含 reasoning/error）；流式中间态不落；空回复且非错误不落（防 400）
      if (finalText.trim() || finalErr) {
        sid = await saveMsg(sid, {
          role: 'assistant', content: finalText, reasoning: finalReason,
          error: finalErr,
        });
        setChatSid(sid);
      }
    } catch (e) {
      setChat((prev) => [...prev,
        { role: 'assistant', content: e.message || 'AI 调用失败', error: true }]);
      sid = await saveMsg(sid, {
        role: 'assistant', content: e.message || 'AI 调用失败', error: true,
      });
      setChatSid(sid);
    } finally {
      setAiBusy(false);
    }
  };

  // Esc 关闭 AI 聊天窗（capture 阶段，先于页面级 Esc 处理；带动画退场）
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape' && !e.defaultPrevented) {
        e.preventDefault();
        e.stopPropagation();
        onOpenChange(false);
      }
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [open, onOpenChange]);

  return (
    <div ref={panelRef}
      className={`ssh-ai-panel${open ? ' open' : ''}${aiDrag ? ' dragging' : ''}`}
      style={aiPos ? { left: aiPos.x, top: aiPos.y, right: 'auto', bottom: 'auto' } : undefined}
      onPointerMove={onDragMove} onPointerUp={onDragEnd} onPointerCancel={onDragEnd}
      aria-hidden={!open}>
      <div className="ssh-ai-head" onPointerDown={onDragStart}>
        <span className="ssh-ai-avatar">
          <EyeTracker size={30} shape="Cube" eyes="Slant" follow={70} />
        </span>
        <div className="ssh-ai-title">
          <b>AI 运维助手</b>
          <span>{sessionLabel || '未连接终端'}</span>
        </div>
        <Tooltip title="附带当前终端最近输出，AI 排查时参考">
          <Checkbox checked={aiCtx} disabled={!sessionId}
            onChange={(e) => setAiCtx(e.target.checked)}>
            附终端输出
          </Checkbox>
        </Tooltip>
        <Button size="small" type="text" className={view === 'hist' ? 'on' : ''}
          icon={<HistoryOutlined />} onClick={toggleHist}
          title={view === 'hist' ? '返回聊天' : '会话记录'} />
        <Button size="small" type="text" className="x"
          icon={<CloseOutlined />} onClick={() => onOpenChange(false)}
          title="关闭 (Esc)" />
      </div>
      {view === 'hist' ? (
        <div className="ssh-ai-hist ssh-scroll">
          <div className="ssh-ai-hist-top">
            <Button size="small" type="primary" icon={<PlusOutlined />}
              onClick={newChat}>新会话</Button>
          </div>
          {histLoading ? (
            <div className="ssh-ai-hist-empty">加载中…</div>
          ) : !hist.length ? (
            <div className="ssh-ai-hist-empty">
              还没有会话记录——发一条消息就会自动存档
            </div>
          ) : hist.map((s) => (
            <div key={s.id}
              className={`ssh-ai-hist-item${s.id === chatSid ? ' on' : ''}`}>
              <button type="button" className="pick"
                onClick={() => openSession(s.id)}>
                <b>{s.title || '未命名会话'}</b>
                <span>{dayjs(s.updated_at).format('MM-DD HH:mm')}</span>
              </button>
              <Popconfirm title="删除该会话及其全部消息？" okText="删除"
                cancelText="取消" okButtonProps={{ danger: true }}
                onConfirm={() => removeSession(s.id)}>
                <Button size="small" type="text" danger title="删除会话"
                  icon={<DeleteOutlined />} />
              </Popconfirm>
            </div>
          ))}
        </div>
      ) : (
        <>
          <div ref={listRef} onScroll={onListScroll} className="ssh-ai-list ssh-scroll">
            {llmHasKey === false && (
              <div className="ssh-ai-setup">
                <span>未配置 AI API Key——到「设置 → AI 设置」填写后即可使用</span>
                <Button size="small" onClick={() => go?.('#/settings')}>去设置</Button>
              </div>
            )}
            {!chat.length && (
              <div className="ssh-ai-welcome">
                <span className="icon"><RobotOutlined /></span>
                <p>遇到问题，先问 AI</p>
                <span>
                  描述现象让 AI 帮你排查；勾选「附终端输出」AI 能看到你的屏幕；
                  建议的命令可一键发送到终端执行
                </span>
              </div>
            )}
            {chat.map((m, i) => (
              <div key={i} className={`bubble-row ${m.role}${m.error ? ' err' : ''}`}>
                {m.role === 'assistant' && (
                  <span className="bub-avatar">
                    <EyeTracker size={26} shape="Cube" eyes="Slant" follow={70} />
                  </span>
                )}
                <div className="bubble">
                  {m.reasoning ? (
                    <details className="think" open={!!m.streaming}>
                      <summary>思考过程 ▸</summary>
                      <div className="think-body">{m.reasoning}</div>
                    </details>
                  ) : null}
                  {m.role === 'assistant'
                    ? renderReply(m.content)
                    : <span className="txt">{m.content}</span>}
                  {m.streaming && <span className="cursor">▍</span>}
                </div>
              </div>
            ))}
            {aiBusy && !chat.some((m) => m.streaming) && (
              <div className="bubble-row assistant">
                <span className="bub-avatar">
                  <EyeTracker size={26} shape="Cube" eyes="Slant" follow={70} />
                </span>
                <div className="bubble typing">
                  <span className="dot-pulse"><i /><i /><i /></span>思考中…
                </div>
              </div>
            )}
          </div>
          {/* 快捷提问：空会话时显示常用排查问题，一点即问 */}
          {!chat.length && (
            <div className="ssh-ai-chips">
              {AI_CHIPS.map((c) => (
                <button key={c} type="button" disabled={aiBusy || llmHasKey === false}
                  onClick={() => sendAi(c)}>{c}</button>
              ))}
            </div>
          )}
          <div className="ssh-ai-input">
            <CommandBar
              value={aiInput}
              onChange={setAiInput}
              onSend={() => sendAi()}
              busy={aiBusy}
              disabled={llmHasKey === false}
              inputRef={aiInputRef}
              placeholder={llmHasKey === false
                ? '未配置 AI API Key，到「设置 → AI 设置」填写'
                : '描述问题，如：磁盘占用过高怎么排查'}
            />
            <div className="ssh-ai-hint">Enter 发送 · Esc 关闭</div>
          </div>
        </>
      )}
    </div>
  );
}
