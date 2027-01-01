import { belongsToHost, sendInput } from '../features/ssh/session.js';
import { usePageInitialLoads } from '../components/PagePreparation.jsx';
import React, { useCallback, useEffect, useReducer, useRef, useState } from 'react';
import { App as AntApp, Button, Dropdown, Input, Modal } from 'antd';
import {
  CloudServerOutlined, CloseOutlined, CodeOutlined,
  PlusOutlined, SearchOutlined, RobotOutlined, EditOutlined, MoreOutlined, CopyOutlined, FontSizeOutlined,
  HighlightOutlined, ThunderboltOutlined, FileTextOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { BUILTIN_SNIPS } from '../features/ssh/sshSnips.js';
import TermStreamSanitizer from '../features/ssh/ssh-sanitizer.js';
import { isTerminalAutoReply, SshLogHighlighter } from '../features/ssh/sshLogHighlight.js';
import { useDockResize } from '../features/ssh/useDockResize.js';
import { useSftpListing } from '../features/ssh/useSftpListing.js';
import TerminalSearchBar from '../features/ssh/TerminalSearchBar.jsx';
import SshTransferPopover from '../features/ssh/SshTransferPopover.jsx';
import TerminalWorkspaceToolbar from '../features/ssh/TerminalWorkspaceToolbar.jsx';
import PageHead from '../components/PageHead.jsx';
import HostLibrary from '../features/ssh/HostLibrary.jsx';
import TerminalPanes, { SplitTools } from '../features/ssh/TerminalPanes.jsx';
import { initialLayout, readPref, sessionTitle, workspace, writePref } from '../features/ssh/workspace.js';
import SshAiPanel from './SshAiPanel.jsx';
import { dropSshAiJob } from '../features/ssh/sshAiJobs.js';
import SshCommandBar from './SshCommandBar.jsx';
import SshHostModal from './SshHostModal.jsx';
import SshSearchPalette, { SSH_ACTIONS } from './SshSearchPalette.jsx';
import SshSnipModal from './SshSnipModal.jsx';
import SshBatchInspectModal from '../features/ssh/SshBatchInspectModal.jsx';
import SshConfigImportModal from '../features/ssh/SshConfigImportModal.jsx';
import SshSnipVarsModal from '../features/ssh/SshSnipVarsModal.jsx';
import SshDispatchModal from '../features/ssh/SshDispatchModal.jsx';
import SshCrossHostModal from '../features/ssh/SshCrossHostModal.jsx';
import SshLogTailModal from '../features/ssh/SshLogTailModal.jsx';
import { envMeta, extractSnipVars, isProdEnv, nextReconnectDelay } from '../features/ssh/sshEnv.js';
import { guardedSend } from '../features/ssh/sshGuard.js';
import SshHostPicker from '../features/ssh/SshHostPicker.jsx';
import SshDock from '../features/ssh/SshDock.jsx';
import { SshStatusBar } from '../features/ssh/SshStatusBar.jsx';
import { fetchEntityProjectIds, saveEntityProjects } from '../components/ProjectTagPicker.jsx';
import TermContextMenu from '../features/ssh/TermContextMenu.jsx';
import { readClipboardText, writeClipboard } from '../features/ssh/termCopy.js';
import { nativePaths, stageDroppedItems } from '../features/ssh/dropStage.js';
import { joinRemote } from '../features/ssh/sftpFs.js';
import '../styles/ssh.css';
import '../styles/ssh-workspace.css';
import '../styles/ssh-files.css';

const SshFileEditor = React.lazy(() => import('../features/ssh/SshFileEditor.jsx'));

const DOCK_TABS = [
  { key: 'info', label: '信息' },
  { key: 'svc', label: '服务' },
  { key: 'sftp', label: '文件' },
  { key: 'cmds', label: '命令' },
  { key: 'fwd', label: '转发' },
];

/** 主机库与工作区共享同一组会话，切换视图不卸载终端。 */
export default function SshPage({ go }) {
  const { message, modal } = AntApp.useApp();
  const [hosts, setHosts] = useState([]);
  const [sshReady, setSshReady] = useState(null);      // paramiko 可用性
  const [installing, setInstalling] = useState(false);
  const [llmHasKey, setLlmHasKey] = useState(null);   // LLM API Key 是否已配置
  const [sessions, setSessions] = useState([]);        // [{id, label, host_key, closed}]
  const [layout, dispatch] = useReducer(workspace, initialLayout);
  const activeId = layout.active;
  const [library, setLibrary] = useState(false);
  const browsing = library || !sessions.length;
  const [hostError, setHostError] = useState(false);
  const [rename, setRename] = useState(null);
  const [fontSize, setFontSize] = useState(() => Math.max(10, Math.min(24, Number(readPref('fontSize', 13)) || 13)));
  const drafts = useRef(new Map());
  const aiDrafts = useRef(new Map());
  const selectSession = id => {
    dispatch({ type: 'select', id });
    setLibrary(false);
  };
  useEffect(() => {
    if (activeId) {
      const { active, panes, direction } = layout;
      writePref('layout', { active, panes, direction }, 'sessionStorage');
    }
  }, [layout]);
  useEffect(() => { writePref('fontSize', fontSize); }, [fontSize]);
  // 连接中的主机集合：一次点几台就并发连几台（同一台在途时不重复握手）
  const [connecting, setConnecting] = useState(() => new Set());
  const connectingRef = useRef(new Set());
  const markConnecting = useCallback((key, on) => {
    if (!key) return;
    const next = new Set(connectingRef.current);
    if (on) next.add(key); else next.delete(key);
    connectingRef.current = next;
    setConnecting(next);
  }, []);
  const [hostModal, setHostModal] = useState(null);    // 编辑中的主机表单
  const [customSnips, setCustomSnips] = useState([]);
  const [snipForm, setSnipForm] = useState(null);      // {name, command} | {id...}
  const [sftpDrag, setSftpDrag] = useState(false);     // 拖放高亮
  const [sftpSelectedEntries, setSftpSelectedEntries] = useState([]);
  const [editingFile, setEditingFile] = useState(null);
  const [uploadJobs, setUploadJobs] = useState([]);    // 上传队列（排队/运行/完成）
  const uploadPollRef = useRef(null);
  const uploadJobsRef = useRef([]);
  uploadJobsRef.current = uploadJobs;
  const uploadRunningRef = useRef(null);               // 正在跑的上传 localId
  const uploadSeqRef = useRef(0);
  const uploadPumpRef = useRef(null);
  const uploadPollFnRef = useRef(null);
  const [downloadJobs, setDownloadJobs] = useState([]);
  const downloadPollRef = useRef(new Map());
  const [crossJobs, setCrossJobs] = useState([]);
  const crossPollRef = useRef(new Map());
  const [logTailTarget, setLogTailTarget] = useState(null);
  const [vaultUnlockReq, setVaultUnlockReq] = useState(null); // { payload, key, splitFrom, opts }
  const [vaultMaster, setVaultMaster] = useState('');
  const [vaultUnlocking, setVaultUnlocking] = useState(false);
  const [aiOpen, setAiOpen] = useState(false);
  const [aiBadge, setAiBadge] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [inspectOpen, setInspectOpen] = useState(false);
  const [cfgImportOpen, setCfgImportOpen] = useState(false);
  const [pendingSnipVars, setPendingSnipVars] = useState(null);
  const [dispatchState, setDispatchState] = useState({ open: false, command: '' });
  const [crossHostTarget, setCrossHostTarget] = useState(null);
  const [followCwd, setFollowCwd] = useState(() => readPref('followCwd', false) === true);
  const [autoReconnect, setAutoReconnect] = useState(null); // { label, payload, attempt, remain }
  const manualClosingRef = useRef(new Set());
  const lastFollowedCwdRef = useRef({});
  const [sshProjectMeta, setSshProjectMeta] = useState({ projects: [], map: {} });

  useEffect(() => {
    if (aiOpen && aiBadge) setAiBadge(false);
  }, [aiOpen, aiBadge]);

  const loadSshProjectLinks = useCallback(() => {
    api('GET', '/api/projects/links-map?kind=ssh')
      .then((d) => setSshProjectMeta({ projects: d.projects || [], map: d.map || {} }))
      .catch(() => {});
  }, []);

  const openAiPanel = () => {
    if (activeId) setLibrary(false);
    setAiOpen(true);
  };
  const screenRef = useRef(null);

  // 专注态独立于底坞开合，退出后恢复进入前的工作区。
  const [termFocused, setTermFocused] = useState(false);
  const [filesExpanded, setFilesExpanded] = useState(false);
  const [termSearchId, setTermSearchId] = useState('');
  const [dockOpen, setDockOpen] = useState(
    () => localStorage.getItem('vigil_ssh_panel') !== '0');
  const [pickOpen, setPickOpen] = useState(false);  // ＋ 服务器选择器（可连续连多台）
  const [dockTab, setDockTab] = useState(() => {
    const saved = localStorage.getItem('vigil_ssh_docktab') || '';
    return DOCK_TABS.some((t) => t.key === saved) ? saved : 'info';   // 旧值 servers → info
  });
  const { list: sftpList, history: directoryHistory, busy: sftpBusy, error: sftpError,
    load: loadSftp, refresh: refreshSftp, forget: forgetSftp } =
    useSftpListing(activeId, !browsing && dockOpen && dockTab === 'sftp' && !termFocused);
  useEffect(() => {
    setTermSearchId('');
    setTermMenu(null);
  }, [activeId, browsing]);
  useEffect(() => {
    if (!sessions.length) setTermFocused(false);
  }, [sessions.length]);
  useEffect(() => {
    try { localStorage.setItem('vigil_ssh_panel', dockOpen ? '1' : '0'); } catch { /* ignore */ }
  }, [dockOpen]);
  useEffect(() => {
    try { localStorage.setItem('vigil_ssh_docktab', dockTab); } catch { /* ignore */ }
  }, [dockTab]);

  /* 底坞高度：拖分隔条改高度（逻辑在 features/ssh/useDockResize.js），记忆到 localStorage */
  const [dockH, dockDragging, onDockResizeStart] = useDockResize(screenRef);
  const [askReq, setAskReq] = useState(null);
  const [linkedMonitor, setLinkedMonitor] = useState(null);
  const pendingHandoffRef = useRef(null);
  // 请求仅交付一次，切换会话后不能再次执行上一个会话的操作。
  useEffect(() => { if (askReq) setAskReq(null); }, [askReq]);
  // 接收来自站点监控等模块的「SSH AI 排查」上下文交棒（支持自动连接关联主机并等待会话就绪后填入）
  useEffect(() => {
    try {
      const raw = sessionStorage.getItem('daymark_ssh_ai_prompt');
      if (!raw) return;
      sessionStorage.removeItem('daymark_ssh_ai_prompt');
      const payload = JSON.parse(raw);
      if (payload?.monitorId) {
        setLinkedMonitor({ id: Number(payload.monitorId), name: String(payload.monitorName || '') });
      }
      if (payload?.text) {
        pendingHandoffRef.current = {
          text: String(payload.text),
          hostId: Number(payload.hostId || 0),
          connected: false,
        };
        if (activeId && !payload.hostId) {
          setAskReq({ n: Date.now(), sid: activeId, mode: 'fill', text: String(payload.text) });
          openAiPanel();
          pendingHandoffRef.current = null;
        } else if (!payload.hostId) {
          message.info('已携带监控故障快照，选择并连接主机后将自动打开 SSH AI 排障');
        }
      }
    } catch {
      /* ignore invalid handoff */
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  // 主机列表加载后，若交棒指定了关联 ssh_host_id，自动发起连接
  useEffect(() => {
    const h = pendingHandoffRef.current;
    if (!h || !h.hostId || h.connected || !hosts.length) return;
    const target = hosts.find((x) => Number(x.id) === h.hostId);
    if (!target) {
      h.connected = true;
      return;
    }
    h.connected = true;
    connectHost(target);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hosts]);
  // 接收项目视图的「连终端」深链（#/ssh?connect_host=<id>）
  const connectParamDoneRef = useRef('');
  useEffect(() => {
    if (!hosts.length) return;
    const qs = (window.location.hash || '').split('?')[1] || '';
    const hid = Number(new URLSearchParams(qs).get('connect_host') || 0);
    if (!hid || connectParamDoneRef.current === `${hid}:${window.location.hash}`) return;
    const target = hosts.find((x) => Number(x.id) === hid);
    if (!target) return;
    connectParamDoneRef.current = `${hid}:${window.location.hash}`;
    connectHost(target);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hosts]);

  // 会话激活后把待交付的故障快照填入 SSH AI 面板
  useEffect(() => {
    const h = pendingHandoffRef.current;
    if (!h || !activeId) return;
    setAskReq({ n: Date.now(), sid: activeId, mode: 'fill', text: h.text });
    openAiPanel();
    pendingHandoffRef.current = null;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeId]);
  const expanded = filesExpanded && dockOpen && dockTab === 'sftp' && !termFocused && !browsing;
  useEffect(() => { if (!expanded) setFilesExpanded(false); }, [expanded]);
  const analyzeFile = entry => {
    if (activeRef.current !== activeId || !entry || entry.is_dir || !sftpList || sftpBusy) return;
    if (llmHasKey === false) { message.info('请先在设置中配置 SSH 使用的 AI 模型'); return; }
    setAskReq({ n: Date.now(), mode: 'file', sid: activeId, path: joinRemote(sftpList.path, entry.name) });
    openAiPanel();
  };
  const [termMenu, setTermMenu] = useState(null);      // 终端右键菜单 {x,y,selection}

  const openDock = (tab) => {
    setLibrary(false);
    setTermFocused(false);
    setDockOpen(true);
    setDockTab(tab);
  };

  const termsRef = useRef({});                         // id -> {term, fit}
  const sinceRef = useRef({});                         // id -> 已读输出绝对偏移
  const sessionsRef = useRef([]);                      // 轮询循环读最新表
  const activeRef = useRef('');
  const terminalHidden = useRef(browsing || expanded);
  const sendRef = useRef(null);
  const resizeRef = useRef(null);
  const payloadsRef = useRef({});                      // 会话 id -> 连接载荷（重连用）
  const pendingRef = useRef({});                       // 会话 id -> {buf, inflight} 按键合并
  const pollKickRef = useRef(null);                    // AbortController：会话集变化时踢醒轮询
  const tabBtnRefs = useRef({});                       // 坞页签按钮（滑动指示器测量）
  const tabIndRef = useRef(null);                      // 指示器元素

  sessionsRef.current = sessions;
  activeRef.current = activeId;
  terminalHidden.current = browsing || expanded;

  /* ---------- 终端右键菜单：复制 / 粘贴 / 问 AI / 解释这段 ----------
     右键不再直接复制（用户口径 2026-11-13）：先弹菜单，复制只是其中一项。
     问 AI / 解释这段复用「选中即问」的 askReq 通道，落到右侧 AI 面板。 */
  const closeTermMenu = useCallback(() => setTermMenu(null), []);
  const termMenuCopy = async () => {
    const text = termMenu?.selection || '';
    closeTermMenu();
    const ok = await writeClipboard(text);
    message[ok ? 'success' : 'warning'](ok ? '已复制' : '写剪贴板被系统拒绝');
  };
  const termMenuPaste = async () => {
    const sid = termMenu?.sid;
    closeTermMenu();
    const text = await readClipboardText();
    if (!text) { message.warning('剪贴板里没有文字'); return; }
    if (!sid || terminalHidden.current || sid !== activeRef.current || !termsRef.current[sid]) {
      message.warning('终端已切换，未粘贴'); return;
    }
    sendRef.current?.(sid, text);
    termsRef.current[sid]?.term?.focus?.();
  };
  const termMenuAsk = () => {
    const text = termMenu?.selection || '';
    closeTermMenu();
    setAskReq({ n: Date.now(), sid: activeId, mode: 'fill', text: `> 选中的终端内容：\n${text}\n` });
    setAiOpen(true);
  };
  const termMenuExplain = () => {
    const text = termMenu?.selection || '';
    closeTermMenu();
    setAskReq({
      n: Date.now(), sid: activeId, mode: 'ask',
      text: `解释这段终端输出（可能截断）：\n\`\`\`\n${text}\n\`\`\``,
    });
    setAiOpen(true);
  };
  const termMenuSmartAction = (target) => {
    closeTermMenu();
    if (!target) return;
    if (target.kind === 'url') {
      window.open(target.value, '_blank', 'noopener,noreferrer');
    } else if (target.kind === 'path') {
      openDock('sftp');
      if (activeId) loadSftp(activeId, target.value);
    } else if (target.kind === 'ip') {
      go?.('#/sites');
      message.info(`已跳转站点监控（可检索 ${target.value}）`);
    } else if (target.kind === 'port') {
      openDock('fwd');
      message.info(`已打开端口转发，可新建本地/远程 ${target.value} 端口转发`);
    }
  };

  // 页签滑动指示器：跟随激活页签平移（项目统一弹性曲线）
  useEffect(() => {
    const move = () => {
      const btn = tabBtnRefs.current[dockTab];
      const ind = tabIndRef.current;
      if (!btn || !ind) return;
      ind.style.width = `${btn.offsetWidth}px`;
      ind.style.transform = `translateX(${btn.offsetLeft}px)`;
    };
    move();
    // 首次渲染字体加载后宽度可能变化，二次校正
    const t = setTimeout(move, 300);
    return () => clearTimeout(t);
  }, [dockTab, dockOpen, browsing, termFocused]);

  /* ---------- 数据加载 ---------- */
  const loadHosts = useCallback(async () => {
    try {
      const d = await api('GET', '/api/ssh/hosts');
      setHosts(d.hosts || []);
      setHostError(false);
    } catch { setHostError(true); }
  }, []);

  const loadSnips = useCallback(async () => {
    try {
      const d = await api('GET', '/api/ssh/snips');
      setCustomSnips(d.snips || []);
    } catch { /* ignore */ }
  }, []);

  const loadSshStatus = useCallback(() =>
    api('GET', '/api/ssh/status').then((d) => {
      setSshReady(!!d?.available);
      setLlmHasKey(!!d?.llm_has_key);
    }).catch(() => setSshReady(false)), []);
  usePageInitialLoads(loadHosts, loadSnips, loadSshProjectLinks, loadSshStatus);

  /* ---------- 跨菜单存活：重挂载时从后端恢复活着的会话（回放缓冲区还原历史） ---------- */
  const restoreSessions = useCallback(async () => {
      try {
        const d = await api('GET', '/api/ssh/sessions');
        const live = (d.sessions || []).filter((s) => !s.closed);
        if (!live.length) return;
        const restored = live.filter(s => !sessionsRef.current.some(item => item.id === s.id))
          .map(s => ({
            id: s.id,
            label: s.label,
            host_key: s.host_key || '',
            env_tag: s.env_tag || '',
            jump_host_id: Number(s.jump_host_id || 0),
            cwd: s.cwd || '',
            recording: !!s.recording,
            ephemeral: !!s.ephemeral,
            channel_mode: s.channel_mode || 'dual',
            caps: s.caps || { sftp: null, exec: null },
            source_format: s.source_format || '',
          }));
        sessionsRef.current = [...sessionsRef.current, ...restored];
        setSessions(sessionsRef.current);
        dispatch({ type: 'restore', ids: live.map(s => s.id), saved: readPref('layout', null, 'sessionStorage') });
        for (const s of restored) sinceRef.current[s.id] = 0;   // 从头回放缓冲区 → 历史还原
        pollKickRef.current?.abort();
      } catch (error) {
        console.warn('终端会话恢复失败', error.message);
      }
  }, []);
  usePageInitialLoads(restoreSessions);

  /* ---------- 服务器信息（连接后自动采集，60s 缓存；可强制刷新） ---------- */
  const [info, setInfo] = useState(null);
  const [infoLoading, setInfoLoading] = useState(false);
  const infoRequest = useRef(0);
  const loadInfo = useCallback(async (sid, force = false) => {
    if (!sid) return true;
    const request = ++infoRequest.current;
    setInfoLoading(true);
    try {
      const d = await api('GET',
        `/api/ssh/info?session_id=${encodeURIComponent(sid)}${force ? '&force=1' : ''}`);
      if (request !== infoRequest.current || activeIdRef.current !== sid) return false;
      setInfo(d);
      return true;       // 信息卡靠返回值区分「刷新成功」与「静默失败」
    } catch {
      return false;
    } finally {
      if (request === infoRequest.current) setInfoLoading(false);
    }
  }, []);

  // 消费来自 USM / 堡垒机 / ssh:// 外部唤起的待连接请求（凭据仅在后端内存，前端只拿元数据 id）
  const consumingExtRef = useRef(false);
  const consumeExternalSsh = useCallback(async () => {
    if (consumingExtRef.current) return;
    consumingExtRef.current = true;
    try {
      const d = await api('GET', '/api/ssh/external/pending');
      const items = d?.items || [];
      for (const it of items) {
        try {
          const r = await api('POST', '/api/ssh/external/connect', { id: it.id });
          sinceRef.current[r.id] = 0;
          sessionsRef.current = [...sessionsRef.current, {
            id: r.id,
            label: r.label,
            host_key: r.host_key || '',
            env_tag: '',
            jump_host_id: 0,
            cwd: '',
            recording: false,
            ephemeral: true,
            channel_mode: r.channel_mode || 'mux',
            caps: r.caps || { sftp: null, exec: null },
            source_format: r.source_format || it.source_format || 'external',
          }];
          setSessions(sessionsRef.current);
          selectSession(r.id);
          pollKickRef.current?.abort();
          setDockOpen(false);
          message.success(`已通过外部会话连接 ${r.label}`);
        } catch (err) {
          message.error(err.message || `外部 SSH 连接失败（${it.host}）`, 6);
        }
      }
    } catch {
      /* ignore when endpoint unavailable */
    } finally {
      consumingExtRef.current = false;
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [message]);

  useEffect(() => {
    consumeExternalSsh();
    const onExt = () => consumeExternalSsh();
    window.addEventListener('daymark:ssh-external', onExt);
    return () => window.removeEventListener('daymark:ssh-external', onExt);
  }, [consumeExternalSsh]);

  // 切换到某会话时自动刷新该服务器的信息（临时/堡垒机会话跳过自动探测，避免抢占单通道或打断 OTP 菜单）
  useEffect(() => {
    setInfo(null);
    if (!activeId) return;
    const cur = sessionsRef.current.find((x) => x.id === activeId);
    if (cur?.ephemeral) return;
    loadInfo(activeId);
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
  const [logHighlight, setLogHighlight] = useState(() => readPref('logHighlight', true) !== false);
  const logHighlightRef = useRef(logHighlight);
  logHighlightRef.current = logHighlight;
  const [broadcastOn, setBroadcastOn] = useState(false);
  const broadcastRef = useRef(false);
  broadcastRef.current = broadcastOn;
  const layoutRef = useRef(layout);
  layoutRef.current = layout;

  // 退出分屏或放大单窗时自动关闭广播输入，防止离开分屏后误操作多台主机
  const splitActive = layout.panes.length >= 2 && !layout.zoom;
  useEffect(() => {
    if (!splitActive && broadcastOn) setBroadcastOn(false);
  }, [splitActive, broadcastOn]);

  const toggleLogHighlight = () => {
    setLogHighlight((prev) => {
      const next = !prev;
      writePref('logHighlight', next);
      message.info(next ? '已开启终端日志关键词高亮（自动避让 vim/htop）' : '已关闭终端日志关键词高亮');
      return next;
    });
  };

  const toggleBroadcast = () => {
    if (!splitActive) return;
    setBroadcastOn((prev) => {
      const next = !prev;
      message.info(next ? `已开启分屏广播输入（同步发送到 ${layout.panes.length} 个分屏终端）` : '已关闭分屏广播输入');
      return next;
    });
  };

  const activeIdRef = useRef('');
  activeIdRef.current = activeId;
  const errScanAtRef = useRef(0);                       // 报错感知去抖（60s）
  const writeB64 = useCallback((sid, b64) => {
    const t = termsRef.current[sid];
    if (!t || !b64) return;
    t.sanitizer ??= new TermStreamSanitizer();
    const bytes = t.sanitizer.feed(Uint8Array.from(atob(b64), (ch) => ch.charCodeAt(0)));
    if (bytes.length) {
      if (logHighlightRef.current) {
        t.highlighter ??= new SshLogHighlighter();
        t.term.write(t.highlighter.process(bytes));
      } else {
        t.highlighter?.observe(bytes);
        t.term.write(bytes);
      }
    }
  }, []);

  // 从前端会话表摘除（服务端 gone/closed 或主动关闭）。同步改 ref：
  // 轮询循环读的是 ref，等 setState 落地会读到旧表造成 hot loop
  const dropSession = useCallback((sid) => {
    drafts.current.delete(sid);
    aiDrafts.current.delete(sid);
    dropSshAiJob(sid);
    delete pendingRef.current[sid];
    delete sinceRef.current[sid];
    delete payloadsRef.current[sid];
    sessionsRef.current = sessionsRef.current.filter((x) => x.id !== sid);
    setSessions(sessionsRef.current);
    forgetSftp(sid);
    const next = sessionsRef.current[0]?.id || '';
    dispatch({ type: 'drop', id: sid, next });
  }, [forgetSftp]);

  const closeSession = useCallback(async (sid) => {
    manualClosingRef.current.add(sid);
    try {
      await api('POST', '/api/ssh/close', { session_id: sid });
    } catch (error) {
      manualClosingRef.current.delete(sid);
      message.error(error.message || '断开会话失败，请重试');
      return false;
    }
    dropSession(sid);
    manualClosingRef.current.delete(sid);
    pollKickRef.current?.abort();
    return true;
  }, [dropSession, message]);

  const scheduleAutoReconnect = useCallback((sid, attempt = 0) => {
    if (manualClosingRef.current.has(sid)) return;
    const sess = sessionsRef.current.find((x) => x.id === sid);
    if (sess?.ephemeral) {
      message.info(`堡垒机会话「${sess.alias || sess.label}」已断开，请在堡垒机客户端重新发起连接`);
      return;
    }
    const payload = payloadsRef.current[sid];
    if (!payload) return;
    const delay = nextReconnectDelay(attempt);
    setAutoReconnect({
      label: sess?.alias || sess?.label || '服务器',
      payload,
      attempt,
      remain: delay,
    });
  }, [message]);

  // 多路复用长轮询：所有会话共用一条连接（浏览器每 host 只有 6 条
  // HTTP/1.1 连接——每会话各挂一条在 5 台以上会吃光连接池，按键 POST
  // 全部排队，表现为「连多台后打字卡顿」）。会话增删时 abort 踢醒，
  // 立即带新会话集重发；异常退避 1s。常驻循环，不随会话数重启。
  useEffect(() => {
    let stop = false;
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    (async () => {
      while (!stop) {
        const list = sessionsRef.current.filter((s) => !s.closed && termsRef.current[s.id]);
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
              if (!termsRef.current[sid]) continue;
              if (r.gone) {
                scheduleAutoReconnect(sid, 0);
                dropSession(sid);
                continue;
              }
              if (r.closed) {           // 先交付尾部数据再收标签
                if (r.data) writeB64(sid, r.data);
                scheduleAutoReconnect(sid, 0);
                dropSession(sid);
                continue;
              }
              // 先渲染再推 since：write 抛错时 since 不动，下轮自动重取（自愈，
              // 不丢数据块）
              if (r.data) writeB64(sid, r.data);
              sinceRef.current[sid] = r.index ?? sinceRef.current[sid] ?? 0;
            } catch (e) {
              message.warning({ key: 'ssh-render', content: '终端显示异常，正在重试' });
              await sleep(1000);
            }
          }
        } catch (e) {
          if (stop) break;
          if (ac.signal.aborted) continue;   // 被 kick：立即用新会话集重来
          message.warning({ key: 'ssh-output', content: '终端输出异常，正在重试' });
          await sleep(1000);
        }
      }
    })();
    return () => { stop = true; pollKickRef.current?.abort(); };
  }, [dropSession, writeB64, message, scheduleAutoReconnect]);

  // 发送按键到指定会话。请求在途时新按键先进缓冲，回包后合并补发：
  // 单键零延迟（首次立即发），连击/粘贴把 N 个请求并为 1-2 个。
  // 每会话独立队列，保证按键与快捷命令的先后顺序不变。
  // 发送失败且连接已死（410）时摘除标签并提示，绝不无声冻结。
  const sendToSession = useCallback((sid, data) => {
    const lay = layoutRef.current;
    const shouldBroadcast = broadcastRef.current
      && lay.panes.length >= 2
      && !lay.zoom
      && lay.panes.includes(sid)
      && !isTerminalAutoReply(data);
    if (shouldBroadcast) {
      const liveIds = lay.panes.filter((pid) => {
        const s = sessionsRef.current.find((x) => x.id === pid);
        return s && !s.closed;
      });
      if (liveIds.length > 1) {
        liveIds.forEach((pid) => sendInput(
          pendingRef.current, pid, data, { api, dropSession, message, modal }));
        return;
      }
    }
    return sendInput(pendingRef.current, sid, data, { api, dropSession, message, modal });
  }, [dropSession, message, modal]);

  sendRef.current = sendToSession;
  resizeRef.current = (sid, cols, rows) =>
    api('POST', '/api/ssh/resize', { session_id: sid, cols, rows }).catch(() => {});

  const onTermReady = useCallback((sid, term, fit) => {
    termsRef.current[sid] = { term, fit };
    pollKickRef.current?.abort();
  }, []);
  const onTermDispose = useCallback((sid) => {
    delete termsRef.current[sid];
    delete sinceRef.current[sid];
  }, []);

  const doConnect = async (payload, key, splitFrom = '', opts = {}) => {
    if (key && connectingRef.current.has(key)) return;   // 同一台在途：忽略重复点击
    markConnecting(key, true);
    try {
      const d = await api('POST', '/api/ssh/connect', payload);
      sinceRef.current[d.id] = 0;
      payloadsRef.current[d.id] = payload;
      sessionsRef.current = [...sessionsRef.current, {
        id: d.id,
        label: d.label,
        host_key: d.host_key || '',
        env_tag: d.env_tag || '',
        jump_host_id: Number(d.jump_host_id || 0),
        cwd: d.cwd || '',
        recording: false,
      }];
      setSessions(sessionsRef.current);
      if (!opts.reconnecting) setAutoReconnect(null);
      if (splitFrom && activeRef.current === splitFrom) {
        dispatch({ type: 'split', id: d.id, direction: 'columns' });
      } else {
        selectSession(d.id);
      }
      pollKickRef.current?.abort();   // 新会话立即纳入轮询，不等当前长轮询返回
      message.success(`已连接 ${d.label}`);
      loadHosts();
      setDockOpen(false);             // 终端优先：连上即把舞台还给终端
      return d.id;
    } catch (e) {
      if (e.status === 423 || /密码库/.test(String(e.message || '')) && /解锁/.test(String(e.message || ''))) {
        setVaultMaster('');
        setVaultUnlockReq({ payload, key, splitFrom, opts });
        return '';
      }
      message.error(e.message || '连接失败', 5);
      return '';
    } finally {
      markConnecting(key, false);
    }
  };

  const submitVaultUnlockAndConnect = async () => {
    if (!vaultUnlockReq) return;
    if (!vaultMaster) { message.warning('请输入密码库主密码'); return; }
    setVaultUnlocking(true);
    try {
      await api('POST', '/api/passwords/unlock', { master: vaultMaster });
      const req = vaultUnlockReq;
      setVaultUnlockReq(null);
      setVaultMaster('');
      await doConnect(req.payload, req.key, req.splitFrom, req.opts);
    } catch (e) {
      message.error(e.message || '主密码不正确');
    } finally {
      setVaultUnlocking(false);
    }
  };

  // 自动重连倒计时（指数退避：3 -> 6 -> 12 -> 24 -> 30s）
  useEffect(() => {
    if (!autoReconnect) return undefined;
    if (autoReconnect.remain > 0) {
      const t = setTimeout(() => {
        setAutoReconnect((cur) => (cur ? { ...cur, remain: Math.max(0, cur.remain - 1) } : null));
      }, 1000);
      return () => clearTimeout(t);
    }
    let alive = true;
    (async () => {
      const { payload, attempt, label } = autoReconnect;
      const newId = await doConnect(payload, payload.host_id || payload.host || '', '', { reconnecting: true });
      if (!alive) return;
      if (newId) {
        setAutoReconnect(null);
        if (dockTab === 'sftp') refreshSftp(newId);
        message.success(`已自动重连 ${label}`);
      } else if (attempt < 5) {
        const nextAttempt = attempt + 1;
        setAutoReconnect({ label, payload, attempt: nextAttempt, remain: nextReconnectDelay(nextAttempt) });
      } else {
        setAutoReconnect(null);
        message.warning(`多次自动重连 ${label} 失败，请手动检查网络或主机状态`);
      }
    })();
    return () => { alive = false; };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoReconnect]);

  // 跟随终端 cwd（启用后与 SFTP 目录自动同步）
  const syncSessionMeta = useCallback(async (sid) => {
    if (!sid) return null;
    try {
      const d = await api('GET', '/api/ssh/sessions');
      const list = d?.sessions || [];
      const found = list.find((s) => s.id === sid);
      if (found) {
        sessionsRef.current = sessionsRef.current.map((s) => (
          s.id === sid
            ? { ...s, cwd: found.cwd || s.cwd || '', recording: !!found.recording }
            : s
        ));
        setSessions(sessionsRef.current);
      }
      return found || null;
    } catch {
      return null;
    }
  }, []);

  const followCwdNow = useCallback(async () => {
    if (!activeId) return;
    const found = await syncSessionMeta(activeId);
    const cwd = found?.cwd || '';
    if (cwd) {
      lastFollowedCwdRef.current[activeId] = cwd;
      loadSftp(activeId, cwd);
      message.info(`SFTP 已切换到 ${cwd}`);
    } else {
      message.info('尚未检测到终端当前目录，请在终端内执行一次 cd 或回车');
    }
  }, [activeId, syncSessionMeta, loadSftp, message]);

  useEffect(() => {
    if (!followCwd || !activeId || dockTab !== 'sftp' || !dockOpen) return undefined;
    let alive = true;
    const poll = async () => {
      const found = await syncSessionMeta(activeId);
      if (!alive) return;
      const cwd = found?.cwd || '';
      if (cwd && cwd !== lastFollowedCwdRef.current[activeId]) {
        lastFollowedCwdRef.current[activeId] = cwd;
        loadSftp(activeId, cwd);
      }
    };
    poll();
    const timer = setInterval(poll, 1500);
    return () => { alive = false; clearInterval(timer); };
  }, [followCwd, activeId, dockTab, dockOpen, syncSessionMeta, loadSftp]);

  const reconnect = async (sid) => {
    const session = sessionsRef.current.find(s => s.id === sid);
    const host = hosts.find(h => belongsToHost(session, h));
    const payload = payloadsRef.current[sid] || (host && { host_id: host.id });
    if (!payload) { message.warning('该会话无连接载荷，请从服务器列表重连'); return; }
    if (!await closeSession(sid)) return;
    await doConnect(payload, payload.host_id || payload.host || '');
  };

  const hostSession = (host) => sessions.find((s) => belongsToHost(s, host));

  const connectHost = (host, opts = {}) => {
    const exist = hostSession(host);
    if (exist && !opts.newWindow) {
      focusSession(exist.id); return;
    }
    if (host.auth_type === 'password' && !host.has_password && !host.vault_item_id) {
      message.warning('该主机未保存密码，请先编辑补全'); return;
    }
    doConnect({ host_id: host.id }, host.id, opts.splitFrom);   // 在途防重：连点不会连开两个
  };

  const connectNewWindow = (host) => connectHost(host, { newWindow: true });

  /* ---------- 主机表单 ---------- */
  const openHostModal = (host) => {
    setHostModal(host ? {
      id: host.id, name: host.name, host: host.host, port: host.port,
      username: host.username, auth_type: host.auth_type,
      key_path: host.key_path || '',
      group_name: host.group_name || '',
      env_tag: host.env_tag || '',
      jump_host_id: Number(host.jump_host_id || 0),
      vault_item_id: host.vault_item_id || '',
      project_ids: [],
    } : { name: '', host: '', port: 22, username: 'root',
          auth_type: 'password', key_path: '', group_name: '',
          env_tag: '', jump_host_id: 0, vault_item_id: '', project_ids: [] });
    if (host?.id) {
      fetchEntityProjectIds('ssh', host.id)
        .then((ids) => setHostModal((cur) => (cur && cur.id === host.id ? { ...cur, project_ids: ids } : cur)))
        .catch(() => {});
    }
  };

  const saveHost = async () => {
    const { project_ids: projIds, ...payload } = hostModal || {};
    if (!payload.password) delete payload.password;   // 编辑留空 = 保留原密码
    try {
      const d = await api('POST', '/api/ssh/host/save', payload);
      const savedId = d.id || payload.id;
      if (savedId && Array.isArray(projIds)) {
        await saveEntityProjects('ssh', savedId, projIds).catch(() => {});
        loadSshProjectLinks();
      }
      setHosts(d.hosts || []);
      setHostModal(null);
      message.success('已保存');
    } catch (e) {
      message.error(e.message);
    }
  };

  const deleteHost = host => modal.confirm({
    title: `删除主机「${host.name}」？`,
    content: '该主机的本地连接配置和保存的凭据将一并移除。',
    okText: '删除', okButtonProps: { danger: true }, cancelText: '取消',
    onOk: () => removeHost(host),
  });
  const removeHost = async (host) => {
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

  const dispatchSingleSnip = (rawCmd) => {
    const targetSid = activeId;
    const sess = sessionsRef.current.find((x) => x.id === targetSid);
    const host = hosts.find((h) => belongsToHost(sess, h));
    const isProd = isProdEnv(host?.env_tag || sess?.env_tag);
    const hostLabel = sess ? sessionTitle(sess, sessionsRef.current) : '';
    guardedSend({
      api,
      modal,
      command: rawCmd,
      isProd,
      hostLabel,
      send: (cmd) => {
        if (!targetSid || terminalHidden.current || activeRef.current !== targetSid) {
          message.warning('终端已切换，命令未发送');
          return;
        }
        sendRef.current(targetSid, `${cmd}\n`);
        appendCmdHist(cmd);
      },
    });
  };

  const sendSnip = (cmd, name = '') => {
    if (!activeId || terminalHidden.current || activeRef.current !== activeId) {
      message.warning('请先连接并选中一个终端'); return;
    }
    if (extractSnipVars(cmd).length > 0) {
      setPendingSnipVars({ name, command: cmd });
      return;
    }
    dispatchSingleSnip(cmd);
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

  /* 下载：起后台 job → 轮询进度（服务端线程在跑，大文件不占前端）。
     文件与目录都走这条：目录由后端递归展开、保留结构；完成后后端
     自动在资源管理器里打开下载目录，前端只负责提示与进度。 */
  const stopDownloadPoll = useCallback(() => {
    downloadPollRef.current.forEach((timer) => clearTimeout(timer));
    downloadPollRef.current.clear();
  }, []);

  const stopCrossPoll = useCallback(() => {
    crossPollRef.current.forEach((timer) => clearTimeout(timer));
    crossPollRef.current.clear();
  }, []);

  const pollCrossJob = useCallback((jobId) => {
    const polls = crossPollRef.current;
    const update = (patch) => setCrossJobs((jobs) => jobs.map((j) => (
      j.job_id === jobId ? { ...j, ...patch } : j
    )));
    const tick = async () => {
      try {
        const d = await api('GET', `/api/ssh/sftp/cross/status?job_id=${encodeURIComponent(jobId)}`);
        if (!polls.has(jobId)) return;
        update(d);
        if (d.status === 'running') {
          polls.set(jobId, setTimeout(tick, 450));
          return;
        }
        polls.delete(jobId);
        if (d.status === 'done') {
          message.success(`跨机直传完成：${d.dst_path}`);
          if (d.dst_session_id) refreshSftp(d.dst_session_id, { onlyLoaded: true });
        } else if (d.status === 'error') {
          message.error(`跨机直传失败：${d.error || '未知错误'}`);
        } else if (d.status === 'cancelled') {
          message.info('跨机直传已取消');
        }
      } catch (e) {
        if (!polls.has(jobId)) return;
        polls.delete(jobId);
        update({ status: 'error', error: e.message || '状态查询失败' });
      }
    };
    polls.set(jobId, setTimeout(tick, 350));
  }, [message, refreshSftp]);

  const startCrossJob = useCallback((job) => {
    if (!job?.job_id) return;
    setCrossJobs((prev) => [...prev, { ...job, localId: `cross-${job.job_id}`, kind: 'cross' }]);
    pollCrossJob(job.job_id);
  }, [pollCrossJob]);

  const cancelCrossJob = async (job, dismiss) => {
    if (dismiss || job.status !== 'running') {
      setCrossJobs((jobs) => jobs.filter((x) => x.job_id !== job.job_id));
      return;
    }
    try {
      await api('POST', '/api/ssh/sftp/cross/cancel', { job_id: job.job_id });
      message.info('正在取消跨机直传…');
    } catch (e) {
      message.warning(e.message || '取消失败');
    }
  };

  const pollDownloadJob = useCallback((jobId) => {
    const polls = downloadPollRef.current;
    const update = (patch) => setDownloadJobs((jobs) => jobs.map((job) =>
      job.job_id === jobId ? { ...job, ...patch } : job));
    let retries = 0;
    const tick = async () => {
      try {
        const d = await api('GET',
          `/api/ssh/sftp/download/status?job_id=${encodeURIComponent(jobId)}`);
        if (!polls.has(jobId)) return;
        retries = 0;
        update(d);
        if (d.status === 'running') {
          polls.set(jobId, setTimeout(tick, 400));
          return;
        }
        polls.delete(jobId);
        if (d.status === 'done') {
          message.success(`已下载 ${d.files_done || 0} 个文件到 ${d.local_dir || '本地目录'}`);
        } else if (d.status === 'error') {
          message.error(`已下载 ${d.files_done || 0} 个，${d.error || '下载失败'}`);
        } else if (d.status === 'cancelled') {
          message.info('下载已取消');
        }
      } catch (e) {
        if (!polls.has(jobId)) return;
        if (e.status === 404) {
          polls.delete(jobId);
          update({ status: 'error', error: e.message });
          message.error(e.message);
          return;
        }
        if (!retries++) message.warning('下载状态查询失败，正在重试');
        polls.set(jobId, setTimeout(tick, Math.min(10000, retries * 1000)));
      }
    };
    polls.set(jobId, setTimeout(tick, 300));
  }, [message]);

  const downloadRemote = async ({ sessionId, path, paths, name }) => {
    try {
      const d = await api('POST', '/api/ssh/sftp/download', {
        session_id: sessionId,
        remote_paths: paths || [path],
      });
      if (!transfersMounted.current) return;
      setDownloadJobs((jobs) => [...jobs, {
        localId: d.job_id,
        status: 'running', percent: 0, job_id: d.job_id,
        files_total: d.files_total, files_done: 0,
        bytes_total: d.bytes_total, bytes_done: 0,
        current: name, errors: [], local_dir: d.local_dir,
      }]);
      pollDownloadJob(d.job_id);
    } catch (e) {
      message.error(e.message || '下载启动失败');
    }
  };
  const sftpDownload = (selection) => {
    if (!activeId || !sftpList) { message.warning('请先打开远程目录'); return; }
    const entries = Array.isArray(selection) ? selection : [selection];
    const paths = entries.map((entry) => joinRemote(sftpList.path, entry.name));
    downloadRemote({
      sessionId: activeId,
      path: paths[0],
      paths,
      name: entries.length > 1 ? `${entries.length} 项` : entries[0]?.name,
    });
  };

  const cancelSftpDownload = async (job, dismiss) => {
    if (dismiss || job.status !== 'running') {
      setDownloadJobs((jobs) => jobs.filter((item) => item.job_id !== job.job_id));
      return;
    }
    try {
      await api('POST', '/api/ssh/sftp/download/cancel', { job_id: job.job_id });
      message.info('正在取消…');
    } catch (e) {
      message.warning(e.message || '取消失败');
    }
  };

  /* 批量上传：本地串行队列（一次只跑一个 job）。
     后端每个 job 本来就独立，但前端以前只有一个 uploadJob 槽位：第二次上传
     会把第一条的轮询停掉——后端还在传，界面却丢了进度、也取消不到它。
     现在后加的任务进队列显示「排队中」，前一个完成/取消后自动接上。
     串行而非并发：同一台服务器共用一条 SSH/TCP，并发上传互相抢带宽，
     列目录会更慢。 */
  const transfersMounted = useRef(true);
  const stopUploadPoll = useCallback(() => {
    if (uploadPollRef.current) {
      clearTimeout(uploadPollRef.current);
      uploadPollRef.current = null;
    }
  }, []);

  const patchUpload = useCallback((localId, patch) => {
    uploadJobsRef.current = uploadJobsRef.current.map((j) => (
      j.localId === localId ? { ...j, ...patch } : j));
    setUploadJobs(uploadJobsRef.current);
  }, []);

  const removeUpload = useCallback((localId) => {
    uploadJobsRef.current = uploadJobsRef.current.filter(
      (j) => j.localId !== localId);
    setUploadJobs(uploadJobsRef.current);
  }, []);

  const pollUploadJob = useCallback((jobId, localId) => {
    stopUploadPoll();
    let retries = 0;
    const tick = async () => {
      try {
        const d = await api('GET',
          `/api/ssh/sftp/upload/status?job_id=${encodeURIComponent(jobId)}`);
        if (!transfersMounted.current) return;
        retries = 0;
        patchUpload(localId, d);
        if (d.status === 'running') {
          uploadPollRef.current = setTimeout(tick, 700);
          return;
        }
        if (d.status === 'done') {
          const ok = (d.files_done || 0) + (d.files_skipped || 0);
          message.success(
            d.files_skipped
              ? `上传完成：成功 ${d.files_done || 0}，跳过 ${d.files_skipped}`
              : `已上传 ${ok} 个文件`);
        } else if (d.status === 'error') {
          message.error(`已上传 ${d.files_done || 0} 个，${d.error || '上传失败'}`);
        } else if (d.status === 'cancelled') {
          message.info('上传已取消');
        }
        const sid = uploadJobsRef.current.find((job) => job.localId === localId)?.session_id;
        if (sid) refreshSftp(sid, { onlyLoaded: true });
        uploadRunningRef.current = null;
        uploadPumpRef.current?.();   // 队列里还有就接着跑下一个
      } catch (e) {
        if (!transfersMounted.current) return;
        if (e.status !== 404) {
          if (!retries++) message.warning('上传状态查询失败，正在重试');
          uploadPollRef.current = setTimeout(tick, Math.min(10000, retries * 1000));
          return;
        }
        message.error(e.message || '上传状态查询失败');
        patchUpload(localId, { status: 'error', error: e.message });
        uploadRunningRef.current = null;
        uploadPumpRef.current?.();
      }
    };
    uploadPollRef.current = setTimeout(tick, 300);
  }, [patchUpload, refreshSftp, stopUploadPoll, message]);

  const pumpUploadQueue = useCallback(async () => {
    if (uploadRunningRef.current || !transfersMounted.current) return;
    const next = uploadJobsRef.current.find((j) => j.status === 'queued');
    if (!next) return;
    uploadRunningRef.current = next.localId;
    patchUpload(next.localId, { status: 'starting' });
    try {
      const d = await api('POST', '/api/ssh/sftp/upload', {
        session_id: next.session_id,
        paths: next.paths,
        remote_dir: next.remote_dir,
        mode: 'overwrite',
      });
      // 启动请求返回前用户已把这条移除（移出队列/收起）→ 顺手取消刚建的任务
      if (!uploadJobsRef.current.some((j) => j.localId === next.localId)) {
        try {
          await api('POST', '/api/ssh/sftp/upload/cancel', { job_id: d.job_id });
        } catch (e) {
          message.warning(e.message || '取消已移除的上传失败');
        }
        uploadRunningRef.current = null;
        uploadPumpRef.current?.();
        return;
      }
      patchUpload(next.localId, {
        status: 'running', job_id: d.job_id, percent: 0,
        files_total: d.files_total, files_done: 0,
        bytes_total: d.bytes_total, bytes_sent: 0, current: '', errors: [],
      });
      if (transfersMounted.current) uploadPollFnRef.current?.(d.job_id, next.localId);
    } catch (e) {
      patchUpload(next.localId, {
        status: 'error', error: e.message || '上传启动失败' });
      uploadRunningRef.current = null;
      uploadPumpRef.current?.();
    }
  }, [patchUpload, message]);

  uploadPollFnRef.current = pollUploadJob;
  uploadPumpRef.current = pumpUploadQueue;

  const startSftpUpload = (paths) => {
    if (!activeId || !sftpList) { message.warning('请先打开远程目录'); return; }
    const list = (paths || []).map(String).filter(Boolean);
    if (!list.length) return;
    const entry = {
      localId: `up-${Date.now()}-${++uploadSeqRef.current}`,
      session_id: activeId,
      paths: list,
      remote_dir: sftpList.path.replace(/\/+$/, ''),
      status: 'queued', percent: 0, files_total: 0, files_done: 0,
      bytes_total: 0, bytes_sent: 0, current: '', errors: [],
    };
    // ref 同步追加：pump 立刻读 ref，不能等下一次渲染
    uploadJobsRef.current = [...uploadJobsRef.current, entry];
    setUploadJobs(uploadJobsRef.current);
    uploadPumpRef.current?.();
  };

  const sftpUploadFiles = async () => {
    const bridge = window.pywebview?.api?.pick_any_files;
    if (!bridge) { message.info('上传需在桌面端使用'); return; }
    const picked = await bridge();
    if (!picked?.length) return;
    await startSftpUpload(picked);
  };

  const sftpUploadFolder = async () => {
    const bridge = window.pywebview?.api?.pick_folder;
    if (!bridge) { message.info('上传文件夹需在桌面端使用'); return; }
    const dir = await bridge();
    if (!dir) return;
    await startSftpUpload([dir]);
  };

  const cancelSftpUpload = async (job) => {
    if (!job) return;
    // 排队中 / 已结束 / 刚启动还没拿到 job_id：直接从队列里拿掉；
    // 最后一种由 pump 在 POST 返回后补发一次取消
    if (job.status !== 'running' || !job.job_id) {
      removeUpload(job.localId);
      return;
    }
    try {
      await api('POST', '/api/ssh/sftp/upload/cancel', { job_id: job.job_id });
      message.info('正在取消…');
    } catch (e) {
      message.warning(e.message || '取消失败');
    }
  };

  const onSftpDropPaths = (paths, meta) => {
    if (meta?.hint || !paths?.length) {
      message.warning('没有检测到可上传的文件，请拖入文件/文件夹或用上传按钮选择');
      return;
    }
    startSftpUpload(paths);
  };

  /* 整页兜底文件拖放：用户在 SSH 页面任意位置（如终端区或底部未切到 SFTP 时）
     松开外部文件，直接上传到当前会话的远程目录，避免 WebView2 导航打开本地文件。
     SshSftpPanel 内部的 onDrop 已 stopPropagation，不会重复触发。 */
  const handleScreenDrop = async (e) => {
    const dt = e.dataTransfer;
    if (!dt || !Array.from(dt.types || []).includes('Files')) return;
    e.preventDefault();
    setSftpDrag(false);
    if (!live || !activeId) {
      message.warning('请先连接 SSH 主机后再拖入文件上传');
      return;
    }
    const native = nativePaths(dt);
    if (native.length) {
      onSftpDropPaths(native);
      return;
    }
    const hasPayload = (dt.files && dt.files.length)
      || Array.from(dt.items || []).some((it) => it.kind === 'file');
    if (!hasPayload) {
      onSftpDropPaths([], { hint: true });
      return;
    }
    const stageKey = 'ssh-screen-drop-stage';
    const timer = setTimeout(() => {
      message.loading({ content: '正在暂存拖入的文件…', key: stageKey, duration: 0 });
    }, 250);
    try {
      const { paths, emptyTops } = await stageDroppedItems(dt);
      if (!paths.length) {
        message.info(emptyTops ? '拖入的目录里没有文件' : '没有可上传的文件');
        return;
      }
      if (emptyTops) message.info(`已跳过 ${emptyTops} 个空目录`);
      onSftpDropPaths(paths);
    } catch (err) {
      message.error(err.message || '拖入文件暂存失败');
    } finally {
      clearTimeout(timer);
      message.destroy(stageKey);
    }
  };

  // 离开页面就停轮询：后台 job 继续在服务端跑，回来再看不影响
  useEffect(() => {
    transfersMounted.current = true;
    return () => {
      transfersMounted.current = false;
      stopUploadPoll();
      stopDownloadPoll();
      stopCrossPoll();
    };
  }, [stopUploadPoll, stopDownloadPoll, stopCrossPoll]);

  /* ---------- Ctrl+K 搜索 & Ctrl+Shift+A AI 助手快捷键 ---------- */
  useEffect(() => {
    const onKey = (e) => {
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && (e.key === 'k' || e.key === 'K')) {
        const el = document.activeElement;
        if (el && (el.closest?.('.xterm') || el.closest?.('.ssh-cmdbar'))) return;
        e.preventDefault();
        setSearchOpen((v) => !v);
      } else if ((e.ctrlKey || e.metaKey) && e.shiftKey && !e.altKey && e.key.toLowerCase() === 'a') {
        e.preventDefault();
        setAiOpen((v) => !v);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  /* ---------- 渲染 ---------- */
  const activeSess = sessions.find((s) => s.id === activeId);
  const live = !!activeSess && !activeSess.closed;
  const termSearching = !!activeId && termSearchId === activeId;
  const activeHost = hosts.find(h => belongsToHost(activeSess, h));
  const activeEnvTag = activeHost?.env_tag || activeSess?.env_tag || '';
  const activeIsProd = isProdEnv(activeEnvTag);
  const activeName = activeSess ? sessionTitle(activeSess, sessions) : '';
  const focusSession = id => {
    selectSession(id);
    requestAnimationFrame(() => {
      if (activeRef.current === id) termsRef.current[id]?.term.focus();
    });
  };
  useEffect(() => {
    if (!activeId || browsing) return;
    const tab = screenRef.current?.querySelector('.ssh-tab.on');
    tab?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    if (document.activeElement === document.body) termsRef.current[activeId]?.term.focus();
  }, [activeId, browsing]);
  const applyRename = () => {
    sessionsRef.current = sessionsRef.current.map(s =>
      s.id === rename.id ? { ...s, alias: rename.name.trim() } : s);
    setSessions(sessionsRef.current);
    setRename(null);
  };
  const saveTranscript = async (s, target) => {
    try {
      const res = await api('POST', '/api/ssh/transcript/save', { id: s.id, target });
      message.success(res.target === 'inbox' ? '已发送脱敏排障日志到收件箱' : '已保存脱敏排障日志为笔记');
    } catch (e) {
      message.error(e.message || '导出排障日志失败');
    }
  };
  const exportTranscriptFile = async (s) => {
    try {
      const res = await api('GET', `/api/ssh/transcript?id=${encodeURIComponent(s.id)}`);
      const text = res?.text || '';
      if (!text) { message.warning('当前终端还没有可导出的输出'); return; }
      const blob = new Blob([text], { type: 'text/plain;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `ssh-${String(s.alias || s.label || 'log').replace(/[^\w.-]+/g, '_')}.log`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      message.success('已导出脱敏 .log 文件');
    } catch (e) {
      message.error(e.message || '导出失败');
    }
  };
  const toggleTranscriptRecord = async (s) => {
    const action = s.recording ? 'stop' : 'start';
    try {
      const res = await api('POST', '/api/ssh/transcript/record', { id: s.id, action });
      sessionsRef.current = sessionsRef.current.map((x) => (
        x.id === s.id ? { ...x, recording: action === 'start' } : x
      ));
      setSessions(sessionsRef.current);
      message.success(action === 'start'
        ? `已开启自动会话日志记录：${res.path || ''}`
        : `已停止会话日志记录（共 ${res.bytes || 0} 字节）`);
    } catch (e) {
      message.error(e.message || '切换记录状态失败');
    }
  };
  const tabMenu = s => {
    const host = hosts.find(h => belongsToHost(s, h));
    return [
      { key: 'rename', icon: <EditOutlined />, label: '重命名标签', onClick: () => setRename({ id: s.id, name: s.alias || s.label }) },
      ...(host ? [{ key: 'duplicate', icon: <CopyOutlined />, label: '复制会话', onClick: () => connectNewWindow(host) }] : []),
      { key: 'transcript', icon: <FileTextOutlined />, label: '排障日志（已脱敏）', children: [
        { key: 'tr-note', label: '存为排障笔记', onClick: () => saveTranscript(s, 'note') },
        { key: 'tr-inbox', label: '发送到收件箱', onClick: () => saveTranscript(s, 'inbox') },
        { key: 'tr-dl', label: '导出 .log 文件', onClick: () => exportTranscriptFile(s) },
        { type: 'divider' },
        { key: 'tr-rec', label: s.recording ? '停止自动落盘记录' : '开启自动落盘记录', onClick: () => toggleTranscriptRecord(s) },
      ] },
      { key: 'font', icon: <FontSizeOutlined />, label: `终端字号 · ${fontSize}px`, children:
        [11, 12, 13, 14, 15, 16, 18, 20].map(size => ({
          key: 'font-' + size, label: size + ' px' + (size === fontSize ? ' ✓' : ''), onClick: () => setFontSize(size),
        })) },
      { type: 'divider' },
      { key: 'close', icon: <CloseOutlined />, label: '关闭会话', danger: true, onClick: () => closeSession(s.id) },
    ];
  };
  const closeTermSearch = () => {
    setTermSearchId('');
    requestAnimationFrame(() => {
      if (activeRef.current === activeId) termsRef.current[activeId]?.term.focus();
    });
  };
  const toggleTermSearch = () => {
    if (termSearching) closeTermSearch();
    else if (termsRef.current[activeId]) setTermSearchId(activeId);
  };
  const paletteActions = [
    { ...SSH_ACTIONS.newHost, run: () => openHostModal(null) },
    { ...SSH_ACTIONS.inspect, run: () => setInspectOpen(true) },
    { ...SSH_ACTIONS.info, run: () => openDock('info') },
    { ...SSH_ACTIONS.services, run: () => openDock('svc') },
    { ...SSH_ACTIONS.sftp, run: () => openDock('sftp') },
    { ...SSH_ACTIONS.forward, run: () => openDock('fwd') },
    { ...SSH_ACTIONS.ai, run: () => openAiPanel() },
    { ...SSH_ACTIONS.settings, run: () => go?.('#/settings') },
    ...(activeId && !browsing ? [
      { ...SSH_ACTIONS.reconnect, run: () => reconnect(activeId) },
      { ...SSH_ACTIONS.disconnect, run: () => closeSession(activeId) },
    ] : []),
  ];

  const askAiFromOps = useCallback((promptText) => {
    if (!promptText) return;
    if (llmHasKey === false) {
      message.info('请先在设置中配置 SSH 使用的 AI 模型');
      return;
    }
    if (activeId) {
      setLibrary(false);
      setAskReq({ n: Date.now(), sid: activeId, mode: 'fill', text: String(promptText) });
      setAiOpen(true);
    } else {
      message.info('请先连接一台主机，再使用 AI 运维助手分析');
    }
  }, [activeId, llmHasKey, message]);

  /* 传输条数据源：下载列表 + 上传队列 + 跨机异步直传 */
  const transfers = [
    ...downloadJobs.map((j) => ({ ...j, kind: 'down' })),
    ...uploadJobs.map((j) => ({ ...j, kind: 'up' })),
    ...crossJobs.map((j) => ({ ...j, kind: 'cross' })),
  ].filter(Boolean);
  const cancelTransfer = (job, dismiss) => (
    job.kind === 'down' ? cancelSftpDownload(job, dismiss)
      : job.kind === 'cross' ? cancelCrossJob(job, dismiss)
        : cancelSftpUpload(job));
  const sendAiToTerminal = useCallback((cmd) => {
    if (!activeId || activeRef.current !== activeId || terminalHidden.current) {
      message.warning('请在目标终端中重新确认命令');
      return false;
    }
    sendRef.current?.(activeId, `${cmd}\n`);
  }, [activeId, message]);
  const getTerminalSelection = useCallback(() => (
    termsRef.current[activeId]?.term?.getSelection() || ''
  ), [activeId]);

  return (
    <div ref={screenRef}
      className={`page-screen ssh-screen${sessions.length ? (dockOpen ? '' : ' dock-collapsed') : ' no-dock'}${termFocused ? ' term-focused' : ''}`}
      onDragOver={(e) => {
        if (!Array.from(e.dataTransfer?.types || []).includes('Files')) return;
        e.preventDefault();
        if (live && activeId) e.dataTransfer.dropEffect = 'copy';
      }}
      onDrop={handleScreenDrop}>
      <main className={`ssh-main${browsing ? ' sh-browsing' : ''}${expanded ? ' sf-expanded' : ''}${!browsing && activeIsProd ? ' is-prod-active' : ''}`} onKeyDownCapture={(event) => {
        if (browsing) return;
        if (activeId && !event.isComposing && event.altKey && !event.shiftKey && !event.ctrlKey
          && /^[1-9]$/.test(event.key) && sessions[Number(event.key) - 1]) {
          event.preventDefault();
          event.stopPropagation();
          focusSession(sessions[Number(event.key) - 1].id);
          return;
        }
        if (expanded || !activeId || event.isComposing || event.altKey || !(event.ctrlKey || event.metaKey)
          || !event.shiftKey || event.key.toLowerCase() !== 'f'
          || !event.target.closest?.('.ssh-main')) return;
        event.preventDefault();
        event.stopPropagation();
        if (termSearching) event.currentTarget.querySelector('.ssh-term-search input')?.focus();
        else toggleTermSearch();
      }}>
        <PageHead
          icon={<CodeOutlined />}
          title="SSH 终端"
          sub={browsing ? `${hosts.length} 台主机` : `${sessions.length} 个会话`}
          acts={<>
            <Button icon={<SearchOutlined />} onClick={() => setSearchOpen(true)} title="搜索主机、命令或操作（Ctrl+K）">快速搜索</Button>
            {hosts.length > 0 && (
              <Button icon={<ThunderboltOutlined />} onClick={() => setInspectOpen(true)} title="多机批量只读巡检">
                批量巡检
              </Button>
            )}
            {sessions.length > 0 && <Button icon={browsing ? <CodeOutlined /> : <CloudServerOutlined />}
              onClick={() => browsing ? focusSession(activeId) : setLibrary(true)}>
              {browsing ? '返回终端' : '主机库'}
            </Button>}
            {browsing && <Button className={`ssh-ai-entry-btn${aiOpen ? ' is-open' : ''}`} icon={<RobotOutlined />} title="AI 运维助手" aria-label="AI 运维助手" onClick={() => setAiOpen((v) => !v)}>AI 助手</Button>}
            {browsing && hosts.length > 0 && <Button type="primary" icon={<PlusOutlined />} onClick={() => openHostModal(null)}>新建主机</Button>}
          </>}
        />
        {browsing && <HostLibrary hosts={hosts} sessions={sessions} connecting={connecting}
          onConnect={connectHost} onEdit={openHostModal} onNewWindow={connectNewWindow}
          onDelete={deleteHost} onNew={() => openHostModal(null)}
          onImportConfig={() => setCfgImportOpen(true)}
          ready={sshReady}
          installing={installing} onInstall={installParamiko} error={hostError} onReload={loadHosts}
          projectMeta={sshProjectMeta} go={go} />}
        {sessions.length > 0 && (
        <div className="ssh-topbar">
          <div className="ssh-tab-list">
            {sessions.map((s) => {
              const name = sessionTitle(s, sessions);
              const em = envMeta(hosts.find((h) => belongsToHost(s, h))?.env_tag || s.env_tag);
              return (
              <Dropdown key={s.id} trigger={['contextMenu']} menu={{ items: tabMenu(s) }}>
              <span className={`ssh-tab${activeId === s.id ? ' on' : ''}${s.closed ? ' closed' : ''}${em.tone ? ` is-env-${em.tone}` : ''}`}>
                <button type="button" className="ssh-tab-select" title={name}
                  aria-pressed={activeId === s.id} onClick={() => focusSession(s.id)}
                  onDoubleClick={() => setRename({ id: s.id, name: s.alias || s.label })}>
                  <span className={`ssh-tab-dot${s.closed ? '' : ' live'}`} />
                  {em.short && <i className={`ssh-tab-env is-${em.tone}`}>{em.short}</i>}
                  {s.ephemeral && <i className="ssh-tab-mode" title="外部堡垒机/临时会话（断开不自动重连）">临时</i>}
                  {s.channel_mode === 'mux' && <i className="ssh-tab-mode is-mux" title="单连接多 Channel 复用（L2，不消耗二次令牌）">复用</i>}
                  {s.channel_mode === 'shell' && <i className="ssh-tab-mode is-shell" title="受堡垒机策略限制：仅交互终端可用（L3）">仅终端</i>}
                  <span className="t">{s.closed ? `${name}（已断开）` : name}</span>
                  {s.recording && <i className="ssh-tab-rec" title="正在自动记录脱敏会话日志" />}
                </button>
                <button type="button" className="x" title={`关闭 ${name}`} aria-label={`关闭 ${name}`}
                  onClick={() => closeSession(s.id)}><CloseOutlined /></button>
              </span>
              </Dropdown>
              );
            })}
            {connecting.size > 0 && (
              <span className="ssh-tab connecting">
                <span className="ssh-tab-dot pulse" />
                <span className="t">
                  连接中{connecting.size > 1 ? ` ${connecting.size}` : ''}…
                </span>
              </span>
            )}
            <SshHostPicker
              open={pickOpen}
              onOpenChange={setPickOpen}
              hosts={hosts}
              sessions={sessions}
              connecting={connecting}
              sshReady={sshReady}
              installing={installing}
              installParamiko={installParamiko}
              connectHost={connectHost}
              connectNewWindow={connectNewWindow}
              openHostModal={openHostModal}
              deleteHost={deleteHost}
            />
          </div>
          <TerminalWorkspaceToolbar focused={termFocused} onFocusToggle={() => setTermFocused(!termFocused)}
            searching={termSearching} onSearch={() => { setFilesExpanded(false); toggleTermSearch(); }} onFiles={() => openDock('sftp')}
            onAi={() => setAiOpen((v) => !v)}
            aiOpen={aiOpen && !(browsing && activeId)}
            aiBadge={aiBadge}
            transferPanel={dockTab === 'sftp' && activeSess ? (
              <SshTransferPopover
                canAct={live && !!sftpList && !sftpBusy}
                selectedEntries={sftpSelectedEntries}
                onUploadFiles={sftpUploadFiles}
                onUploadFolder={sftpUploadFolder}
                onDownload={sftpDownload}
                transfers={transfers}
                onCancelTransfer={cancelTransfer}
              />
            ) : null}>
            <SplitTools sessions={sessions} layout={layout} dispatch={dispatch}
              broadcastOn={broadcastOn} onToggleBroadcast={toggleBroadcast}
              duplicate={activeHost && (() => connectHost(activeHost, { newWindow: true, splitFrom: activeId }))} />
            <Button
              size="small"
              type="text"
              icon={<HighlightOutlined />}
              className={`ssh-hl-btn${logHighlight ? ' is-on' : ''}`}
              aria-pressed={logHighlight}
              title={logHighlight
                ? '日志关键词高亮已开启（ERROR/WARN/502/OOM 自动着色，自动避让 vim/htop，点击关闭）'
                : '开启终端日志关键词高亮（自动着色 ERROR/WARN/502/OOM）'}
              onClick={toggleLogHighlight}
            />
            {activeSess && <Dropdown trigger={['click']} menu={{ items: tabMenu(activeSess) }}>
              <Button size="small" type="text" aria-label="会话操作" title="会话操作" icon={<MoreOutlined />} />
            </Dropdown>}
          </TerminalWorkspaceToolbar>
        </div>
        )}
        {!browsing && activeIsProd && (
          <div className="ssh-prod-bar" role="status">
            <span>生产环境会话（{activeName}）— 变更操作前请二次确认</span>
          </div>
        )}
        {autoReconnect && (
          <div className="ssh-reconnect-bar" role="status">
            <span>
              与 <b>{autoReconnect.label}</b> 连接已断开，
              {autoReconnect.remain > 0 ? `${autoReconnect.remain} 秒后自动重连` : '正在重连…'}
            </span>
            <span className="ssh-reconnect-acts">
              <Button size="small" type="primary" onClick={() => setAutoReconnect((c) => (c ? { ...c, remain: 0 } : null))}>
                立即重连
              </Button>
              <Button size="small" type="text" onClick={() => setAutoReconnect(null)}>取消</Button>
            </span>
          </div>
        )}
        {termSearching && (
          <TerminalSearchBar key={activeId} terminal={termsRef.current[activeId]?.term} onClose={closeTermSearch} />
        )}
        <TerminalPanes sessions={sessions} layout={layout} dispatch={dispatch} fontSize={fontSize}
          broadcastOn={broadcastOn}
          onMenu={setTermMenu} termsRef={termsRef} sendRef={sendRef} resizeRef={resizeRef}
          onReady={onTermReady} onDispose={onTermDispose} />

        <div className="ssh-cmdbar-slot">
          <SshCommandBar key={activeId} drafts={drafts}
            sessionId={activeId} sessionName={activeName}
            snips={allSnips}
            envTag={activeEnvTag}
            broadcastCount={splitActive && broadcastOn ? layout.panes.length : 0}
            sendToTerminal={(t) => sendRef.current?.(activeId, t)}
          />
        </div>

        <SshDock
          dockDragging={dockDragging}
          dockOpen={dockOpen}
          setDockOpen={setDockOpen}
          sessionsLength={sessions.length}
          dockH={dockH}
          onDockResizeStart={onDockResizeStart}
          tabIndRef={tabIndRef}
          tabBtnRefs={tabBtnRefs}
          dockTabs={DOCK_TABS}
          dockTab={dockTab}
          openDock={openDock}
          activeSess={activeSess}
          activeId={activeId}
          live={live}
          hosts={hosts}
          belongsToHost={belongsToHost}
          info={info}
          infoLoading={infoLoading}
          loadInfo={loadInfo}
          openHostModal={openHostModal}
          closeSession={closeSession}
          go={go}
          loadSshProjectLinks={loadSshProjectLinks}
          askAiFromOps={askAiFromOps}
          sftpList={sftpList}
          sftpBusy={sftpBusy}
          sftpError={sftpError}
          sftpDrag={sftpDrag}
          setSftpDrag={setSftpDrag}
          sftpSelectedEntries={sftpSelectedEntries}
          setSftpSelectedEntries={setSftpSelectedEntries}
          sftpDownload={sftpDownload}
          sftpUploadFiles={sftpUploadFiles}
          sftpUploadFolder={sftpUploadFolder}
          analyzeFile={analyzeFile}
          expanded={expanded}
          setFilesExpanded={setFilesExpanded}
          directoryHistory={directoryHistory}
          loadSftp={loadSftp}
          refreshSftp={refreshSftp}
          onSftpDropPaths={onSftpDropPaths}
          setEditingFile={setEditingFile}
          allSnips={allSnips}
          sendSnip={sendSnip}
          onDispatchSnip={(cmd) => setDispatchState({ open: true, command: cmd || '' })}
          setSnipForm={setSnipForm}
          deleteSnip={deleteSnip}
          followCwd={followCwd}
          onToggleFollowCwd={() => {
            setFollowCwd((prev) => {
              const next = !prev;
              writePref('followCwd', next);
              if (next) followCwdNow();
              return next;
            });
          }}
          onFollowCwdNow={followCwdNow}
          otherLiveCount={sessions.filter((s) => !s.closed && s.id !== activeId).length}
          onCrossHost={(entry) => {
            if (!activeId || !sftpList || !entry) return;
            setCrossHostTarget({
              sessionId: activeId,
              path: joinRemote(sftpList.path, entry.name),
              size: entry.size,
              mode: 'compare',
            });
          }}
          onTailFile={(entry) => {
            if (!activeId || !sftpList || !entry) return;
            setLogTailTarget({
              kind: 'tail',
              sessionId: activeId,
              path: joinRemote(sftpList.path, entry.name),
              label: activeName,
            });
          }}
          onRemoteSearch={() => {
            if (!activeId) return;
            setLogTailTarget({
              kind: 'search',
              sessionId: activeId,
              baseDir: sftpList?.path || '/',
              label: activeName,
            });
          }}
        />

        <SshStatusBar
          live={live}
          activeSess={activeSess}
          activeName={activeName}
          dockTab={dockTab}
          sftpList={sftpList}
          hostsCount={hosts.length}
          sessionsCount={sessions.length}
          expanded={expanded}
        />
      </main>

      <Modal title="重命名标签" open={!!rename} onCancel={() => setRename(null)}
        okText="保存" cancelText="取消" onOk={applyRename} width={380} destroyOnClose>
        <Input autoFocus value={rename?.name || ''} maxLength={48} placeholder="留空恢复原名"
          onChange={e => setRename({ ...rename, name: e.target.value })} onPressEnter={applyRename} />
      </Modal>
      <SshSearchPalette
        open={searchOpen} onClose={() => setSearchOpen(false)}
        hosts={hosts} sessions={sessions} snips={allSnips} activeId={!browsing && !expanded && live ? activeId : ''}
        onConnect={connectHost} onSendSnip={sendSnip} actions={paletteActions}
      />

      <SshSnipModal form={snipForm} onChange={setSnipForm}
        onSave={saveSnip} onClose={() => setSnipForm(null)} />

      <SshHostModal form={hostModal} hosts={hosts} onChange={setHostModal}
        onSave={saveHost} onClose={() => setHostModal(null)} />

      <SshBatchInspectModal
        open={inspectOpen}
        onClose={() => setInspectOpen(false)}
        hosts={hosts}
        sessions={sessions}
        onConnectHost={connectHost}
        onAskAi={activeId ? askAiFromOps : undefined}
      />

      <SshConfigImportModal
        open={cfgImportOpen}
        onClose={() => setCfgImportOpen(false)}
        onImported={(nextHosts) => setHosts(nextHosts)}
      />

      <SshSnipVarsModal
        pending={pendingSnipVars}
        onCancel={() => setPendingSnipVars(null)}
        onConfirm={(rendered) => {
          setPendingSnipVars(null);
          if (!activeId || terminalHidden.current || activeRef.current !== activeId) {
            message.warning('请先连接并选中一个终端');
            return;
          }
          dispatchSingleSnip(rendered);
        }}
      />

      <SshDispatchModal
        open={dispatchState.open}
        initialCommand={dispatchState.command}
        sessions={sessions.map((s) => ({
          ...s,
          env_tag: hosts.find((h) => belongsToHost(s, h))?.env_tag || s.env_tag || '',
        }))}
        onClose={() => setDispatchState({ open: false, command: '' })}
      />

      <SshCrossHostModal
        target={crossHostTarget}
        sessions={sessions}
        onClose={() => setCrossHostTarget(null)}
        onCrossJobStarted={startCrossJob}
        onOpenCompare={() => {
          setCrossHostTarget(null);
          go?.('#/compare');
        }}
        onTransferred={(dstSid) => refreshSftp(dstSid, { onlyLoaded: true })}
      />

      <SshLogTailModal
        target={logTailTarget}
        onClose={() => setLogTailTarget(null)}
        onAskAi={activeId ? askAiFromOps : undefined}
        onOpenDir={(dir) => {
          if (activeId) {
            openDock('sftp');
            loadSftp(activeId, dir);
          }
        }}
        onTailPath={(path) => {
          if (activeId) {
            setLogTailTarget({ kind: 'tail', sessionId: activeId, path, label: activeName });
          }
        }}
      />

      {editingFile && (
        <React.Suspense fallback={null}>
          <SshFileEditor sessionId={editingFile.sessionId}
            key={`${editingFile.sessionId}:${editingFile.path}`} file={editingFile}
            onClose={() => setEditingFile(null)} onDownload={() => downloadRemote(editingFile)}
            onSaved={() => refreshSftp(editingFile.sessionId, { onlyLoaded: true })} />
        </React.Suspense>
      )}

      {/* 终端右键菜单：复制 / 粘贴 / 问 AI / 解释这段 */}
      <TermContextMenu
        menu={termMenu}
        onClose={closeTermMenu}
        onCopy={termMenuCopy}
        onPaste={termMenuPaste}
        onAsk={termMenuAsk}
        onExplain={termMenuExplain}
        onSmartAction={termMenuSmartAction}
      />

      {/* AI 运维助手：右侧常驻分栏；会话/历史逻辑在组件内 */}
      <Modal
        open={!!vaultUnlockReq}
        title="解锁密码库并连接 SSH"
        width={400}
        okText="解锁并连接"
        cancelText="取消"
        confirmLoading={vaultUnlocking}
        onOk={submitVaultUnlockAndConnect}
        onCancel={() => { if (!vaultUnlocking) { setVaultUnlockReq(null); setVaultMaster(''); } }}
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          <div style={{ fontSize: 12.5, color: 'var(--ink-muted)' }}>
            该主机（或其跳板机）引用了本地密码库凭据。输入主密码解锁后将立即继续建立连接（10 分钟无操作自动重新锁定）。
          </div>
          <Input.Password
            autoFocus
            placeholder="请输入密码库主密码"
            value={vaultMaster}
            onChange={(e) => setVaultMaster(e.target.value)}
            onPressEnter={submitVaultUnlockAndConnect}
          />
        </div>
      </Modal>

      <SshAiPanel key={activeId} drafts={aiDrafts} terminalVisible={!expanded}
        open={aiOpen && !(browsing && activeId)} onOpenChange={setAiOpen}
        onNotify={() => { if (!aiOpen) setAiBadge(true); }}
        isProd={activeIsProd}
        sessionId={activeId}
        sessionLabel={live ? activeName : ''}
        hostKey={activeSess?.host_key || ''}
        hostLabel={activeSess?.label || ''}
        llmHasKey={llmHasKey}
        sendToTerminal={sendAiToTerminal}
        getSelection={getTerminalSelection}
        askReq={askReq?.sid === activeId ? askReq : null}
        linkedMonitor={linkedMonitor}
        onClearMonitor={() => setLinkedMonitor(null)}
        sessionDown={!!activeSess?.closed}
        go={go}
      />
    </div>
  );
}


