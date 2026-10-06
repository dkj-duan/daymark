import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Tooltip } from 'antd';
import {
  ApiOutlined, AppstoreOutlined, CloseOutlined, CodeOutlined,
  FolderOpenOutlined, MenuFoldOutlined, MenuUnfoldOutlined,
  PlusOutlined, ReloadOutlined, RobotOutlined, SearchOutlined, SettingOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import { EyeTracker } from '../EyeTracker.jsx';
import SshAiPanel from './SshAiPanel.jsx';
import SshCommandBar from './SshCommandBar.jsx';
import SshForwardModal from './SshForwardModal.jsx';
import SshHostModal from './SshHostModal.jsx';
import SshHostRail from './SshHostRail.jsx';
import SshSearchPalette, { SSH_ACTIONS } from './SshSearchPalette.jsx';
import SshSftpPanel from './SshSftpPanel.jsx';
import SshSidePanel from './SshSidePanel.jsx';
import SshSnipModal from './SshSnipModal.jsx';
import SshTermView from './SshTermView.jsx';
import '../styles/ssh.css';

/* 内置排查命令模板（用户自定义存库） */
const BUILTIN_SNIPS = [
  ['磁盘', 'df -h'],
  ['内存', 'free -m'],
  ['失败的服务', 'systemctl list-units --state=failed'],
  ['端口监听', 'ss -tlnp'],
  ['最近日志', 'journalctl -n 100 --no-pager'],
  ['容器列表', 'docker ps -a'],
];

/* vim/全屏程序启动会向终端发「查询」并等应答。xterm.js 6 的写入管线
   对其中两类会直接卡死（之后所有输出写都不再上屏，表现为 vim「进去
   就不能操作」）：
   ① XTGETTCAP 能力查询（DCS +q … ESC \）
   ② DECRQM 模式查询（CSI [?] Pm $ p，如 ESC[?12$p 查闪烁、?2026 查同步输出）
   xterm.js 不应答这些查询，程序收不到会回落内置 terminfo 默认值，功能
   不受影响，所以在写入前整段剥掉。状态机跨分片安全（查询可能被长轮询
   切块）。 */
class TermStreamSanitizer {
  constructor() {
    this.state = 0;
    this.hold = [];
  }   // 0常态 1见ESC 2见DCS 3见+ 4吞DCS 5吞中见ESC 6 CSI收集 7见$中间字节
  feed(bytes) {
    const out = [];
    for (const b of bytes) {
      switch (this.state) {
        case 0:
          if (b === 0x1b) this.state = 1;
          else out.push(b);
          break;
        case 1:
          if (b === 0x50) this.state = 2;                    // DCS 引入
          else if (b === 0x5b) { this.hold = [0x1b, 0x5b]; this.state = 6; }
          else { out.push(0x1b, b); this.state = 0; }
          break;
        case 2:
          if (b === 0x2b) { this.hold = [0x1b, 0x50, 0x2b]; this.state = 3; }
          else { out.push(0x1b, 0x50, b); this.state = 0; }
          break;
        case 3:
          if (b === 0x71) { this.hold = []; this.state = 4; }   // +q → 吞整个查询
          else { out.push(...this.hold, b); this.hold = []; this.state = 0; }
          break;
        case 4:
          if (b === 0x1b) this.state = 5;
          break;
        case 5:
          if (b === 0x5c) this.state = 0;                    // ST → 结束
          else if (b !== 0x1b) this.state = 4;
          break;
        case 6:                                              // CSI 参数区
          this.hold.push(b);
          if (b === 0x24) this.state = 7;                    // '$' 中间字节
          else if (b >= 0x40 && b <= 0x7e) {                 // 普通终字节
            out.push(...this.hold); this.hold = []; this.state = 0;
          } else if (b < 0x20) {                             // 控制字符内嵌（罕见）
            out.push(...this.hold); this.hold = [b] /*重新起头*/;
            this.state = b === 0x1b ? 1 : 0;
          }
          break;
        case 7:                                              // 见 '$' 后
          this.hold.push(b);
          if (b === 0x70) { this.hold = []; this.state = 0; } // 'p' → DECRQM，吞
          else if (b >= 0x40 && b <= 0x7e) {                 // 其他终字节，放行
            out.push(...this.hold); this.hold = []; this.state = 0;
          } else if (b < 0x20) {
            out.push(...this.hold); this.hold = [b];
            this.state = b === 0x1b ? 1 : 0;
          }
          break;
      }
    }
    return out.length === bytes.length ? bytes : Uint8Array.from(out);
  }
}

/** 菜单 · SSH 终端：舞台化布局——终端永远占满中栏，其余全部悬浮。
 *  左右两条悬浮坞（主机 / 信息+SFTP）盖在终端上、开合不挤压终端；
 *  Ctrl+K 命令面板聚合主机/命令/动作；键盘原样透传远端 shell。
 *  凭据只存本地库、只在服务端用于连接；API 永不回传明文。 */
export default function SshPage({ go }) {
  const { message } = AntApp.useApp();
  const [hosts, setHosts] = useState([]);
  const [sshReady, setSshReady] = useState(null);      // paramiko 可用性
  const [installing, setInstalling] = useState(false);
  const [llmHasKey, setLlmHasKey] = useState(null);   // LLM API Key 是否已配置
  const [sessions, setSessions] = useState([]);        // [{id, label, host_key, closed}]
  const [activeId, setActiveId] = useState('');
  const [connecting, setConnecting] = useState('');
  const [hostModal, setHostModal] = useState(null);    // 编辑中的主机表单
  const [customSnips, setCustomSnips] = useState([]);
  const [snipForm, setSnipForm] = useState(null);      // {name, command} | {id...}
  const [sftpList, setSftpList] = useState(null);      // {path, entries}
  const [sftpBusy, setSftpBusy] = useState(false);
  const [fwdOpen, setFwdOpen] = useState(false);
  const [aiOpen, setAiOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const screenRef = useRef(null);

  // 悬浮坞开合：记忆在 localStorage。终端优先 → 右坞默认收起
  const [railOpen, setRailOpen] = useState(
    () => localStorage.getItem('vigil_ssh_rail') !== '0');
  useEffect(() => {
    try { localStorage.setItem('vigil_ssh_rail', railOpen ? '1' : '0'); } catch { /* ignore */ }
  }, [railOpen]);
  const [dockOpen, setDockOpen] = useState(
    () => localStorage.getItem('vigil_ssh_panel') === '1');
  const [dockTab, setDockTab] = useState(
    () => (localStorage.getItem('vigil_ssh_docktab') === 'sftp' ? 'sftp' : 'server'));
  useEffect(() => {
    try { localStorage.setItem('vigil_ssh_panel', dockOpen ? '1' : '0'); } catch { /* ignore */ }
  }, [dockOpen]);
  const toggleRail = () => setRailOpen((v) => !v);
  const openDock = (tab) => {
    setDockOpen(true);
    setDockTab(tab);
    if (tab === 'sftp' && !sftpList) sftpLoad('');
  };

  const termsRef = useRef({});                         // id -> {term, fit}
  const sinceRef = useRef({});                         // id -> 已读输出绝对偏移
  const sessionsRef = useRef([]);                      // 轮询循环读最新表
  const activeRef = useRef('');
  const sendRef = useRef(null);
  const resizeRef = useRef(null);
  const payloadsRef = useRef({});                      // 会话 id -> 连接载荷（重连用）
  const pendingRef = useRef({});                       // 会话 id -> {buf, inflight} 按键合并
  const pollKickRef = useRef(null);                    // AbortController：会话集变化时踢醒轮询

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

  /* ---------- 跨菜单存活：重挂载时从后端恢复活着的会话（回放缓冲区还原历史） ---------- */
  useEffect(() => {
    (async () => {
      try {
        const d = await api('GET', '/api/ssh/sessions');
        const live = (d.sessions || []).filter((s) => !s.closed);
        if (!live.length) return;
        sessionsRef.current = live.map((s) => (
          { id: s.id, label: s.label, host_key: s.host_key || '' }));
        setSessions(sessionsRef.current);
        setActiveId((cur) => cur || live[0].id);
        for (const s of live) sinceRef.current[s.id] = 0;   // 从头回放缓冲区 → 历史还原
        pollKickRef.current?.abort();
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
    // 直接喂字节：xterm 内部按流式 UTF-8 解码，跨轮询分片的多字节
    // 字符不会碎；这里若先 TextDecoder 成字符串，分片边界上的中文
    // 会变 U+FFFD（vim/日志里的中文内容必踩）
    t.sanitizer ??= new TermStreamSanitizer();
    const bytes = t.sanitizer.feed(Uint8Array.from(atob(b64), (ch) => ch.charCodeAt(0)));
    if (bytes.length) t.term.write(bytes);
  }, []);

  // 从前端会话表摘除（服务端 gone/closed 或主动关闭）。同步改 ref：
  // 轮询循环读的是 ref，等 setState 落地会读到旧表造成 hot loop
  const dropSession = useCallback((sid) => {
    sessionsRef.current = sessionsRef.current.filter((x) => x.id !== sid);
    setSessions(sessionsRef.current);
    setActiveId((cur) => (cur === sid ? '' : cur));
  }, []);

  const closeSession = useCallback(async (sid) => {
    try { await api('POST', '/api/ssh/close', { session_id: sid }); } catch { /* ignore */ }
    delete sinceRef.current[sid];   // 终端实例由 TermView 卸载时自行 dispose
    delete pendingRef.current[sid];
    dropSession(sid);
    pollKickRef.current?.abort();
  }, [dropSession]);

  // 多路复用长轮询：所有会话共用一条连接（浏览器每 host 只有 6 条
  // HTTP/1.1 连接——每会话各挂一条在 5 台以上会吃光连接池，按键 POST
  // 全部排队，表现为「连多台后打字卡顿」）。会话增删时 abort 踢醒，
  // 立即带新会话集重发；异常退避 1s。常驻循环，不随会话数重启。
  useEffect(() => {
    let stop = false;
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    (async () => {
      while (!stop) {
        const list = sessionsRef.current.filter((s) => !s.closed);
        if (!list.length) { await sleep(250); continue; }
        const ac = new AbortController();
        pollKickRef.current = ac;
        const params = new URLSearchParams({ wait: '6' });
        params.set('sids', list.map((s) => s.id).join(','));
        for (const s of list) {
          params.set(`since_${s.id}`, String(sinceRef.current[s.id] ?? 0));
        }
        try {
          const d = await api('GET', `/api/ssh/output/multi?${params.toString()}`,
            undefined, { signal: ac.signal });
          if (stop) break;
          for (const [sid, r] of Object.entries(d.sessions || {})) {
            try {
              if (r.gone) { dropSession(sid); continue; }
              if (r.closed) {           // 先交付尾部数据再收标签
                if (r.data) writeB64(sid, r.data);
                dropSession(sid);
                continue;
              }
              // 先渲染再推 since：write 抛错时 since 不动，下轮自动重取（自愈，
              // 不丢数据块）
              if (r.data) writeB64(sid, r.data);
              sinceRef.current[sid] = r.index ?? sinceRef.current[sid] ?? 0;
            } catch (e) { /* 该会话本轮失败：since 未推进，下轮重取 */ }
          }
        } catch (e) {
          if (stop) break;
          if (ac.signal.aborted) continue;   // 被 kick：立即用新会话集重来
          await sleep(1000);
        }
      }
    })();
    return () => { stop = true; pollKickRef.current?.abort(); };
  }, [dropSession, writeB64]);

  // 发送按键到指定会话。请求在途时新按键先进缓冲，回包后合并补发：
  // 单键零延迟（首次立即发），连击/粘贴把 N 个请求并为 1-2 个。
  // 每会话独立队列，保证按键与快捷命令的先后顺序不变。
  // 发送失败且连接已死（410）时摘除标签并提示，绝不无声冻结。
  const sendToSession = useCallback((sid, data) => {
    if (!sid || data == null) return;
    const st = pendingRef.current[sid]
      || (pendingRef.current[sid] = { buf: '', inflight: false });
    st.buf += data;
    if (st.inflight) return;
    st.inflight = true;
    const flush = () => {
      const payload = st.buf;
      st.buf = '';
      api('POST', '/api/ssh/input', { session_id: sid, data: payload })
        .catch((e) => {
          const msg = String(e.message || '');
          if (msg.includes('连接已断开') || msg.includes('会话不存在')) {
            dropSession(sid);
            message.warning('连接已断开，可从服务器列表重连');
          }
        })
        .finally(() => { if (st.buf) flush(); else st.inflight = false; });
    };
    flush();
  }, [dropSession, message]);

  sendRef.current = sendToSession;
  resizeRef.current = (sid, cols, rows) => {
    api('POST', '/api/ssh/resize', { session_id: sid, cols, rows }).catch(() => {});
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
      payloadsRef.current[d.id] = payload;
      sessionsRef.current = [...sessionsRef.current,
        { id: d.id, label: d.label, host_key: d.host_key || '' }];
      setSessions(sessionsRef.current);
      setActiveId(d.id);
      pollKickRef.current?.abort();   // 新会话立即纳入轮询，不等当前长轮询返回
      message.success(`已连接 ${d.label}`);
      loadHosts();
    } catch (e) {
      message.error(e.message || '连接失败', 5);
    } finally {
      setConnecting('');
    }
  };

  const reconnect = async (sid) => {
    const payload = payloadsRef.current[sid];
    if (!payload) { message.warning('该会话无连接载荷，请从左侧重连'); return; }
    await closeSession(sid);
    await doConnect(payload, payload.host_id || payload.host || '');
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
    if (exist) { setActiveId(exist.id); return; }
    doConnect({ host_id: host.id }, host.id);
  };

  /* ---------- 主机表单 ---------- */
  const openHostModal = (host) => {
    setHostModal(host ? {
      id: host.id, name: host.name, host: host.host, port: host.port,
      username: host.username, auth_type: host.auth_type,
      key_path: host.key_path || '',
      group_name: host.group_name || '',
    } : { name: '', host: '', port: 22, username: 'root',
          auth_type: 'password', key_path: '', group_name: '' });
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

  const appendCmdHist = (cmd) => {
    const t = String(cmd || '').trim();
    if (!t) return;
    try {
      const prev = JSON.parse(localStorage.getItem('vigil_ssh_cmdhist') || '[]');
      const next = [t, ...prev.filter((x) => x !== t)].slice(0, 50);
      localStorage.setItem('vigil_ssh_cmdhist', JSON.stringify(next));
    } catch { /* ignore */ }
  };

  const sendSnip = (cmd) => {
    if (!activeRef.current) { message.warning('请先连接并选中一个终端'); return; }
    sendRef.current(activeRef.current, `${cmd}\n`);
    appendCmdHist(cmd);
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

  /* ---------- Ctrl+K 搜索（终端内不抢：Ctrl+K 是 bash 的 kill-line） ---------- */
  useEffect(() => {
    const onKey = (e) => {
      if ((e.ctrlKey || e.metaKey) && (e.key === 'k' || e.key === 'K')) {
        const el = document.activeElement;
        if (el && (el.closest?.('.xterm') || el.closest?.('.ssh-cmdbar'))) return;
        e.preventDefault();
        setSearchOpen((v) => !v);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  /* ---------- 渲染 ---------- */
  const activeSess = sessions.find((s) => s.id === activeId);
  const live = !!activeId && !activeSess?.closed;
  const paletteActions = [
    { ...SSH_ACTIONS.newHost, run: () => openHostModal(null) },
    { ...SSH_ACTIONS.info, run: () => openDock('server') },
    { ...SSH_ACTIONS.sftp, run: () => openDock('sftp') },
    { ...SSH_ACTIONS.forward, run: () => setFwdOpen(true) },
    { ...SSH_ACTIONS.ai, run: () => setAiOpen(true) },
    { ...SSH_ACTIONS.settings, run: () => go?.('#/settings') },
    ...(activeId ? [
      { ...SSH_ACTIONS.reconnect, run: () => reconnect(activeId) },
      { ...SSH_ACTIONS.disconnect, run: () => closeSession(activeId) },
    ] : []),
  ];

  return (
    <div ref={screenRef}
      className={`page-screen ssh-screen${railOpen ? '' : ' rail-closed'}${dockOpen ? '' : ' panel-closed'}`}>
      <main className="ssh-main">
        <div className="ssh-topbar">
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
            <button type="button" className="ssh-tab-add" title="新建连接"
              onClick={() => openHostModal(null)}><PlusOutlined /></button>
          </div>
          <div className="ssh-toolbar">
            {activeSess?.closed && (
              <Button size="small" type="text" icon={<ReloadOutlined />}
                onClick={() => reconnect(activeId)}>重连</Button>
            )}
            <Button size="small" type="text" icon={<SearchOutlined />}
              onClick={() => setSearchOpen(true)}>搜索</Button>
            <Tooltip title="服务器信息"><Button size="small" type="text"
              className={dockOpen && dockTab === 'server' ? 'on' : ''}
              icon={<AppstoreOutlined />} onClick={() => openDock('server')} /></Tooltip>
            <Tooltip title="SFTP 文件"><Button size="small" type="text"
              className={dockOpen && dockTab === 'sftp' ? 'on' : ''}
              icon={<FolderOpenOutlined />} onClick={() => openDock('sftp')} /></Tooltip>
            <Tooltip title="AI 运维助手"><Button size="small" type="text"
              className={aiOpen ? 'on' : ''}
              icon={<RobotOutlined />} onClick={() => setAiOpen(true)} /></Tooltip>
            <Tooltip title="端口转发"><Button size="small" type="text"
              icon={<ApiOutlined />} onClick={() => setFwdOpen(true)} /></Tooltip>
            <Tooltip title="设置"><Button size="small" type="text"
              icon={<SettingOutlined />} onClick={() => go?.('#/settings')} /></Tooltip>
            <span className="ssh-toolbar-sep" />
            <Tooltip title={railOpen ? '收起服务器列表' : '打开服务器列表'}>
              <Button size="small" type="text"
                icon={railOpen ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
                onClick={toggleRail} />
            </Tooltip>
            <Tooltip title={dockOpen ? '收起信息栏' : '打开信息栏'}>
              <Button size="small" type="text"
                icon={dockOpen ? <MenuFoldOutlined /> : <MenuUnfoldOutlined />}
                onClick={() => (dockOpen ? setDockOpen(false) : openDock(dockTab))} />
            </Tooltip>
          </div>
        </div>
        <div className="ssh-term-area">
          {sessions.map((s) => (
            <SshTermView key={s.id} sid={s.id} active={activeId === s.id}
              onReady={onTermReady} onDispose={onTermDispose}
              sendRef={sendRef} resizeRef={resizeRef} />
          ))}
          {!sessions.length && (
            <div className="ssh-welcome">
              <CodeOutlined className="icon" />
              <p>从服务器列表选择主机建立连接，或按 Ctrl+K 搜索</p>
              <span>
                支持密码 / 私钥登录 · Tab 补全与控制键原样透传 ·
                会话保活 · 断线提示 · SFTP 文件互传
              </span>
            </div>
          )}

          {/* ── 悬浮坞·左：主机列表（盖在终端上，不挤压） ── */}
          <aside className="ssh-rail ssh-scroll">
            {sshReady === false && (
              <div className="ssh-install">
                <span>SSH 终端需要 paramiko 组件（含依赖约 10MB，国内镜像）</span>
                <Button size="small" type="primary" ghost loading={installing}
                  onClick={installParamiko}>一键安装</Button>
              </div>
            )}
            <SshHostRail
              hosts={hosts}
              sessions={sessions}
              connecting={connecting}
              onConnect={connectHost}
              onEdit={openHostModal}
              onDelete={deleteHost}
              onNew={() => openHostModal(null)}
            />
          </aside>

          {/* ── 悬浮坞·右：服务器信息 / SFTP（页签切换，开合不挤压终端） ── */}
          <aside className="ssh-panel">
            <div className="ssh-dock-head">
              <div className="ssh-dock-tabs">
                <button type="button" className={dockTab === 'server' ? 'on' : ''}
                  onClick={() => openDock('server')}>信息</button>
                <button type="button" className={dockTab === 'sftp' ? 'on' : ''}
                  onClick={() => openDock('sftp')}>SFTP</button>
              </div>
              <Button size="small" type="text" icon={<CloseOutlined />}
                onClick={() => setDockOpen(false)} title="收起" />
            </div>
            <div className="ssh-dock-body ssh-scroll">
              {dockTab === 'server' ? (
                <SshSidePanel
                  host={hosts.find((h) => h.name === activeSess?.label
                    || `${h.username}@${h.host}` === activeSess?.label)}
                  sessionLabel={live ? activeSess?.label || '' : ''}
                  live={live}
                  info={info}
                  sessionId={activeId}
                  snips={allSnips}
                  onSendSnip={sendSnip}
                  onEditHost={() => { const h = hosts.find((x) => x.name === activeSess?.label
                    || `${x.username}@${x.host}` === activeSess?.label); if (h) openHostModal(h); }}
                  onDisconnect={() => closeSession(activeId)}
                  onEditSnip={setSnipForm}
                  onDeleteSnip={deleteSnip}
                  onNewSnip={() => setSnipForm({ name: '', command: '' })}
                  onOpenForwards={() => setFwdOpen(true)}
                />
              ) : (
                <SshSftpPanel
                  list={sftpList} busy={sftpBusy} connected={!!activeId}
                  onNavigate={sftpLoad}
                  onReload={() => sftpLoad(sftpList?.path || '')}
                  onUpload={sftpUpload}
                  onDownload={sftpDownload}
                />
              )}
            </div>
          </aside>
        </div>
        <div className="ssh-cmdbar-slot">
          <SshCommandBar
            sessionId={activeId}
            sendToTerminal={(t) => sendRef.current?.(activeId, t)}
          />
        </div>
      </main>

      <SshSearchPalette
        open={searchOpen} onClose={() => setSearchOpen(false)}
        hosts={hosts} sessions={sessions} snips={allSnips} activeId={activeId}
        onConnect={connectHost} onSendSnip={sendSnip} actions={paletteActions}
      />

      <SshSnipModal form={snipForm} onChange={setSnipForm}
        onSave={saveSnip} onClose={() => setSnipForm(null)} />

      <SshHostModal form={hostModal} hosts={hosts} onChange={setHostModal}
        onSave={saveHost} onClose={() => setHostModal(null)} />

      {/* AI 悬浮球（右下角）：白底圆角方块眼球，聊天窗打开时淡出收起 */}
      <button type="button" className={`ssh-ai-fab${aiOpen ? ' hide' : ''}`}
        onClick={() => setAiOpen(true)} aria-label="AI 运维助手" aria-hidden={aiOpen}
        tabIndex={aiOpen ? -1 : 0}>
        <EyeTracker size={44} shape="Cube" eyes="Slant" follow={75} bounce={40} />
      </button>

      <SshForwardModal open={fwdOpen} onClose={() => setFwdOpen(false)}
        hostKey={activeSess?.host_key || ''} sessionId={activeId} live={live} />

      {/* AI 悬浮聊天窗：常驻 DOM 双向过渡；会话/历史逻辑在组件内 */}
      <SshAiPanel
        open={aiOpen} onOpenChange={setAiOpen}
        containerRef={screenRef}
        sessionId={activeId}
        sessionLabel={live ? activeSess?.label || '' : ''}
        hostKey={activeSess?.host_key || ''}
        hostLabel={activeSess?.label || ''}
        llmHasKey={llmHasKey}
        sendToTerminal={(cmd) => sendRef.current?.(activeId, `${cmd}\n`)}
        go={go}
      />
    </div>
  );
}
