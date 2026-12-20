import { belongsToHost, sendInput } from '../features/ssh/session.js';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Dropdown, Input, Select, Tooltip } from 'antd';
import {
  CodeOutlined, RightOutlined, ApiOutlined, ClearOutlined, CloseOutlined, CopyOutlined, DownOutlined, LinkOutlined,
  PlayCircleOutlined, PlusOutlined, ReloadOutlined, RobotOutlined, SnippetsOutlined,
  ThunderboltOutlined, UpOutlined,
} from '@ant-design/icons';
import { isComposing, startPopupWindowDrag } from '../lib/popupWindow.js';
import { api } from '../lib/api.js';
import { BUILTIN_SNIPS } from '../features/ssh/sshSnips.js';
import TermStreamSanitizer from '../features/ssh/ssh-sanitizer.js';
import { getStoredTheme } from '../lib/util.js';
import { termTheme, watchTermTheme } from '../features/ssh/sshTermTheme.js';
import { bindTermContextMenu } from '../features/ssh/termCopy.js';
import { Markdown } from '../lib/markdown.jsx';
import SshCommandCards from './SshCommandCards.jsx';

function closeWin() {
  if (window.pywebview?.api?.close_ssh_quick) window.pywebview.api.close_ssh_quick();
  else window.close();
}

/* ── 字号缩放（11–18，默认 12.5 与终端创建时一致） ──
   小窗是**隐藏复用**的（进程内只挂载一次，不重新走初始化），所以字号只存
   localStorage + 内存 state；改字号要对**所有已挂载终端**生效（多会话切换后
   回来还是新字号），fit() 会触发 onResize → 后端 pty 的行列跟着重算。 */
const FONT_KEY = 'vigil_sshq_font';
const FONT_MIN = 11;
const FONT_MAX = 18;
const FONT_DEF = 13;   // 整数档：A−/A+ 走 12/13/14…，不会出现 12.5/13.5 这种半档

function readFontSize() {
  try {
    const n = Number.parseFloat(localStorage.getItem(FONT_KEY));
    if (Number.isFinite(n)) return Math.round(Math.min(FONT_MAX, Math.max(FONT_MIN, n)));
  } catch { /* 存储不可用就用默认值 */ }
  return FONT_DEF;
}

/* 对一组 {term, fit} 改字号并重排。xterm 6 走 term.options.fontSize；
   老版本没有 options 时退回 setOption('fontSize', n)。 */
function applyFontSize(items, n) {
  items.forEach(({ term, fit } = {}) => {
    if (!term) return;
    try {
      if (term.options) term.options.fontSize = n;
      else term.setOption?.('fontSize', n);
    } catch { /* ignore */ }
    try { fit?.fit(); } catch { /* 隐藏容器里 fit 会抛，忽略 */ }
  });
}

/* 常用命令下拉的菜单项：名称 + 命令预览（命令太长时省略号），
   同时回传 key → 命令文本的映射（菜单项 key 是唯一身份）。 */
function snipLabel(name, command) {
  return (
    <span className="sshq-snip" title={command}>
      <span className="sshq-snip-name">{name}</span>
      <span className="sshq-snip-cmd">{command}</span>
    </span>
  );
}

function snipMenu(mySnips) {
  const cmds = {};
  const items = [{
    key: 'g-builtin',
    type: 'group',
    label: '常用',
    children: BUILTIN_SNIPS.map(([name, command], i) => {
      cmds[`b${i}`] = command;
      return { key: `b${i}`, label: snipLabel(name, command) };
    }),
  }, {
    key: 'g-mine',
    type: 'group',
    label: '我的命令',
    children: mySnips.length
      ? mySnips.map((s, i) => {
        const key = `u${s.id ?? i}`;
        cmds[key] = s.command;
        return { key, label: snipLabel(s.name || s.command, s.command) };
      })
      : [{ key: 'g-mine-empty', disabled: true, label: '还没有保存的命令，先去主窗口 SSH 页添加' }],
  }];
  return { items, cmds };
}

/* SSH 快捷终端小窗：热键呼出即用，会话与主窗口共享（后端会话管理器在
   HTTP 服务层，小窗只是又一个「客户端」）。单会话附着：顶部切换会话/主机，
   再按呼出热键隐藏并保活，Esc 留给终端。 */
export default function SshQuick() {
  const { message, modal } = AntApp.useApp();
  const [hosts, setHosts] = useState([]);
  const [sessions, setSessions] = useState([]);       // 活会话（服务端为准）
  const [activeId, setActiveId] = useState('');
  const [connecting, setConnecting] = useState('');   // 正在连接的 host_id
  const [needAuth, setNeedAuth] = useState(false);
  const [mySnips, setMySnips] = useState([]);         // /api/ssh/snips 我的命令
  const [fontSize, setFontSize] = useState(readFontSize);
  const boxRef = useRef(null);

  const termsRef = useRef({});
  const sinceRef = useRef({});
  const activeRef = useRef('');
  const sessionsRef = useRef([]);
  const sendRef = useRef(null);
  const resizeRef = useRef(null);
  const pendingRef = useRef({});
  const pollAbort = useRef(null);
  const fontRef = useRef(fontSize);                   // 供 SshTerm 创建时读取当前字号
  sessionsRef.current = sessions;
  activeRef.current = activeId;
  fontRef.current = fontSize;

  const writeB64 = useCallback((sid, b64) => {
    const t = termsRef.current[sid];
    if (!t || !b64) return;
    t.sanitizer ??= new TermStreamSanitizer();
    const bytes = t.sanitizer.feed(Uint8Array.from(atob(b64), (ch) => ch.charCodeAt(0)));
    if (bytes.length) t.term.write(bytes);
  }, []);

  const dropSession = useCallback((sid) => {
    delete pendingRef.current[sid];
    delete sinceRef.current[sid];
    sessionsRef.current = sessionsRef.current.filter((x) => x.id !== sid);
    setSessions(sessionsRef.current);
    setActiveId(cur => cur === sid ? '' : cur);
  }, []);

  /* 单会话长轮询：常驻循环，跟随 activeId 重启 */
  useEffect(() => {
    if (!activeId) return undefined;
    const sid = activeId;
    if (sinceRef.current[sid] == null) sinceRef.current[sid] = 0;
    let stop = false;
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    (async () => {
      while (!stop) {
        if (!termsRef.current[sid]) { await sleep(100); continue; }
        try {
          const d = await api('GET',
            `/api/ssh/output?session_id=${encodeURIComponent(sid)}&since=${sinceRef.current[sid] ?? 0}&wait=6`);
          if (stop) break;
          if (!termsRef.current[sid]) continue;
          if (d.closed) {           // 先交付尾部数据再收
            if (d.data) writeB64(sid, d.data);
            dropSession(sid);
            break;
          }
          if (d.data) writeB64(sid, d.data);
          sinceRef.current[sid] = d.index ?? sinceRef.current[sid] ?? 0;
        } catch (error) {
          if (stop) break;
          if ([404, 410].includes(error.status)) {
            dropSession(sid);
            break;
          }
          message.warning({ key: 'ssh-output', content: '终端输出异常，正在重试' });
          await sleep(1500);
        }
      }
    })();
    return () => { stop = true; };
  }, [activeId, dropSession, writeB64, message]);

  /* 按键发送（在途合并，同主窗口策略） */
  const sendToSession = useCallback((sid, data) => sendInput(
    pendingRef.current, sid, data, { api, dropSession, message, modal }),
  [dropSession, message, modal]);

  sendRef.current = sendToSession;
  resizeRef.current = (sid, cols, rows) => {
    api('POST', '/api/ssh/resize', { session_id: sid, cols, rows }).catch(() => {});
  };

  const onTermReady = useCallback((sid, term, fit) => {
    termsRef.current[sid] = { term, fit };
    // 后挂载的终端跟上当前字号（SshTerm 创建时已按 fontRef 取过，这里兜一次）
    applyFontSize([{ term, fit }], fontRef.current);
  }, []);
  const onTermDispose = useCallback((sid) => {
    delete termsRef.current[sid];
  }, []);

  /* 我的命令：进小窗拉一次（之后每次打开下拉再刷新一次，主窗口存的新命令立刻可见） */
  const loadSnips = useCallback(async () => {
    try {
      const d = await api('GET', '/api/ssh/snips');
      setMySnips(d.snips || []);
    } catch { /* 拉不到就只显示内置命令 */ }
  }, []);

  /* ── 初始化：鉴权检查 + 主机/会话加载 + 自动附着/回连 ── */
  const loadSessions = useCallback(async () => {
    try {
      const d = await api('GET', '/api/ssh/sessions');
      const live = (d.sessions || []).filter((s) => !s.closed);
      sessionsRef.current = live;
      setSessions(live);
      setActiveId(cur => live.some(s => s.id === cur) ? cur : (live[0]?.id || ''));
      return live;
    } catch { return []; }
  }, []);

  const doConnect = useCallback(async (host) => {
    setConnecting(host.id);
    try {
      const d = await api('POST', '/api/ssh/connect', { host_id: host.id });
      sinceRef.current[d.id] = 0;
      const live = await loadSessions();
      setActiveId(d.id);
      message.success(`已连接 ${d.label}`);
      // 新会话不在 live 列表也无妨：setSessions 由 loadSessions 完成，
      // activeId 已指向它
      void live;
    } catch (e) {
      message.error(e.message || '连接失败', 4);
    } finally {
      setConnecting('');
    }
  }, [loadSessions, message]);

  useEffect(() => {
    (async () => {
      try {
        const s = await api('GET', '/api/session');
        if (s.auth_required && !s.authed) { setNeedAuth(true); return; }
      } catch { /* 无鉴权端点异常按未设密码处理 */ }
      try {
        const d = await api('GET', '/api/ssh/hosts');
        const hosts = d.hosts || [];
        setHosts(hosts);
        const live = await loadSessions();
        if (live.length) return;                    // 有活会话 → 自动附着第一个
        // 没有会话：自动回连最近使用的主机
        const last = [...hosts]
          .sort((a, b) => (b.last_connected_at || 0) - (a.last_connected_at || 0))[0];
        if (last) {
          if (last.auth_type === 'password' && !last.has_password) return;
          void (async () => {
            setConnecting(last.id);
            try {
              const d2 = await api('POST', '/api/ssh/connect', { host_id: last.id });
              sinceRef.current[d2.id] = 0;
              await loadSessions();
              setActiveId(d2.id);
            } catch { /* 连不上就停在欢迎页 */ }
            finally { setConnecting(''); }
          })();
        }
      } catch { /* ignore */ }
    })();
  }, [loadSessions]);

  /* 我的命令：挂载时拉一次（小窗是隐藏复用的，所以下拉每次打开还会再刷一次） */
  useEffect(() => { loadSnips(); }, [loadSnips]);

  useEffect(() => {
    if (!activeId) return;
    const frame = requestAnimationFrame(() => termsRef.current[activeId]?.fit.fit());
    return () => cancelAnimationFrame(frame);
  }, [activeId]);

  const refresh = useCallback(async () => {
    try {
      const d = await api('GET', '/api/ssh/hosts');
      setHosts(d.hosts || []);
      setNeedAuth(false);
      await Promise.all([loadSessions(), loadSnips()]);
    } catch (e) {
      message.error(e.message || '无法刷新主机列表');
    }
  }, [loadSessions, loadSnips, message]);

  // 隐藏复用只刷新主机和会话，不重复发起连接。Esc 留给 vim 等终端程序。
  useEffect(() => {
    const wake = () => {
      refresh();
      const current = termsRef.current[activeRef.current];
      if (current?.term.element?.offsetWidth) current.fit.fit();
      current?.term.focus();
    };
    window.addEventListener('vigil-reshow', wake);
    return () => window.removeEventListener('vigil-reshow', wake);
  }, [refresh]);

  const openWorkbench = async () => {
    try {
      const result = await window.pywebview?.api?.nav_main?.('#/ssh');
      if (!result?.ok) throw new Error(result?.error || '请在桌面端打开 SSH 工作台');
      closeWin();
    } catch (error) { message.error(error.message); }
  };

  /* Select 选项：活会话（可附着） + 主机（可新连） */
  const sessOptions = sessions.map((s) => ({
    value: `s:${s.id}`, label: `● ${s.label}`, live: true, sid: s.id,
  }));
  const hostOptions = hosts
    .filter((h) => !(h.auth_type === 'password' && !h.has_password))
    .filter((h) => !sessions.some((s) => belongsToHost(s, h)))
    .map((h) => ({
      value: `h:${h.id}`, label: `＋ ${h.name || h.host}`, host: h,
    }));

  const onPick = (v) => {
    if (v.startsWith('s:')) { setActiveId(v.slice(2)); return; }
    if (v.startsWith('h:')) {
      const host = hosts.find((h) => `h:${h.id}` === v);
      if (host) doConnect(host);
    }
  };

  const activeSess = sessions.find((s) => s.id === activeId);
  const snip = snipMenu(mySnips);

  /* ── 终端操作：都作用于「当前活动会话」，没有会话只提示，不抛 ── */

  /* 常用命令：与主窗口 sendSnip 用同一个换行符（主窗是 `\n`）——两处语义必须一致，
     否则同一条命令在主窗能跑、在小窗不执行（\r 在个别 shell 下只算回车不换行）。 */
  const runSnip = ({ key }) => {
    const cmd = snip.cmds[key];
    if (!cmd) return;
    if (!activeRef.current) { message.warning('先连接一台主机'); return; }
    sendRef.current?.(activeRef.current, `${cmd}\n`);
    termsRef.current[activeRef.current]?.term?.focus?.();   // 发完把键盘交回终端
  };

  /* 清屏：只清本地显示（当前行变首行），不打扰远端 shell */
  const clearTerm = () => {
    const t = termsRef.current[activeRef.current];
    if (!t?.term) { message.warning('先连接一台主机'); return; }
    try { t.term.clear(); } catch { /* ignore */ }
  };

  /* 复制选区 */
  const copySel = async () => {
    const sel = termsRef.current[activeRef.current]?.term?.getSelection?.() || '';
    if (!sel) { message.warning('先选中终端里的文字'); return; }
    try {
      await navigator.clipboard.writeText(sel);
      message.success('已复制');
    } catch { message.warning('写剪贴板被系统拒绝，请用 Ctrl+Shift+C'); }
  };

  /* 粘贴：原样发到当前会话，**不追加回车**（粘贴是往命令行里贴内容） */
  const pasteToTerm = async () => {
    if (!activeRef.current) { message.warning('先连接一台主机'); return; }
    let text = '';
    try { text = await navigator.clipboard.readText(); }
    catch { message.warning('系统不允许读取剪贴板，请用 Ctrl+Shift+V'); return; }
    if (!text) { message.warning('剪贴板里没有文字'); return; }
    sendRef.current?.(activeRef.current, text);
    termsRef.current[activeRef.current]?.term?.focus?.();     // 粘完能接着敲
  };

  /* 字号：写 state + 所有已挂载终端 + localStorage */
  const setFont = (n) => {
    const next = Math.round(Math.min(FONT_MAX, Math.max(FONT_MIN, n)));
    setFontSize(next);
    applyFontSize(Object.values(termsRef.current), next);
    try { localStorage.setItem(FONT_KEY, String(next)); } catch { /* ignore */ }
  };

  /* ── AI 运维助手（复用主窗同一套接口：/api/ssh/ai 流式 + 会话历史由前端持有） ──
     小窗里刻意只做「问一句 + 看回答 + 一键把命令发到终端」，不做会话存档/列表
     （那套留在主窗），保持这里一屏能装下。 */
  const [aiOpen, setAiOpen] = useState(false);
  const [aiLogOpen, setAiLogOpen] = useState(true);
  const [aiCtx, setAiCtx] = useState(true);          // 附上终端最近输出当上下文
  const [chat, setChat] = useState([]);              // [{role, content, error?, streaming?}]
  const [aiInput, setAiInput] = useState('');
  const [aiBusy, setAiBusy] = useState(false);
  const [chatSid, setChatSid] = useState(null);      // 存档会话 id（与主窗共用同一份）
  const conversation = useRef(0);
  const aiLogRef = useRef(null);
  const aiStickRef = useRef(true);                   // 是否贴底跟滚（用户往上翻时不要拽他）

  /* 存档一条消息：与主窗 SshAiPanel 同一套接口与口径（不带 session_id 时后端建新会话）；
     失败只提示、绝不打断聊天。会话已被删除（404）时回 null，下一条自动建新会话。 */
  const saveAiMsg = async (sid, msg) => {
    try {
      const d = await api('POST', '/api/ssh/ai/session/save', {
        session_id: sid || undefined,
        host_key: activeSess?.host_key || '',
        host_label: activeSess?.label || '',
        ...msg,
      });
      return d.session_id;
    } catch (e) {
      message.warning('历史保存失败');
      return String(e.message || '').includes('不存在') ? null : sid;
    }
  };

  // 切换终端后，旧会话的延迟回包不能覆盖新会话，也不能借用新终端输出。
  useEffect(() => {
    setChat([]);
    setChatSid(null);
    setAiInput('');
    setAiBusy(false);
    return () => { conversation.current++; };
  }, [activeId]);

  /* 切会话/切主机：默认载入该主机**最新一条**存档会话（列表按 updated_at DESC，第一条即最新），
     这样主窗问过的东西在小窗能接着问，反过来也一样。读不到存档不影响聊天。 */
  useEffect(() => {
    if (!aiOpen || aiBusy) return undefined;
    const id = conversation.current;
    const hostKey = activeSess?.host_key || '';
    if (!hostKey) return undefined;
    let alive = true;
    (async () => {
      try {
        const d = await api('GET',
          `/api/ssh/ai/sessions?host=${encodeURIComponent(hostKey)}`);
        const first = (d.sessions || [])[0];
        if (!first) {
          if (alive && id === conversation.current) { setChat([]); setChatSid(null); }
          return;
        }
        const m = await api('GET',
          `/api/ssh/ai/session/messages?session_id=${first.id}`);
        if (!alive || id !== conversation.current) return;
        setChat((m.messages || []).map((x) => ({
          role: x.role, content: x.content, error: !!x.error, streaming: false,
        })));
        setChatSid(first.id);
        aiStickRef.current = true;
      } catch { /* 存档接口不可用时照样能问，只是不留档 */ }
    })();
    return () => { alive = false; };
  }, [aiOpen, activeId, activeSess?.host_key]);

  /* 回复渲染：共用主窗的 SshCommandCards（命令卡带危险护栏 / 存为快捷命令 / 预判影响） */
  const renderReply = (text) => (
    <SshCommandCards
      text={text}
      terminalReady={!!activeId}
      sendToTerminal={(cmd) => {
        sendRef.current?.(activeRef.current, `${cmd}\n`);
        termsRef.current[activeRef.current]?.term?.focus?.();
      }}
      onAskImpact={(cmd) => setAiInput(
        '先别执行。分析这条命令会改动什么、有什么风险、如何回退：\n```bash\n'
        + cmd + '\n```')}
    />
  );

  const sendAi = async () => {
    const prompt = aiInput.trim();
    if (!prompt || aiBusy) return;
    const id = ++conversation.current;
    // 条数与后端 SSH_HISTORY_MAX 对齐，长会话由上下文预算决定压缩（见设置 → AI 设置）
    const history = chat.filter((m) => !m.error).slice(-60)
      .map((m) => ({ role: m.role, content: m.content }));
    setAiInput('');
    setAiLogOpen(true);
    aiStickRef.current = true;      // 主动提问后重新贴底跟滚
    setAiBusy(true);
    setChat((prev) => [...prev,
      { role: 'user', content: prompt },
      { role: 'assistant', content: '', streaming: true }]);
    // 存档与主窗共用一份：首条消息会建会话拿回 session_id；终态才落库（中间态不落）
    let sid = await saveAiMsg(chatSid, { role: 'user', content: prompt });
    if (id !== conversation.current) return;
    setChatSid(sid);
    try {
      const d = await api('POST', '/api/ssh/ai', {
        prompt,
        history,
        session_id: activeId || '',
        chat_session: sid || '',
        host_key: activeSess?.host_key || '',
        include_screen: aiCtx && !!activeId,
      });
      let finalText = '';
      let finalErr = false;
      while (id === conversation.current) {
        const r = await api('GET', `/api/ssh/ai/result?job_id=${encodeURIComponent(d.job_id)}`);
        if (id !== conversation.current) return;
        setChat((prev) => prev.map((m, i) => (
          i === prev.length - 1 && m.role === 'assistant'
            ? { ...m, content: r.text || m.content }
            : m)));
        if (r.done) {
          finalText = r.error ? `AI 出错：${r.error}` : (r.text || '');
          finalErr = !!r.error;
          setChat((prev) => prev.map((m, i) => (
            i === prev.length - 1
              ? (r.error
                ? { ...m, error: true, streaming: false, content: `AI 出错：${r.error}` }
                : { ...m, streaming: false })
              : m)));
          break;
        }
        await new Promise((res) => setTimeout(res, 250));   // 250ms 轮询，流式跟手
      }
      if (finalText.trim() || finalErr) {
        sid = await saveAiMsg(sid, { role: 'assistant', content: finalText, error: finalErr });
        if (id === conversation.current) setChatSid(sid);
      }
    } catch (e) {
      if (id !== conversation.current) return;
      const text = e.message || 'AI 调用失败';
      setChat((prev) => prev.map((m, i) => (
        i === prev.length - 1
          ? { role: 'assistant', error: true, content: text }
          : m)));
      sid = await saveAiMsg(sid, { role: 'assistant', content: text, error: true });
      if (id === conversation.current) setChatSid(sid);
    } finally {
      if (id === conversation.current) setAiBusy(false);
    }
  };

  /* 回答进来自动贴底——但**只在用户本来就贴着底**时跟（否则往上翻看历史会被一直拽回去） */
  const onAiScroll = () => {
    const el = aiLogRef.current;
    if (el) aiStickRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24;
  };
  useEffect(() => {
    const el = aiLogRef.current;
    if (el && aiStickRef.current) el.scrollTop = el.scrollHeight;
  }, [chat, aiLogOpen]);

  /* 快捷键：工具条上的操作都有键盘入口。用 ref 存最新回调，订阅只挂一次。
     Ctrl+Shift+C/V（避开终端的 Ctrl+C = SIGINT）、Ctrl +/- 调字号。 */
  const actRef = useRef({});
  actRef.current = { copySel, pasteToTerm, setFont, fontSize };
  useEffect(() => {
    const onKey = (e) => {
      if (e.defaultPrevented || e.isComposing || e.target.closest?.('.sshq-ai,.ant-select')) return;
      if (!(e.ctrlKey || e.metaKey)) return;
      const k = e.key.toLowerCase();
      const act = actRef.current;
      if (e.shiftKey && k === 'c') { e.preventDefault(); act.copySel?.(); return; }
      if (e.shiftKey && k === 'v') { e.preventDefault(); act.pasteToTerm?.(); return; }
      if (e.shiftKey) return;
      if (k === '=' || k === '+') { e.preventDefault(); act.setFont?.(act.fontSize + 1); return; }
      if (k === '-' || k === '_') { e.preventDefault(); act.setFont?.(act.fontSize - 1); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  return (
    <div ref={boxRef} className="sshq">
      <div className="sshq-bar" onMouseDown={event => startPopupWindowDrag('ssh', event)}>
        <strong className="sshq-title"><CodeOutlined /> SSH</strong>
        <span className={`dot${activeSess ? ' on' : ''}`} />
        <Select
          disabled={!!connecting}
          className="sshq-pick"
          aria-label="选择会话或主机"
          showSearch
          filterOption={(text, option) => [option.label, option.host?.host, option.host?.username]
            .some(value => value?.toLowerCase().includes(text.toLowerCase()))}
          size="small"
          placeholder={connecting ? '连接中…' : '选择会话或主机'}
          value={activeId ? `s:${activeId}` : undefined}
          options={[...sessOptions, ...hostOptions]}
          onChange={onPick}
          notFoundContent="没有匹配的会话或可连接主机"
          popupMatchSelectWidth={false}
        />
        <span className="sshq-grip" title="按住拖动窗口" />
        <div className="sshq-actions">
          <Dropdown
            trigger={['click']}
            placement="bottomLeft"
            onOpenChange={(open) => { if (open) loadSnips(); }}
            menu={{ items: snip.items, onClick: runSnip }}
          >
            {/* 触发键用原生 title 而非 antd Tooltip：Tooltip 是 forwardRef 组件，
                rc-trigger 会把它当触发节点（拿到的是 imperative handle 不是 DOM），
                两层弹层嵌套会让下拉定位失效 */}
            <Button size="small" type="text" icon={<ThunderboltOutlined />} title="常用命令" />
          </Dropdown>
          <Tooltip title={`减小字号（当前 ${fontSize}）`}>
            <Button className="sshq-abtn" size="small" type="text"
              onClick={() => setFont(fontSize - 1)}>A−</Button>
          </Tooltip>
          <Tooltip title={`放大字号（当前 ${fontSize}）`}>
            <Button className="sshq-abtn" size="small" type="text"
              onClick={() => setFont(fontSize + 1)}>A+</Button>
          </Tooltip>
          <Tooltip title="清屏（只清本地显示，不动 shell）">
            <Button size="small" type="text" icon={<ClearOutlined />} onClick={clearTerm} />
          </Tooltip>
          <Tooltip title="复制选中文字">
            <Button size="small" type="text" icon={<CopyOutlined />} onClick={copySel} />
          </Tooltip>
          <Tooltip title="粘贴剪贴板内容到当前会话">
            <Button size="small" type="text" icon={<SnippetsOutlined />} onClick={pasteToTerm} />
          </Tooltip>
          <Tooltip title={aiOpen ? '收起 AI 运维助手' : 'AI 运维助手（问一句，命令可一键发到终端）'}>
            <Button size="small" type="text" aria-label="AI 运维助手" aria-pressed={aiOpen} className={aiOpen ? 'on' : ''}
              icon={<RobotOutlined />} onClick={() => setAiOpen((v) => !v)} />
          </Tooltip>

          <Tooltip title="刷新会话与主机">
            <Button size="small" type="text" icon={<ReloadOutlined />}
              aria-label="刷新会话与主机" onClick={refresh} />
          </Tooltip>
          {activeSess && (
            <Tooltip title={`断开 ${activeSess.label}`}>
              <Button size="small" type="text" danger icon={<LinkOutlined />}
                onClick={async () => {
                  try {
                    await api('POST', '/api/ssh/close', { session_id: activeId });
                    dropSession(activeId);
                  } catch (error) { message.error(error.message || '断开会话失败'); }
                }} />
            </Tooltip>
          )}
          <Tooltip title="在主窗口打开完整 SSH 工作台">
            <Button size="small" type="text" icon={<ApiOutlined />}
              aria-label="打开 SSH 工作台" onClick={openWorkbench} />
          </Tooltip>
        </div>
        <Tooltip title="隐藏窗口，保留会话">
          <Button size="small" type="text" icon={<CloseOutlined />} aria-label="隐藏终端窗口" onClick={closeWin} />
        </Tooltip>
      </div>

      <div className="sshq-term">
        {sessions.map((s) => (
          <div key={s.id} className={`sshq-term-box${activeId === s.id ? ' active' : ''}`}>
            <SshTerm
              sid={s.id} active={activeId === s.id}
              onReady={onTermReady} onDispose={onTermDispose}
              sendRef={sendRef} resizeRef={resizeRef} fontRef={fontRef} />
          </div>
        ))}
        {!activeSess && (
          <div className="sshq-empty">
            <div className="sshq-welcome">
              <CodeOutlined className="sshq-hero" />
              <strong>{connecting ? '正在连接主机…' : '快捷终端'}</strong>
              {needAuth ? '请先在主窗口登录'
                : sessions.length ? '在上方选择会话继续操作'
                : hostOptions.length ? '选择主机快速连接，也可以在上方搜索'
                  : hosts.length ? '当前主机需要在 SSH 工作台验证身份' : '在 SSH 工作台添加主机后即可快速连接'}
              {!needAuth && hostOptions.slice(0, 4).map(({ host }) => (
                <button type="button" key={host.id} className="sshq-host" disabled={!!connecting}
                  onClick={() => doConnect(host)}>
                  <span>{host.name || host.host}</span>
                  <small>{host.username ? host.username + '@' : ''}{host.host}</small>
                  <RightOutlined />
                </button>
              ))}
              <Button type="link" onClick={openWorkbench}>打开 SSH 工作台</Button>
            </div>
          </div>
        )}
      </div>

      {/* AI 运维助手：终端**下方**一条，默认关（关了整窗给终端）；开着时回答区最多 1/3 窗高、
          可单独收起，输入行恒定一行。回答里的 bash 命令可一键发到当前会话。 */}
      {aiOpen && (
        <div className="sshq-ai">
          {aiLogOpen && chat.length > 0 && (
            <div className="sshq-ai-log" ref={aiLogRef} onScroll={onAiScroll}>
              {chat.map((m, i) => (
                m.role === 'user' ? (
                  <div key={i} className="sshq-ai-q">{m.content}</div>
                ) : (
                  <div key={i} className={`sshq-ai-a${m.error ? ' err' : ''}`}>
                    {m.content ? renderReply(m.content) : null}
                    {m.streaming && <span className="sshq-ai-dots">思考中…</span>}
                  </div>
                )
              ))}
            </div>
          )}
          <div className="sshq-ai-row">
            <RobotOutlined className="sshq-ai-mark" title="AI 运维助手" />
            <Input
              className="sshq-ai-input"
              size="small"
              value={aiInput}
              placeholder={activeId ? '问 AI：这台机器怎么了…（Enter 发送）' : '先连接一台主机'}
              onChange={(e) => setAiInput(e.target.value)}
              onPressEnter={event => { if (!isComposing(event) && !event.repeat) sendAi(); }}
              disabled={aiBusy}
            />
            <Tooltip title={activeId
              ? '把当前终端最近输出一起发给 AI（排查更准）'
              : '先连接一台主机才能附带终端输出'}>
              <button
                type="button"
                className={`sshq-ai-ctx${aiCtx && activeId ? ' on' : ''}`}
                disabled={!activeId}
                onClick={() => setAiCtx((v) => !v)}
              >
                附终端输出
              </button>
            </Tooltip>
            {chat.length > 0 && (
              <>
                <Tooltip title={aiLogOpen ? '收起回答（终端多一截）' : '展开回答'}>
                  <Button size="small" type="text"
                    icon={aiLogOpen ? <DownOutlined /> : <UpOutlined />}
                    onClick={() => setAiLogOpen((v) => !v)} />
                </Tooltip>
                <Tooltip title="新对话（当前这段留在主窗历史里）">
                  <Button size="small" type="text" icon={<PlusOutlined />}
                    disabled={aiBusy} onClick={() => { conversation.current++; setChat([]); setChatSid(null); setAiInput(''); }} />
                </Tooltip>
              </>
            )}
            <Button size="small" type="primary" loading={aiBusy}
              disabled={!aiInput.trim()} onClick={sendAi}>发送</Button>
          </div>
        </div>
      )}
    </div>
  );
}

/* xterm 终端视图：与主窗口同款生命周期（挂载创建一次，卸载销毁）。
   fontRef 是稳定 ref，只用来在创建时读当前字号——不进每次改字号的路径
   （改字号对已存在的 term 生效，不重建实例） */
function SshTerm({ sid, active, onReady, onDispose, sendRef, resizeRef, fontRef }) {
  const boxRef = useRef(null);
  const termRef = useRef(null);
  useEffect(() => {
    let disposed = false;
    let term;
    let fit;
    let ro;
    let unwatchTheme;
    let unbindCtx;
    (async () => {
      const [{ Terminal }, { FitAddon }] = await Promise.all([
        import('@xterm/xterm'), import('@xterm/addon-fit'),
      ]);
      await import('@xterm/xterm/css/xterm.css');
      if (disposed || !boxRef.current) return;
      // 配色与字号都取「当前值」，创建后由 watchTermTheme 跟随主题刷新
      //（xterm 的颜色是创建时写进实例的，切主题不会自己重绘）
      term = new Terminal({
        fontFamily: 'ui-monospace, Consolas, "Courier New", monospace',
        fontSize: fontRef?.current ?? FONT_DEF, cursorBlink: true, scrollback: 3000,
        theme: termTheme(getStoredTheme()),
      });
      termRef.current = term;
      fit = new FitAddon();
      term.loadAddon(fit);
      term.open(boxRef.current);
      try { fit.fit(); } catch { /* ignore */ }
      term.onData((data) => sendRef.current?.(sid, data));
      term.onResize(({ cols, rows }) => resizeRef.current?.(sid, cols, rows));
      onReady(sid, term, fit);
      if (boxRef.current.offsetWidth && !document.activeElement?.closest('input,textarea')) term.focus();
      unwatchTheme = watchTermTheme(() => [term]);
      ro = new ResizeObserver(() => { try { fit.fit(); } catch { /* ignore */ } });
      ro.observe(boxRef.current);
      unbindCtx = bindTermContextMenu(boxRef.current, () => termRef.current);
    })();
    return () => {
      disposed = true;
      unbindCtx?.();
      unwatchTheme?.();
      ro?.disconnect();
      termRef.current = null;
      try { term?.dispose(); } catch { /* ignore */ }
      onDispose(sid);
    };
  }, [sid, onReady, onDispose, sendRef, resizeRef, fontRef]);

  useEffect(() => {
    if (!active) return;
    const frame = requestAnimationFrame(() => termRef.current?.focus());
    return () => cancelAnimationFrame(frame);
  }, [active]);

  return (
    <div ref={boxRef}
      className={`sshq-xterm${active ? ' active' : ''}`}
      style={{ display: active ? 'block' : 'none', height: '100%' }} />
  );
}
