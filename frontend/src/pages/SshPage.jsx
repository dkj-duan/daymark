import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Checkbox, Input, InputNumber, Modal, Popover, Radio, Space, Tooltip } from 'antd';
import { Terminal } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';
import '@xterm/xterm/css/xterm.css';
import {
  ArrowLeftOutlined, CloseOutlined, CloudServerOutlined, CodeOutlined, CopyOutlined,
  DeleteOutlined, DownloadOutlined, EditOutlined, FileOutlined, FolderFilled,
  FolderOpenOutlined, MenuFoldOutlined, MenuUnfoldOutlined, PlayCircleOutlined,
  PlusOutlined, RobotOutlined, ReloadOutlined, SendOutlined, VerticalLeftOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import { EyeTracker } from '../EyeTracker.jsx';
import '../styles/ssh.css';

const fmtSize = (n) => {
  if (n == null) return '';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`;
};

/* 内置排查命令模板（用户自定义存库） */
const BUILTIN_SNIPS = [
  ['磁盘', 'df -h'],
  ['内存', 'free -m'],
  ['失败的服务', 'systemctl list-units --state=failed'],
  ['端口监听', 'ss -tlnp'],
  ['最近日志', 'journalctl -n 100 --no-pager'],
  ['容器列表', 'docker ps -a'],
];

const TERM_THEME = {
  background: '#171a21', foreground: '#e8eaed',
  cursor: '#3b82f6', selectionBackground: 'rgba(59, 130, 246, 0.4)',
};

/* 单个终端：只在挂载时创建一次（放在内联 ref 里会被每次重渲染销毁重建，
   表现为终端空白、打字无效）；send/resize 经父级 ref 转发，避免依赖变更重建 */
function TermView({ sid, active, onReady, onDispose, sendRef, resizeRef }) {
  const boxRef = useRef(null);
  const fitRef = useRef(null);

  useEffect(() => {
    const term = new Terminal({
      fontFamily: 'ui-monospace, Consolas, "Courier New", monospace',
      fontSize: 13, cursorBlink: true, theme: TERM_THEME, scrollback: 5000,
    });
    const fit = new FitAddon();
    term.loadAddon(fit);
    term.open(boxRef.current);
    try { fit.fit(); } catch { /* 隐藏容器时跳过 */ }
    term.onData((data) => sendRef.current?.(sid, data));
    term.onResize(({ cols, rows }) => resizeRef.current?.(sid, cols, rows));
    onReady(sid, term, fit);
    const ro = new ResizeObserver(() => { try { fit.fit(); } catch { /* ignore */ } });
    ro.observe(boxRef.current);
    return () => {
      ro.disconnect();
      try { term.dispose(); } catch { /* ignore */ }
      onDispose(sid);
    };
  }, []);   // 仅挂载一次

  useEffect(() => {
    if (!active) return;
    const t = setTimeout(() => { try { fitRef.current?.fit(); } catch { /* ignore */ } }, 60);
    return () => clearTimeout(t);
  }, [active]);

  return <div ref={boxRef} className={`ssh-term${active ? ' active' : ''}`} />;
}

/** 菜单 · SSH 终端：主机管理 + 多标签终端（xterm）+ 快捷命令 + SFTP。
 *  键盘原样透传给远端 shell——Tab 补全 / Ctrl+R 等由服务器完成。
 *  凭据只存本地库、只在服务端用于连接；API 永不回传明文。 */
export default function SshPage({ go }) {
  const { message } = AntApp.useApp();
  const [hosts, setHosts] = useState([]);
  const [sshReady, setSshReady] = useState(null);      // paramiko 可用性
  const [installing, setInstalling] = useState(false);
  // AI 助手
  const [llmHasKey, setLlmHasKey] = useState(null);   // LLM API Key 是否已配置
  const [chat, setChat] = useState([]);                // [{role, content, error?}]
  const [aiInput, setAiInput] = useState('');
  const [aiBusy, setAiBusy] = useState(false);
  const [aiCtx, setAiCtx] = useState(true);            // 附终端输出
  // 常见运维问题——聊天窗空白时一键提问
  const AI_CHIPS = ['磁盘满了怎么快速定位？', '服务起不来怎么排查？',
    '看下最近的报错日志', '端口被占用怎么查？'];
  const [sessions, setSessions] = useState([]);        // [{id, label, closed}]
  const [activeId, setActiveId] = useState('');
  const [connecting, setConnecting] = useState('');
  const [hostModal, setHostModal] = useState(null);    // 编辑中的主机表单
  const [customSnips, setCustomSnips] = useState([]);
  const [snipForm, setSnipForm] = useState(null);      // {name, command} | {id...}
  const [sftpOpen, setSftpOpen] = useState(
    () => localStorage.getItem('vigil_ssh_sftp') !== '0');
  useEffect(() => {
    try { localStorage.setItem('vigil_ssh_sftp', sftpOpen ? '1' : '0'); } catch { /* ignore */ }
  }, [sftpOpen]);
  const [sftpPath, setSftpPath] = useState('');
  const [sftpList, setSftpList] = useState(null);      // {path, entries}
  const [sftpBusy, setSftpBusy] = useState(false);
  // AI 悬浮聊天窗开关
  const [aiOpen, setAiOpen] = useState(false);
  const [aiPos, setAiPos] = useState(null);            // 拖拽后的面板位置（相对页面容器）
  const [aiDrag, setAiDrag] = useState(false);         // 正在拖拽头部
  const screenRef = useRef(null);
  const panelRef = useRef(null);
  const listRef = useRef(null);
  const aiInputRef = useRef(null);
  const stickRef = useRef(true);                       // 贴底自动滚动（用户上翻后暂停）
  const dragRef = useRef(null);
  // 布局折叠状态：记忆在 localStorage
  const [railOpen, setRailOpen] = useState(
    () => localStorage.getItem('vigil_ssh_rail') !== '0');
  useEffect(() => {
    try { localStorage.setItem('vigil_ssh_rail', railOpen ? '1' : '0'); } catch { /* ignore */ }
  }, [railOpen]);
  // 两段式：打开先看连接列表，连接成功才进终端面板
  const [stage, setStage] = useState('list');   // 'list' | 'term'
  // 终端面板里关掉最后一个会话 → 回到连接列表
  useEffect(() => {
    if (stage === 'term' && !sessions.length && !connecting) setStage('list');
  }, [stage, sessions.length, connecting]);
  // 列表 → 终端：窗口从 display:none 恢复后 xterm 不会自己 fit，补一次
  useEffect(() => {
    if (stage !== 'term') return undefined;
    const t = setTimeout(() => {
      const term = termsRef.current[activeRef.current];
      try { term?.fit?.fit(); } catch { /* ignore */ }
    }, 60);
    return () => clearTimeout(t);
  }, [stage]);

  const termsRef = useRef({});                         // id -> {term, fit}
  const sinceRef = useRef({});                         // id -> 已读输出偏移
  const sessionsRef = useRef([]);                      // 轮询循环读最新表
  const activeRef = useRef('');
  const sendRef = useRef(null);
  const resizeRef = useRef(null);

  sessionsRef.current = sessions;
  activeRef.current = activeId;

  /* ---------- 数据加载 ---------- */
  const loadHosts = useCallback(async () => {
    try {
      const d = await api('GET', '/api/ssh/hosts');
      setHosts(d.hosts || []);
    } catch { /* ignore */ }
  }, []);

  const loadSnips = useCallback(async () => {
    try {
      const d = await api('GET', '/api/ssh/snips');
      setCustomSnips(d.snips || []);
    } catch { /* ignore */ }
  }, []);

  useEffect(() => {
    loadHosts();
    loadSnips();
    api('GET', '/api/ssh/status').then((d) => {
      setSshReady(!!d?.available);
      setLlmHasKey(!!d?.llm_has_key);
    }).catch(() => setSshReady(false));
  }, [loadHosts, loadSnips]);

  // AI 配置探测改由 /api/ssh/status 返回（llm_has_key）

  /* ---------- AI 助手 ---------- */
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

  const openAi = () => {
    setAiOpen(true);
    stickRef.current = true;
    setTimeout(() => aiInputRef.current?.focus(), 200);   // 等开窗动画后聚焦输入框
  };
  const closeAi = () => setAiOpen(false);

  /* 头部拖拽：面板可拖到页面任意位置（坐标相对 ssh-screen，pointer capture 防移出丢失） */
  const onDragStart = (e) => {
    if (e.target.closest('button, .ant-checkbox-wrapper, input, label')) return;
    const panel = panelRef.current;
    const host = screenRef.current;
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
    if (!d || !aiDrag || !panelRef.current || !screenRef.current) return;
    const hr = screenRef.current.getBoundingClientRect();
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
            <pre>{cmd}</pre>
            <div className="ops">
              <Button size="small" type="text" icon={<CopyOutlined />}
                onClick={() => {
                  navigator.clipboard.writeText(cmd).then(
                    () => message.success('已复制'),
                    () => message.warning('复制失败'));
                }}>复制</Button>
              <Button size="small" type="text" icon={<PlayCircleOutlined />}
                disabled={!activeRef.current}
                onClick={() => {
                  sendRef.current(activeRef.current, cmd + '\n');
                  message.success('已发送到终端');
                }}>发送到终端</Button>
            </div>
          </div>
        );
      }
      return <span key={i} className="txt">{part}</span>;
    });
  };

  const sendAi = async (quick) => {
    const prompt = (typeof quick === 'string' ? quick : aiInput).trim();
    if (!prompt || aiBusy) return;
    if (llmHasKey === false) {
      message.warning('未配置 AI API Key，请到「设置 → 周报 AI」填写'); return;
    }
    const history = chat.filter((m) => !m.error).slice(-12)
      .map((m) => ({ role: m.role, content: m.content }));
    setChat((prev) => [...prev,
      { role: 'user', content: prompt },
      { role: 'assistant', content: '', reasoning: '', streaming: true }]);
    setAiInput('');
    setAiBusy(true);
    stickRef.current = true;   // 主动提问后恢复贴底跟滚
    try {
      const d = await api('POST', '/api/ssh/ai', {
        prompt,
        history,
        session_id: activeRef.current,
        include_screen: aiCtx && !!activeRef.current,
      });
      // 流式轮询 job：增量刷新最后一条 assistant 消息（正文 + 思考过程）
      for (;;) {
        const r = await api('GET',
          `/api/ssh/ai/result?job_id=${encodeURIComponent(d.job_id)}`);
        setChat((prev) => prev.map((m, i) => (
          i === prev.length - 1 && m.role === 'assistant'
            ? { ...m, content: r.text || m.content, reasoning: r.reasoning || '' }
            : m)));
        if (r.done) {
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
    } catch (e) {
      setChat((prev) => [...prev,
        { role: 'assistant', content: e.message || 'AI 调用失败', error: true }]);
    } finally {
      setAiBusy(false);
    }
  };

  // Esc 关闭 AI 聊天窗（capture 阶段，先于页面级 Esc 处理；带动画退场）
  useEffect(() => {
    if (!aiOpen) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape' && !e.defaultPrevented) {
        e.preventDefault();
        e.stopPropagation();
        closeAi();
      }
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [aiOpen]);

  /* ---------- 跨菜单存活：重挂载时从后端恢复活着的会话（回放缓冲区还原历史） ---------- */
  useEffect(() => {
    (async () => {
      try {
        const d = await api('GET', '/api/ssh/sessions');
        const live = (d.sessions || []).filter((s) => !s.closed);
        if (!live.length) return;
        setSessions(live.map((s) => ({ id: s.id, label: s.label })));
        setActiveId((cur) => cur || live[0].id);
        for (const s of live) sinceRef.current[s.id] = 0;   // 从头回放缓冲区 → 历史还原
      } catch { /* ignore */ }
    })();
  }, []);  // 仅重挂载时执行一次

  /* ---------- 服务器信息（连接后自动采集，60s 缓存） ---------- */
  const [info, setInfo] = useState(null);
  const loadInfo = useCallback(async (sid) => {
    if (!sid) return;
    try {
      const d = await api('GET',
        `/api/ssh/info?session_id=${encodeURIComponent(sid)}`);
      setInfo(d);
    } catch { /* ignore */ }
  }, []);

  // 切换到某会话时自动刷新该服务器的信息
  useEffect(() => {
    if (activeId) loadInfo(activeId);
  }, [activeId, loadInfo]);

  const installParamiko = async () => {
    setInstalling(true);
    try {
      const r = await api('POST', '/api/ssh/install', {});
      if (r.ok) {
        message.success(r.message || 'SSH 组件安装成功');
        setSshReady(true);
      } else {
        message.error(r.message || '安装失败', 6);
      }
    } catch (e) {
      message.error(e.message);
    } finally {
      setInstalling(false);
    }
  };

  /* ---------- 终端会话 ---------- */
  const writeB64 = useCallback((sid, b64) => {
    const t = termsRef.current[sid];
    if (!t || !b64) return;
    const bytes = Uint8Array.from(atob(b64), (ch) => ch.charCodeAt(0));
    t.term.write(new TextDecoder('utf-8').decode(bytes));
  }, []);

  const closeSession = useCallback(async (sid) => {
    try { await api('POST', '/api/ssh/close', { session_id: sid }); } catch { /* ignore */ }
    delete sinceRef.current[sid];   // 终端实例由 TermView 卸载时自行 dispose
    setSessions((prev) => {
      const next = prev.filter((s) => s.id !== sid);
      setActiveId((cur) => (cur === sid ? next[0]?.id || '' : cur));
      return next;
    });
  }, []);

  // 单一长轮询循环：并行拉取所有会话的新输出（服务端无新数据时各挂 6s）
  useEffect(() => {
    if (!sessions.length) return undefined;
    let stop = false;
    (async () => {
      while (!stop && sessionsRef.current.length) {
        const list = sessionsRef.current.filter((s) => !s.closed);
        await Promise.all(list.map(async (s) => {
          const since = sinceRef.current[s.id] ?? 0;
          try {
            const d = await api('GET',
              `/api/ssh/output?session_id=${encodeURIComponent(s.id)}&since=${since}&wait=6`);
            sinceRef.current[s.id] = d.index ?? since;
            if (d.data) writeB64(s.id, d.data);
          } catch (e) {
            // 会话已被服务端移除（断开清理）：静默收起标签，停止轮询
            if (String(e.message || '').includes('会话不存在')) {
              setSessions((prev) => prev.filter((x) => x.id !== s.id));
              setActiveId((cur) => (cur === s.id ? '' : cur));
            }
          }
        }));
        if (stop) break;
      }
    })();
    return () => { stop = true; };
  }, [sessions.length, writeB64]);

  // 发送按键到指定会话（TermView 传入会话 id + 按键数据，两个参数都要用）
  const sendToSession = useCallback((sid, data) => {
    if (!sid || data == null) return;
    api('POST', '/api/ssh/input', { session_id: sid, data }).catch(() => {});
  }, []);

  sendRef.current = sendToSession;
  resizeRef.current = (sid, cols, rows) => {
    api('POST', '/api/ssh/resize', { session_id: sid, cols, rows }).catch(() => {});
  };
  // 面板开合后重算终端尺寸（隐藏/恢复时 xterm 不会自己 fit）
  const fitActive = () => {
    const t = termsRef.current[activeRef.current];
    try { t?.fit?.fit(); } catch { /* ignore */ }
  };

  const onTermReady = useCallback((sid, term, fit) => {
    termsRef.current[sid] = { term, fit };
  }, []);
  const onTermDispose = useCallback((sid) => {
    delete termsRef.current[sid];
    delete sinceRef.current[sid];
  }, []);

  const doConnect = async (payload, key) => {
    setConnecting(key);
    try {
      const d = await api('POST', '/api/ssh/connect', payload);
      sinceRef.current[d.id] = 0;
      setSessions((prev) => [...prev, { id: d.id, label: d.label }]);
      setActiveId(d.id);
      setStage('term');            // 连接成功 → 进入终端面板
      message.success(`已连接 ${d.label}`);
      loadHosts();
    } catch (e) {
      message.error(e.message || '连接失败', 5);
    } finally {
      setConnecting('');
    }
  };

  // 该主机是否已有活着的会话（label = 主机名 或 user@host，与后端 connect 一致）
  const hostSession = (host) => sessions.find((s) => !s.closed
    && (s.label === host.name
        || s.label === `${host.username}@${host.host}`));

  const connectHost = (host) => {
    if (host.auth_type === 'password' && !host.has_password) {
      message.warning('该主机未保存密码，请先编辑补全'); return;
    }
    // 已连接 → 直接复用会话进面板，不重复握手
    const exist = hostSession(host);
    if (exist) { setActiveId(exist.id); setStage('term'); return; }
    doConnect({ host_id: host.id }, host.id);
  };

  /* ---------- 主机表单 ---------- */
  const openHostModal = (host) => {
    setHostModal(host ? {
      id: host.id, name: host.name, host: host.host, port: host.port,
      username: host.username, auth_type: host.auth_type,
      key_path: host.key_path || '',
    } : { name: '', host: '', port: 22, username: 'root',
          auth_type: 'password', key_path: '' });
  };

  const saveHost = async () => {
    const payload = { ...hostModal };
    if (!payload.password) delete payload.password;   // 编辑留空 = 保留原密码
    try {
      const d = await api('POST', '/api/ssh/host/save', payload);
      setHosts(d.hosts || []);
      setHostModal(null);
      message.success('已保存');
    } catch (e) {
      message.error(e.message);
    }
  };

  const deleteHost = async (host) => {
    try {
      const d = await api('POST', '/api/ssh/host/delete', { id: host.id });
      setHosts(d.hosts || []);
    } catch (e) {
      message.error(e.message);
    }
  };

  /* ---------- 快捷命令 ---------- */
  const allSnips = [...BUILTIN_SNIPS.map(([name, command], i) => (
    { id: `b${i}`, name, command, builtin: true })), ...customSnips];

  const sendSnip = (cmd) => {
    if (!activeRef.current) { message.warning('请先连接并选中一个终端'); return; }
    sendRef.current(activeRef.current, `${cmd}\n`);
  };

  const saveSnip = async () => {
    if (!snipForm?.name?.trim() || !snipForm?.command?.trim()) return;
    try {
      const d = await api('POST', '/api/ssh/snip/save', snipForm);
      setCustomSnips(d.snips || []);
      setSnipForm(null);
    } catch (e) {
      message.error(e.message);
    }
  };

  const deleteSnip = async (snip) => {
    try {
      const d = await api('POST', '/api/ssh/snip/delete', { id: snip.id });
      setCustomSnips(d.snips || []);
    } catch (e) {
      message.error(e.message);
    }
  };

  /* ---------- SFTP ---------- */
  const sftpLoad = async (path) => {
    const sid = activeRef.current;
    if (!sid) { message.warning('请先连接服务器'); return; }
    setSftpBusy(true);
    try {
      const d = await api('GET',
        `/api/ssh/sftp/list?session_id=${encodeURIComponent(sid)}&path=${encodeURIComponent(path || '')}`);
      setSftpList(d);
      setSftpPath(d.path || path);
    } catch (e) {
      message.error(e.message);
    } finally {
      setSftpBusy(false);
    }
  };

  const sftpDownload = async (entry) => {
    const dir = (sftpList?.path || '').replace(/\/+$/, '');
    const hide = message.loading(`下载 ${entry.name}…`, 0);
    try {
      const d = await api('POST', '/api/ssh/sftp/download', {
        session_id: activeRef.current,
        remote_path: `${dir}/${entry.name}`,
      });
      message.success(`已下载到 ${d.path}`);
    } catch (e) {
      message.error(e.message);
    } finally {
      hide();
    }
  };

  const sftpUpload = async () => {
    const bridge = window.pywebview?.api?.pick_any_files;
    if (!bridge) { message.info('上传需在桌面端使用'); return; }
    const picked = await bridge();
    if (!picked?.length) return;
    const dir = (sftpList?.path || '').replace(/\/+$/, '');
    const hide = message.loading(`上传 ${picked.length} 个文件…`, 0);
    let ok = 0;
    for (const p of picked) {
      try {
        await api('POST', '/api/ssh/sftp/upload',
          { session_id: activeRef.current, local_path: p, remote_dir: dir });
        ok += 1;
      } catch (e) {
        message.error(e.message);
      }
    }
    hide();
    if (ok) {
      message.success(`已上传 ${ok} 个文件`);
      sftpLoad(dir);
    }
  };

  /* ---------- 渲染 ---------- */
  const activeSess = sessions.find((s) => s.id === activeId);
  const live = !!activeId && !activeSess?.closed;
  const liveSessions = sessions.filter((s) => !s.closed);
  const toggleSftp = () => {
    const next = !sftpOpen;
    setSftpOpen(next);
    if (next && !sftpList) sftpLoad('');
    setTimeout(fitActive, 80);
  };
  const toggleRail = () => {
    setRailOpen((v) => !v);
    setTimeout(fitActive, 140);
  };
  // 服务器信息 · 状态条 Popover 内容
  const infoPop = info ? (
    <div className="ssh-info-pop">
      <div className="ssh-info-rows">
        {[['主机', info.hostname], ['系统', info.os], ['内核', info.kernel],
          ['运行', info.uptime], ['核心', info.cores ? `${info.cores} 核` : ''],
          ['内存', info.mem], ['磁盘 /', info.disk]].map(([k, v]) => (
          v ? <div key={k} className="kv"><span>{k}</span><b title={v}>{v}</b></div> : null
        ))}
      </div>
      <div className="ssh-info-pop-foot">
        <Button size="small" type="text" icon={<ReloadOutlined />}
          onClick={() => loadInfo(activeId)}>刷新</Button>
      </div>
    </div>
  ) : null;

  return (
    <div ref={screenRef}
      className={`page-screen ssh-screen stage-${stage}${railOpen ? '' : ' rail-closed'}`}>
      {/* ── 第一段 · 连接列表：打开页面先看到的就是这里，点主机才进终端 ── */}
      {stage === 'list' && (
        <div className="ssh-gate ssh-scroll">
          <div className="ssh-gate-head">
            <span className="ssh-gate-ico"><CodeOutlined /></span>
            <div className="ssh-gate-txt">
              <b>SSH 终端</b>
              <span>
                {sshReady === false ? '需要 paramiko 组件才能连接'
                  : connecting ? '正在连接…'
                  : hosts.length ? `${hosts.length} 台主机 · 选一台开始`
                  : '还没有主机，先新建一个连接'}
              </span>
            </div>
            <div className="ssh-gate-acts">
              {sshReady === false && (
                <Button size="small" loading={installing}
                  onClick={installParamiko}>一键安装组件</Button>
              )}
              <Button size="small" type="primary" icon={<PlusOutlined />}
                onClick={() => openHostModal(null)}>新建连接</Button>
            </div>
          </div>

          {/* 会话在后台保活：返回列表后从这里一键回终端 */}
          {liveSessions.length > 0 && (
            <button type="button" className="ssh-gate-resume" onClick={() => setStage('term')}>
              <span className="dot" />
              <span className="txt">
                <b>{liveSessions.length} 个会话在线</b>
                <em>{liveSessions.map((s) => s.label).join(' · ')}</em>
              </span>
              <span className="go">进入终端 →</span>
            </button>
          )}

          {hosts.length ? (
            <div className="ssh-gate-list">
              {hosts.map((h) => {
                const exist = hostSession(h);
                const busy = connecting === h.id;
                return (
                  <div key={h.id}
                    className={`ssh-gate-host${exist ? ' connected' : ''}${busy ? ' busy' : ''}`}
                    onClick={() => connectHost(h)}
                    title={`${h.username}@${h.host}:${h.port} · 点击连接`}>
                    <span className="ssh-avatar">{(h.name || h.host)[0]}</span>
                    <div className="info">
                      <div className="nm">
                        {h.name}
                        {exist && <em className="ssh-pill on">已连接</em>}
                      </div>
                      <div className="sub">{h.username}@{h.host}:{h.port}</div>
                    </div>
                    <span className="acts" onClick={(e) => e.stopPropagation()}>
                      <Tooltip title="编辑">
                        <Button size="small" type="text" icon={<EditOutlined />}
                          onClick={() => openHostModal({
                            id: h.id, name: h.name, host: h.host, port: h.port,
                            username: h.username, auth_type: h.auth_type,
                            key_path: h.key_path,
                          })} />
                      </Tooltip>
                      <Tooltip title="删除">
                        <Button size="small" type="text" danger icon={<DeleteOutlined />}
                          onClick={() => deleteHost(h)} />
                      </Tooltip>
                    </span>
                    <span className="go">
                      {busy ? '连接中…' : exist ? '进入' : '连接'}
                    </span>
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="ssh-gate-empty">
              <CodeOutlined className="ico" />
              <p>还没有主机</p>
              <span>添加一台服务器，密码或私钥登录都支持</span>
              <Button type="primary" icon={<PlusOutlined />}
                onClick={() => openHostModal(null)}>新建连接</Button>
            </div>
          )}

          <p className="ssh-gate-foot">
            支持密码 / 私钥登录 · 会话保活 · 断线提示 · SFTP 文件互传
          </p>
        </div>
      )}

      {/* ── 第二段 · 终端面板：常驻 DOM（xterm 不随切换重建），列表态由 CSS 藏起 ── */}
      <div className="ssh-window">
        <div className="ssh-titlebar">
          <span className="mac-dots" aria-hidden="true"><i /><i /><i /></span>
          <span className="ssh-win-title">
            {live ? activeSess.label : connecting ? '连接中…' : 'SSH 终端'}
          </span>
          <div className="ssh-tab-list">
            {sessions.map((s) => (
              <span key={s.id} className={`ssh-tab${activeId === s.id ? ' on' : ''}${s.closed ? ' closed' : ''}`}
                onClick={() => setActiveId(s.id)}>
                <span className={`ssh-tab-dot${s.closed ? '' : ' live'}`} />
                <span className="t">{s.closed ? `${s.label}（已断开）` : s.label}</span>
                <CloseOutlined className="x" onClick={(e) => {
                  e.stopPropagation();
                  closeSession(s.id);
                }} />
              </span>
            ))}
            {connecting && (
              <span className="ssh-tab connecting">
                <span className="ssh-tab-dot pulse" /><span className="t">连接中…</span>
              </span>
            )}
          </div>
          <div className="ssh-tb-acts">
            <Tooltip title="返回连接列表（会话保持在线）">
              <Button size="small" type="text" className="ssh-back"
                icon={<ArrowLeftOutlined />} onClick={() => setStage('list')}>列表</Button>
            </Tooltip>
            {sshReady === false && (
              <Button size="small" loading={installing}
                onClick={installParamiko}>安装 SSH 组件</Button>
            )}
            <Tooltip title="新建连接">
              <Button size="small" type="text" icon={<PlusOutlined />}
                onClick={() => openHostModal(null)}>新建</Button>
            </Tooltip>
            <Button size="small" type="text" className={sftpOpen ? 'on' : ''}
              icon={<FolderOpenOutlined />} onClick={toggleSftp}>SFTP</Button>
            <Button size="small" type="text" className={aiOpen ? 'on' : ''}
              icon={<RobotOutlined />} onClick={() => (aiOpen ? closeAi() : openAi())}>AI</Button>
            <Tooltip title={railOpen ? '收起侧栏' : '展开侧栏'}>
              <Button size="small" type="text"
                icon={railOpen ? <MenuFoldOutlined /> : <MenuUnfoldOutlined />}
                onClick={toggleRail} />
            </Tooltip>
          </div>
        </div>

        <div className="ssh-cols">
          {/* 左：Finder 式浅灰侧栏（主机 + 快捷命令，整体内滚） */}
          <aside className="ssh-side ssh-scroll">
            {sshReady === false && (
              <div className="ssh-install">
                <span>SSH 终端需要 paramiko 组件（含依赖约 10MB，国内镜像）</span>
                <Button size="small" type="primary" ghost loading={installing}
                  onClick={installParamiko}>一键安装</Button>
              </div>
            )}
            <section className="ssh-side-sec">
              <div className="ssh-grp">
                <span>主机</span>
                <Button size="small" type="text" icon={<PlusOutlined />}
                  onClick={() => openHostModal(null)} title="新建连接" />
              </div>
              {hosts.length ? (
                <div className="ssh-hosts">
                  {hosts.map((h) => (
                    <div key={h.id} className="ssh-host">
                      <span className="ssh-avatar">{(h.name || h.host)[0]}</span>
                      <div className="info" onClick={() => connectHost(h)}
                        title={`${h.username}@${h.host}:${h.port} · 点击连接`}>
                        <div className="nm">{h.name}</div>
                        <div className="sub">{h.username}@{h.host}</div>
                      </div>
                      <span className="acts">
                        <Tooltip title="编辑">
                          <Button size="small" type="text" icon={<EditOutlined />}
                            onClick={() => openHostModal({
                              id: h.id, name: h.name, host: h.host, port: h.port,
                              username: h.username, auth_type: h.auth_type,
                              key_path: h.key_path,
                            })} />
                        </Tooltip>
                        <Tooltip title="删除">
                          <Button size="small" type="text" danger icon={<DeleteOutlined />}
                            onClick={() => deleteHost(h)} />
                        </Tooltip>
                      </span>
                      {connecting === h.id && <span className="ssh-connecting">连接中…</span>}
                    </div>
                  ))}
                </div>
              ) : (
                <div className="ssh-side-empty">还没有主机——点上方「新建」添加连接</div>
              )}
            </section>

            <section className="ssh-side-sec">
              <div className="ssh-grp">
                <span>快捷命令</span>
                <Button size="small" type="text" icon={<PlusOutlined />}
                  onClick={() => setSnipForm({ name: '', command: '' })}
                  title="新增片段" />
              </div>
              <div className="ssh-snips">
                {allSnips.map((snip) => (
                  <button key={snip.id} type="button" className="ssh-snip"
                    onClick={() => sendSnip(snip.command)}
                    title={`发送：${snip.command}`}>
                    <span className="nm">{snip.name}</span>
                    <span className="cmd">{snip.command}</span>
                    {!snip.builtin && (
                      <span className="acts" onClick={(e) => e.stopPropagation()}>
                        <Tooltip title="删除">
                          <Button size="small" type="text" danger icon={<DeleteOutlined />}
                            onClick={() => deleteSnip(snip)} />
                        </Tooltip>
                      </span>
                    )}
                  </button>
                ))}
              </div>
            </section>
          </aside>

          {/* 中：深色终端区（无窗框装饰，内容即主角） */}
          <main className="ssh-term-col">
            <div className="ssh-term-area">
              {sessions.map((s) => (
                <TermView key={s.id} sid={s.id} active={activeId === s.id}
                  onReady={onTermReady} onDispose={onTermDispose}
                  sendRef={sendRef} resizeRef={resizeRef} />
              ))}
              {!sessions.length && (
                <div className="ssh-welcome">
                  <CodeOutlined className="icon" />
                  <p>从侧栏选择主机建立连接</p>
                  <span>
                    支持密码 / 私钥登录 · Tab 补全与控制键原样透传 ·
                    会话保活 · 断线提示 · SFTP 文件互传
                  </span>
                </div>
              )}
            </div>
            <div className="ssh-status">
              <span className={`ssh-status-dot${live ? ' on' : ''}`} />
              <span className="ssh-status-label">{activeId ? activeSess?.label || '' : '未连接'}</span>
              <div className="spacer" />
              {info && (
                <Popover placement="topRight" trigger="click" content={infoPop}>
                  <button type="button" className="ssh-status-chip">
                    <CloudServerOutlined />
                    <span>{info.hostname}</span>
                    <em>{info.disk}</em>
                  </button>
                </Popover>
              )}
              <span className="ssh-status-ai"
                onClick={() => (aiOpen ? closeAi() : openAi())}>
                <RobotOutlined /> AI 助手
              </span>
            </div>
          </main>

        {/* 右：SFTP 文件面板（窗口右栏内嵌） */}
        {sftpOpen && (
          <aside className="ssh-sftp">
            <div className="ssh-grp">
              <span>SFTP 文件</span>
              <Space size={0}>
                <Tooltip title="刷新">
                  <Button size="small" type="text" icon={<ReloadOutlined />}
                    onClick={() => sftpLoad(sftpList?.path || '')} />
                </Tooltip>
                <Tooltip title="上传本地文件到当前目录">
                  <Button size="small" type="text" icon={<PlusOutlined />}
                    disabled={!sessions.length} onClick={sftpUpload} />
                </Tooltip>
                <Button size="small" type="text" icon={<VerticalLeftOutlined />}
                  onClick={() => { setSftpOpen(false); setTimeout(fitActive, 80); }} title="收起" />
              </Space>
            </div>
            <div className="ssh-sftp-crumbs">
              {(() => {
                const raw = (sftpList?.path || '/').replace(/\/+$/, '') || '/';
                const parts = raw.split('/').filter(Boolean);
                const crumbs = [{ name: '根目录', path: '/' }];
                let acc = '';
                for (const part of parts) {
                  acc += '/' + part;
                  crumbs.push({ name: part, path: acc });
                }
                return crumbs.map((c, i) => (
                  <span key={c.path} className="crumb">
                    {i > 0 && <span className="sep">/</span>}
                    <button type="button"
                      className={i === crumbs.length - 1 ? ' on' : ''}
                      onClick={() => sftpLoad(c.path)}>{c.name}</button>
                  </span>
                ));
              })()}
            </div>
            <div className="ssh-sftp-list ssh-scroll">
              {sftpBusy ? (
                <div className="ssh-sftp-empty">读取中…</div>
              ) : sftpList?.entries?.length ? (
                sftpList.entries.map((e) => (
                  <div key={e.name} className={`ssh-sftp-row${e.is_dir ? ' is-dir' : ''}`}
                    onClick={() => {
                      if (e.is_dir) {
                        sftpLoad(`${(sftpList.path || '').replace(/\/+$/, '')}/${e.name}`);
                      }
                    }}>
                    <span className={`ssh-sftp-ico${e.is_dir ? ' dir' : ''}`}>
                      {e.is_dir ? <FolderFilled /> : <FileOutlined />}
                    </span>
                    <span className="nm" title={e.name}>{e.name}</span>
                    <span className="sz">{e.is_dir ? '—' : fmtSize(e.size)}</span>
                    {!e.is_dir && (
                      <Tooltip title="下载到电脑（数据目录/ssh-files）">
                        <Button size="small" type="text" className="row-dl"
                          icon={<DownloadOutlined />}
                          onClick={(ev) => { ev.stopPropagation(); sftpDownload(e); }} />
                      </Tooltip>
                    )}
                  </div>
                ))
              ) : (
                <div className="ssh-sftp-empty">
                  <FolderFilled className="ico" />
                  <span>{sessions.length ? '目录为空' : '连接后可浏览远端文件'}</span>
                </div>
              )}
            </div>
          </aside>
        )}
        </div>
      </div>

      {/* 快捷命令表单 */}
      <Modal title={snipForm?.id ? '编辑片段' : '新增片段'}
        open={!!snipForm} onOk={saveSnip} onCancel={() => setSnipForm(null)}
        okText="保存" cancelText="取消" zIndex={1200} destroyOnClose>
        <Space direction="vertical" style={{ width: '100%' }} size={8}>
          <Input placeholder="名称（如：查磁盘）" value={snipForm?.name || ''}
            onChange={(e) => setSnipForm((f) => ({ ...f, name: e.target.value }))} />
          <Input.TextArea placeholder="命令（如：df -h）" rows={3}
            value={snipForm?.command || ''}
            onChange={(e) => setSnipForm((f) => ({ ...f, command: e.target.value }))} />
        </Space>
      </Modal>

      {/* 主机表单 */}
      <Modal title={hostModal?.id ? '编辑连接' : '新建连接'}
        open={!!hostModal} onOk={saveHost} onCancel={() => setHostModal(null)}
        okText="保存" cancelText="取消" zIndex={1100} destroyOnClose>
        {hostModal && (
          <Space direction="vertical" style={{ width: '100%' }} size={10}>
            <Space style={{ width: '100%' }} size={8}>
              <Input style={{ flex: 1 }} placeholder="连接名称（如：生产机）"
                value={hostModal.name}
                onChange={(e) => setHostModal(
                  (f) => ({ ...f, name: e.target.value }))} />
              <InputNumber style={{ width: 90 }} min={1} max={65535}
                value={hostModal.port}
                onChange={(v) => setHostModal((f) => ({ ...f, port: v || 22 }))} />
            </Space>
            <Input placeholder="主机地址（IP 或域名）" value={hostModal.host}
              onChange={(e) => setHostModal((f) => ({ ...f, host: e.target.value }))} />
            <Input placeholder="用户名" value={hostModal.username}
              onChange={(e) => setHostModal((f) => ({ ...f, username: e.target.value }))} />
            <Radio.Group value={hostModal.auth_type} buttonStyle="solid"
              optionType="button"
              onChange={(e) => setHostModal((f) => ({ ...f, auth_type: e.target.value }))}
              options={[{ value: 'password', label: '密码登录' },
                { value: 'key', label: '私钥登录' }]} />
            {hostModal.auth_type === 'password' ? (
              <Input.Password placeholder="密码（保存在本机，不会上传）"
                value={hostModal.password || ''}
                onChange={(e) => setHostModal((f) => ({ ...f, password: e.target.value }))} />
            ) : (
              <Input placeholder="私钥路径（如 C:\\Users\\你\\.ssh\\id_rsa）"
                value={hostModal.key_path}
                onChange={(e) => setHostModal((f) => ({ ...f, key_path: e.target.value }))} />
            )}
          </Space>
        )}
      </Modal>

      {/* AI 悬浮球（右下角）：白底圆角方块眼球，聊天窗打开时淡出收起 */}
      <button type="button" className={`ssh-ai-fab${aiOpen ? ' hide' : ''}`}
        onClick={openAi} aria-label="AI 运维助手" aria-hidden={aiOpen}
        tabIndex={aiOpen ? -1 : 0}>
        <EyeTracker size={44} shape="Cube" eyes="Slant" follow={75} bounce={40} />
      </button>

      {/* AI 聊天窗：常驻 DOM 以获得开/关双向过渡 · 可拖拽 · 贴底流式 · 快捷提问 */}
      <div ref={panelRef}
        className={`ssh-ai-panel${aiOpen ? ' open' : ''}${aiDrag ? ' dragging' : ''}`}
        style={aiPos ? { left: aiPos.x, top: aiPos.y, right: 'auto', bottom: 'auto' } : undefined}
        onPointerMove={onDragMove} onPointerUp={onDragEnd} onPointerCancel={onDragEnd}
        aria-hidden={!aiOpen}>
        <div className="ssh-ai-head" onPointerDown={onDragStart}>
          <span className="ssh-ai-avatar">
            <EyeTracker size={30} shape="Ball" eyes="Dots" follow={70} />
          </span>
          <div className="ssh-ai-title">
            <b>AI 运维助手</b>
            <span>{live ? activeSess.label : '未连接终端'}</span>
          </div>
          <Tooltip title="附带当前终端最近输出，AI 排查时参考">
            <Checkbox checked={aiCtx} disabled={!activeId}
              onChange={(e) => setAiCtx(e.target.checked)}>
              附终端输出
            </Checkbox>
          </Tooltip>
          <Button size="small" type="text" className="x"
            icon={<CloseOutlined />} onClick={closeAi}
            title="关闭 (Esc)" />
        </div>
        <div ref={listRef} onScroll={onListScroll} className="ssh-ai-list ssh-scroll">
          {llmHasKey === false && (
            <div className="ssh-ai-setup">
              <span>未配置 AI API Key——到「设置 → 周报 AI」填写后即可使用</span>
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
            <div key={i} className={`ssh-msg ${m.role}${m.error ? ' err' : ''}`}>
              {m.reasoning ? (
                <details className="think" open={!!m.streaming}>
                  <summary>思考过程</summary>
                  <div className="think-body">{m.reasoning}</div>
                </details>
              ) : null}
              {m.role === 'assistant'
                ? renderReply(m.content)
                : <span className="txt">{m.content}</span>}
              {m.streaming && <span className="cursor">▍</span>}
            </div>
          ))}
          {aiBusy && !chat.some((m) => m.streaming) && (
            <div className="ssh-msg assistant loading">
              <span className="dot-pulse"><i /><i /><i /></span>思考中…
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
          <div className="ssh-ai-input-row">
            <Input.TextArea
              ref={aiInputRef}
              value={aiInput}
              placeholder="描述问题，如：磁盘占用过高怎么排查"
              autoSize={{ minRows: 1, maxRows: 5 }}
              onChange={(e) => setAiInput(e.target.value)}
              onPressEnter={(e) => {
                if (!e.shiftKey) { e.preventDefault(); sendAi(); }
              }}
            />
            <Button type="primary" icon={<SendOutlined />} loading={aiBusy}
              disabled={llmHasKey === false} onClick={() => sendAi()} />
          </div>
          <div className="ssh-ai-hint">Enter 发送 · Shift+Enter 换行 · Esc 关闭</div>
        </div>
      </div>
    </div>
  );
}
