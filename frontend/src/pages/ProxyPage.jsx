import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { usePageInitialLoads } from '../components/PagePreparation.jsx';
import {
  Button, Dropdown, Input, Modal, Popconfirm, Select, Space, Switch,
  Tag, Tooltip, message,
} from 'antd';
import PageHead from '../components/PageHead.jsx';
import {
  BorderBottomOutlined, BugOutlined, CheckOutlined, ClearOutlined, ColumnWidthOutlined,
  DashboardOutlined, DeleteOutlined, DownloadOutlined, FolderOpenOutlined, GlobalOutlined,
  MenuFoldOutlined, MenuUnfoldOutlined, PauseCircleOutlined, PlayCircleOutlined,
  RadarChartOutlined, SafetyCertificateOutlined, SaveOutlined, SearchOutlined, SendOutlined,
  SettingOutlined, ThunderboltOutlined, UploadOutlined,
  VerticalAlignBottomOutlined, WarningOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import '../styles/proxy.css';
import {
  CATEGORY_FILTERS, TAG_META, aggregateHosts, aggregateProcesses,
  fmtBytes, fmtDuration, methodTone, statusTone,
} from './proxy/utils.js';
import FlowInspector from './proxy/FlowInspector.jsx';
import RulesModal from './proxy/RulesModal.jsx';
import ComposerModal from './proxy/ComposerModal.jsx';
import BreakpointModal from './proxy/BreakpointModal.jsx';
import CertGuideModal from './proxy/CertGuideModal.jsx';
import ProxyConfigModal from './proxy/ProxyConfigModal.jsx';
import DiffModal from './proxy/DiffModal.jsx';

export default function ProxyPage({ go }) {
  const [status, setStatus] = useState(null);
  const [toggling, setToggling] = useState(false);
  const [flows, setFlows] = useState([]);
  const [breakpoints, setBreakpoints] = useState([]);
  const [sessions, setSessions] = useState([]);
  const [rulesCount, setRulesCount] = useState(0);

  // 选中与详情
  const [selectedId, setSelectedId] = useState(null);
  const [selectedDetail, setSelectedDetail] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);

  // 过滤状态
  const [search, setSearch] = useState('');
  const [category, setCategory] = useState('all');
  const [methodFilter, setMethodFilter] = useState('ALL');
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [sideTab, setSideTab] = useState('hosts'); // hosts | procs | sessions
  const [sideVisible, setSideVisible] = useState(true);
  const [selectedHost, setSelectedHost] = useState('');
  const [selectedProc, setSelectedProc] = useState('');
  const [autoScroll, setAutoScroll] = useState(true);
  const [layoutMode, setLayoutMode] = useState(() => localStorage.getItem('vigil_proxy_layout') || 'right');
  const [inspSize, setInspSize] = useState(() => (window.innerWidth >= 1400 ? 520 : 460));

  // 弹窗状态
  const [rulesOpen, setRulesOpen] = useState(false);
  const [ruleDraft, setRuleDraft] = useState(null);
  const [composerOpen, setComposerOpen] = useState(false);
  const [composerFlow, setComposerFlow] = useState(null);

  useEffect(() => {
    let handoff = null;
    try {
      const raw = sessionStorage.getItem('daymark_proxy_compose');
      if (raw) {
        sessionStorage.removeItem('daymark_proxy_compose');
        handoff = JSON.parse(raw);
      }
    } catch { /* ignore */ }
    const qi = location.hash.indexOf('?');
    const sp = qi >= 0 ? new URLSearchParams(location.hash.slice(qi + 1)) : new URLSearchParams();
    const curl = (handoff?.url || sp.get('compose_url') || '').trim();
    if (!curl) return;
    setComposerFlow({
      method: handoff?.method || 'GET',
      url: curl,
      request: {
        headers: Array.isArray(handoff?.headers) ? handoff.headers : [],
        body_text: typeof handoff?.body_text === 'string' ? handoff.body_text : '',
      },
    });
    setComposerOpen(true);
    if (sp.has('compose_url')) {
      sp.delete('compose_url');
      const rest = sp.toString();
      history.replaceState(null, '', `#/proxy${rest ? `?${rest}` : ''}`);
    }
  }, []);
  const [bpOpen, setBpOpen] = useState(false);
  const [certOpen, setCertOpen] = useState(false);
  const [configOpen, setConfigOpen] = useState(false);
  const [saveSessionOpen, setSaveSessionOpen] = useState(false);
  const [sessionName, setSessionName] = useState('');
  const [sessionNote, setSessionNote] = useState('');

  // 对比状态
  const [compareA, setCompareA] = useState(null);
  const [compareB, setCompareB] = useState(null);
  const [diffOpen, setDiffOpen] = useState(false);

  // 右键菜单
  const [ctxMenu, setCtxMenu] = useState(null);

  // 增量轮询 refs
  const revRef = useRef(0);
  const flowMapRef = useRef(new Map());
  const selectedIdRef = useRef(null);
  const selectedRevRef = useRef(0);
  const listBodyRef = useRef(null);
  const harInputRef = useRef(null);
  const searchInputRef = useRef(null);
  const prevBpCountRef = useRef(0);

  selectedIdRef.current = selectedId;

  const loadStatus = useCallback(async () => {
    try {
      const res = await api('GET', '/api/proxy/status');
      setStatus(res);
      return res;
    } catch (e) {
      message.error(e.message || '读取抓包状态失败');
      return null;
    }
  }, []);

  const loadMeta = useCallback(async () => {
    try {
      const [rRes, sRes] = await Promise.all([
        api('GET', '/api/proxy/rules'),
        api('GET', '/api/proxy/sessions'),
      ]);
      setRulesCount((rRes.rules || []).filter((r) => r.enabled).length);
      setSessions(sRes.sessions || []);
    } catch {
      // 静默忽略初始辅助加载错误
    }
  }, []);

  const fetchDetail = useCallback(async (id, silent = false) => {
    if (!id) {
      setSelectedDetail(null);
      return;
    }
    if (!silent) setDetailLoading(true);
    try {
      const res = await api('GET', `/api/proxy/flows/${id}`);
      if (selectedIdRef.current === id) {
        setSelectedDetail(res.flow);
        selectedRevRef.current = res.flow?.rev || 0;
      }
    } catch {
      if (!silent && selectedIdRef.current === id) {
        setSelectedDetail(null);
      }
    } finally {
      if (!silent) setDetailLoading(false);
    }
  }, []);

  const pullFlows = useCallback(async (forceFull = false) => {
    try {
      const since = forceFull ? 0 : revRef.current;
      const res = await api('GET', `/api/proxy/flows?since_rev=${since}`);
      if (res.reset || forceFull) {
        flowMapRef.current.clear();
      }
      const items = res.items || [];
      let changed = res.reset || forceFull || items.length > 0;
      let selectedUpdated = false;
      for (const item of items) {
        flowMapRef.current.set(item.id, item);
        if (item.id === selectedIdRef.current && item.rev !== selectedRevRef.current) {
          selectedUpdated = true;
        }
      }
      revRef.current = res.rev || revRef.current;
      if (changed) {
        const arr = Array.from(flowMapRef.current.values()).sort((a, b) => a.seq - b.seq);
        setFlows(arr);
      }
      const bps = res.breakpoints || [];
      setBreakpoints((prev) => {
        if (prev.length === bps.length && prev.every((x, i) => x.id === bps[i]?.id && x.phase === bps[i]?.phase)) {
          return prev;
        }
        return bps;
      });
      if (bps.length > prevBpCountRef.current) {
        message.warning(`命中断点：当前有 ${bps.length} 条请求已暂停等待处理`, 3);
      }
      prevBpCountRef.current = bps.length;

      setStatus((prev) => {
        if (!prev) return prev;
        if (
          prev.running === res.running
          && prev.sysproxy_active === res.sysproxy_active
          && prev.flow_count === res.total
          && prev.breakpoint_count === bps.length
        ) {
          return prev;
        }
        return {
          ...prev,
          running: res.running,
          sysproxy_active: res.sysproxy_active,
          flow_count: res.total,
          breakpoint_count: bps.length,
        };
      });

      if (selectedUpdated && selectedIdRef.current) {
        fetchDetail(selectedIdRef.current, true);
      }
    } catch {
      // 轮询瞬时错误不弹框刷屏
    }
  }, [fetchDetail]);

  const loadInitialFlows = useCallback(() => pullFlows(true), [pullFlows]);
  usePageInitialLoads(loadStatus, loadMeta, loadInitialFlows);

  // 增量轮询定时器（运行中 600ms，空闲 2500ms；窗口隐藏时暂停，恢复可见立即补拉）
  useEffect(() => {
    if (!status?.available) return undefined;
    const interval = status.running ? 600 : 2500;
    const timer = setInterval(() => {
      if (!document.hidden) pullFlows(false);
    }, interval);
    const onVis = () => { if (!document.hidden) pullFlows(false); };
    document.addEventListener('visibilitychange', onVis);
    return () => {
      clearInterval(timer);
      document.removeEventListener('visibilitychange', onVis);
    };
  }, [status?.available, status?.running, pullFlows]);

  // 安装 mitmproxy 时的进度轮询
  useEffect(() => {
    if (!status?.install?.running) return undefined;
    const timer = setInterval(async () => {
      try {
        const res = await api('GET', '/api/proxy/install/status');
        setStatus((prev) => (prev ? { ...prev, available: res.available, install: res } : prev));
        if (!res.running) {
          if (res.ok) {
            message.success('mitmproxy 安装完成！');
            loadStatus();
          } else if (res.error) {
            message.error(res.error);
          }
        }
      } catch {
        // ignore
      }
    }, 1000);
    return () => clearInterval(timer);
  }, [status?.install?.running, loadStatus]);

  // 关闭右键菜单
  useEffect(() => {
    if (!ctxMenu) return undefined;
    const close = () => setCtxMenu(null);
    window.addEventListener('click', close);
    window.addEventListener('contextmenu', close);
    return () => {
      window.removeEventListener('click', close);
      window.removeEventListener('contextmenu', close);
    };
  }, [ctxMenu]);

  // 自动滚动到底部
  useEffect(() => {
    if (!autoScroll || !listBodyRef.current) return;
    listBodyRef.current.scrollTop = listBodyRef.current.scrollHeight;
  }, [flows.length, autoScroll]);

  // 聚合与筛选
  const hostItems = useMemo(() => aggregateHosts(flows), [flows]);
  const procItems = useMemo(() => aggregateProcesses(flows), [flows]);

  const filteredFlows = useMemo(() => {
    const q = search.trim().toLowerCase();
    let regex = null;
    if (q.startsWith('/') && q.endsWith('/') && q.length > 2) {
      try {
        regex = new RegExp(q.slice(1, -1), 'i');
      } catch {
        regex = null;
      }
    }
    return flows.filter((f) => {
      if (selectedHost && f.host !== selectedHost) return false;
      if (selectedProc) {
        const pname = (f.process && f.process.name) || '未识别进程';
        if (pname !== selectedProc) return false;
      }
      if (methodFilter !== 'ALL' && f.method !== methodFilter) return false;
      if (statusFilter !== 'ALL') {
        const c = Number(f.status_code || 0);
        if (statusFilter === '2xx' && !(c >= 200 && c < 300)) return false;
        if (statusFilter === '3xx' && !(c >= 300 && c < 400)) return false;
        if (statusFilter === '4xx' && !(c >= 400 && c < 500)) return false;
        if (statusFilter === '5xx' && !(c >= 500 && c < 600)) return false;
        if (statusFilter === 'err' && f.state !== 'error' && c < 400) return false;
      }
      if (category !== 'all') {
        if (category === 'ws' && f.category !== 'ws' && f.category !== 'sse') return false;
        if (category === 'error' && !(f.state === 'error' || Number(f.status_code || 0) >= 400)) return false;
        if (category === 'modified') {
          const tags = f.tags || [];
          if (!tags.some((t) => ['mock', 'map_remote', 'rewrite', 'breakpoint'].includes(t))) return false;
        }
        if (!['ws', 'error', 'modified'].includes(category) && f.category !== category) return false;
      }
      if (q) {
        if (regex) {
          return regex.test(f.url || '') || regex.test(f.process?.name || '');
        }
        const hay = `${f.url || ''} ${f.status_code || ''} ${f.method || ''} ${f.process?.name || ''} ${f.mime || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [flows, selectedHost, selectedProc, methodFilter, statusFilter, category, search]);

  const maxDur = useMemo(() => {
    let m = 200;
    for (const f of filteredFlows) {
      if (f.duration_ms > m) m = f.duration_ms;
    }
    return m;
  }, [filteredFlows]);

  const errorCount = useMemo(
    () => flows.filter((f) => f.state === 'error' || Number(f.status_code || 0) >= 400).length,
    [flows],
  );

  // 键盘导航 ↑ / ↓、/ 聚焦搜索、Ctrl+L 清空
  useEffect(() => {
    const onKey = (e) => {
      if (e.target && ['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName)) return;
      if (e.key === '/' && !e.ctrlKey && !e.metaKey && !e.altKey) {
        e.preventDefault();
        searchInputRef.current?.focus();
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'l') {
        e.preventDefault();
        handleClear();
        return;
      }
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        if (!filteredFlows.length) return;
        e.preventDefault();
        const idx = filteredFlows.findIndex((f) => f.id === selectedIdRef.current);
        const nextIdx = e.key === 'ArrowDown'
          ? Math.min(filteredFlows.length - 1, idx + 1)
          : Math.max(0, idx <= 0 ? 0 : idx - 1);
        const next = filteredFlows[nextIdx];
        if (next) {
          setSelectedId(next.id);
          fetchDetail(next.id);
        }
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [filteredFlows, fetchDetail]);

  // ---------- 操作动作 ----------

  const toggleProxy = async () => {
    if (!status) return;
    setToggling(true);
    try {
      if (status.running) {
        const res = await api('POST', '/api/proxy/stop');
        setStatus((prev) => ({ ...prev, ...res }));
        message.info('抓包代理已停止，系统代理已还原');
      } else {
        const res = await api('POST', '/api/proxy/start', {});
        setStatus((prev) => ({ ...prev, ...res }));
        message.success(`抓包代理已启动（端口 ${res.config?.port || 8888}）`);
      }
    } catch (e) {
      message.error(e.message || '操作失败');
    } finally {
      setToggling(false);
    }
  };

  const toggleSysproxy = async (checked) => {
    try {
      const res = await api('POST', '/api/proxy/sysproxy', { enabled: checked });
      setStatus((prev) => ({ ...prev, ...res }));
      message.success(checked ? '已接管 Windows 系统代理' : '已还原 Windows 系统代理');
    } catch (e) {
      message.error(e.message || '切换系统代理失败');
    }
  };

  const changeThrottle = async (preset) => {
    try {
      const res = await api('POST', '/api/proxy/config', { throttle_preset: preset });
      setStatus((prev) => (prev ? { ...prev, config: res.config } : prev));
      const label = status?.throttle_presets?.[preset]?.label || preset;
      message.success(`弱网模拟：${label}`);
    } catch (e) {
      message.error(e.message || '切换弱网失败');
    }
  };

  const handleClear = async () => {
    try {
      await api('POST', '/api/proxy/flows/clear');
      flowMapRef.current.clear();
      setFlows([]);
      setSelectedId(null);
      setSelectedDetail(null);
      setSelectedHost('');
      setSelectedProc('');
    } catch (e) {
      message.error(e.message || '清空失败');
    }
  };

  const handleDeleteFlow = async (flow) => {
    try {
      await api('DELETE', `/api/proxy/flows/${flow.id}`);
      flowMapRef.current.delete(flow.id);
      setFlows((prev) => prev.filter((x) => x.id !== flow.id));
      if (selectedId === flow.id) {
        setSelectedId(null);
        setSelectedDetail(null);
      }
    } catch (e) {
      message.error(e.message || '删除失败');
    }
  };

  const handleReplay = async (flow) => {
    try {
      const res = await api('POST', `/api/proxy/flows/${flow.id}/replay`, { via_proxy: true });
      const st = res.result?.status_code;
      message.success(st ? `重放完成：HTTP ${st}` : '已发起重放');
      pullFlows(false);
    } catch (e) {
      message.error(e.message || '重放失败');
    }
  };

  const openEditCompose = async (flowSummary) => {
    let full = flowSummary;
    if (!full.request) {
      try {
        const res = await api('GET', `/api/proxy/flows/${flowSummary.id}`);
        full = res.flow;
      } catch (e) {
        message.error(e.message || '读取详情失败');
        return;
      }
    }
    setComposerFlow(full);
    setComposerOpen(true);
  };

  const openRuleFromFlow = async (flowSummary, ruleType) => {
    let full = flowSummary;
    if (ruleType === 'map_local' && !full.response) {
      try {
        const res = await api('GET', `/api/proxy/flows/${flowSummary.id}`);
        full = res.flow;
      } catch {
        // ignore
      }
    }
    const baseUrl = String(flowSummary.url || '').split('?')[0];
    const draft = {
      name: `${ruleType === 'map_local' ? 'Mock' : ruleType === 'map_remote' ? '转发' : '断点'} ${flowSummary.path?.split('?')[0]?.slice(0, 32) || flowSummary.host}`,
      rule_type: ruleType,
      match_mode: 'wildcard',
      pattern: `${baseUrl}*`,
      methods: flowSummary.method ? [flowSummary.method] : [],
      ...(ruleType === 'map_local' ? {
        status_code: full.status_code || 200,
        content_type: full.content_type || 'application/json; charset=utf-8',
        body: full.response?.body_text || '{\n  "ok": true\n}',
      } : {}),
      ...(ruleType === 'map_remote' ? {
        target_url: `http://127.0.0.1:3000${(flowSummary.path || '/').split('?')[0]}*`,
      } : {}),
    };
    setRuleDraft(draft);
    setRulesOpen(true);
  };

  const handleBypassHost = async (host) => {
    const cleanHost = String(host || '').trim();
    if (!cleanHost) return;
    try {
      const curAllow = Array.isArray(status?.config?.allow_hosts) ? status.config.allow_hosts : [];
      const curIgnore = Array.isArray(status?.config?.ignore_hosts) ? status.config.ignore_hosts : [];
      const nextIgnore = curIgnore.includes(cleanHost) ? curIgnore : [...curIgnore, cleanHost];
      const nextAllow = curAllow.filter((h) => h !== cleanHost);
      await api('POST', '/api/proxy/config', {
        ignore_hosts: nextIgnore,
        allow_hosts: nextAllow,
      });
      await loadStatus();
      message.success(`已将 ${cleanHost} 加入透传域名（立即生效，刷新网页即可原样直通）`);
    } catch (e) {
      message.error(e.message || '添加透传域名失败');
    }
  };

  const handleAllowHost = async (host) => {
    const cleanHost = String(host || '').trim();
    if (!cleanHost) return;
    try {
      const curAllow = Array.isArray(status?.config?.allow_hosts) ? status.config.allow_hosts : [];
      const curIgnore = Array.isArray(status?.config?.ignore_hosts) ? status.config.ignore_hosts : [];
      const nextAllow = curAllow.includes(cleanHost) ? curAllow : [...curAllow, cleanHost];
      const nextIgnore = curIgnore.filter((h) => h !== cleanHost);
      await api('POST', '/api/proxy/config', {
        decrypt_mode: status?.config?.decrypt_mode === 'off' ? 'allowlist' : (status?.config?.decrypt_mode || 'allowlist'),
        allow_hosts: nextAllow,
        ignore_hosts: nextIgnore,
      });
      await loadStatus();
      message.success(`已开启 ${cleanHost} 的 HTTPS 解密（立即生效，刷新页面即可看到明文）`);
    } catch (e) {
      message.error(e.message || '开启域名解密失败');
    }
  };

  const handleSwitchAllowlist = async () => {
    try {
      await api('POST', '/api/proxy/config', { decrypt_mode: 'allowlist' });
      await loadStatus();
      message.success('已切换为「白名单解密」模式：未加白名单的 HTTPS 网站全部原样透传，不影响日常上网');
    } catch (e) {
      message.error(e.message || '切换解密模式失败');
    }
  };

  const handleSelectCompare = async (flowSummary) => {
    let full = flowSummary;
    if (!full.request) {
      try {
        const res = await api('GET', `/api/proxy/flows/${flowSummary.id}`);
        full = res.flow;
      } catch (e) {
        message.error(e.message || '读取详情失败');
        return;
      }
    }
    if (!compareA || compareA.id === full.id) {
      setCompareA(full);
      message.info(`已选 #${full.seq} 作为对比 A，请再选择另一条请求点击「与 A 对比」`);
    } else {
      setCompareB(full);
      setDiffOpen(true);
    }
  };

  const handleExportHar = async () => {
    try {
      const ids = filteredFlows.length !== flows.length ? filteredFlows.map((f) => f.id) : null;
      const res = await api('POST', '/api/proxy/har/export', { ids });
      const blob = new Blob([JSON.stringify(res.har, null, 2)], { type: 'application/json;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `daymark-capture-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-')}.har`;
      a.click();
      URL.revokeObjectURL(url);
      message.success(`已导出 ${res.count} 条记录为 HAR 文件`);
    } catch (e) {
      message.error(e.message || '导出 HAR 失败');
    }
  };

  const handleImportHarFile = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    try {
      const text = await file.text();
      const res = await api('POST', '/api/proxy/har/import', { har: text, replace: false });
      message.success(`已导入 ${res.imported} 条 HAR 记录`);
      pullFlows(true);
    } catch (err) {
      message.error(err.message || '导入 HAR 失败');
    }
  };

  const handleSaveSession = async () => {
    if (!sessionName.trim()) {
      message.warning('请输入会话名称');
      return;
    }
    try {
      const res = await api('POST', '/api/proxy/sessions', {
        name: sessionName.trim(),
        note: sessionNote.trim(),
      });
      setSessions(res.sessions || []);
      setSaveSessionOpen(false);
      setSessionName('');
      setSessionNote('');
      message.success('抓包会话已归档');
    } catch (e) {
      message.error(e.message || '保存会话失败');
    }
  };

  const handleLoadSession = async (s) => {
    try {
      const res = await api('POST', `/api/proxy/sessions/${s.id}/load`, { replace: true });
      message.success(`已加载会话「${res.session_name}」（${res.imported} 条）`);
      setSelectedId(null);
      setSelectedDetail(null);
      pullFlows(true);
    } catch (e) {
      message.error(e.message || '加载会话失败');
    }
  };

  const handleDeleteSession = async (s) => {
    try {
      const res = await api('DELETE', `/api/proxy/sessions/${s.id}`);
      setSessions(res.sessions || []);
      message.success('会话已删除');
    } catch (e) {
      message.error(e.message || '删除会话失败');
    }
  };

  const startInstallEngine = async () => {
    try {
      const res = await api('POST', '/api/proxy/install');
      setStatus((prev) => (prev ? { ...prev, install: res } : prev));
    } catch (e) {
      message.error(e.message || '启动安装失败');
    }
  };

  const toggleLayout = () => {
    const next = layoutMode === 'right' ? 'bottom' : 'right';
    setLayoutMode(next);
    localStorage.setItem('vigil_proxy_layout', next);
    setInspSize(next === 'right' ? 460 : 300);
  };

  // 拖拽调整检视器大小
  const startResize = (e) => {
    e.preventDefault();
    const isRight = layoutMode === 'right';
    const startPos = isRight ? e.clientX : e.clientY;
    const startSize = inspSize;
    const onMove = (ev) => {
      const delta = startPos - (isRight ? ev.clientX : ev.clientY);
      const next = Math.max(isRight ? 300 : 200, Math.min(isRight ? 920 : 640, startSize + delta));
      setInspSize(next);
    };
    const onUp = () => {
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  };

  // 未安装 mitmproxy 时的引导视图
  if (status && !status.available) {
    const inst = status.install || {};
    return (
      <div className="page px-page">
        <PageHead icon={<RadarChartOutlined />} title="网络抓包" sub="需安装可选引擎 mitmproxy" />
        <div className="px-install-card">
          <div style={{ fontSize: 18, fontWeight: 600 }}>安装网络抓包引擎（mitmproxy）</div>
          <div style={{ fontSize: 13, color: 'var(--text3)', lineHeight: 1.7 }}>
            网络抓包工作台基于 <strong>mitmproxy</strong> 提供完整的 HTTP/1.1、HTTP/2、HTTPS 解密、WebSocket、SSE、Mock、远程转发、改写与断点拦截能力。
            当前 Python 环境尚未安装该可选依赖。
          </div>
          <Space>
            <Button type="primary" loading={!!inst.running} onClick={startInstallEngine}>
              {inst.running ? '正在安装中...' : '一键安装 mitmproxy 引擎'}
            </Button>
            <Button onClick={loadStatus}>重新检测</Button>
          </Space>
          {inst.log && (
            <pre className="px-code-box" style={{ maxHeight: 260 }}>{inst.log}</pre>
          )}
        </div>
      </div>
    );
  }

  const certTrusted = !!status?.cert?.trusted;
  const decryptMode = status?.config?.decrypt_mode || (status?.config?.https_decrypt === false ? 'off' : 'all');
  const allowCount = Array.isArray(status?.config?.allow_hosts) ? status.config.allow_hosts.length : 0;
  const port = status?.config?.port || 8888;
  const throttlePreset = status?.config?.throttle_preset || 'none';
  const throttleLabel = status?.throttle_presets?.[throttlePreset]?.label || '不限速';
  const isThrottled = throttlePreset !== 'none';

  const harMenu = {
    items: [
      { key: 'export', icon: <DownloadOutlined />, label: '导出为 HAR 文件' },
      { key: 'import', icon: <UploadOutlined />, label: '导入外部 HAR 文件' },
      { type: 'divider' },
      { key: 'save', icon: <SaveOutlined />, label: '归档当前会话到本机库' },
    ],
    onClick: ({ key }) => {
      if (key === 'export') handleExportHar();
      if (key === 'import') harInputRef.current?.click();
      if (key === 'save') {
        setSessionName(`抓包会话 ${new Date().toLocaleString('zh-CN', { hour12: false }).slice(0, 16)}`);
        setSaveSessionOpen(true);
      }
    },
  };

  const throttleMenu = {
    items: Object.entries(status?.throttle_presets || { none: { label: '不限速' } }).map(([k, v]) => ({
      key: k,
      label: (
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <span style={{ width: 14, display: 'inline-flex' }}>{throttlePreset === k ? <CheckOutlined /> : null}</span>
          <span>{v.label}</span>
        </span>
      ),
    })),
    onClick: ({ key }) => changeThrottle(key),
  };

  return (
    <div className={`page px-page${status?.running ? ' is-running' : ''}`}>
      <input
        ref={harInputRef}
        type="file"
        accept=".har,application/json"
        style={{ display: 'none' }}
        onChange={handleImportHarFile}
      />

      {/* 统一页头（同站唯一规范：PageHead） */}
      <PageHead
        className="px-page-head"
        icon={<RadarChartOutlined />}
        title="网络抓包"
        sub={(
          <span className="px-head-sub-wrap">
            <span className="px-dot-wrap">
              {status?.running && <span className="px-dot-ring" />}
              <span className={`px-dot ${status?.running ? 'on' : ''}`} />
            </span>
            <span className={status?.running ? 'px-head-live' : ''}>
              {status?.running ? `监听中 :${port}` : `未启动 :${port}`}
            </span>
            <span className="px-chip-divider" />
            <Tooltip title="接管 Windows 系统代理；停止抓包或退出日迹时自动无损还原原代理（注意：本机 127.0.0.1 / localhost HTTP 默认被 Windows 绕过，可用「发包器」测试）">
              <span className="px-sysproxy-toggle">
                <span>系统代理</span>
                <Switch
                  size="small"
                  checked={!!status?.sysproxy_active}
                  disabled={!status?.running}
                  onChange={toggleSysproxy}
                />
              </span>
            </Tooltip>
            <Tooltip title="管理本机 HTTPS 解密证书与手机扫码抓包向导（支持 HTTP 明文与 HTTPS 白名单/全量解密）">
              <button
                type="button"
                className={`px-head-cert ${certTrusted ? 'ok' : 'warn'}`}
                onClick={() => setCertOpen(true)}
              >
                {certTrusted ? <SafetyCertificateOutlined /> : <WarningOutlined />}
                <span>
                  {!certTrusted
                    ? 'HTTPS 证书未配置'
                    : decryptMode === 'allowlist'
                      ? `白名单解密 (${allowCount})`
                      : decryptMode === 'off'
                        ? '仅 HTTP / HTTPS 透传'
                        : 'HTTPS 全部解密'}
                </span>
              </button>
            </Tooltip>
          </span>
        )}
        acts={(
          <>
            {breakpoints.length > 0 && (
              <button type="button" className="px-tool-chip bp" onClick={() => setBpOpen(true)}>
                <BugOutlined />
                <span>断点 ({breakpoints.length})</span>
              </button>
            )}
            <button
              type="button"
              className="px-tool-chip"
              onClick={() => { setComposerFlow(null); setComposerOpen(true); }}
            >
              <SendOutlined />
              <span>发包器</span>
            </button>
            <button
              type="button"
              className={`px-tool-chip ${rulesCount > 0 ? 'active' : ''}`}
              onClick={() => { setRuleDraft(null); setRulesOpen(true); }}
            >
              <ThunderboltOutlined />
              <span>规则</span>
              {rulesCount > 0 && <span className="px-chip-badge">{rulesCount}</span>}
            </button>
            <Dropdown menu={throttleMenu} trigger={['click']}>
              <button type="button" className={`px-tool-chip ${isThrottled ? 'warn' : ''}`}>
                <DashboardOutlined />
                <span>{isThrottled ? throttleLabel : '弱网'}</span>
              </button>
            </Dropdown>
            <button type="button" className="px-tool-chip" onClick={() => setConfigOpen(true)}>
              <SettingOutlined />
              <span>配置</span>
            </button>
            <span className="px-chip-divider" />
            <Dropdown menu={harMenu} trigger={['click']}>
              <Tooltip title="HAR 导入导出与会话归档">
                <button type="button" className="px-icon-btn" aria-label="HAR 与会话">
                  <FolderOpenOutlined />
                </button>
              </Tooltip>
            </Dropdown>
            <Tooltip title="清空当前抓包列表 (Ctrl+L)">
              <button type="button" className="px-icon-btn" onClick={handleClear} aria-label="清空列表">
                <ClearOutlined />
              </button>
            </Tooltip>
            <Tooltip title={layoutMode === 'right' ? '切换为上下分屏' : '切换为左右分屏'}>
              <button
                type="button"
                className="px-icon-btn"
                onClick={toggleLayout}
                aria-label="切换分屏"
              >
                {layoutMode === 'right' ? <BorderBottomOutlined /> : <ColumnWidthOutlined />}
              </button>
            </Tooltip>
            <button
              type="button"
              className={`px-record-btn ${status?.running ? 'running' : ''}`}
              disabled={toggling}
              onClick={toggleProxy}
            >
              {status?.running ? <PauseCircleOutlined /> : <PlayCircleOutlined />}
              <span>{toggling ? '处理中...' : (status?.running ? '停止抓包' : '开始抓包')}</span>
            </button>
          </>
        )}
      />

      {/* 紧凑过滤栏 */}
      <div className="px-filterbar">
        <Tooltip title={sideVisible ? '收起左侧域名与进程栏' : '展开左侧域名与进程栏'}>
          <button
            type="button"
            className={`px-icon-btn ${sideVisible ? 'active' : ''}`}
            style={{ width: 26, height: 26 }}
            onClick={() => setSideVisible((v) => !v)}
          >
            {sideVisible ? <MenuFoldOutlined /> : <MenuUnfoldOutlined />}
          </button>
        </Tooltip>

        <Input
          ref={searchInputRef}
          size="small"
          allowClear
          prefix={<SearchOutlined style={{ color: 'var(--text3)' }} />}
          placeholder="搜索 URL / 域名 / 进程（按 / 聚焦，支持 /正则/）"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          style={{ width: 252 }}
        />

        <div className="px-filter-pills">
          {CATEGORY_FILTERS.map((c) => (
            <button
              key={c.key}
              type="button"
              className={`px-pill ${category === c.key ? 'active' : ''}`}
              onClick={() => setCategory(c.key)}
            >
              {c.label}
            </button>
          ))}
        </div>

        <div className="px-filter-right">
          {errorCount > 0 && (
            <Tooltip title="点击仅查看异常请求">
              <button
                type="button"
                className="px-err-stat-pill"
                onClick={() => setCategory((cur) => (cur === 'error' ? 'all' : 'error'))}
              >
                <WarningOutlined />
                <span>{errorCount} 异常</span>
              </button>
            </Tooltip>
          )}
          <Select
            size="small"
            value={methodFilter}
            onChange={setMethodFilter}
            style={{ width: 100 }}
            options={['ALL', 'GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'].map((m) => ({
              value: m, label: m === 'ALL' ? '全部方法' : m,
            }))}
          />
          <Select
            size="small"
            value={statusFilter}
            onChange={setStatusFilter}
            style={{ width: 102 }}
            options={[
              { value: 'ALL', label: '全部状态' },
              { value: '2xx', label: '2xx 成功' },
              { value: '3xx', label: '3xx 重定向' },
              { value: '4xx', label: '4xx 客户端错' },
              { value: '5xx', label: '5xx 服务端错' },
              { value: 'err', label: '仅异常' },
            ]}
          />
          <Tooltip title={autoScroll ? '新请求到达时自动滚动到底部（已开启）' : '点击开启自动跟随最新请求'}>
            <button
              type="button"
              className={`px-icon-btn ${autoScroll ? 'active' : ''}`}
              style={{ width: 26, height: 26 }}
              onClick={() => setAutoScroll((v) => !v)}
            >
              <VerticalAlignBottomOutlined />
            </button>
          </Tooltip>
        </div>
      </div>

      {/* 主三栏工作台 */}
      <div className="px-workbench">
        <aside className={`px-sidebar ${sideVisible ? '' : 'collapsed'}`}>
            <div className="px-sidebar-tabs">
              <button
                type="button"
                className={`px-stab ${sideTab === 'hosts' ? 'active' : ''}`}
                onClick={() => setSideTab('hosts')}
              >
                域名 ({hostItems.length})
              </button>
              <button
                type="button"
                className={`px-stab ${sideTab === 'procs' ? 'active' : ''}`}
                onClick={() => setSideTab('procs')}
              >
                进程 ({procItems.length})
              </button>
              <button
                type="button"
                className={`px-stab ${sideTab === 'sessions' ? 'active' : ''}`}
                onClick={() => setSideTab('sessions')}
              >
                归档 ({sessions.length})
              </button>
            </div>

            <div className="px-sidebar-list">
              {sideTab === 'hosts' && (
                <>
                  <button
                    type="button"
                    className={`px-side-item ${!selectedHost ? 'active' : ''}`}
                    onClick={() => setSelectedHost('')}
                  >
                    <span className="px-side-name"><GlobalOutlined /> 全部域名</span>
                    <span className="px-side-count">{flows.length}</span>
                  </button>
                  {hostItems.map((h) => (
                    <button
                      key={h.host}
                      type="button"
                      className={`px-side-item ${selectedHost === h.host ? 'active' : ''}`}
                      onClick={() => setSelectedHost(selectedHost === h.host ? '' : h.host)}
                      title={h.host}
                    >
                      <span className="px-side-name">{h.host}</span>
                      <span className="px-side-count" style={h.errors ? { color: '#dc2626' } : undefined}>
                        {h.count}
                      </span>
                    </button>
                  ))}
                </>
              )}

              {sideTab === 'procs' && (
                <>
                  <button
                    type="button"
                    className={`px-side-item ${!selectedProc ? 'active' : ''}`}
                    onClick={() => setSelectedProc('')}
                  >
                    <span className="px-side-name">全部进程</span>
                    <span className="px-side-count">{flows.length}</span>
                  </button>
                  {procItems.map((p) => (
                    <button
                      key={p.name}
                      type="button"
                      className={`px-side-item ${selectedProc === p.name ? 'active' : ''}`}
                      onClick={() => setSelectedProc(selectedProc === p.name ? '' : p.name)}
                      title={p.name}
                    >
                      <span className="px-side-name">{p.name}</span>
                      <span className="px-side-count">{p.count}</span>
                    </button>
                  ))}
                </>
              )}

              {sideTab === 'sessions' && (
                <>
                  {!sessions.length ? (
                    <div style={{ padding: 14, fontSize: 12, color: 'var(--text3)', textAlign: 'center' }}>
                      暂无归档会话，可在顶部「HAR / 会话」中保存。
                    </div>
                  ) : sessions.map((s) => (
                    <div key={s.id} className="px-session-card">
                      <div style={{ fontWeight: 500, marginBottom: 2, wordBreak: 'break-all', color: 'var(--text)' }}>{s.name}</div>
                      <div style={{ fontSize: 11, color: 'var(--text3)', marginBottom: 6 }}>
                        {s.flow_count} 条 · {fmtBytes(s.size_bytes)}
                      </div>
                      <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                        <Button size="small" type="link" style={{ padding: 0, height: 'auto' }} onClick={() => handleLoadSession(s)}>
                          加载查看
                        </Button>
                        <Popconfirm title="删除该会话归档？" onConfirm={() => handleDeleteSession(s)}>
                          <Button size="small" type="text" danger icon={<DeleteOutlined />} style={{ height: 20 }} />
                        </Popconfirm>
                      </div>
                    </div>
                  ))}
                </>
              )}
            </div>
          </aside>

        <div className={`px-main-split ${layoutMode === 'bottom' ? 'vertical' : ''}`}>
          {/* 请求列表 */}
          <div className="px-list-pane">
            <div className="px-table-scroll">
              <div className="px-table-head">
                <span>#</span>
                <span>状态</span>
                <span>方法</span>
                <span>主机</span>
                <span>路径</span>
                <span>进程</span>
                <span style={{ textAlign: 'right' }}>大小</span>
                <span style={{ textAlign: 'right' }}>耗时</span>
              </div>

              <div className="px-table-body" ref={listBodyRef}>
              {!filteredFlows.length ? (
                <div className="px-empty">
                  {flows.length > 0 ? (
                    <>
                      <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--text)' }}>当前筛选条件下无匹配请求</div>
                      <div style={{ fontSize: 12 }}>已捕获 {flows.length} 条记录，试试清空关键词或切回「全部」</div>
                      <Button
                        size="small"
                        onClick={() => {
                          setSearch('');
                          setCategory('all');
                          setMethodFilter('ALL');
                          setStatusFilter('ALL');
                          setSelectedHost('');
                          setSelectedProc('');
                        }}
                      >
                        重置全部筛选
                      </Button>
                    </>
                  ) : status?.running ? (
                    <>
                      <span className="px-dot-wrap" style={{ width: 12, height: 12 }}>
                        <span className="px-dot-ring" />
                        <span className="px-dot on" style={{ width: 10, height: 10 }} />
                      </span>
                      <div style={{ fontSize: 14, fontWeight: 600, color: 'var(--text)' }}>正在监听端口 :{port}，等待请求进入...</div>
                      <div style={{ fontSize: 12, maxWidth: 380, lineHeight: 1.65 }}>
                        {status?.sysproxy_active
                          ? '已接管 Windows 系统代理，现在打开浏览器或应用访问任意接口即可实时捕获。'
                          : '系统代理未开启：你可以打开上方「系统代理」开关，或在手机/浏览器手动配置代理端口。'}
                      </div>
                      <Space size={8}>
                        <Button size="small" type="primary" icon={<SendOutlined />} onClick={() => { setComposerFlow(null); setComposerOpen(true); }}>
                          用发包器测一条
                        </Button>
                        <Button size="small" icon={<SafetyCertificateOutlined />} onClick={() => setCertOpen(true)}>
                          手机扫码抓包向导
                        </Button>
                      </Space>
                    </>
                  ) : (
                    <>
                      <div style={{ fontSize: 15, fontWeight: 600, color: 'var(--text)' }}>三步开始抓包调试</div>
                      <div className="px-empty-guide">
                        <div className="px-guide-step">
                          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                            <span className={`px-guide-num ${certTrusted ? 'done' : ''}`}>{certTrusted ? <CheckOutlined /> : '1'}</span>
                            <div>
                              <div style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--text)' }}>
                                {certTrusted ? 'HTTPS 根证书已信任' : '信任本机 HTTPS 根证书'}
                              </div>
                              <div style={{ fontSize: 11.5, color: 'var(--text3)' }}>仅首次需要，支持解密 HTTPS 报文与手机扫码安装</div>
                            </div>
                          </div>
                          <Button size="small" type={certTrusted ? 'default' : 'primary'} onClick={() => setCertOpen(true)}>
                            {certTrusted ? '查看/手机' : '去配置'}
                          </Button>
                        </div>

                        <div className="px-guide-step">
                          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                            <span className="px-guide-num">2</span>
                            <div>
                              <div style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--text)' }}>启动代理并自动接管系统流量</div>
                              <div style={{ fontSize: 11.5, color: 'var(--text3)' }}>自动兼容 Clash / V2Ray，停止或退出时无损还原</div>
                            </div>
                          </div>
                          <Button size="small" className="px-guide-cta" loading={toggling} onClick={toggleProxy}>
                            开始抓包
                          </Button>
                        </div>

                        <div className="px-guide-step">
                          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                            <span className="px-guide-num">3</span>
                            <div>
                              <div style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--text)' }}>查看、重放、Mock 或 AI 诊断</div>
                              <div style={{ fontSize: 11.5, color: 'var(--text3)' }}>支持 JSON 格式化、断点改包、弱网模拟与 HAR 归档</div>
                            </div>
                          </div>
                          <Button size="small" onClick={() => { setComposerFlow(null); setComposerOpen(true); }}>
                            打开发包器
                          </Button>
                        </div>
                      </div>
                    </>
                  )}
                </div>
              ) : filteredFlows.map((f) => {
                const isSelected = f.id === selectedId;
                const tone = statusTone(f.status_code, f.state);
                const durPct = Math.min(100, Math.max(2, (Number(f.duration_ms || 0) / maxDur) * 100));
                const durCls = f.duration_ms > 2000 ? 'very-slow' : (f.duration_ms > 600 ? 'slow' : '');
                return (
                  <div
                    key={f.id}
                    className={`px-row ${isSelected ? 'selected' : ''} ${tone === 'err' ? 'row-err' : ''} ${f.state === 'paused' ? 'row-paused' : ''}`}
                    onClick={() => {
                      setSelectedId(f.id);
                      fetchDetail(f.id);
                    }}
                    onContextMenu={(e) => {
                      e.preventDefault();
                      setSelectedId(f.id);
                      fetchDetail(f.id);
                      setCtxMenu({ x: e.clientX, y: e.clientY, flow: f });
                    }}
                  >
                    <span className="px-cell px-cell-muted">{f.seq}</span>
                    <span className="px-cell">
                      <span className={`px-status ${tone}`}>
                        {f.state === 'paused' ? '暂停' : (f.state === 'tunnel' ? '透传' : (f.status_code || (f.state === 'error' ? 'ERR' : '...')))}
                      </span>
                    </span>
                    <span className={`px-cell px-method ${methodTone(f.method)}`}>{f.method}</span>
                    <span className="px-cell" title={f.host}>{f.host}</span>
                    <span className="px-cell" title={f.url}>
                      <span className="px-path-wrap">
                        <span className="px-path-text">{f.path}</span>
                        {(f.tags || []).slice(0, 2).map((t) => (
                          <span key={t} className="px-mini-tag">{TAG_META[t]?.label || t}</span>
                        ))}
                      </span>
                    </span>
                    <span className="px-cell px-cell-muted" title={f.process?.name || ''}>
                      {f.process?.name || '-'}
                    </span>
                    <span className="px-cell px-cell-num">{fmtBytes(f.res_size)}</span>
                    <span className="px-cell px-cell-num">
                      <span className="px-time-wrap">
                        <span>{fmtDuration(f.duration_ms)}</span>
                        <span className="px-time-bar">
                          <span className={`px-time-fill ${durCls}`} style={{ width: `${durPct}%` }} />
                        </span>
                      </span>
                    </span>
                  </div>
                );
              })}
              </div>
            </div>

            <div className="px-statusbar">
              <span>
                显示 {filteredFlows.length} / 总计 {flows.length} 条
                {selectedHost ? ` · 域名: ${selectedHost}` : ''}
                {selectedProc ? ` · 进程: ${selectedProc}` : ''}
                {status?.effective_upstream ? ` · 上游: ${status.effective_upstream}` : ''}
              </span>
              <span>
                {status?.mitmproxy_version ? `mitmproxy ${status.mitmproxy_version}` : ''}
                {compareA ? ` · 对比 A: #${compareA.seq}` : ''}
              </span>
            </div>
          </div>

          <div
            className={layoutMode === 'right' ? 'px-resizer-v' : 'px-resizer-h'}
            onMouseDown={startResize}
          />

          {/* 详情检视器 */}
          <div
            className="px-inspector"
            style={layoutMode === 'right' ? { width: inspSize } : { height: inspSize }}
          >
            <FlowInspector
              flow={selectedDetail}
              loading={detailLoading}
              aiMeta={status?.ai}
              proxyStatus={status}
              onReplay={handleReplay}
              onEditCompose={openEditCompose}
              onCreateMock={(f) => openRuleFromFlow(f, 'map_local')}
              onCreateMapRemote={(f) => openRuleFromFlow(f, 'map_remote')}
              onCreateBreakpoint={(f) => openRuleFromFlow(f, 'breakpoint')}
              onBypassHost={handleBypassHost}
              onAllowHost={handleAllowHost}
              onSwitchAllowlist={handleSwitchAllowlist}
              onOpenConfig={() => setConfigOpen(true)}
              onSelectCompare={handleSelectCompare}
              compareAId={compareA?.id}
              go={go}
            />
          </div>
        </div>
      </div>

      {/* 右键快捷菜单 */}
      {ctxMenu && (
        <div
          className="px-ctx-menu"
          style={{
            left: Math.min(ctxMenu.x, window.innerWidth - 210),
            top: Math.min(ctxMenu.y, window.innerHeight - 320),
          }}
        >
          <button type="button" className="px-ctx-item" onClick={() => handleReplay(ctxMenu.flow)}>
            一键重放 (Replay)
          </button>
          <button type="button" className="px-ctx-item" onClick={() => openEditCompose(ctxMenu.flow)}>
            编辑后重发 (Compose)
          </button>
          <div className="px-ctx-sep" />
          <button
            type="button"
            className="px-ctx-item"
            onClick={async () => {
              await navigator.clipboard.writeText(ctxMenu.flow.url || '');
              message.success('已复制 URL');
            }}
          >
            复制 URL
          </button>
          <button
            type="button"
            className="px-ctx-item"
            onClick={async () => {
              const res = await api('POST', `/api/proxy/flows/${ctxMenu.flow.id}/code`, { target: 'curl' });
              await navigator.clipboard.writeText(res.code || '');
              message.success('已复制 cURL');
            }}
          >
            复制为 cURL
          </button>
          <button
            type="button"
            className="px-ctx-item"
            onClick={async () => {
              const res = await api('POST', `/api/proxy/flows/${ctxMenu.flow.id}/code`, { target: 'python' });
              await navigator.clipboard.writeText(res.code || '');
              message.success('已复制 Python requests');
            }}
          >
            复制为 Python requests
          </button>
          <div className="px-ctx-sep" />
          <button type="button" className="px-ctx-item" onClick={() => openRuleFromFlow(ctxMenu.flow, 'map_local')}>
            基于此接口创建 Mock
          </button>
          <button type="button" className="px-ctx-item" onClick={() => openRuleFromFlow(ctxMenu.flow, 'map_remote')}>
            基于此接口创建远程转发
          </button>
          <button type="button" className="px-ctx-item" onClick={() => openRuleFromFlow(ctxMenu.flow, 'breakpoint')}>
            为此接口添加断点
          </button>
          {ctxMenu.flow.host && (ctxMenu.flow.state === 'tunnel' || decryptMode === 'allowlist') && (
            <button type="button" className="px-ctx-item" onClick={() => handleAllowHost(ctxMenu.flow.host)}>
              解密此域名（加入白名单）
            </button>
          )}
          {ctxMenu.flow.host && (
            <button type="button" className="px-ctx-item" onClick={() => handleBypassHost(ctxMenu.flow.host)}>
              透传此域名（不解密 HTTPS）
            </button>
          )}
          <button type="button" className="px-ctx-item" onClick={() => handleSelectCompare(ctxMenu.flow)}>
            {compareA && compareA.id !== ctxMenu.flow.id ? `与 #${compareA.seq} 对比差异` : '设为对比基准 A'}
          </button>
          <div className="px-ctx-sep" />
          <button type="button" className="px-ctx-item danger" onClick={() => handleDeleteFlow(ctxMenu.flow)}>
            删除此条记录
          </button>
        </div>
      )}

      {/* 各类工作台弹窗 */}
      <RulesModal
        open={rulesOpen}
        onClose={() => setRulesOpen(false)}
        initialDraft={ruleDraft}
        onRulesChanged={loadMeta}
      />
      <ComposerModal
        open={composerOpen}
        onClose={() => setComposerOpen(false)}
        initialFlow={composerFlow}
        onSent={() => pullFlows(false)}
        go={go}
      />
      <BreakpointModal
        open={bpOpen}
        onClose={() => setBpOpen(false)}
        breakpoints={breakpoints}
        onResolved={(items) => {
          setBreakpoints(items);
          pullFlows(false);
        }}
      />
      <CertGuideModal
        open={certOpen}
        onClose={() => setCertOpen(false)}
        onUpdated={loadStatus}
      />
      <ProxyConfigModal
        open={configOpen}
        onClose={() => setConfigOpen(false)}
        status={status}
        onSaved={loadStatus}
        onOpenCert={() => {
          setConfigOpen(false);
          setCertOpen(true);
        }}
      />
      <DiffModal
        open={diffOpen}
        onClose={() => setDiffOpen(false)}
        flowA={compareA}
        flowB={compareB}
      />

      <Modal
        open={saveSessionOpen}
        onCancel={() => setSaveSessionOpen(false)}
        onOk={handleSaveSession}
        title="归档当前抓包会话"
        okText="保存归档"
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          <Input
            addonBefore="会话名称"
            value={sessionName}
            onChange={(e) => setSessionName(e.target.value)}
            placeholder="例如：支付接口联调 2026-12-22"
          />
          <Input.TextArea
            rows={3}
            value={sessionNote}
            onChange={(e) => setSessionNote(e.target.value)}
            placeholder="备注（可选）"
          />
        </div>
      </Modal>
    </div>
  );
}
