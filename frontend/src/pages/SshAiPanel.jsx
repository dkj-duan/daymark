import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Checkbox, Input, Popconfirm, Popover, Tooltip } from 'antd';
import {
  BookOutlined, CloseOutlined, DeleteOutlined, ExportOutlined,
  HistoryOutlined, PlusOutlined, RobotOutlined, SelectOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../lib/api.js';
import { EyeTracker } from '../components/EyeTracker.jsx';
import CommandBar from '../components/CommandBar.jsx';
import SshCommandCards from '../components/SshCommandCards.jsx';

/* SSH 页 AI 运维助手：右侧常驻分栏（与终端并排、不遮挡），流式问答、
   执行回传闭环、快捷提问、会话历史、主机画像。终端经 props 注入
   （sessionId / sendToTerminal / getSelection）。 */
export default function SshAiPanel({
  open, onOpenChange, sessionId, sessionLabel,
  hostKey, hostLabel, llmHasKey, sendToTerminal, go, getSelection,
  askReq, sessionDown,
}) {
  const { message } = AntApp.useApp();
  const [chat, setChat] = useState([]);                // [{role, content, reasoning?, error?, streaming?}]
  const [aiInput, setAiInput] = useState('');
  const [aiBusy, setAiBusy] = useState(false);
  const [aiCtx, setAiCtx] = useState(true);            // 附终端输出
  const [aiSnap, setAiSnap] = useState(false);         // 附体检快照（整机只读命令采集）
  const [aiFile, setAiFile] = useState('');            // 附远端文件（开头约 8KB）
  const [fileOpen, setFileOpen] = useState(false);
  const [fileDraft, setFileDraft] = useState('');
  const [memory, setMemory] = useState([]);            // 主机画像 + 全局偏好
  const [memDraft, setMemDraft] = useState('');
  const [memScope, setMemScope] = useState('host');    // host 本机画像 | global 全局偏好
  const [ctxOpen, setCtxOpen] = useState(false);      // AI 视野预览弹层
  const [ctxView, setCtxView] = useState(null);
  const [ctxLoading, setCtxLoading] = useState(false);
  const [view, setView] = useState('chat');     // 'chat' 聊天 | 'hist' 会话列表
  const [hist, setHist] = useState([]);         // 当前主机的会话列表
  const [histLoading, setHistLoading] = useState(false);
  const [chatSid, setChatSid] = useState(null); // 当前聊天对应的存档会话 id
  const listRef = useRef(null);
  const aiInputRef = useRef(null);
  const stickRef = useRef(true);                       // 贴底自动滚动

  /* 一行横向滚动的 chips（工具行 / 快捷提问行）：普通鼠标滚轮只发 deltaY，
     而 Chrome 不会把它映射到 `overflow-x: auto` 的横向容器上（实测：
     deltaY 滚动 scrollLeft 恒为 0，只有触控板横滑 / Shift+滚轮 的 deltaX 有效）。
     这一条把「竖直滚轮」转成横向滚动，保证任何一个 chip 都用普通鼠标够得着。
     只在真的能横滚（内容溢出）时才接管，且到边界后放行——不吞页面滚动。 */
  const onChipsWheel = (e) => {
    const el = e.currentTarget;
    const max = el.scrollWidth - el.clientWidth;
    if (max <= 0) return;                        // 没溢出：保持默认行为
    const d = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
    if (!d) return;
    // 边界只看「是否真的还能往那个方向滚」，不能拿未 clamp 的 next 去比：
    // 大 delta（触控板一次几百）会让 next 直接越过 max，若据此放行就永远滚不到底。
    if (d < 0 && el.scrollLeft <= 0) return;     // 已到最左，继续往上滚不拦
    if (d > 0 && el.scrollLeft >= max) return;   // 已到最右，放行给祖先
    e.preventDefault();
    el.scrollLeft = Math.max(0, Math.min(max, el.scrollLeft + d));
  };

  const AI_CHIPS = [
    { label: '一键体检', snap: true,
      prompt: '帮我体检这台机器：结合诊断快照指出异常与风险'
        + '（磁盘/内存/服务/日志/端口），按严重程度排序并给建议命令' },
    { label: '分析屏幕报错',
      prompt: '分析我屏幕上最近的报错，定位根因并给出处理命令' },
    { label: '上次排查到哪了',
      prompt: '结合上下文总结我们排查到哪了、发现了什么，给出下一步计划' },
    { label: '磁盘满了怎么快速定位？', prompt: '磁盘满了怎么快速定位？' },
    { label: '服务起不来怎么排查？', prompt: '服务起不来怎么排查？' },
    { label: '端口被占用怎么查？', prompt: '端口被占用怎么查？' },
  ];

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

  // 面板已是右侧常驻分栏（方案 A）：拖拽与浮层定位已退役，无需坐标管理

  // 回复渲染：共用 SshCommandCards（命令卡带危险护栏 / 存为快捷命令 / 预判影响）
  const renderReply = (text) => (
    <SshCommandCards
      text={text}
      sendToTerminal={sendToTerminal}
      terminalReady={!!sessionId}
      onRunAnalyze={sessionId ? runAnalyze : undefined}
      onAskImpact={(cmd) => sendAi({
        prompt: '先别执行。分析这条命令：会改动什么、影响面多大、有什么风险、'
          + '如何回退？\n```bash\n' + cmd + '\n```',
      })}
    />
  );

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

  // 面板打开或切换终端主机时刷新列表与记忆
  useEffect(() => {
    if (open) { loadHist(); loadMemory(); }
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

  /* ---------- 记忆：主机画像（host_key）+ 全局回答偏好（'*'） ---------- */
  const loadMemory = async () => {
    try {
      const [h, g] = await Promise.all([
        hostKey ? api('GET', `/api/ssh/ai/memory?scope=${encodeURIComponent(hostKey)}`)
          : Promise.resolve({ memory: [] }),
        api('GET', '/api/ssh/ai/memory?scope=*'),
      ]);
      const seen = new Set();
      const rows = [
        ...(h.memory || []).map((m) => ({ ...m, scope: 'host' })),
        ...(g.memory || []).map((m) => ({ ...m, scope: 'global' })),
      ].filter((m) => !seen.has(m.id) && seen.add(m.id));
      setMemory(rows);
    } catch { /* 记忆列表加载失败不打扰聊天 */ }
  };

  const remember = async (content, scope) => {
    const text = String(content || '').trim().slice(0, 500);
    if (!text) return;
    try {
      await api('POST', '/api/ssh/ai/memory/save',
        { scope: scope === 'global' ? '*' : (hostKey || '*'), content: text });
      message.success(scope === 'global' ? '已记入全局偏好' : '已记入主机画像');
      loadMemory();
    } catch (e) {
      message.warning(e.message || '记忆保存失败');
    }
  };

  const forgetMemory = async (id) => {
    try {
      await api('POST', '/api/ssh/ai/memory/delete', { id });
      loadMemory();
    } catch (e) {
      message.warning(e.message || '删除失败');
    }
  };

  const memPopover = (
    <div className="ssh-ai-mem">
      <div className="mem-list">
        {!memory.length && (
          <div className="mem-empty">还没有记忆——记一条，之后每次问答 AI 都会带上</div>
        )}
        {memory.map((m) => (
          <div key={m.id} className="mem-item">
            <em>{m.scope === 'global' ? '偏好' : '本机'}</em>
            <span title={m.content}>{m.content}</span>
            <Button size="small" type="text" danger title="删除"
              icon={<DeleteOutlined />} onClick={() => forgetMemory(m.id)} />
          </div>
        ))}
      </div>
      <div className="mem-add">
        <Input.TextArea rows={2} maxLength={500} value={memDraft}
          placeholder="记一条：如「这台是 2C4G，跑着 nginx」「回答尽量简洁」"
          onChange={(e) => setMemDraft(e.target.value)} />
        <div className="mem-add-acts">
          <Button size="small" type={memScope === 'host' ? 'primary' : 'default'}
            disabled={!hostKey} onClick={() => setMemScope('host')}>本机画像</Button>
          <Button size="small" type={memScope === 'global' ? 'primary' : 'default'}
            onClick={() => setMemScope('global')}>全局偏好</Button>
          <Button size="small" type="primary" disabled={!memDraft.trim()}
            onClick={async () => { await remember(memDraft, memScope); setMemDraft(''); }}>
            记下
          </Button>
        </div>
      </div>
    </div>
  );

  /* ---------- 导出排障报告 / 引用终端选区 ---------- */
  const exportReport = () => {
    const lines = [
      `# 排障记录 · ${sessionLabel || 'SSH'} · ${dayjs().format('YYYY-MM-DD HH:mm')}`, '',
    ];
    chat.forEach((m) => {
      lines.push(m.role === 'user' ? `**问：** ${m.content}` : `**AI：** ${m.content}`);
      lines.push('');
    });
    const blob = new Blob([lines.join('\n')],
      { type: 'text/markdown;charset=utf-8' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `ssh-ai-${dayjs().format('YYYYMMDD-HHmm')}.md`;
    a.click();
    URL.revokeObjectURL(a.href);
    message.success('已导出 Markdown 排障报告');
  };

  const quoteSelection = () => {
    const sel = String(getSelection?.() || '').trim();
    if (!sel) { message.info('先在终端里选中文字'); return; }
    setAiInput((prev) => (prev ? `${prev}\n` : '') + `> 选中的终端内容：\n${sel}\n`);
    aiInputRef.current?.focus();
  };

  /* ---------- 执行回传闭环：「发送并分析」（AI 与终端联动的核心） ---------- */
  const runAnalyze = async (cmd, onStage) => {
    // 执行记录进对话流（本地标记行，不进存档——分析提问里已带完整信息）
    const execRow = { role: 'exec', content: cmd, status: 'running' };
    setChat((prev) => [...prev, execRow]);
    const updateRow = (patch) => setChat((prev) => prev.map((m) => (
      m === execRow ? { ...m, ...patch } : m)));
    sendToTerminal(`${cmd}\n`);
    onStage?.('capturing');
    updateRow({ status: 'capturing' });
    let out = '';
    try {
      const r = await api('POST', '/api/ssh/run-capture',
        { session_id: sessionId, command: cmd });
      out = String(r.output || '');
      updateRow({ status: 'done' });
    } catch (e) {
      updateRow({ status: 'error' });
      throw e;
    }
    onStage?.('analyzing');
    await sendAi({
      prompt: '我刚在终端执行了这条命令，请结合输出分析：结果是否正常、'
        + '有没有问题；有问题就定位原因并给下一步建议命令。\n```bash\n'
        + cmd + '\n```\n输出（可能截断）：\n```\n' + out.slice(-12000) + '\n```',
    });
  };

  /* ---------- AI 视野预览：这次提问 AI 实际会看到什么 ---------- */
  const loadCtx = async () => {
    setCtxLoading(true);
    try {
      const d = await api('GET',
        `/api/ssh/ai/context?session_id=${encodeURIComponent(sessionId || '')}`
        + `&snapshot=${aiSnap ? '1' : '0'}`
        + `&file=${encodeURIComponent(aiFile || '')}`);
      setCtxView(d);
    } catch (e) {
      setCtxView({ error: e.message || '加载失败' });
    } finally {
      setCtxLoading(false);
    }
  };

  /* 外部唤起：SshPage 的「选中即问 / 报错感知」经 askReq 驱动（n 变一次触发一次） */
  useEffect(() => {
    if (!askReq?.n) return;
    if (askReq.mode === 'fill') {
      setAiInput((prev) => (prev ? `${prev}\n` : '') + askReq.text);
      setTimeout(() => aiInputRef.current?.focus(), 80);
    } else {
      sendAi({ prompt: askReq.text });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [askReq?.n]);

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
    const opt = typeof quick === 'string' ? { prompt: quick } : (quick || {});
    const prompt = (opt.prompt ?? aiInput).trim();
    const snap = opt.snap ?? aiSnap;            // 快捷提问可临时指定体检快照
    const fpath = opt.file ?? aiFile;
    if (!prompt || aiBusy) return;
    if (llmHasKey === false) {
      message.warning('未配置 AI API Key，请到「设置 → AI 设置」填写'); return;
    }
    // 条数上限与后端 SSH_HISTORY_MAX 对齐：谁该退出上下文由「设置 → AI 设置 →
    // 会话上下文」的预算决定（超临界会压成摘要），别在这里再掐一次小的
    const history = chat.filter((m) => !m.error).slice(-60)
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
        chat_session: sid || '',
        host_key: hostKey || '',
        include_screen: aiCtx && !!sessionId,
        include_snapshot: snap && !!sessionId,
        include_file: fpath && sessionId ? fpath : undefined,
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
    <div className={`ssh-ai-panel${open ? ' open' : ''}`} aria-hidden={!open}>
      <div className="ssh-ai-head">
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
                  描述现象让 AI 帮你排查；「附终端输出 / 体检快照 / 附文件」让 AI 看见现场；
                  命令卡可一键发送（自动过危险命令护栏）、存为快捷命令、预判影响
                </span>
              </div>
            )}
            {chat.map((m, i) => (m.role === 'exec' ? (
              <div key={i} className="exec-row">
                <span className="cmd">▶ {m.content}</span>
                <span className={`st${m.status === 'error' ? ' err' : ''}`}>
                  {m.status === 'running' ? '执行中…'
                    : m.status === 'capturing' ? '等待输出…'
                    : m.status === 'error' ? '执行失败' : '✓ 已回传分析'}
                </span>
              </div>
            ) : (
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
                  {m.role === 'assistant' && !m.streaming && !m.error
                    && String(m.content || '').trim() && (
                    <div className="bubble-acts">
                      <Button size="small" type="text" icon={<BookOutlined />}
                        title="把这条结论记入主机画像，之后问答自动带上"
                        onClick={() => remember(m.content, 'host')}>记入画像</Button>
                    </div>
                  )}
                </div>
              </div>
            )))}
            {sessionDown && (
              <div className="sys-row">
                ⚠ 会话已断开——对话与分析继续可用，重连后可接着操作终端
              </div>
            )}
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
            <div className="ssh-ai-chips" onWheel={onChipsWheel}>
              {AI_CHIPS.map((c) => (
                <button key={c.label} type="button" disabled={aiBusy || llmHasKey === false}
                  onClick={() => sendAi(c)}>{c.label}</button>
              ))}
            </div>
          )}
          <div className="ssh-ai-input">
            <div className="ssh-ai-tools" onWheel={onChipsWheel}>
              <Popover trigger="click" placement="topLeft"
                open={ctxOpen}
                onOpenChange={(v) => { setCtxOpen(v); if (v) loadCtx(); }}
                content={(
                  <div className="ssh-ai-ctx">
                    {ctxLoading ? <div className="ctx-empty">加载中…</div> : ctxView?.error
                      ? <div className="ctx-empty">{ctxView.error}</div> : (
                        <>
                          <div className="ctx-sec">
                            <b>
                              屏幕尾部（约 {ctxView?.screen_kb || 32}KB
                              ，可在「AI 设置 → SSH AI」里调）
                            </b>
                            <pre>{ctxView?.screen || '（空）'}</pre>
                          </div>
                          {aiSnap && (
                            <div className="ctx-sec">
                              <b>体检快照</b>
                              <pre>{ctxView?.snapshot || '（空）'}</pre>
                            </div>
                          )}
                          {aiFile && (
                            <div className="ctx-sec">
                              <b>附文件：{aiFile}</b>
                              <pre>{ctxView?.file || '（空）'}</pre>
                            </div>
                          )}
                          <div className="ctx-foot">这就是这次提问 AI 会看到的全部内容</div>
                        </>
                      )}
                  </div>
                )}>
                <button type="button" className="chip" disabled={!sessionId}
                  title="预览这次提问 AI 实际会看到的内容">
                  AI 视野
                </button>
              </Popover>
              <button type="button" className={`chip${aiSnap ? ' on' : ''}`}
                disabled={!sessionId}
                title="附带整机诊断快照（一组只读命令采集），体检/排查更准"
                onClick={() => setAiSnap((v) => !v)}>体检快照</button>
              <button type="button" className="chip" disabled={!sessionId}
                title="把终端里选中的文字作为上下文引用"
                onClick={quoteSelection}>
                <SelectOutlined /> 选区
              </button>
              <Popover trigger="click" placement="topLeft"
                open={fileOpen} onOpenChange={setFileOpen}
                content={(
                  <div className="ssh-ai-filepop">
                    <Input size="small" value={fileDraft}
                      placeholder="远端文件路径，如 /var/log/nginx/error.log"
                      onChange={(e) => setFileDraft(e.target.value)}
                      onPressEnter={() => { setAiFile(fileDraft.trim()); setFileOpen(false); }} />
                    <Button size="small" type="primary"
                      onClick={() => { setAiFile(fileDraft.trim()); setFileOpen(false); }}>
                      附上
                    </Button>
                  </div>
                )}>
                <button type="button" className={`chip${aiFile ? ' on' : ''}`}
                  disabled={!sessionId}
                  title={aiFile ? `已附：${aiFile}（点击更换）` : '附带远端文件开头内容（约 8KB）'}
                  onClick={() => setFileDraft(aiFile)}>附文件</button>
              </Popover>
              {aiFile && (
                <button type="button" className="chip" title="移除已附文件"
                  onClick={() => { setAiFile(''); setFileDraft(''); }}>×</button>
              )}
              <Popover trigger="click" placement="topLeft" content={memPopover}
                onOpenChange={(v) => v && loadMemory()}>
                <button type="button" className="chip" title="主机画像与全局偏好（每次问答自动带上）">
                  <BookOutlined /> 画像{memory.length ? ` ${memory.length}` : ''}
                </button>
              </Popover>
              <button type="button" className="chip" disabled={!chat.length}
                title="导出当前对话为 Markdown 排障报告"
                onClick={exportReport}>
                <ExportOutlined /> 导出
              </button>
            </div>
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
            <div className="ssh-ai-hint">Enter 发送 · Esc 关闭 · 命令发送前自动过危险命令护栏</div>
          </div>
        </>
      )}
    </div>
  );
}
