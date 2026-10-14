/* 小说会话：可持续对话的写作搭档（流式打字机，对齐 SSH AI 助手）。
   用户右 / 搭档左；回复边生成边刷；命令条输入（与 SSH 同套）。
   指令不再铺成一片按钮：在输入框里打「/」召唤指令表，↑↓ 选、Enter 执行。
   表里的每一条都对应后端真实存在的工具（novels_agent），不做假入口。 */
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, Button, Input, Select } from 'antd';
import Chat, { Bubble as UiBubble } from '@chatui/core';
import '@chatui/core/dist/index.css';
import {
  ArrowUpOutlined, CloseOutlined, DownOutlined, LoadingOutlined, MessageOutlined,
  PlusOutlined, RightOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import AiTurns, { toolLabel } from './AiTimeline.jsx';
import { AiFoldText } from './AiText.jsx';

const POLL_MS = 250;

/** 超长正文才折叠；渲染统一走 AiFoldText（Markdown + 光标）。 */
function ReplyBody({ text, streaming }) {
  return (
    <AiFoldText text={text} streaming={streaming}
                foldAt={1200} previewAt={400}
                className="nws-bubble-text ai-text" />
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

/** 字母头像（内联 SVG data-URI）：ChatUI 的 Avatar 只吃图片地址。 */
function letterAvatar(ch, bg) {
  return `data:image/svg+xml;utf8,${encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="72" height="72">`
    + `<rect width="72" height="72" rx="18" fill="${bg}"/>`
    + `<text x="36" y="47" font-size="30" fill="#fff" text-anchor="middle"`
    + ` font-family="PingFang SC,sans-serif">${ch}</text></svg>`)}`;
}
/* 头像用纯色 data-URI（拿不到 CSS 变量）：AI 用中性石板灰，不搞 AI 专属紫 */
const AVATAR_AI = letterAvatar('搭', '#64748b');
const AVATAR_ME = letterAvatar('我', '#2563eb');

/** 时间戳 → 日期分隔条文案（今天 / 昨天 / M月D日）。 */
function dayLabel(ts) {
  const d = new Date(ts);
  const now = new Date();
  const same = (a, b) => a.toDateString() === b.toDateString();
  if (same(d, now)) return '今天';
  if (same(d, new Date(now.getTime() - 864e5))) return '昨天';
  return `${d.getMonth() + 1}月${d.getDate()}日`;
}

/** AI 消息内容：思考/工具轨迹条 + ChatUI 原生气泡卡。 */
function AiContent({ m, onContinue }) {
  const streaming = !!m.streaming;
  const { text, logs } = splitReply(m.content);
  // 兼容旧消息：历史数据只有 reasoning 字符串，没有按轮 thinking
  const rounds = (m.thinking && m.thinking.length)
    ? m.thinking
    : (m.reasoning ? [{ turn: 1, text: m.reasoning }] : []);
  const hasTrace = rounds.length > 0 || (m.events || []).length > 0
    || (streaming && m.activity);
  return (
    <div className={`nws-ai${m.error ? ' err' : ''}`}>
      {hasTrace && (
        <div className="nws-ai-trace">
          <AiTurns thinking={rounds} events={m.events || []}
                   activity={streaming ? m.activity : null}
                   streaming={streaming} />
        </div>
      )}
      <UiBubble type="text">
        {logs.length > 0 && (
          <div className="nws-logs">
            {logs.map((x, i) => <div key={i} className="nws-log">· {x}</div>)}
          </div>
        )}
        {/* 光标含义：正文还在流才闪；正在跑工具时由轨迹条转圈，别两个动效打架 */}
        <ReplyBody text={text} streaming={streaming && !m.activity} />
      </UiBubble>
      {/* 停止后的收尾：内容已落库，一键接着写（等价于自己打「继续」） */}
      {m.stopped && !streaming && (
        <div className="nws-stopped">
          <span>已停止 · 上面这段已保留</span>
          <button type="button" className="nws-continue"
                  onClick={() => onContinue?.()}>继续写 →</button>
        </div>
      )}
    </div>
  );
}

/* （消息区用 ChatUI 的 <Chat> 容器；输入条是自定义的 DeepSeek Harness
   风格卡：圆角卡 + 底部工具行 + 圆形发送键，斜杠指令表浮在它上方。） */

export default function NovelSessionChat({
  uid, onGoWorkspace, onChanged, mode = 'full', onClose,
  commands = [], command = null, onCommandUsed, onStatus,
  focusSignal = 0, placeholder = '', extras = null, extrasRight = null,
  /* 会话 chrome 上移（工作台把会话选择并进右栏头部时用）：
     apiRef 拿到 {selectSession,newSession}，onSessionsChange 收回会话表/当前/忙态；
     showSessionBar=false 则不渲染组件自带的会话行。 */
  apiRef = null, onSessionsChange = null, showSessionBar = true,
  /* AI 头像：作品设了封面就用封面（一本书一个"搭子"的样子），没封面回落字母头像 */
  aiAvatar = '',
  /* 开局建议：健康风险前 3 条（空会话时给"当前最该做的事"） */
  suggestions = [],
  /* 工作台自己的生成链在跑（不经过会话 job）：圆形键也要变「停止」——
     以前只有会话回合才有停止键，跑闭环时输入条看着像"没有暂停按钮" */
  externalBusy = false, onStopExternal = null,
}) {
  const { message } = AntApp.useApp();
  const [sessions, setSessions] = useState([]);
  const [sid, setSid] = useState(null);
  const [msgs, setMsgs] = useState([]);
  const [input, setInput] = useState('');
  const [job, setJob] = useState(null);
  const [stopping, setStopping] = useState(false);
  const [slashIdx, setSlashIdx] = useState(0);   // 斜杠指令表当前高亮项
  const [live, setLive] = useState({ think: '', tools: [], text: '' });
  /* 讨论模式（只聊不落盘）：打开后这轮会话不执行任何改动，只分析建议 */
  const [discuss, setDiscuss] = useState(false);
  /* 长期偏好提议：用户消息像"以后都要…"时给一个「存为偏好」入口 */
  const [prefHint, setPrefHint] = useState(null);
  const msgRef = useRef(null);   // ChatUI 消息列表句柄（scrollToEnd 统一滚动）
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
  const inputRef = useRef(null);      // 自定义输入条的文本域（聚焦用）

  // 外部「点我」信号（工作台搭档卡）：聚焦输入框
  useEffect(() => {
    if (focusSignal) inputRef.current?.focus();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusSignal]);

  useEffect(() => {
    if (stickRef.current) msgRef.current?.scrollToEnd?.({ force: true });
  }, [msgs, live, job]);

  /* ---------- 滚动：贴底跟随 + 「回到最新」提示 ----------
     ChatUI 自带两条行为都不能用：
     ① `isTyping` 一变就无条件 scrollToEnd()——流式期间 typing 会反复翻转，
        用户往上翻会被一直拽回底部（关掉 isTyping，指示器我们自有）；
     ② BackBottom 的 newCount 在首帧 ref 未同步时会粘住——首次加载历史就被
        记成「1 条新消息」。所以改用我们自己的提示：只有真的新增消息才计数。*/
  const [atBottom, setAtBottom] = useState(true);
  const [awayCount, setAwayCount] = useState(0);
  const seenLenRef = useRef(0);

  const jumpToEnd = () => {
    stickRef.current = true;
    setAtBottom(true);
    setAwayCount(0);
    msgRef.current?.scrollToEnd?.({ animated: true, force: true });
  };

  useEffect(() => {
    const cur = msgs.length;
    const prev = seenLenRef.current;
    seenLenRef.current = cur;
    if (atBottom) { setAwayCount(0); return; }
    if (cur > prev) setAwayCount((n) => n + (cur - prev));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [msgs.length, atBottom]);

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
      const remote = d.messages || [];
      // 本地流式气泡（正在生成 / 切页回来刚挂上的）不能被历史替换冲掉
      setMsgs((prev) => [...remote,
        ...prev.filter((m) => m.streaming && !remote.some((r) => r.id === m.id))]);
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

  /* 轮询执行中的回合：气泡实时刷新 + 状态回调。
     say() 与「切页回来重新挂上」共用同一套（aid 是气泡 id）。 */
  const startPoll = (jobId, aid, sessionId) => {
    clearInterval(pollRef.current);   // 旧轮询先清掉（双发/重入防泄漏）
    busyRef.current = true;
    let fails = 0;
    pollRef.current = setInterval(async () => {
      let r;
      try {
        r = await api('GET',
          `/api/ai/chat/result?job_id=${encodeURIComponent(jobId)}`);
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
          // 记下「是用户停的」：气泡上给一条「已停止 · 继续」，比让用户自己打字友好
          setMsgs((prev) => prev.map((m) => (m.id === aid
            ? { ...m, streaming: false, stopped: !!r.stop } : m)));
        }
        // 落库版替换本地气泡（含动作摘要）
        await loadMsgs(sessionId);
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
  };

  /* 切页回来重新挂上正在跑的回合：恢复流式气泡 +「正在调用」+ 轮询。
     服务端 job 还在，接上 /api/ai/chat/result 就跟没切走过一样。 */
  useEffect(() => {
    if (!uid) return undefined;
    let dead = false;
    (async () => {
      try {
        const d = await api('GET',
          `/api/novels/ai/active?uid=${encodeURIComponent(uid)}`);
        if (dead || unmountedRef.current || busyRef.current) return;
        const j = (d.jobs || []).find((x) => x.meta?.kind === 'session');
        if (!j) return;
        const jsid = j.meta.session_id || sid;
        if (j.meta.session_id && j.meta.session_id !== sid) setSid(jsid);
        const aid = `a${j.job_id}`;
        setMsgs((m) => (m.some((x) => x.id === aid) ? m
          : [...m, { id: aid, role: 'assistant', content: '',
                     streaming: true, reasoning: '', events: [] }]));
        setLive({ think: '', tools: [], text: '' });
        setJob({ id: j.job_id });
        reportStatus({ text: '正在调用' });
        startPoll(j.job_id, aid, jsid);
      } catch { /* 读不到就不挂：不影响正常聊天 */ }
    })();
    return () => { dead = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [uid]);

  /* 会话 chrome 上移（工作台把会话选择并进右栏头部）：方法交给父级、状态报上去 */
  useEffect(() => {
    if (apiRef) {
      apiRef.current = {
        selectSession: (id) => { if (!busyRef.current) setSid(Number(id)); },
        newSession,
      };
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  });
  useEffect(() => {
    onSessionsChange?.({ sessions, sid, busy: !!job });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessions, sid, job]);

  /* 手动停止：置服务端 stop 标志（当前动作/这一轮跑完就收尾），
     已写出的内容照样落库——停完接着说「继续」就能接着写。 */
  const stopTurn = async () => {
    const jid = job?.id;
    if (!jid || stopping) return;
    setStopping(true);
    try {
      await api('POST', '/api/ai/chat/stop', { job_id: jid });
      message.info('已请求停止：这一段会保留，停稳后可以点「继续」');
      reportStatus({ text: '正在停止', detail: '跑完当前这步就停' });
    } catch (e) { message.error(e.message); }
    finally { setStopping(false); }
  };

  /* 圆形键：会话回合在跑 → 停会话；工作台闭环在跑 → 让工作台收手。
     两种"在生成"都要能停，别让用户对着跑动的生成找不到暂停键。 */
  const running = !!job || !!externalBusy;
  const doStop = () => {
    if (job) { stopTurn(); return; }
    try { onStopExternal?.(); } catch { /* noop */ }
  };

  const say = async (text) => {
    const t = String(text || '').trim();
    if (!t) return;
    if (busyRef.current) return;        // 同步守卫：快速回车/双击不会双发    if (!sid) { message.warning('会话还在加载，稍候再发'); return; }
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
        { text: t, discuss_only: discuss });
      setJob({ id: r0.job_id });
      // 用户这句像是长期要求（"以后都…/请一直…"）→ 提议存为偏好
      if (/以后|今后|记住|每次都|请一直|一直这样|别再|不要总是/.test(t)) {
        setPrefHint(t);
      }
      setJob({ id: r0.job_id });
      reportStatus({ text: '已发出指令' });
      if (unmountedRef.current) return;
      startPoll(r0.job_id, aid, sid);
    } catch (e) {
      busyRef.current = false;
      reportStatus(null);
      message.error(e.message);
      setMsgs((prev) => prev.map((m) => (m.id === aid && m.streaming
        ? { ...m, streaming: false, error: true, content: e.message } : m)));
    }
  };

  /* 把一句"以后都要…"存成长期偏好（note_preference 同源，每次写作都会带上） */
  const savePref = async (text) => {
    try {
      await api('POST', `/api/novels/${uid}/prefs`, { note: String(text).slice(0, 200) });
      message.success('已存为长期偏好：之后每次写作都会带上这条');
      setPrefHint(null);
    } catch (e) {
      message.error(`存偏好失败：${e.message}`);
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

  /* ── 斜杠指令 ──────────────────────────────────────────
     输入框里打「/」就把真实指令列成表：/后面跟字就过滤（标签/副标题/
     分组都能匹配）。↑↓ 选、Enter 执行、Esc 取消；执行即发进对话。 */
  const slashQuery = input.startsWith('/') ? input.slice(1).trim().toLowerCase() : null;
  const shown = useMemo(() => {
    if (slashQuery === null) return [];
    if (!slashQuery) return commands;
    return commands.filter((c) => (
      `${c.label}${c.hint || ''}${c.group || ''}${c.key}`
        .toLowerCase().includes(slashQuery)
    ));
  }, [commands, slashQuery]);
  const paletteOpen = slashQuery !== null && shown.length > 0;
  useEffect(() => { setSlashIdx(0); }, [slashQuery]);

  const pickCommand = (c) => {
    if (!c) return;
    setSlashIdx(0);
    if (c.fill) {
      // 需要补一句才能干的指令（如生成总纲）：填进输入框并选中占位句，
      // 直接打字替换 → Enter 发送；不立刻执行
      setInput(c.command);
      requestAnimationFrame(() => {
        const ta = inputRef.current?.resizableTextArea?.textArea;
        if (!ta) { inputRef.current?.focus?.(); return; }
        ta.focus();
        const i = c.select ? c.command.indexOf(c.select) : -1;
        if (i >= 0) ta.setSelectionRange(i, i + c.select.length);
        else ta.setSelectionRange(c.command.length, c.command.length);
      });
      return;
    }
    setInput('');
    say(c.command);
  };
  const openPalette = () => {
    setInput('/');
    setSlashIdx(0);
    inputRef.current?.focus();
  };
  /* 返回 true 表示按键已被指令表吃掉，输入条不再当发送处理 */
  const onInputKeyDown = (e) => {
    if (!paletteOpen) return false;
    const used = () => { e.preventDefault(); e.stopPropagation(); return true; };
    if (e.key === 'ArrowDown') {
      setSlashIdx((i) => (i + 1) % shown.length);
      return used();
    }
    if (e.key === 'ArrowUp') {
      setSlashIdx((i) => (i - 1 + shown.length) % shown.length);
      return used();
    }
    if (e.key === 'Escape') {
      setInput('');
      return used();
    }
    if (e.key === 'Enter' || e.key === 'Tab') {
      pickCommand(shown[Math.min(slashIdx, shown.length - 1)]);
      return used();
    }
    return false;
  };

  /* 消息 → ChatUI MessageProps：头像 + 日期分隔条 + 稀疏时间戳（间隔 >5 分钟才显示） */
  const chatMsgs = useMemo(() => {
    const out = [];
    let lastDay = '';
    let prevTs = 0;
    for (const m of msgs) {
      const ts = Number(m.created_at) || 0;
      if (ts) {
        const label = dayLabel(ts);
        if (label !== lastDay) {
          out.push({ _id: `day-${label}`, type: 'system', content: { text: label } });
          lastDay = label;
        }
      }
      out.push(m.role === 'user'
        ? { _id: String(m.id), type: 'text', content: { text: m.content },
            position: 'right', createdAt: ts || undefined,
            hasTime: !!(ts && (!prevTs || ts - prevTs > 5 * 60 * 1000)),
            user: { avatar: AVATAR_ME } }
        : { _id: String(m.id), type: 'ai', content: m,
            position: 'left', createdAt: ts || undefined,
            hasTime: !!(ts && (!prevTs || ts - prevTs > 5 * 60 * 1000)),
            user: { avatar: aiAvatar || AVATAR_AI } });
      if (ts) prevTs = ts;
    }
    return out;
  }, [msgs, aiAvatar]);

  const renderMessageContent = (msg) => (msg.type === 'ai'
    ? <AiContent m={msg.content} onContinue={() => say('继续')} />
    : <UiBubble content={msg.content.text} />);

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
        <div className="nws-main">
          <Chat
            locale="zh-CN"
            colorScheme="light"
            messages={chatMsgs}
            renderMessageContent={renderMessageContent}
            isTyping={false}
            messagesRef={msgRef}
            onSend={(_type, val) => say(val)}
            onScroll={(e) => {
              const el = e.target;
              const near = el.scrollHeight - el.scrollTop - el.clientHeight < 48;
              stickRef.current = near;
              setAtBottom((v) => (v === near ? v : near));
            }}
            onBackBottomClick={() => { stickRef.current = true; }}
            renderNavbar={showSessionBar ? () => (
              <div className="nws-head">
                {mode === 'panel' ? (
                  <>
                    <Select size="small" style={{ flex: 1, minWidth: 0 }}
                            value={sid || undefined}
                            placeholder="选择会话"
                            disabled={!!job}
                            options={sessions.map((s) => ({
                              value: s.id, label: s.title || '会话',
                            }))}
                            onChange={(v) => setSid(Number(v))} />
                    {onGoWorkspace && (
                      <Button size="small" type="text" icon={<RightOutlined />}
                              title="进入写作台（骨架搭完就开写）"
                              onClick={onGoWorkspace}>写作台</Button>
                    )}
                    <Button size="small" type="text" title="新会话"
                            icon={<PlusOutlined />}
                            disabled={!!job} onClick={newSession} />
                    {onClose && (
                      <Button size="small" type="text" title="收起"
                              icon={<CloseOutlined />}
                              onClick={onClose} />
                    )}
                  </>
                ) : (
                  <>
                    <b className="nws-nav-title">✦ AI 写作助手</b>
                    {onGoWorkspace && (
                      <Button size="small" type="text" icon={<RightOutlined />}
                              onClick={onGoWorkspace}>
                        返回工作台
                      </Button>
                    )}
                    <Button size="small" type="text" title="新会话"
                            icon={<PlusOutlined />}
                            disabled={!!job} onClick={newSession} />
                  </>
                )}
              </div>
            ) : undefined}
            renderBeforeMessageList={() => (msgs.length === 0 && !job ? (
              <div className="nws-hero">
                <div className="nws-hero-title">你好，我是你的 AI 写作助手</div>
                <div className="nws-hero-sub">
                  你可以直接说想写什么、改哪里。
                  {commands.length > 0 && (
                    <>
                      想用现成能力就在下面输入框里打一个 <b>/</b>，
                      按 ↑↓ 挑、回车执行；
                    </>
                  )}
                  我自己找章节、自己动手，改一句不用整章重写。
                </div>
              </div>
            ) : null)}
            Composer={() => null}
          />
          {/* 「回到最新」：只在真的离开底部时出现，且计数只统计离开后的新增消息 */}
          {!atBottom && (
            <button type="button" className="nws-jump2" onClick={jumpToEnd}>
              <DownOutlined />
              {awayCount > 0 ? `${awayCount} 条新消息 · 回到最新` : '回到最新'}
            </button>
          )}
          {/* 输入条：DeepSeek Harness 风格（圆角卡 + 底部工具行 + 圆形发送键） */}
          <div className="nws-composer">
            {paletteOpen && (
              <div className="nws-slash">
                <div className="nws-slash-head">
                  <b>指令</b>
                  <span>↑↓ 选 · Enter 用 · 标「先补一句」的会填进输入框</span>
                </div>
                <div className="nws-slash-list">
                  {shown.map((cmd, i) => (
                    <button key={cmd.key} type="button"
                            className={`nws-slash-item${i === slashIdx ? ' on' : ''}`}
                            disabled={!!job || !sid}
                            onMouseEnter={() => setSlashIdx(i)}
                            onMouseDown={(e) => { e.preventDefault(); pickCommand(cmd); }}>
                      <b>{cmd.label}</b>
                      {cmd.hint ? <i>{cmd.hint}</i> : null}
                      {cmd.fill ? <em className="need">先补一句</em> : null}
                      {cmd.group ? <em>{cmd.group}</em> : null}
                    </button>
                  ))}
                </div>
              </div>
            )}
            <div className="nws-cbox">
              {suggestions.length > 0 && msgs.length === 0 && (
                <div style={{ padding: '2px 2px 6px', fontSize: 12,
                              color: 'var(--text2)' }}>
                  当前最值得做的事：{suggestions.slice(0, 3).map((s, i) => (
                    <span key={i}> · {s}</span>
                  ))}
                </div>
              )}
              {prefHint && !job && (
                <div style={{ padding: '2px 2px 6px', fontSize: 12,
                              color: 'var(--text2)' }}>
                  这句像是长期要求 ——
                  <button type="button" className="nws-chip"
                          onClick={() => savePref(prefHint)}>存为偏好</button>
                  <button type="button" className="nws-chip"
                          onClick={() => setPrefHint(null)}>不用</button>
                </div>
              )}
              <Input.TextArea
                className="nws-cinput"
                autoSize={{ minRows: 1, maxRows: 6 }}
                value={input}
                placeholder={placeholder || '说你想写什么、改哪里……（/ 指令 · Enter 发送）'}
                ref={inputRef}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (onInputKeyDown(e)) return;
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault();
                    say(input);
                  }
                }}
              />
              <div className="nws-cfoot">
                <div className="nws-cbar">
                  <button type="button" className="nws-chip" onClick={openPalette}
                          disabled={!commands.length}>
                    / 指令
                  </button>
                  {/* 标签宽度恒定：激活只变色——「讨论」→「讨论中」变宽会把
                      贴边的工具行顶溢出、圆形键被挤到第二行（真实反馈） */}
                  <button type="button"
                          className={`nws-chip${discuss ? ' on' : ''}`}
                          title="讨论模式：只聊方案、不落盘（写入类工具会被拦下）"
                          onClick={() => setDiscuss((v) => !v)}>
                    讨论
                  </button>
                  {extras}
                  <span className="nws-cspacer" />
                  {extrasRight}
                </div>
                {running ? (
                  /* 生成中：圆形键变「停止」（不是在转圈的禁用按钮）——
                     停下来这段会保留，之后可以点「继续写」接着来 */
                  <button type="button" className="nws-send stop"
                          title="停止生成（当前这段会保留，可继续）"
                          disabled={stopping || (!job && !onStopExternal)}
                          onClick={doStop}>
                    {stopping
                      ? <LoadingOutlined spin />
                      : <span className="nws-stop-square" />}
                  </button>
                ) : (
                  <button type="button" className="nws-send"
                          disabled={!input.trim()}
                          title="发送（Enter）"
                          onClick={() => say(input)}>
                    <ArrowUpOutlined />
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>
      </div>
  );
}
