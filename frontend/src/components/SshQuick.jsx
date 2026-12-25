import { belongsToHost, sendInput } from '../features/ssh/session.js';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Dropdown, Input, Select, Tooltip } from 'antd';
import {
  ApiOutlined, ClearOutlined, CloseOutlined, CodeOutlined, CopyOutlined,
  DownOutlined, FolderOpenOutlined, LinkOutlined, PlusOutlined, ReloadOutlined,
  RightOutlined, RobotOutlined, SearchOutlined, SnippetsOutlined, StopOutlined,
  ThunderboltOutlined, UpOutlined,
} from '@ant-design/icons';
import { isComposing, startPopupWindowDrag } from '../lib/popupWindow.js';
import { api } from '../lib/api.js';
import { BUILTIN_SNIPS } from '../features/ssh/sshSnips.js';
import TermStreamSanitizer from '../features/ssh/ssh-sanitizer.js';
import { getStoredTheme } from '../lib/util.js';
import { termTheme, watchTermTheme } from '../features/ssh/sshTermTheme.js';
import { bindTermContextMenu } from '../features/ssh/termCopy.js';
import { parseDisk, parseFrac } from '../features/ssh/sysMetrics.jsx';
import { nativePaths, stageDroppedItems } from '../features/ssh/dropStage.js';
import TerminalSearchBar from '../features/ssh/TerminalSearchBar.jsx';
import SshQuickSftp from '../features/ssh/SshQuickSftp.jsx';
import SshCommandCards from './SshCommandCards.jsx';
import AiModelControl from './AiModelControl.jsx';
import AiContextPicker from './AiContextPicker.jsx';
import PromptSnippetPicker from './PromptSnippetPicker.jsx';

function closeWin() {
  if (window.pywebview?.api?.close_ssh_quick) window.pywebview.api.close_ssh_quick();
  else window.close();
}

const FONT_KEY = 'vigil_sshq_font';
const FONT_MIN = 11;
const FONT_MAX = 18;
const FONT_DEF = 13;

const AI_QUICK_PROMPTS = [
  { label: '分析报错', prompt: '请根据当前终端最近的输出，分析报错原因并给出排查和修复命令。' },
  { label: '查 CPU / 内存', prompt: '给我一条安全只读命令，查看当前占用 CPU 和内存最高的前 10 个进程。' },
  { label: '查端口服务', prompt: '给我一条安全只读命令，查看当前监听的 TCP/UDP 端口及对应进程。' },
  { label: '查磁盘空间', prompt: '给我一条安全只读命令，检查磁盘挂载点使用率和占用最大的目录。' },
];

function readFontSize() {
  try {
    const n = Number.parseFloat(localStorage.getItem(FONT_KEY));
    if (Number.isFinite(n)) return Math.round(Math.min(FONT_MAX, Math.max(FONT_MIN, n)));
  } catch { /* 存储不可用就用默认值 */ }
  return FONT_DEF;
}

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

function shellQuote(path) {
  return `'${String(path || '').replace(/'/g, "'\\''")}'`;
}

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
    label: '常用命令',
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
      : [{ key: 'g-mine-empty', disabled: true, label: '还没有保存的命令，可在主窗口 SSH 页添加' }],
  }];
  return { items, cmds };
}

function metricLevel(pct) {
  const n = Number(pct);
  if (!Number.isFinite(n)) return '';
  if (n >= 85) return 'hot';
  if (n >= 65) return 'warm';
  return 'cool';
}

/* SSH 快捷终端小窗：多会话标签 + 终端搜索 + 侧滑 SFTP + 拖拽上传 + AI 运维助手 + 实时遥测状态条 */
export default function SshQuick() {
  const { message, modal } = AntApp.useApp();
  const [hosts, setHosts] = useState([]);
  const [sessions, setSessions] = useState([]);
  const [activeId, setActiveId] = useState('');
  const [connecting, setConnecting] = useState('');
  const [needAuth, setNeedAuth] = useState(false);
  const [mySnips, setMySnips] = useState([]);
  const [fontSize, setFontSize] = useState(readFontSize);
  const [searchOpen, setSearchOpen] = useState(false);
  const [sftpOpen, setSftpOpen] = useState(false);
  const [termDragOver, setTermDragOver] = useState(false);
  const [hostInfo, setHostInfo] = useState(null);
  const [hostStats, setHostStats] = useState(null);
  const [infoLoading, setInfoLoading] = useState(false);
  const boxRef = useRef(null);

  const termsRef = useRef({});
  const sinceRef = useRef({});
  const activeRef = useRef('');
  const sessionsRef = useRef([]);
  const sendRef = useRef(null);
  const resizeRef = useRef(null);
  const pendingRef = useRef({});
  const fontRef = useRef(fontSize);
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
    setActiveId((cur) => (cur === sid ? (sessionsRef.current[0]?.id || '') : cur));
  }, []);

  /* 单会话长轮询 */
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
          const d = await api(
            'GET',
            `/api/ssh/output?session_id=${encodeURIComponent(sid)}&since=${sinceRef.current[sid] ?? 0}&wait=6`,
          );
          if (stop) break;
          if (!termsRef.current[sid]) continue;
          if (d.closed) {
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

  const sendToSession = useCallback((sid, data) => sendInput(
    pendingRef.current, sid, data, { api, dropSession, message, modal },
  ), [dropSession, message, modal]);

  sendRef.current = sendToSession;
  resizeRef.current = (sid, cols, rows) => {
    api('POST', '/api/ssh/resize', { session_id: sid, cols, rows }).catch(() => {});
  };

  const onTermReady = useCallback((sid, term, fit) => {
    termsRef.current[sid] = { term, fit };
    applyFontSize([{ term, fit }], fontRef.current);
  }, []);
  const onTermDispose = useCallback((sid) => {
    delete termsRef.current[sid];
  }, []);

  const loadSnips = useCallback(async () => {
    try {
      const d = await api('GET', '/api/ssh/snips');
      setMySnips(d.snips || []);
    } catch { /* 静默降级到内置命令 */ }
  }, []);

  const loadSessions = useCallback(async () => {
    try {
      const d = await api('GET', '/api/ssh/sessions');
      const live = (d.sessions || []).filter((s) => !s.closed);
      sessionsRef.current = live;
      setSessions(live);
      setActiveId((cur) => (live.some((s) => s.id === cur) ? cur : (live[0]?.id || '')));
      return live;
    } catch { return []; }
  }, []);

  const doConnect = useCallback(async (host) => {
    setConnecting(host.id);
    try {
      const d = await api('POST', '/api/ssh/connect', { host_id: host.id });
      sinceRef.current[d.id] = 0;
      await loadSessions();
      setActiveId(d.id);
      message.success(`已连接 ${d.label}`);
    } catch (e) {
      message.error(e.message || '连接失败', 4);
    } finally {
      setConnecting('');
    }
  }, [loadSessions, message]);

  const disconnectSession = useCallback(async (sid, label) => {
    try {
      await api('POST', '/api/ssh/close', { session_id: sid });
      dropSession(sid);
      if (label) message.info(`已断开 ${label}`);
    } catch (error) {
      message.error(error.message || '断开会话失败');
    }
  }, [dropSession, message]);

  /* 实时拉取当前主机遥测（CPU / 内存 / 磁盘 / 延迟），失败静默不打扰终端 */
  const fetchTelemetry = useCallback(async (sid, force = false) => {
    if (!sid) return;
    if (force) setInfoLoading(true);
    try {
      const [infoRes, statsRes] = await Promise.all([
        api('GET', `/api/ssh/info?session_id=${encodeURIComponent(sid)}${force ? '&force=1' : ''}`).catch(() => null),
        api('GET', `/api/ssh/stats?session_id=${encodeURIComponent(sid)}`).catch(() => null),
      ]);
      if (activeRef.current !== sid) return;
      if (infoRes?.ok) setHostInfo(infoRes);
      if (statsRes?.ok) setHostStats(statsRes);
    } finally {
      if (force) setInfoLoading(false);
    }
  }, []);

  useEffect(() => {
    setHostInfo(null);
    setHostStats(null);
    setSearchOpen(false);
    if (!activeId) return undefined;
    const sid = activeId;
    const t0 = setTimeout(() => fetchTelemetry(sid, false), 600);
    const iv = setInterval(() => {
      if (!document.hidden && activeRef.current === sid) fetchTelemetry(sid, false);
    }, 25000);
    return () => { clearTimeout(t0); clearInterval(iv); };
  }, [activeId, fetchTelemetry]);

  useEffect(() => {
    (async () => {
      try {
        const s = await api('GET', '/api/session');
        if (s.auth_required && !s.authed) { setNeedAuth(true); return; }
      } catch { /* 无鉴权端点异常按未设密码处理 */ }
      try {
        const d = await api('GET', '/api/ssh/hosts');
        const list = d.hosts || [];
        setHosts(list);
        const live = await loadSessions();
        if (live.length) return;
        const last = [...list]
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

  useEffect(() => { loadSnips(); }, [loadSnips]);

  useEffect(() => {
    if (!activeId) return;
    const frame = requestAnimationFrame(() => termsRef.current[activeId]?.fit.fit());
    return () => cancelAnimationFrame(frame);
  }, [activeId, sftpOpen]);

  const refresh = useCallback(async () => {
    try {
      const d = await api('GET', '/api/ssh/hosts');
      setHosts(d.hosts || []);
      setNeedAuth(false);
      await Promise.all([loadSessions(), loadSnips()]);
      if (activeRef.current) fetchTelemetry(activeRef.current, true);
    } catch (e) {
      message.error(e.message || '无法刷新主机列表');
    }
  }, [fetchTelemetry, loadSessions, loadSnips, message]);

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

  /* 拖放文件直接上传至远端当前用户目录 */
  const handleTerminalDrop = async (e) => {
    e.preventDefault();
    setTermDragOver(false);
    const sid = activeRef.current;
    if (!sid) {
      message.warning('先连接一台主机再拖入上传');
      return;
    }
    const direct = nativePaths(e.dataTransfer);
    const key = 'sshq-drop-up';
    message.loading({ key, content: '正在准备上传文件…', duration: 0 });
    try {
      let paths = direct;
      if (!paths.length) {
        const staged = await stageDroppedItems(e.dataTransfer);
        paths = staged.paths;
      }
      if (!paths.length) {
        message.destroy(key);
        return;
      }
      const d = await api('POST', '/api/ssh/sftp/upload', {
        session_id: sid,
        paths,
        remote_dir: '.',
        mode: 'overwrite',
      });
      if (!d.job_id) {
        message.success({ key, content: `已上传 ${paths.length} 项到远端主目录` });
        return;
      }
      for (let i = 0; i < 300; i += 1) {
        await new Promise((r) => setTimeout(r, 450));
        const st = await api('GET', `/api/ssh/sftp/upload/status?job_id=${encodeURIComponent(d.job_id)}`);
        if (st.status !== 'running') {
          if (st.status === 'done') {
            message.success({ key, content: `上传完成（${st.done_files || paths.length} 项 → 远端主目录）` });
          } else {
            message.error({ key, content: st.error || '上传失败' });
          }
          return;
        }
      }
      message.info({ key, content: '后台仍在继续上传，可在主窗口 SSH 页查看进度' });
    } catch (err) {
      message.error({ key, content: err.message || '文件上传失败' });
    }
  };

  const sessOptions = sessions.map((s) => ({
    value: `s:${s.id}`, label: `● ${s.label}`, live: true, sid: s.id,
  }));
  const connectableHosts = hosts.filter((h) => !(h.auth_type === 'password' && !h.has_password));
  const hostOptions = connectableHosts
    .filter((h) => !sessions.some((s) => belongsToHost(s, h)))
    .map((h) => ({
      value: `h:${h.id}`, label: `＋ ${h.name || h.host}`, host: h,
    }));

  const onPick = (v) => {
    if (!v) return;
    if (v.startsWith('s:')) { setActiveId(v.slice(2)); return; }
    if (v.startsWith('h:')) {
      const host = hosts.find((h) => `h:${h.id}` === v);
      if (host) doConnect(host);
    }
  };

  const activeSess = sessions.find((s) => s.id === activeId);
  const snip = snipMenu(mySnips);

  const runSnip = ({ key }) => {
    const cmd = snip.cmds[key];
    if (!cmd) return;
    if (!activeRef.current) { message.warning('先连接一台主机'); return; }
    sendRef.current?.(activeRef.current, `${cmd}\n`);
    termsRef.current[activeRef.current]?.term?.focus?.();
  };

  const clearTerm = () => {
    const t = termsRef.current[activeRef.current];
    if (!t?.term) { message.warning('先连接一台主机'); return; }
    try { t.term.clear(); } catch { /* ignore */ }
  };

  const copySel = async () => {
    const sel = termsRef.current[activeRef.current]?.term?.getSelection?.() || '';
    if (!sel) { message.warning('先选中终端里的文字'); return; }
    try {
      await navigator.clipboard.writeText(sel);
      message.success('已复制');
    } catch { message.warning('写剪贴板被系统拒绝，请用 Ctrl+Shift+C'); }
  };

  const pasteToTerm = async () => {
    if (!activeRef.current) { message.warning('先连接一台主机'); return; }
    let text = '';
    try { text = await navigator.clipboard.readText(); }
    catch { message.warning('系统不允许读取剪贴板，请用 Ctrl+Shift+V'); return; }
    if (!text) { message.warning('剪贴板里没有文字'); return; }
    sendRef.current?.(activeRef.current, text);
    termsRef.current[activeRef.current]?.term?.focus?.();
  };

  const setFont = (n) => {
    const next = Math.round(Math.min(FONT_MAX, Math.max(FONT_MIN, n)));
    setFontSize(next);
    applyFontSize(Object.values(termsRef.current), next);
    try { localStorage.setItem(FONT_KEY, String(next)); } catch { /* ignore */ }
  };

  /* ── AI 运维助手（增强：模型切换 / @引用 / 模板 / 一键诊断 / 停止生成） ── */
  const [aiOpen, setAiOpen] = useState(false);
  const [aiLogOpen, setAiLogOpen] = useState(true);
  const [aiCtx, setAiCtx] = useState(true);
  const [chat, setChat] = useState([]);
  const [aiInput, setAiInput] = useState('');
  const [aiBusy, setAiBusy] = useState(false);
  const [chatSid, setChatSid] = useState(null);
  const aiJobIdRef = useRef('');
  const conversation = useRef(0);
  const aiLogRef = useRef(null);
  const aiStickRef = useRef(true);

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

  useEffect(() => {
    setChat([]);
    setChatSid(null);
    setAiInput('');
    setAiBusy(false);
    aiJobIdRef.current = '';
    return () => { conversation.current++; };
  }, [activeId]);

  useEffect(() => {
    if (!aiOpen || aiBusy) return undefined;
    const id = conversation.current;
    const hostKey = activeSess?.host_key || '';
    if (!hostKey) return undefined;
    let alive = true;
    (async () => {
      try {
        const d = await api('GET', `/api/ssh/ai/sessions?host=${encodeURIComponent(hostKey)}`);
        const first = (d.sessions || [])[0];
        if (!first) {
          if (alive && id === conversation.current) { setChat([]); setChatSid(null); }
          return;
        }
        const m = await api('GET', `/api/ssh/ai/session/messages?session_id=${first.id}`);
        if (!alive || id !== conversation.current) return;
        setChat((m.messages || []).map((x) => ({
          role: x.role, content: x.content, error: !!x.error, streaming: false,
        })));
        setChatSid(first.id);
        aiStickRef.current = true;
      } catch { /* 存档接口不可用时照样能问 */ }
    })();
    return () => { alive = false; };
  }, [aiOpen, activeId, activeSess?.host_key]);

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
        + cmd + '\n```',
      )}
    />
  );

  const stopAi = async () => {
    const jid = aiJobIdRef.current;
    if (!jid) return;
    try {
      await api('POST', '/api/ssh/ai/stop', { job_id: jid });
    } catch { /* 忽略停止失败 */ }
  };

  const sendAi = async (overridePrompt = null) => {
    const prompt = String(overridePrompt !== null ? overridePrompt : aiInput).trim();
    if (!prompt || aiBusy) return;
    const id = ++conversation.current;
    const history = chat.filter((m) => !m.error).slice(-60)
      .map((m) => ({ role: m.role, content: m.content }));
    if (overridePrompt === null) setAiInput('');
    setAiLogOpen(true);
    aiStickRef.current = true;
    setAiBusy(true);
    setChat((prev) => [...prev,
      { role: 'user', content: prompt },
      { role: 'assistant', content: '', streaming: true }]);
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
      aiJobIdRef.current = d.job_id || '';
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
        await new Promise((res) => setTimeout(res, 250));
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
      aiJobIdRef.current = '';
      if (id === conversation.current) setAiBusy(false);
    }
  };

  const onAiScroll = () => {
    const el = aiLogRef.current;
    if (el) aiStickRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24;
  };
  useEffect(() => {
    const el = aiLogRef.current;
    if (el && aiStickRef.current) el.scrollTop = el.scrollHeight;
  }, [chat, aiLogOpen]);

  /* 快捷键：Ctrl+Shift+F 搜索 / Ctrl+Shift+C/V 复制粘贴 / Ctrl +/- 调字号 / Ctrl+1..9 切标签 */
  const actRef = useRef({});
  actRef.current = { copySel, pasteToTerm, setFont, fontSize, sessions, activeId };
  useEffect(() => {
    const onKey = (e) => {
      if (e.defaultPrevented || e.isComposing || e.target.closest?.('.sshq-ai,.sshq-sftp,.ant-select')) return;
      if (!(e.ctrlKey || e.metaKey)) return;
      const k = e.key.toLowerCase();
      const act = actRef.current;
      if (e.shiftKey && k === 'f') {
        e.preventDefault();
        if (act.activeId) setSearchOpen((v) => !v);
        return;
      }
      if (e.shiftKey && k === 'c') { e.preventDefault(); act.copySel?.(); return; }
      if (e.shiftKey && k === 'v') { e.preventDefault(); act.pasteToTerm?.(); return; }
      if (e.shiftKey) return;
      if (/^[1-9]$/.test(k)) {
        const target = act.sessions[Number(k) - 1];
        if (target) { e.preventDefault(); setActiveId(target.id); }
        return;
      }
      if (k === '=' || k === '+') { e.preventDefault(); act.setFont?.(act.fontSize + 1); return; }
      if (k === '-' || k === '_') { e.preventDefault(); act.setFont?.(act.fontSize - 1); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  /* 解析实时遥测数据 */
  const cpuPct = hostInfo?.cpu !== '' && hostInfo?.cpu != null ? Math.round(Number(hostInfo.cpu)) : null;
  const memParsed = hostInfo?.mem ? parseFrac(hostInfo.mem) : null;
  const diskParsed = hostInfo?.disk ? parseDisk(hostInfo.disk) : null;
  const latestLat = hostStats?.latency?.length ? hostStats.latency[hostStats.latency.length - 1] : null;
  const osShort = String(hostInfo?.os || '').replace(/\s+LTS.*/i, '').slice(0, 22);
  const telemetryTip = hostInfo
    ? [
      hostInfo.hostname && `主机：${hostInfo.hostname}`,
      hostInfo.os && `系统：${hostInfo.os}`,
      hostInfo.kernel && `内核：${hostInfo.kernel}`,
      hostInfo.uptime && `运行：${hostInfo.uptime}`,
      hostInfo.load && `负载：${hostInfo.load}`,
      '点击刷新实时指标',
    ].filter(Boolean).join('\n')
    : '点击采集主机指标';

  const newHostMenu = {
    items: connectableHosts.length
      ? connectableHosts.map((h) => ({
        key: h.id,
        label: (
          <span className="sshq-host-opt">
            <span>{h.name || h.host}</span>
            <small>{h.username ? `${h.username}@` : ''}{h.host}</small>
          </span>
        ),
      }))
      : [{ key: 'empty', disabled: true, label: '没有可直接连接的主机' }],
    onClick: ({ key }) => {
      const host = hosts.find((h) => h.id === key);
      if (host) doConnect(host);
    },
  };

  return (
    <div ref={boxRef} className="sshq">
      <div className="sshq-bar" onMouseDown={(event) => startPopupWindowDrag('ssh', event)}>
        <strong className="sshq-title"><CodeOutlined /> SSH</strong>

        {sessions.length > 0 ? (
          <div className="sshq-tabs" role="tablist" aria-label="SSH 活动会话">
            {sessions.map((s, idx) => {
              const on = s.id === activeId;
              return (
                <div
                  key={s.id}
                  role="button"
                  tabIndex={0}
                  className={`sshq-tab${on ? ' on' : ''}`}
                  title={`${s.label}（Ctrl+${idx + 1} 切换）`}
                  onClick={() => setActiveId(s.id)}
                  onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') setActiveId(s.id); }}
                >
                  <span className={`dot${on ? ' on' : ''}`} />
                  <span className="sshq-tab-label">{s.label}</span>
                  <button
                    type="button"
                    className="sshq-tab-x"
                    title={`断开 ${s.label}`}
                    aria-label={`断开 ${s.label}`}
                    onClick={(ev) => { ev.stopPropagation(); disconnectSession(s.id, s.label); }}
                  >
                    <CloseOutlined />
                  </button>
                </div>
              );
            })}
            <Dropdown trigger={['click']} menu={newHostMenu} disabled={!!connecting}>
              <button
                type="button"
                className="sshq-tab-add"
                title="新建连接到其他主机"
                aria-label="新建连接"
              >
                <PlusOutlined />
              </button>
            </Dropdown>
          </div>
        ) : (
          <>
            <span className="dot" />
            <Select
              disabled={!!connecting}
              className="sshq-pick"
              aria-label="选择会话或主机"
              showSearch
              filterOption={(text, option) => [option.label, option.host?.host, option.host?.username]
                .some((value) => value?.toLowerCase().includes(text.toLowerCase()))}
              size="small"
              placeholder={connecting ? '连接中…' : '选择主机快速连接…'}
              value={undefined}
              options={[...sessOptions, ...hostOptions]}
              onChange={onPick}
              notFoundContent="没有可连接的主机"
              popupMatchSelectWidth={false}
            />
          </>
        )}

        <span className="sshq-grip" title="按住拖动窗口" />

        <div className="sshq-actions">
          <Dropdown
            trigger={['click']}
            placement="bottomLeft"
            onOpenChange={(open) => { if (open) loadSnips(); }}
            menu={{ items: snip.items, onClick: runSnip }}
          >
            <Button size="small" type="text" icon={<ThunderboltOutlined />} title="常用命令" />
          </Dropdown>
          <Tooltip title="在终端输出中搜索（Ctrl+Shift+F）">
            <Button
              size="small"
              type="text"
              icon={<SearchOutlined />}
              className={searchOpen ? 'on' : ''}
              disabled={!activeSess}
              aria-label="搜索终端输出"
              onClick={() => setSearchOpen((v) => !v)}
            />
          </Tooltip>
          <Tooltip title={sftpOpen ? '收起 SFTP 文件栏' : '快捷 SFTP 文件浏览与上传'}>
            <Button
              size="small"
              type="text"
              icon={<FolderOpenOutlined />}
              className={sftpOpen ? 'on' : ''}
              disabled={!activeSess}
              aria-label="SFTP 文件"
              onClick={() => setSftpOpen((v) => !v)}
            />
          </Tooltip>

          <span className="sshq-div" aria-hidden="true" />

          <Tooltip title={`减小字号（当前 ${fontSize}px）`}>
            <Button className="sshq-abtn" size="small" type="text"
              onClick={() => setFont(fontSize - 1)}>A−</Button>
          </Tooltip>
          <Tooltip title={`放大字号（当前 ${fontSize}px）`}>
            <Button className="sshq-abtn" size="small" type="text"
              onClick={() => setFont(fontSize + 1)}>A+</Button>
          </Tooltip>
          <Tooltip title="清屏（只清本地显示，不动 shell）">
            <Button size="small" type="text" icon={<ClearOutlined />} onClick={clearTerm} />
          </Tooltip>
          <Tooltip title="复制选中文字（Ctrl+Shift+C）">
            <Button size="small" type="text" icon={<CopyOutlined />} onClick={copySel} />
          </Tooltip>
          <Tooltip title="粘贴剪贴板内容到终端（Ctrl+Shift+V）">
            <Button size="small" type="text" icon={<SnippetsOutlined />} onClick={pasteToTerm} />
          </Tooltip>

          <span className="sshq-div" aria-hidden="true" />

          <Tooltip title={aiOpen ? '收起 AI 运维助手' : 'AI 运维助手（一键排查报错与生成命令）'}>
            <Button
              size="small"
              type="text"
              aria-label="AI 运维助手"
              aria-pressed={aiOpen}
              className={aiOpen ? 'on' : ''}
              icon={<RobotOutlined />}
              onClick={() => setAiOpen((v) => !v)}
            />
          </Tooltip>
          <Tooltip title="刷新会话、主机与遥测">
            <Button size="small" type="text" icon={<ReloadOutlined />}
              aria-label="刷新会话与主机" onClick={refresh} />
          </Tooltip>
          {activeSess && (
            <Tooltip title={`断开 ${activeSess.label}`}>
              <Button size="small" type="text" danger icon={<LinkOutlined />}
                onClick={() => disconnectSession(activeId, activeSess.label)} />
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

      <div className="sshq-main">
        <div
          className="sshq-term"
          onDragOver={(e) => {
            if (!activeId) return;
            e.preventDefault();
            setTermDragOver(true);
          }}
          onDragLeave={(e) => {
            if (e.currentTarget.contains(e.relatedTarget)) return;
            setTermDragOver(false);
          }}
          onDrop={handleTerminalDrop}
        >
          {searchOpen && activeId && (
            <div className="sshq-search-float">
              <TerminalSearchBar
                terminal={termsRef.current[activeId]?.term}
                onClose={() => {
                  setSearchOpen(false);
                  termsRef.current[activeId]?.term?.focus?.();
                }}
              />
            </div>
          )}

          {sessions.map((s) => (
            <div key={s.id} className={`sshq-term-box${activeId === s.id ? ' active' : ''}`}>
              <SshTerm
                sid={s.id}
                active={activeId === s.id}
                onReady={onTermReady}
                onDispose={onTermDispose}
                sendRef={sendRef}
                resizeRef={resizeRef}
                fontRef={fontRef}
              />
            </div>
          ))}

          {!activeSess && (
            <div className="sshq-empty">
              <div className="sshq-welcome">
                <CodeOutlined className="sshq-hero" />
                <strong>{connecting ? '正在连接主机…' : '快捷 SSH 终端'}</strong>
                <span className="sshq-welcome-sub">
                  {needAuth ? '请先在主窗口登录'
                    : sessions.length ? '在上方选择会话继续操作'
                      : hostOptions.length ? '点击主机秒连，支持多标签、SFTP 拖放上传与 AI 运维排查'
                        : hosts.length ? '当前主机需要在 SSH 工作台验证身份' : '在 SSH 工作台添加主机后即可快速连接'}
                </span>
                {!needAuth && connectableHosts.slice(0, 5).map((host) => (
                  <button
                    type="button"
                    key={host.id}
                    className="sshq-host"
                    disabled={!!connecting}
                    onClick={() => doConnect(host)}
                  >
                    <span>{host.name || host.host}</span>
                    <small>{host.username ? `${host.username}@` : ''}{host.host}</small>
                    <RightOutlined />
                  </button>
                ))}
                <Button type="link" onClick={openWorkbench}>打开完整 SSH 工作台</Button>
              </div>
            </div>
          )}

          {termDragOver && (
            <div className="sshq-drop">
              <span>松开文件即可 SFTP 上传至远端主目录（~）</span>
            </div>
          )}
        </div>

        {sftpOpen && activeSess && (
          <SshQuickSftp
            sessionId={activeId}
            onClose={() => {
              setSftpOpen(false);
              termsRef.current[activeId]?.term?.focus?.();
            }}
            onInsertPath={(p) => {
              if (!activeRef.current) return;
              sendRef.current?.(activeRef.current, `${shellQuote(p)} `);
              termsRef.current[activeRef.current]?.term?.focus?.();
            }}
            onCdDir={(dir) => {
              if (!activeRef.current) return;
              sendRef.current?.(activeRef.current, `cd ${shellQuote(dir)}\n`);
              termsRef.current[activeRef.current]?.term?.focus?.();
            }}
          />
        )}
      </div>

      {aiOpen && (
        <div className="sshq-ai">
          <div className="sshq-ai-bar">
            <span className="sshq-ai-brand"><RobotOutlined /> AI 运维助手</span>
            <AiModelControl scene="ssh" size="small" />
            <AiContextPicker
              size="small"
              label="@ 引用"
              onInsert={(ctx) => setAiInput((prev) => `${prev ? `${prev}\n\n` : ''}${ctx}`)}
            />
            <PromptSnippetPicker
              size="small"
              label="模板"
              onInsert={(txt) => setAiInput((prev) => `${prev ? `${prev}\n` : ''}${txt}`)}
            />
            <div className="sshq-ai-chips">
              {AI_QUICK_PROMPTS.map((qp) => (
                <button
                  key={qp.label}
                  type="button"
                  className="sshq-ai-chip"
                  disabled={aiBusy || !activeId}
                  onClick={() => sendAi(qp.prompt)}
                >
                  {qp.label}
                </button>
              ))}
            </div>
          </div>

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
            <Input
              className="sshq-ai-input"
              size="small"
              value={aiInput}
              placeholder={activeId ? '问 AI：这台机器怎么了…（Enter 发送）' : '先连接一台主机'}
              onChange={(e) => setAiInput(e.target.value)}
              onPressEnter={(event) => { if (!isComposing(event) && !event.repeat) sendAi(); }}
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
                <Tooltip title="新对话（当前记录保存在主窗历史中）">
                  <Button size="small" type="text" icon={<PlusOutlined />}
                    disabled={aiBusy}
                    onClick={() => { conversation.current++; setChat([]); setChatSid(null); setAiInput(''); }} />
                </Tooltip>
              </>
            )}
            {aiBusy ? (
              <Button size="small" danger icon={<StopOutlined />} onClick={stopAi}>停止</Button>
            ) : (
              <Button size="small" type="primary" disabled={!aiInput.trim()} onClick={() => sendAi()}>发送</Button>
            )}
          </div>
        </div>
      )}

      {/* 底部超紧凑遥测与快捷键状态条 */}
      <footer className="sshq-status">
        {activeSess ? (
          <Tooltip title={telemetryTip}>
            <button
              type="button"
              className="sshq-metrics"
              onClick={() => fetchTelemetry(activeId, true)}
              disabled={infoLoading}
            >
              <span className="sshq-m-host">{activeSess.label}</span>
              {latestLat != null && (
                <span className={`sshq-mpill ${latestLat > 200 ? 'warm' : 'cool'}`}>
                  {Math.round(latestLat)} ms
                </span>
              )}
              {cpuPct != null && (
                <span className={`sshq-mpill ${metricLevel(cpuPct)}`}>CPU {cpuPct}%</span>
              )}
              {memParsed && (
                <span className={`sshq-mpill ${metricLevel(memParsed.pct)}`}>
                  MEM {Math.round(memParsed.pct)}%
                </span>
              )}
              {diskParsed && (
                <span className={`sshq-mpill ${metricLevel(diskParsed.pct)}`}>
                  DISK {diskParsed.pct}%
                </span>
              )}
              {osShort && <span className="sshq-m-os">{osShort}</span>}
            </button>
          </Tooltip>
        ) : (
          <span className="sshq-m-idle">未连接会话</span>
        )}
        <span className="sshq-status-r">
          <span>{fontSize}px</span>
          <span className="sshq-status-sep">·</span>
          <span>拖入文件可上传 · Ctrl+Shift+F 搜索</span>
        </span>
      </footer>
    </div>
  );
}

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
      term = new Terminal({
        fontFamily: 'ui-monospace, Consolas, "Courier New", monospace',
        fontSize: fontRef?.current ?? FONT_DEF, cursorBlink: true, scrollback: 4000,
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
