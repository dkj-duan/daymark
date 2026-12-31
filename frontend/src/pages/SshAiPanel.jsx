import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Input, Popconfirm, Popover, Tooltip } from 'antd';
import {
  ArrowDownOutlined, BookOutlined, CloseOutlined, CodeOutlined, DeleteOutlined, ExportOutlined,
  HistoryOutlined, PlusOutlined, RobotOutlined, SafetyCertificateOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../lib/api.js';
import { attachmentToPayload, extractAiAttachments } from '../lib/aiAttachments.js';
import SshAiComposer from '../features/ssh/SshAiComposer.jsx';
import { SshAiApprovalCard } from '../features/ssh/SshAiCollabCards.jsx';
import SshAiMessage from '../features/ssh/SshAiMessage.jsx';
import { dropSshAiJob, putSshAiJob, sshAiJobKey, takeSshAiJob } from '../features/ssh/sshAiJobs.js';
import SshFileReview from '../features/ssh/SshFileReview.jsx';
import AiModelControl from '../components/AiModelControl.jsx';

/* SSH 页 AI 运维助手：右侧常驻分栏（与终端并排、不遮挡），流式问答、
   执行回传闭环、快捷提问、会话历史、主机画像。终端经 props 注入
   （sessionId / sendToTerminal / getSelection）。 */
export default function SshAiPanel({
  open, onOpenChange, sessionId, sessionLabel,
  hostKey, hostLabel, llmHasKey, sendToTerminal, go, getSelection,
  askReq, linkedMonitor, onClearMonitor, sessionDown, drafts, terminalVisible = true,
  onNotify, isProd = false,
}) {
  const { message } = AntApp.useApp();
  const [chat, setChat] = useState([]);                // [{role, content, reasoning?, error?, streaming?}]
  const [aiInput, setAiInput] = useState(() => drafts?.current.get(sessionId)?.input || '');
  const [aiBusy, setAiBusy] = useState(false);
  const [aiMode, setAiMode] = useState(() => localStorage.getItem('vigil_ssh_ai_mode') || 'advisor');
  const [echoTerm, setEchoTerm] = useState(() => localStorage.getItem('vigil_ssh_ai_echo') !== '0');
  const [showJump, setShowJump] = useState(false);
  const [pendingApproval, setPendingApproval] = useState(null);
  const [approvalBusy, setApprovalBusy] = useState(false);
  const [localAtts, setLocalAtts] = useState([]);
  const [extractingAtts, setExtractingAtts] = useState(false);
  const activeJobRef = useRef('');
  const [aiCtx, setAiCtx] = useState(() => drafts?.current.get(sessionId)?.screen ?? true);
  useEffect(() => {
    if (sessionId) drafts?.current.set(sessionId, { input: aiInput, screen: aiCtx });
  }, [aiInput, aiCtx, sessionId, drafts]);
  const [aiSnap, setAiSnap] = useState(false);         // 附体检快照（整机只读命令采集）
  const [aiFile, setAiFile] = useState('');            // 附远端文件（开头约 8KB）
  const [review, setReview] = useState('');
  const historyRequest = useRef(0);
  const [memory, setMemory] = useState([]);            // 主机画像 + 全局偏好
  const [memDraft, setMemDraft] = useState('');
  const [memScope, setMemScope] = useState('host');    // host 本机画像 | global 全局偏好
  const [ctxView, setCtxView] = useState(null);
  const [ctxLoading, setCtxLoading] = useState(false);
  const [view, setView] = useState('chat');     // 'chat' 聊天 | 'hist' 会话列表
  const [hist, setHist] = useState([]);         // 当前主机的会话列表
  const [histLoading, setHistLoading] = useState(false);
  const [chatSid, setChatSid] = useState(null); // 当前聊天对应的存档会话 id
  const listRef = useRef(null);
  const aiInputRef = useRef(null);
  const sending = useRef(false);
  const contextRequest = useRef(null);
  const rememberRef = useRef(null);
  const sendAiRef = useRef(null);
  const runAnalyzeRef = useRef(null);
  const openRef = useRef(open);
  openRef.current = open;
  const onNotifyRef = useRef(onNotify);
  onNotifyRef.current = onNotify;
  const stickRef = useRef(true);                       // 贴底自动滚动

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
  }, [chat, aiBusy, open, view]);
  const onListScroll = () => {
    const el = listRef.current;
    if (!el) return;
    const pinned = el.scrollHeight - el.scrollTop - el.clientHeight < 56;
    stickRef.current = pinned;
    setShowJump(!pinned);
  };
  const jumpBottom = () => {
    stickRef.current = true;
    setShowJump(false);
    const el = listRef.current;
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
  };

  // 开窗或返回对话时恢复贴底，并把焦点交给原生输入框。
  useEffect(() => {
    if (!open || view !== 'chat') return undefined;
    stickRef.current = true;
    const frame = requestAnimationFrame(() => aiInputRef.current?.focus({ preventScroll: true }));
    return () => cancelAnimationFrame(frame);
  }, [open, view]);

  // 面板已是右侧常驻分栏（方案 A）：拖拽与浮层定位已退役，无需坐标管理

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
    if (open) loadMemory();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, hostKey]);

  // 切换终端主机：旧主机的聊天上下文与存档归属不适用，重置为新会话
  useEffect(() => {
    setChat([]);
    setChatSid(null);
    chatSidRef.current = null;
  }, [hostKey]);
  useEffect(() => {
    setAiFile('');
    setAiSnap(false);
    setCtxView(null);
    setCtxLoading(false);
    return () => contextRequest.current?.abort();
  }, [sessionId]);

  // 面板打开 / 切主机：**默认载入最新一条存档会话**（列表按 updated_at DESC，
  // 第一条就是最新）——不再让面板打开是一片空白（真实反馈：希望默认接着上次聊）。
  useEffect(() => {
    if (!open) return undefined;
    let alive = true;
    (async () => {
      const list = await loadHist();
      if (!alive || !list.length || chatSidRef.current || sending.current || historyRequest.current) return;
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
    historyRequest.current++;
    setAiFile('');
    setAiSnap(false);
    setLocalAtts([]);
    setChat([]);
    setChatSid(null);
    setView('chat');
    stickRef.current = true;
    setTimeout(() => aiInputRef.current?.focus(), 60);
  };

  const openSession = async (id) => {
    if (sending.current) { message.warning('回复生成中，请稍候再切换'); return; }
    const request = ++historyRequest.current;
    try {
      const d = await api('GET',
        `/api/ssh/ai/session/messages?session_id=${id}`);
      if (request !== historyRequest.current || sending.current) return;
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
  rememberRef.current = remember;
  const rememberMessage = useCallback((content) => (
    rememberRef.current?.(content, 'host')
  ), []);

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
  const exportReport = async () => {
    const lines = [
      `# 排障记录 · ${sessionLabel || 'SSH'} · ${dayjs().format('YYYY-MM-DD HH:mm')}`, '',
    ];
    chat.forEach((m) => {
      lines.push(m.role === 'user' ? `**问：** ${m.content}` : `**AI：** ${m.content}`);
      lines.push('');
    });
    const content = lines.join('\n');
    const filename = `ssh-ai-${dayjs().format('YYYYMMDD-HHmm')}.md`;
    const desktop = window.pywebview?.api;
    if (desktop?.save_text_file) {
      try {
        const result = await desktop.save_text_file(content, filename);
        if (result?.ok) message.success(`已导出到 ${result.path}`);
        else if (!result?.cancelled) message.error(result?.error || '导出失败');
      } catch (error) {
        message.error(error.message || '桌面导出失败');
      }
      return;
    }
    const blob = new Blob([content],
      { type: 'text/markdown;charset=utf-8' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = filename;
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
  const target = React.useMemo(() => ({}), [open, sessionId, sessionDown, chatSid, terminalVisible]);
  const runAnalyze = async (cmd, onStage, expected) => {
    if (!open || !sessionId || !terminalVisible || sessionDown || target !== expected) {
      message.warning('目标已切换，未发送命令');
      throw new Error('SSH target changed');
    }
    // 执行记录进对话流（本地标记行，不进存档——分析提问里已带完整信息）
    const execRow = { role: 'exec', content: cmd, status: 'capturing' };
    setChat((prev) => [...prev, execRow]);
    const updateRow = (patch) => setChat((prev) => prev.map((m) => (
      m === execRow ? { ...m, ...patch } : m)));
    // run-capture 在对应的 PTY 上执行一次命令并采集输出，不能再向 input 写入。
    onStage?.('capturing');
    let out = '';
    try {
      const r = await api('POST', '/api/ssh/run-capture',
        { session_id: sessionId, command: cmd });
      out = String(r.output || '');
    } catch (e) {
      updateRow({ status: 'error' });
      throw e;
    }
    if (runAnalyzeRef.current?.target !== expected) {
      updateRow({ status: 'cancelled' });
      throw new Error('SSH target changed');
    }
    updateRow({ status: 'done' });
    onStage?.('analyzing');
    await sendAi({
      prompt: '我刚在终端执行了这条命令，请结合输出分析：结果是否正常、'
        + '有没有问题；有问题就定位原因并给下一步建议命令。\n```bash\n'
        + cmd + '\n```\n输出（可能截断）：\n```\n' + out.slice(-12000) + '\n```',
    });
  };
  React.useLayoutEffect(() => {
    runAnalyzeRef.current = { target, runAnalyze };
    return () => { runAnalyzeRef.current = null; };
  });
  const runAnalyzeMessage = useCallback(async (cmd, onStage) => {
    const current = runAnalyzeRef.current;
    if (!current) throw new Error('SSH panel closed');
    return current.runAnalyze(cmd, onStage, target);
  }, [target]);

  /* ---------- AI 视野预览：这次提问 AI 实际会看到什么 ---------- */
  const loadCtx = async () => {
    contextRequest.current?.abort();
    if (!sessionId || (!aiCtx && !aiSnap && !aiFile)) {
      setCtxView(null);
      setCtxLoading(false);
      return;
    }
    const controller = new AbortController();
    contextRequest.current = controller;
    setCtxLoading(true);
    try {
      const d = await api('GET',
        `/api/ssh/ai/context?session_id=${encodeURIComponent(sessionId || '')}`
        + `&snapshot=${aiSnap ? '1' : '0'}`
        + `&file=${encodeURIComponent(aiFile || '')}`, undefined, { signal: controller.signal });
      if (!controller.signal.aborted) setCtxView(d);
    } catch (e) {
      if (!controller.signal.aborted) setCtxView({ error: e.message || '加载失败' });
    } finally {
      if (!controller.signal.aborted) setCtxLoading(false);
    }
  };

  /* 外部唤起：SshPage 的「选中即问 / 报错感知」经 askReq 驱动（n 变一次触发一次） */
  useEffect(() => {
    if (!askReq?.n) return;
    setView('chat');
    if (askReq.mode === 'file') {
      setReview(askReq.path);
    } else if (askReq.mode === 'fill') {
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

  const handleAddLocalFiles = useCallback(async (fileList) => {
    const files = Array.from(fileList || []);
    if (!files.length) return;
    setExtractingAtts(true);
    try {
      const parsed = await extractAiAttachments(files, {
        maxCount: 4,
        onWarning: (msg) => message.warning(msg),
        onError: (msg) => message.error(msg),
      });
      if (parsed.length) {
        setLocalAtts((prev) => [...prev, ...parsed].slice(-4));
      }
    } finally {
      setExtractingAtts(false);
    }
  }, [message]);

  const handleRemoveLocalAtt = useCallback((key) => {
    setLocalAtts((prev) => prev.filter((a) => (a.id || a.name) !== key));
  }, []);

  // 接收来自桌面截图/钉图「问 AI」的截图直达（当 SSH AI 栏正处于打开态时）
  useEffect(() => {
    const onAttach = (ev) => {
      const att = ev?.detail?.attachment;
      if (!att) return;
      setView('chat');
      setLocalAtts((prev) => [
        ...prev,
        {
          id: ev?.detail?.id || `${Date.now().toString(36)}`,
          kind: att.kind === 'image' ? 'image' : 'file',
          name: att.name || '截图.png',
          text: att.text || att.ocr_text || '',
          chars: Number(att.chars || 0),
          data_url: att.data_url || '',
          ocr_text: att.ocr_text || '',
          width: Number(att.width || 0),
          height: Number(att.height || 0),
          mime: att.mime || '',
        },
      ].slice(-4));
      if (ev?.detail?.prompt) {
        setAiInput((prev) => prev || ev.detail.prompt);
      }
      window.setTimeout(() => aiInputRef.current?.focus(), 80);
    };
    window.addEventListener('vigil-ssh-ai-attach', onAttach);
    return () => window.removeEventListener('vigil-ssh-ai-attach', onAttach);
  }, []);

  const saveMsgRef = useRef(saveMsg);
  saveMsgRef.current = saveMsg;
  // 本实例当前「活着」的终端 key：面板卸载或切终端后置空，旧 job 的轮询据此停手
  const liveKeyRef = useRef('');

  // 跟着一个协作 job 轮询到终态。快照 snap 同时登记在 sshAiJobs 里：面板按终端 key
  // 重挂时旧实例停手、新实例领回快照接着轮询。以前的循环没有任何中止条件，卸载后
  // 还在每 250ms 请求并 setState；pendingApproval 又只存在组件 state——切一下终端标签，
  // 等待审批的命令卡就再也找不回来，协作会话卡死到后端超时。
  const followJob = useCallback(async (jobKey, snap) => {
    const live = () => liveKeyRef.current === jobKey;
    const updateReply = (patch) => setChat((prev) => prev.map((m) => (m.streaming ? { ...m, ...patch } : m)));
    putSshAiJob(jobKey, snap);
    activeJobRef.current = snap.jobId;
    sending.current = true;
    setAiBusy(true);
    try {
      for (;;) {
        if (!live()) return;                       // 卸载 / 切终端：快照留在 store，不再碰 state
        // eslint-disable-next-line no-await-in-loop
        const r = await api('GET',
          `/api/ssh/ai/result?job_id=${encodeURIComponent(snap.jobId)}`);
        if (r.done) {
          dropSshAiJob(jobKey);
          const finalText = r.error ? `AI 出错：${r.error}` : (r.text || '');
          const finalErr = !!r.error;
          // 终态落库（含 reasoning/error）；流式中间态不落；空回复且非错误不落（防 400）。
          // 面板不在时也要落，否则这段回答就丢了
          if (finalText.trim() || finalErr) {
            // eslint-disable-next-line no-await-in-loop
            const sid2 = await saveMsgRef.current(snap.chatSid, {
              role: 'assistant', content: finalText, reasoning: r.reasoning || '', error: finalErr,
            });
            snap.chatSid = sid2;
            if (live()) setChatSid(sid2);
          }
          if (live()) {
            setPendingApproval(null);
            updateReply({
              content: finalText, reasoning: r.reasoning || '', error: finalErr,
              actions: r.actions || [], statusLabel: r.status_label || '', streaming: false,
            });
            if (!openRef.current) onNotifyRef.current?.(finalErr ? 'error' : 'done');
          }
          return;
        }
        snap.pendingApproval = r.pending_approval || null;
        snap.reply = {
          content: r.text || '', reasoning: r.reasoning || '',
          actions: r.actions || [], statusLabel: r.status_label || '',
        };
        if (live()) {
          if (r.pending_approval && !openRef.current) onNotifyRef.current?.('approval');
          setPendingApproval(snap.pendingApproval);
          updateReply(snap.reply);
        }
        await new Promise((res) => setTimeout(res, 250));   // 250ms 轮询，流式更跟手
      }
    } catch (e) {
      dropSshAiJob(jobKey);
      if (live()) {
        setPendingApproval(null);
        updateReply({ content: e.message || 'AI 调用失败', error: true, streaming: false });
        const sid2 = await saveMsgRef.current(snap.chatSid, {
          role: 'assistant', content: e.message || 'AI 调用失败', error: true,
        });
        setChatSid(sid2);
      }
    } finally {
      if (live()) {
        activeJobRef.current = '';
        sending.current = false;
        setAiBusy(false);
      }
    }
  }, []);

  // 面板（重）挂载或切终端：登记本实例活着的终端 key；有在途 job 就领回来接着轮询
  useEffect(() => {
    const jobKey = sshAiJobKey(sessionId, hostKey);
    liveKeyRef.current = jobKey;
    const snap = takeSshAiJob(jobKey);
    if (snap) {
      setChat([snap.userMsg, { role: 'assistant', ...snap.reply, streaming: true, startedAt: Date.now() }]);
      setChatSid(snap.chatSid || null);
      setPendingApproval(snap.pendingApproval);
      followJob(jobKey, snap);
    }
    return () => { liveKeyRef.current = ''; };
    // followJob 只依赖 ref；按 sessionId/hostKey 重新认领即可
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId, hostKey]);

  const sendAi = async (quick) => {
    const opt = typeof quick === 'string' ? { prompt: quick } : (quick || {});
    const reviewing = opt.excerpt != null;
    const attsToSend = (!reviewing && opt.prompt == null) ? localAtts : [];
    const rawPrompt = (opt.prompt ?? aiInput).trim();
    const prompt = rawPrompt || (attsToSend.length ? '请查看并分析我附带的图片或文件，给出结论与排查建议。' : '');
    const snap = opt.snap ?? aiSnap;            // 快捷提问可临时指定体检快照
    const fpath = opt.file ?? aiFile;
    if (!prompt || sending.current) return;
    if (llmHasKey === false) {
      message.warning('未配置 AI API Key，请到「设置 → AI 设置」填写'); return;
    }
    // 条数上限与后端 SSH_HISTORY_MAX 对齐：谁该退出上下文由「设置 → AI 设置 →
    // 会话上下文」的预算决定（超临界会压成摘要），别在这里再掐一次小的
    historyRequest.current++;
    const history = reviewing ? [] : chat.filter((m) => !m.error && m.role !== 'exec').slice(-60)
      .map((m) => ({ role: m.role, content: m.content }));
    const reply = { role: 'assistant', content: '', reasoning: '', streaming: true, startedAt: Date.now() };
    const updateReply = patch => setChat(prev => prev.map(m => m.streaming ? { ...m, ...patch } : m));
    setChat((prev) => [
      ...(reviewing ? [] : prev),
      { role: 'user', content: prompt, attachments: attsToSend.length ? attsToSend : undefined },
      reply,
    ]);
    if (reviewing) { setAiFile(''); setAiSnap(false); setAiCtx(false); }
    if (opt.prompt == null) { setAiInput(''); setLocalAtts([]); }
    sending.current = true;
    setAiBusy(true);
    stickRef.current = true;   // 主动提问后恢复贴底跟滚
    // 存档用户消息（首条消息会建会话拿回 session_id）；不存 base64，只记简短附件名
    const attTag = attsToSend.length
      ? `${attsToSend.map((a) => `[${a.kind === 'image' ? '图片' : '文件'}: ${a.name}]`).join(' ')}\n`
      : '';
    let sid = await saveMsg(reviewing ? null : chatSid, { role: 'user', content: `${attTag}${prompt}` });
    setChatSid(sid);
    try {
      const useMode = (!reviewing && aiMode === 'collab' && sessionId && !sessionDown) ? 'collab' : 'advisor';
      const d = await api('POST', '/api/ssh/ai', {
        prompt,
        history,
        mode: useMode,
        echo_to_terminal: useMode === 'collab' ? echoTerm : false,
        session_id: sessionId,
        chat_session: sid || '',
        host_key: hostKey || '',
        include_screen: !reviewing && aiCtx && !!sessionId,
        include_snapshot: !reviewing && snap && !!sessionId,
        include_file: !reviewing && fpath && sessionId ? fpath : undefined,
        file_excerpt: opt.excerpt,
        attachments: attsToSend.length ? attsToSend.map(attachmentToPayload).filter(Boolean) : undefined,
      });
      // 轮询交给 followJob：面板被切走（按终端 key 重挂）时 job 留在 store 里，回到这个
      // 终端就接着轮询，审批卡也不会丢
      await followJob(sshAiJobKey(sessionId, hostKey), {
        jobId: d.job_id,
        chatSid: sid,
        userMsg: { role: 'user', content: prompt, attachments: attsToSend.length ? attsToSend : undefined },
        reply: { content: '', reasoning: '', actions: [], statusLabel: '' },
        pendingApproval: null,
      });
    } catch (e) {
      // job 还没起来就失败（网络 / 4xx）：没有 job 可跟，就地报错
      setPendingApproval(null);
      updateReply({ content: e.message || 'AI 调用失败', error: true, streaming: false });
      sid = await saveMsg(sid, {
        role: 'assistant', content: e.message || 'AI 调用失败', error: true,
      });
      setChatSid(sid);
    } finally {
      // followJob 正常收尾时已经自己复位；这里兜「job 没起来」的分支，且不碰已切走的终端
      if (liveKeyRef.current === sshAiJobKey(sessionId, hostKey)) {
        sending.current = false;
        setAiBusy(false);
      }
    }
  };
  sendAiRef.current = sendAi;

  const handleApprove = async (decision) => {
    const jid = activeJobRef.current;
    if (!jid || !pendingApproval) return;
    setApprovalBusy(true);
    try {
      await api('POST', '/api/ssh/ai/approve', {
        job_id: jid,
        approval_id: pendingApproval.id,
        decision,
      });
      setPendingApproval(null);
    } catch (e) {
      message.warning(e.message || '审批提交失败');
    } finally {
      setApprovalBusy(false);
    }
  };

  const handleStopCollab = async () => {
    const jid = activeJobRef.current;
    if (!jid) return;
    try {
      await api('POST', '/api/ssh/ai/stop', { job_id: jid });
      setPendingApproval(null);
      message.info('已停止协作操作，终端已交还');
    } catch (e) {
      message.warning(e.message || '停止失败');
    }
  };
  const askImpact = useCallback((cmd) => sendAiRef.current?.({
    prompt: '先别执行。分析这条命令：会改动什么、影响面多大、有什么风险、'
      + '如何回退？\n```bash\n' + cmd + '\n```',
  }), []);

  const preview = (
    <div className="ssh-ai-ctx">
      <strong>本次附带的上下文</strong>
      {ctxLoading ? <div className="ctx-empty">正在读取…</div>
        : ctxView?.error ? <div className="ctx-empty">{ctxView.error}</div>
          : <>
            {aiCtx && <div className="ctx-sec"><b>终端最近输出</b><pre>{ctxView?.screen || '无可用输出'}</pre></div>}
            {aiSnap && <div className="ctx-sec"><b>体检快照</b><pre>{ctxView?.snapshot || '无可用快照'}</pre></div>}
            {aiFile && <div className="ctx-sec"><b>{aiFile}</b><pre>{ctxView?.file || '无可用内容'}</pre></div>}
            {!aiCtx && !aiSnap && !aiFile && <div className="ctx-empty">当前没有附带终端内容</div>}
          </>}
    </div>
  );

  return (
    <aside className={`ssh-ai-panel${open ? ' open' : ''}`} aria-hidden={!open} aria-label="AI 运维助手"
      onKeyDown={(event) => {
        if (!open || event.key !== 'Escape' || event.defaultPrevented || event.nativeEvent.isComposing) return;
        event.preventDefault();
        event.stopPropagation();
        onOpenChange(false);
      }}>
      {open && review && <SshFileReview sessionId={sessionId} sessionLabel={sessionLabel}
        path={review} busy={aiBusy} onCancel={() => setReview('')}
        onSend={(prompt, excerpt) => { setReview(''); sendAi({ prompt, excerpt }); }} />}
      <div className="ssh-ai-head">
        <div className="ssh-ai-head-l">
          <span className="ssh-ai-avatar">
            <RobotOutlined />
          </span>
          <div className="ssh-ai-title">
            <b>AI 运维助手</b>
            {sessionLabel && <span title={sessionLabel}>{sessionLabel}</span>}
          </div>
        </div>
        <div className="ssh-ai-head-r">
          <Popover trigger="click" placement="bottomRight" content={memPopover}
            onOpenChange={(visible) => { if (visible) loadMemory(); }}>
            <Tooltip title="主机画像与全局偏好">
              <button type="button" className={`ssh-ai-ico-btn${memory.length ? ' is-lit' : ''}`}
                aria-label="主机画像和全局偏好">
                <BookOutlined />
              </button>
            </Tooltip>
          </Popover>
          <Tooltip title="导出排障报告">
            <button type="button" className="ssh-ai-ico-btn" disabled={!chat.length}
              aria-label="导出排障报告" onClick={exportReport}>
              <ExportOutlined />
            </button>
          </Tooltip>
          <Tooltip title={view === 'hist' ? '返回聊天' : '会话记录'}>
            <button type="button" className={`ssh-ai-ico-btn${view === 'hist' ? ' is-lit' : ''}`}
              onClick={toggleHist} aria-label={view === 'hist' ? '返回聊天' : '会话记录'}>
              <HistoryOutlined />
            </button>
          </Tooltip>
          <Tooltip title="新对话">
            <button type="button" className="ssh-ai-ico-btn" disabled={aiBusy}
              onClick={newChat} aria-label="新对话">
              <PlusOutlined />
            </button>
          </Tooltip>
          <Tooltip title="关闭 AI 助手">
            <button type="button" className="ssh-ai-ico-btn"
              onClick={() => onOpenChange(false)} aria-label="关闭 AI 助手">
              <CloseOutlined />
            </button>
          </Tooltip>
        </div>
      </div>
      {view === 'chat' && <div className="sf-ai-tools">
        <AiModelControl scene="ssh" size="small" />
        <div className="sf-ai-tools-right">
          <div className="ssh-ai-mode" role="group" aria-label="SSH AI 模式">
            <button
              type="button"
              className={aiMode === 'advisor' ? 'on' : ''}
              onClick={() => { setAiMode('advisor'); localStorage.setItem('vigil_ssh_ai_mode', 'advisor'); }}
              title="顾问模式：仅分析并给命令卡，不自动操作终端"
            >顾问</button>
            <button
              type="button"
              className={aiMode === 'collab' ? 'on is-collab' : ''}
              onClick={() => { setAiMode('collab'); localStorage.setItem('vigil_ssh_ai_mode', 'collab'); }}
              title="安全协作模式：只读排查自动跑，变更与高危操作必须人工确认"
            ><SafetyCertificateOutlined /> 协作</button>
          </div>
          {aiMode === 'collab' && (
            <button
              type="button"
              className={`ssh-ai-sync-pill${echoTerm ? ' on' : ''}`}
              onClick={() => {
                const next = !echoTerm;
                setEchoTerm(next);
                localStorage.setItem('vigil_ssh_ai_echo', next ? '1' : '0');
              }}
              title="将 AI 执行的命令与实时输出同步回显到 SSH 终端窗口（不干扰交互输入）"
            ><CodeOutlined /> 同步终端</button>
          )}
        </div>
      </div>}
      {view === 'chat' && linkedMonitor?.id && (
        <div style={{
          display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8,
          padding: '5px 12px', fontSize: 12, color: 'var(--primary)',
          background: 'color-mix(in srgb, var(--primary) 8%, var(--surface))',
          borderBottom: '1px solid color-mix(in srgb, var(--primary) 22%, var(--border))',
        }}>
          <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
            <SafetyCertificateOutlined /> 关联监控：{linkedMonitor.name || `#${linkedMonitor.id}`}
          </span>
          <span style={{ display: 'inline-flex', gap: 4, flexShrink: 0 }}>
            <Button size="small" type="link" style={{ padding: '0 4px', height: 'auto', fontSize: 11 }}
              onClick={() => go?.(`#/m/${linkedMonitor.id}`)}>返回监控</Button>
            <Button size="small" type="text" style={{ padding: '0 4px', height: 'auto', fontSize: 11 }}
              onClick={onClearMonitor}>取消</Button>
          </span>
        </div>
      )}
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
          <div className="ssh-ai-list-wrap">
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
                <h3>AI 运维助手</h3>
                <p>结合当前终端输出、远程文件或粘贴的报错截图，快速定位故障并安全协作排障。</p>
                <div className="ssh-ai-starters">
                  {AI_CHIPS.map((item) => (
                    <button
                      key={item.label}
                      type="button"
                      className="ssh-ai-starter-chip"
                      disabled={aiBusy || llmHasKey === false}
                      onClick={() => sendAi(item)}
                    >
                      <span className="ssh-ai-starter-tag">{item.label}</span>
                      <span className="ssh-ai-starter-text">{item.prompt}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}
            {chat.map((item, i) => (
              <SshAiMessage
                key={i}
                item={item}
                sendToTerminal={sendToTerminal}
                terminalReady={!!sessionId && terminalVisible && !sessionDown}
                onRunAnalyze={runAnalyzeMessage}
                onAskImpact={askImpact}
                onRemember={rememberMessage}
                isProd={isProd}
                hostLabel={sessionLabel || hostLabel}
                linkedMonitor={linkedMonitor}
                onReportMonitor={async (content) => {
                  if (!linkedMonitor?.id) return;
                  try {
                    await api('POST', `/api/monitors/${linkedMonitor.id}/ssl-report`, {
                      summary: String(content || '').slice(0, 1200),
                      ok: true,
                      recheck: true,
                    });
                    message.success(`已回传至「${linkedMonitor.name || `#${linkedMonitor.id}`}」并触发复核`);
                  } catch (e) {
                    message.error(e.message || '回传失败');
                  }
                }}
                onSaveInbox={async (content) => {
                  try {
                    await api('POST', '/api/inbox', {
                      source: 'ssh',
                      title: `[SSH${sessionLabel ? ` · ${sessionLabel}` : ''}] 运维摘录`.slice(0, 100),
                      text: String(content || '').slice(0, 20000),
                      source_ref: String(sessionLabel || ''),
                    });
                    message.success('已存入统一收件箱');
                  } catch (e) {
                    message.error(e.message || '存入收件箱失败');
                  }
                }}
              />
            ))}
            {sessionDown && (
              <div className="sys-row">
                ⚠ 会话已断开——对话与分析继续可用，重连后可接着操作终端
              </div>
            )}
            </div>
            {showJump && (
              <button type="button" className={`ssh-ai-jump${aiBusy ? ' is-streaming' : ''}`} onClick={jumpBottom}>
                {aiBusy && <span className="ssh-ai-jump-dot" />}
                <ArrowDownOutlined />
                <span>{aiBusy ? '正在生成 · 回到底部' : '返回最新消息'}</span>
              </button>
            )}
          </div>
          <SshAiApprovalCard
            pending={pendingApproval}
            busy={approvalBusy}
            onApprove={handleApprove}
            onStop={handleStopCollab}
          />
          <SshAiComposer inputRef={aiInputRef} value={aiInput} onInput={setAiInput}
            onSend={() => sendAi()}
            onStop={aiBusy && activeJobRef.current && aiMode === 'collab' ? handleStopCollab : undefined}
            busy={aiBusy} disabled={llmHasKey === false} connected={!!sessionId}
            attached={{ screen: aiCtx, snapshot: aiSnap, file: aiFile }}
            onChange={{ screen: setAiCtx, snapshot: setAiSnap, file: setAiFile }}
            onQuote={quoteSelection} preview={preview} onPreview={loadCtx}
            localAtts={localAtts} extracting={extractingAtts}
            onAddFiles={handleAddLocalFiles} onRemoveAtt={handleRemoveLocalAtt} />
        </>
      )}
    </aside>
  );
}
