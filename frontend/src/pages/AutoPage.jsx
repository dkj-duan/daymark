/* 自动化任务——两级页面：
 *
 *   列表页（#/auto）     任务卡片：状态 / 调度 / 需求摘要，可启停、可删除；
 *                        点卡片进详情，「新建任务」开草稿也进详情。
 *   详情页（工作台）     满高画布为主体：瘦顶栏（返回/状态/任务名/调度/运行）→
 *                        画布（左节点面板 + 底部 AI 编排条 + 右侧节点检查器）。
 *
 * 操作逻辑（2026-10 重构）：
 *   · **自动保存**——改动防抖 1.2s 落库，顶栏只显示保存状态字；「立即运行」
 *     先冲刷未保存的改动再跑，没有「先保存再运行」这回事。
 *   · 调度 / 提醒 / 启用收进顶栏「调度 chip」的气泡里，页头不再拥挤。
 *   · 节点编辑走右侧检查器（AutoNodePanel，唯一编辑入口）——画布始终可见。
 *   · AI 编排是画布底部的悬浮条：描述一句话 → 生成/调整流程，进度内联展示。
 *
 * 画布交互在 components/AutoCanvas.jsx；样式全在 auto.css（设计令牌）。
 * AI 编译轮询连挂 3 次就收尾报错，绝不静默卡在「生成中」。
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { usePagePending } from '../components/PagePreparation.jsx';
import {
  App as AntApp, Button, Dropdown, Input, InputNumber, Modal, Popconfirm,
  Popover, Segmented, Select, Switch, Tag, TimePicker, Tooltip,
} from 'antd';
import dayjs from 'dayjs';
import {
  ArrowLeftOutlined, ClockCircleOutlined, CloseOutlined,
  DeleteOutlined, DownloadOutlined, HistoryOutlined, LinkOutlined, MoreOutlined,
  PlayCircleOutlined, PlusOutlined, RedoOutlined, ReloadOutlined,
  StopOutlined, ThunderboltOutlined, UndoOutlined, UploadOutlined, CopyOutlined, CheckCircleOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { fmtAgo, fmtDuration } from '../lib/util.js';
import { PageError, PageLoadingDeferred } from '../lib/ui.jsx';
import PageHead from '../components/PageHead.jsx';
import ChatDock from '../features/auto/ChatDock.jsx';
import useFlowStream from '../features/auto/useFlowStream.js';
import AutoCanvas from '../components/AutoCanvas.jsx';
import AutoNodePanel from '../components/AutoNodePanel.jsx';
import AutoHistoryModal from '../components/AutoHistoryModal.jsx';
import AutoRunView, { triggerText } from '../components/AutoRunView.jsx';

import { dueLabel, filteredTasks, scheduleHint } from '../features/auto/automation.js';
import { TaskFilters, TaskStart } from '../features/auto/TaskStart.jsx';
import { CheckResult, FlowReview } from '../features/auto/FlowReview.jsx';
import '../styles/auto-workspace.css';

const RUN_POLL_MS = 2000;
const RUN_POLL_FAIL_MAX = 3;                // 连续读不到 3 次就收尾
const RUN_POLL_MAX_MS = 30 * 60 * 1000;     // 单次执行最长等待 30 分钟
const AUTOSAVE_MS = 1200;
const EMPTY_GRAPH = { nodes: [], edges: [] };
const WEEKDAYS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
const DAILY_SCHEDULE = { kind: 'daily', time: '09:00' };

const RUN_TAG = { ok: 'success', failed: 'error', running: 'processing', skipped: 'default', cancelled: 'warning' };
const RUN_TEXT = { ok: '成功', failed: '失败', running: '执行中', skipped: '已跳过', cancelled: '已停止' };
const NODE_TAG = { ok: 'success', failed: 'error', running: 'processing', skipped: 'default', cancelled: 'warning' };
// 跑完提醒（deliver.notify）：定时任务无人值守，成败得能推得到人
const NOTIFY_OPTIONS = [
  { value: 'failure', label: '失败时提醒' },
  { value: 'on_change', label: '仅状态变化（失败去重+恢复通知）' },
  { value: 'always', label: '每次都提醒' },
  { value: 'never', label: '不提醒' },
];
const STATUS_DOT = {
  ok: 'var(--green)',
  failed: 'var(--red)',
  skipped: 'var(--text3)',
  cancelled: 'var(--orange)',
};
const NODE_TONE_COLOR = {
  cyan: 'var(--cyan)',
  purple: 'var(--purple)',
  blue: 'var(--primary)',
  gold: 'var(--gold)',
  pink: 'var(--pink)',
  green: 'var(--green)',
  orange: 'var(--orange)',
};

const EVENT_OPTIONS = [
  { value: 'monitor.down', label: '站点故障 (monitor.down)' },
  { value: 'monitor.up', label: '站点恢复 (monitor.up)' },
  { value: 'monitor.expiry', label: '证书/域名临期 (monitor.expiry)' },
  { value: 'inbox.created', label: '收件箱新条目 (inbox.created)' },
  { value: 'git.commit', label: 'Git 新提交 (git.commit)' },
  { value: 'github.watch', label: 'GitHub 新动态 (github.watch)' },
  { value: 'github.star', label: 'GitHub 新 Star (github.star)' },
  { value: 'ssh.inspect.alert', label: 'SSH 巡检异常 (ssh.inspect.alert)' },
];
const EVENT_SHORT = {
  'monitor.down': '站点故障',
  'monitor.up': '站点恢复',
  'monitor.expiry': '证书/域名临期',
  'inbox.created': '收件箱入库',
  'git.commit': 'Git 新提交',
  'github.watch': 'GitHub 新动态',
  'github.star': 'GitHub 新 Star',
  'ssh.inspect.alert': 'SSH 巡检异常',
};

function scheduleText(schedule, tasks) {
  const kind = schedule?.kind || 'daily';
  if (kind === 'cron') {
    return `Cron：${schedule?.expr || '* * * * *'}`;
  }
  if (kind === 'webhook') {
    return schedule?.has_token ? 'Webhook 触发' : 'Webhook（待生成地址）';
  }
  if (kind === 'event') {
    const ev = schedule?.event || 'monitor.down';
    const kw = schedule?.match ? ` · 含「${schedule.match}」` : '';
    return `事件：${EVENT_SHORT[ev] || ev}${kw}`;
  }
  if (kind === 'chain') {
    const ref = (tasks || []).find((t) => t.id === schedule?.task_id);
    return `接在「${ref?.name || `#${schedule?.task_id ?? '?'}`}」之后`;
  }
  if (kind === 'interval') return `每 ${schedule?.hours ?? 24} 小时`;
  const time = schedule?.time || '09:00';
  if (kind === 'weekly') return `每${WEEKDAYS[schedule?.day ?? 0]} ${time}`;
  if (kind === 'weekdays') return `周一至周五 ${time}`;
  return `每天 ${time}`;
}

const sleep = (ms) => new Promise((resolve) => { window.setTimeout(resolve, ms); });

export default function AutoPage({ route }) {
  const { message, modal } = AntApp.useApp();

  const [view, setView] = useState('browse');       // browse 列表 / detail 工作台
  const [types, setTypes] = useState([]);
  const [tasks, setTasks] = useState([]);
  const [current, setCurrent] = useState(null);
  const [nodes, setNodes] = useState([]);
  const [edges, setEdges] = useState([]);
  const [dirty, setDirty] = useState(false);
  const [selectedId, setSelectedId] = useState(null);  // 选中节点：高亮 + 检查器

  const [options, setOptions] = useState({ search: '', filter: 'all', sort: 'recent' });
  const [proposal, setProposal] = useState(null);
  const [candidate, setCandidate] = useState(null);
  const [checking, setChecking] = useState(false);
  const [checkResult, setCheckResult] = useState(null);
  const [seed, setSeed] = useState('');
  const [clock, setClock] = useState(Date.now);
  const workId = useRef(0);
  const chatEpoch = useRef(0);
  const graphVersion = useRef(0);
  const undo = useRef([]);
  const redo = useRef([]);
  const grouping = useRef({});
  useEffect(() => {
    const timer = window.setInterval(() => setClock(Date.now()), 30000);
    return () => { window.clearInterval(timer); workId.current++; chatEpoch.current++; };
  }, []);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [loadError, setLoadError] = useState('');
  const hasLoadedRef = useRef(false);

  // 自动保存：saved / saving / dirty / error 四态，顶栏显示状态字
  const [saveState, setSaveState] = useState('saved');
  const [saveErr, setSaveErr] = useState('');   // 最近一次保存失败的原因（状态字 tooltip）
  const [savedAt, setSavedAt] = useState(0);
  const savingRef = useRef(false);
  const pendingSaveRef = useRef(false);
  const changeVerRef = useRef(0);      // 每次内容改动 +1：保存期间再改动就不回写画布
  const doSaveRef = useRef(null);
  const linkedTaskRef = useRef('');    // 已消费的深链，防列表刷新时重复打开

  // AI 对话式编排：会话由前端持有，每轮带 base_graph（画布是图的真源）
  const [chatMsgs, setChatMsgs] = useState([]);
  const { stream, resetStream, controls } = useFlowStream(message);
  const chatBusy = controls.busy;
  const [chatSessionId, setChatSessionId] = useState(null); // 落库会话 id
  const chatSessionTaskRef = useRef(null);  // 当前会话归属的任务（跨任务别串线）
  const [chatFolded, setChatFolded] = useState(
    () => localStorage.getItem('vigil_auto_chat_fold') === '1');
  /** 折叠状态要落库（下次进详情跟随上次的选择），所以只有一个写入口。 */
  const applyFold = useCallback((next) => {
    setChatFolded(next);
    try { localStorage.setItem('vigil_auto_chat_fold', next ? '1' : '0'); } catch { /* ignore */ }
  }, []);
  const toggleFold = useCallback(() => applyFold(!chatFolded), [applyFold, chatFolded]);
  const [chatInput, setChatInput] = useState('');

  const [activeRun, setActiveRun] = useState(null);   // 进行中/最近一次：驱动画布状态点
  const [runId, setRunId] = useState(null);
  const [starting, setStarting] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [canvasDragging, setCanvasDragging] = useState(false);  // 拖动期间隐藏检查器
  const [resultRun, setResultRun] = useState(null);   // 跑完的那次：runbar/结果弹窗
  const [resultOpen, setResultOpen] = useState(false);
  const [diagnoseState, setDiagnoseState] = useState({ busy: false, runId: 0, text: '' });
  const [historyTask, setHistoryTask] = useState(null);  // 历史弹窗对应的任务
  const [sourcesMeta, setSourcesMeta] = useState({ ssh_hosts: [], vault_items: [], vault_unlocked: false });
  const [cronPreview, setCronPreview] = useState(null);
  const [webhookUrl, setWebhookUrl] = useState('');
  const [webhookBusy, setWebhookBusy] = useState(false);
  const importInputRef = useRef(null);

  const runAiDiagnose = useCallback(async (targetRun) => {
    const rid = targetRun?.id;
    if (!rid) return;
    setDiagnoseState({ busy: true, runId: rid, text: '' });
    setResultOpen(true);
    try {
      const res = await api('POST', `/api/auto/runs/${rid}/diagnose`, {});
      setDiagnoseState({ busy: false, runId: rid, text: res?.diagnosis || '' });
    } catch (err) {
      setDiagnoseState({ busy: false, runId: rid, text: '' });
      message.error(err.message || 'AI 根因诊断失败');
    }
  }, [message]);

  const resetWorkspace = useCallback(() => {
    workId.current++;
    chatEpoch.current++;
    graphVersion.current++;
    undo.current = [];
    redo.current = [];
    grouping.current = {};
    setProposal(null);
    setCandidate(null);
    setChecking(false);
    setCheckResult(null);
    resetStream();
    setChatSessionId(null);
    chatSessionTaskRef.current = null;
    setSavedAt(0);
    setSaveErr('');
    setSeed('');
    setWebhookUrl('');
    setCronPreview(null);
  }, [resetStream]);
  const applyTask = useCallback((task) => {
    resetWorkspace();
    changeVerRef.current += 1;
    setCurrent({
      id: task.id || null, created_at: task.created_at || Date.now(),
      name: task.name || '',
      goal: task.goal || '',
      schedule: task.schedule && task.schedule.kind ? task.schedule : DAILY_SCHEDULE,
      deliver: task.deliver && typeof task.deliver === 'object' ? task.deliver : {},
      enabled: !!task.enabled,
      lastStatus: task.last_status || '',
      lastRun: task.last_run || 0,
    });
    const graph = task.graph && Array.isArray(task.graph.nodes) ? task.graph : EMPTY_GRAPH;
    setNodes(graph.nodes || []);
    setEdges(graph.edges || []);
    setDirty(false);
    setSaveState('saved');
    setSelectedId(null);
  }, [resetWorkspace]);

  const loadAll = useCallback(async (keepId, silent) => {
    const isSilent = silent ?? hasLoadedRef.current;
    if (isSilent) {
      setRefreshing(true);
    } else {
      setLoading(true);
      setLoadError('');
    }
    try {
      const [taskRes, typeRes, srcRes] = await Promise.all([
        api('GET', '/api/auto/tasks'),
        api('GET', '/api/auto/node_types').catch(() => ({ types: [] })),
        api('GET', '/api/auto/sources').catch(() => ({})),
      ]);
      hasLoadedRef.current = true;
      setTypes(typeRes.types || []);
      setSourcesMeta({
        ssh_hosts: srcRes.ssh_hosts || [],
        vault_items: srcRes.vault_items || [],
        vault_unlocked: !!srcRes.vault_unlocked,
      });
      const list = taskRes.tasks || [];
      setTasks(list);
      setLoadError('');
      if (keepId) {
        const pick = list.find((t) => t.id === keepId);
        if (pick) applyTask(pick);
      }
    } catch (err) {
      if (isSilent) message.error(err.message || '刷新失败');
      else setLoadError(err.message || '加载失败');
    } finally {
      if (isSilent) setRefreshing(false);
      else setLoading(false);
    }
  }, [applyTask]);

  useEffect(() => { loadAll(); }, [loadAll]);

  // Cron 表达式实时预览（防抖 280ms 调 /api/auto/cron/preview）
  const cronExprVal = current?.schedule?.kind === 'cron' ? String(current?.schedule?.expr || '').trim() : '';
  useEffect(() => {
    if (current?.schedule?.kind !== 'cron') { setCronPreview(null); return undefined; }
    if (!cronExprVal) {
      setCronPreview({ ok: false, error: '请输入 5 字段 Cron 表达式（如 0 9 * * 1-5）', desc: '', next_runs: [] });
      return undefined;
    }
    let alive = true;
    const timer = window.setTimeout(() => {
      api('POST', '/api/auto/cron/preview', { expr: cronExprVal })
        .then((res) => { if (alive) setCronPreview(res); })
        .catch(() => {});
    }, 280);
    return () => { alive = false; window.clearTimeout(timer); };
  }, [current?.schedule?.kind, cronExprVal]);

  // 运行中轮询：只喂画布——进度看 HUD（画布顶部中央），跑完同位换成收尾条。
  // 不再发应用内通知卡：完成反馈只留画布一处，人不在画布前由
  // deliver.notify 的系统级渠道（弹窗/Toast/Webhook/邮件）负责。
  useEffect(() => {
    if (!runId) return undefined;
    let stopped = false;
    let timer = null;
    let misses = 0;
    const startedAt = Date.now();
    // 轮询失败/超时不许静默：这一行只要停在 running，HUD 就一直转圈、
    // 「立即运行」被 409 顶住，用户看到的正是「卡着任务不动」
    const giveUp = (note) => {
      setActiveRun(null);
      setRunId(null);
      message.warning(note);
    };
    async function tick() {
      try {
        const res = await api('GET', `/api/auto/runs/${runId}`);
        if (stopped) return;
        misses = 0;
        setActiveRun(res.run);
        if (res.run.status === 'running') {
          if (Date.now() - startedAt > RUN_POLL_MAX_MS) {
            giveUp('这次执行超过 30 分钟还没回结果，已停止等待；可到「历史」查看进展');
            return;
          }
          timer = window.setTimeout(tick, RUN_POLL_MS);
        } else {
          setResultRun(res.run);
          setCurrent((c) => (c && c.id === res.run.task_id
            ? { ...c, lastStatus: res.run.status,
                lastRun: res.run.finished_at || Date.now() } : c));
          api('GET', '/api/auto/tasks').then((t) => setTasks(t.tasks || [])).catch(() => {});
        }
      } catch {
        if (stopped) return;
        misses += 1;
        if (misses >= RUN_POLL_FAIL_MAX) {
          giveUp('已读不到这次执行的状态（后端可能重启过），请到「历史」里核对结果');
          return;
        }
        timer = window.setTimeout(tick, RUN_POLL_MS * 2);
      }
    }
    tick();
    return () => { stopped = true; if (timer) window.clearTimeout(timer); };
  }, [runId, current?.id, message]);

  const selectedNode = useMemo(
    () => nodes.find((n) => n.id === selectedId) || null, [nodes, selectedId]);
  const selectedSpec = useMemo(
    () => (selectedNode ? types.find((t) => t.type === selectedNode.type) : null),
    [selectedNode, types]);

  const statusById = useMemo(() => {
    const map = {};
    (activeRun?.steps || []).forEach((step) => {
      if (step.node_id) map[step.node_id] = step.status;
    });
    return map;
  }, [activeRun]);

  const stepsById = useMemo(() => {
    const map = {};
    const src = (activeRun?.steps?.length ? activeRun : resultRun)?.steps || [];
    src.forEach((step) => {
      if (step.node_id) map[step.node_id] = step;
    });
    return map;
  }, [activeRun, resultRun]);

  const typeToneMap = useMemo(() => {
    const map = {};
    (types || []).forEach((t) => { map[t.type] = NODE_TONE_COLOR[t.tone] || 'var(--primary)'; });
    return map;
  }, [types]);

  // 画布运行 HUD 的进度：x/y + 当前节点
  const runStats = useMemo(() => {
    const steps = activeRun?.steps || [];
    const done = steps.filter((s) => s.status === 'ok').length;
    const failed = steps.filter((s) => s.status === 'failed').length;
    const skipped = steps.filter((s) => s.status === 'skipped').length;
    const running = steps.find((s) => s.status === 'running');
    const settled = done + failed + skipped;
    const total = Math.max(nodes.length, settled + (running ? 1 : 0));
    return { settled, running, total };
  }, [activeRun, nodes.length]);

  const askConfirm = useCallback((title) => new Promise((resolve) => {
    modal.confirm({
      title, okText: '继续', cancelText: '取消',
      onOk: () => resolve(true), onCancel: () => resolve(false),
    });
  }), [modal]);

  const patchCurrent = useCallback((fields) => {
    setCurrent((c) => (c ? { ...c, ...fields } : c));
    changeVerRef.current += 1;
    setDirty(true);
    setSaveState('dirty');
  }, []);

  const handleGraphChange = useCallback((nextNodes, nextEdges, group = '') => {
    const time = Date.now();
    if (group !== 'restore') {
      if (!group || group !== grouping.current.key || time - grouping.current.time > 650) {
        undo.current = [...undo.current.slice(-39), { nodes, edges }];
      }
      redo.current = [];
    }
    graphVersion.current++;
    grouping.current = { key: group, time };
    setCandidate(null);
    setCheckResult(null);
    setNodes(nextNodes);
    setEdges(nextEdges);
    changeVerRef.current += 1;
    setDirty(true);
    setSaveState('dirty');
  }, [nodes, edges]);

  const restore = useCallback((forward = false) => {
    const from = forward ? redo : undo;
    const to = forward ? undo : redo;
    const snapshot = from.current.pop();
    if (!snapshot) return;
    to.current.push({ nodes, edges });
    setSelectedId(null);
    handleGraphChange(snapshot.nodes, snapshot.edges, 'restore');
  }, [nodes, edges, handleGraphChange]);

  const checkFlow = async () => {
    const key = workId.current;
    const version = graphVersion.current;
    setChecking(true);
    try {
      const result = await api('POST', '/api/auto/check', { graph: { nodes, edges } });
      if (key !== workId.current) return;
      if (version === graphVersion.current) setCheckResult(result);
      else message.info('流程已修改，请重新检查');
    } catch (e) {
      if (key === workId.current) message.error(e.message || '检查失败');
    } finally { if (key === workId.current) setChecking(false); }
  };

  // ---------- 自动保存 ----------

  const doSave = useCallback(async (quiet) => {
    const name = (current?.name || '').trim();
    if (!name) {
      if (!quiet) message.warning('先给任务起个名字');
      return null;
    }
    // 单飞：保存中又来一次，记成 pending，完成后用最新内容补一枪
    if (savingRef.current) {
      pendingSaveRef.current = true;
      return null;
    }
    savingRef.current = true;
    const ver = changeVerRef.current;
    const key = workId.current;
    setSaveState('saving');
    try {
      const res = await api('POST', '/api/auto/tasks/save', {
        id: current.id || undefined,
        chat_session_id: !current.id ? chatSessionId || undefined : undefined,
        name,
        goal: current.goal || '',
        graph: { nodes, edges },
        schedule: current.schedule,
        // headers 等敏感字段不在前端，留空=保持原值（服务端合并）
        deliver: {
          notify: current?.deliver?.notify || 'failure',
          ai_diagnose: !!current?.deliver?.ai_diagnose,
          timeout_sec: Number(current?.deliver?.timeout_sec || 0),
        },
        enabled: current.enabled,
      });
      api('GET', '/api/auto/tasks').then((t) => setTasks(t.tasks || [])).catch(() => {});
      if (key !== workId.current) return null;
      if (!current.id && chatSessionId) chatSessionTaskRef.current = res.task.id;
      // 保存期间内容又变了：只领回 id，画布保持本地版（下一轮防抖再存）
      if (!current.id) setCurrent((c) => (c ? { ...c, id: res.task.id } : c));
      if (changeVerRef.current === ver) {
        setNodes(res.task.graph?.nodes || []);
        setEdges(res.task.graph?.edges || []);
        setDirty(false);
        setSaveState('saved');
        setSaveErr('');
        setSavedAt(Date.now());
      } else {
        setSaveState('dirty');
      }
      return res.task;
    } catch (err) {
      if (key !== workId.current) return null;
      setSaveState('error');
      // 原因挂到状态字上（超限/成环这些是带数字的具体提示，只标红等于没说）
      setSaveErr(err.message || '保存失败');
      if (!quiet) message.error(err.message || '保存失败');
      return null;
    } finally {
      savingRef.current = false;
      if (pendingSaveRef.current) {
        pendingSaveRef.current = false;
        window.setTimeout(() => doSaveRef.current?.(true), 50);
      }
    }
  }, [current, chatSessionId, nodes, edges, message]);
  doSaveRef.current = doSave;

  // 改动后防抖自动保存；没名字的草稿先不存（起名即存）
  useEffect(() => {
    if (!dirty || view !== 'detail' || !nodes.length) return undefined;
    if (!(current?.name || '').trim()) return undefined;
    const timer = window.setTimeout(() => { doSaveRef.current?.(true); }, AUTOSAVE_MS);
    return () => window.clearTimeout(timer);
  }, [dirty, nodes, edges, current, view]);

  /** 运行/返回前冲刷：等在途保存结束，再把当前改动存掉。 */
  const flushSave = useCallback(async () => {
    if (!dirty) return current?.id ? current : null;
    let waited = 0;
    while (savingRef.current && waited < 3000) {
      await sleep(100);
      waited += 100;
    }
    return await doSaveRef.current?.(true);
  }, [dirty, current]);

  // ---------- 列表 ↔ 工作台 ----------

  /** 启动器深链只负责「进来」：离开详情就把它从地址栏摘掉，避免后退/刷新又弹回任务。 */
  const clearLinkedHash = useCallback(() => {
    if (location.hash.startsWith('#/auto?')) {
      history.replaceState(null, '', '#/auto');
    }
  }, []);

  const leaveDetail = useCallback(() => {
    clearLinkedHash();
    resetWorkspace();
    setCurrent(null);
    setDirty(false);
    setView('browse');
    setSelectedId(null);
    setRunId(null);
    setActiveRun(null);
    setResultRun(null);
    setResultOpen(false);
    loadAll();
  }, [loadAll, clearLinkedHash, resetWorkspace]);

  const openTask = useCallback((task) => {
    applyTask(task);
    setRunId(null);
    setActiveRun(null);
    setResultRun(null);
    setResultOpen(false);
    setChatMsgs([]);
    setChatInput('');
    setView('detail');
  }, [applyTask]);

  /* 启动器「运行自动化」深链：#/auto?task=<id>&run=<id>。
     任务列表就绪后再打开，run id 直接接给轮询——用户落地就能看到执行进度，
     而不是落在列表页自己再点一次。 */
  useEffect(() => {
    if (loading) return;
    const taskId = Number(route?.taskId || 0);
    if (!taskId) return;
    const deepRunId = Number(route?.runId || 0);
    const key = `${taskId}:${deepRunId}`;
    if (linkedTaskRef.current === key) return;
    linkedTaskRef.current = key;   // 找不到也只提示一次，别被后续刷新反复弹
    const task = tasks.find((t) => t.id === taskId);
    if (!task) {
      if (!loadError) message.warning('要打开的自动化任务不存在或已删除');
      return;
    }
    openTask(task);
    if (deepRunId) setRunId(deepRunId);
  }, [loading, loadError, route?.taskId, route?.runId, tasks, openTask, message]);

  const startDraft = useCallback((task = {}, request = '') => {
    openTask({ ...task, enabled: false, deliver: { notify: 'failure' } });
    if (task.graph?.nodes?.length) { setDirty(true); setSaveState('dirty'); }
    applyFold(!request && !!task.graph?.nodes?.length);
    setSeed(request);
  }, [openTask, applyFold]);

  const backToList = useCallback(async () => {
    if (chatBusy && !await askConfirm('返回列表会停止本轮 AI 编排，确认返回？')) return;
    if (dirty && !nodes.length) {
      if (!await askConfirm(current?.id ? '画布已清空，返回将保留上次保存的流程。确认返回？'
        : '当前草稿还没有流程，返回会放弃草稿，确认返回？')) return;
    } else if (dirty) {
      if ((current?.name || '').trim()) {
        const task = await flushSave();
        if (!task) return;                       // 保存失败：留在工作台，状态字已标红
      } else if (!(await askConfirm('这个草稿还没起名字，返回会丢弃已写的内容，继续？'))) {
        return;
      }
    }
    leaveDetail();
  }, [dirty, current, nodes.length, flushSave, askConfirm, leaveDetail, chatBusy]);

  // Esc 分层返回：先收检查器，再返回任务列表。
  // 弹窗/气泡/下拉打开时 Esc 归 antd；正在输入（输入框/文本域）时不触发。
  useEffect(() => {
    if (view !== 'detail') return undefined;
    function onKey(event) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'z'
          && !event.target.closest?.('input,textarea,[contenteditable=true],.ant-modal,.ant-popover')
          && !proposal && !resultOpen && !checkResult) {
        event.preventDefault(); restore(event.shiftKey); return;
      }
      if (event.key !== 'Escape') return;
      const target = event.target;
      if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA'
          || target.isContentEditable)) {
        return;
      }
      const modalOpen = Array.from(
        document.querySelectorAll('.ant-modal-wrap'))
        .some((wrap) => wrap.offsetParent !== null);
      if (modalOpen
          || document.querySelector('.ant-popover:not(.ant-popover-hidden)')
          || document.querySelector('.ant-dropdown:not(.ant-dropdown-hidden)')) {
        return;
      }
      if (selectedId) {
        setSelectedId(null);
        return;
      }
      backToList();
    }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [view, selectedId, backToList, restore, proposal, resultOpen, checkResult]);

  // ---------- AI 对话式编排 ----------

  // 会话历史落库：进详情 / 切任务时载入该任务最近的编排会话。
  // 「刚保存出 task_id、会话还没挂上」的窗口期不拉取（保留内存里的，
  // 下一条消息会把归属补上）；没有会话就等首次发言再建。
  const chatLoadedRef = useRef(null);
  useEffect(() => {
    const tid = current?.id || null;
    if (tid && chatSessionTaskRef.current === tid && chatSessionId) {
      chatLoadedRef.current = tid;
      return;
    }
    const epoch = chatEpoch.current;
    if (chatLoadedRef.current === tid) return;
    chatLoadedRef.current = tid;
    if (!tid) { setChatSessionId(null); setChatMsgs([]); return; }
    let alive = true;
    api('GET', `/api/auto/chat?task_id=${tid}`).then((d) => {
      if (!alive || epoch !== chatEpoch.current || !d.session) return;
      setChatSessionId(d.session.id);
      chatSessionTaskRef.current = tid;
      setChatMsgs((d.messages || []).map((m) => ({
        role: m.role, content: m.content,
        applied: !!m.applied, isErr: !!m.is_err,
      })));
    }).catch(() => { /* 载不进来就先用内存那份，别挡住画布 */ });
    return () => { alive = false; };
  }, [current?.id, chatSessionId]);

  const sendChat = useCallback(async (raw, mode = 'discuss', files = []) => {
    const text = raw.trim();
    if (!text || chatBusy) return;
    const epoch = ++chatEpoch.current;
    const version = graphVersion.current;
    const history = [...chatMsgs.filter(m => !m.isErr), { role: 'user', content: text, files: files.map(f => f.name) }];
    setChatMsgs(history);
    setChatInput('');
    try {
      if (!chatMsgs.length && !current?.goal) patchCurrent({ goal: text.slice(0, 2000) });
      const st = await stream({
        messages: history.map(({ role, content }) => ({ role, content })), mode, files,
        name: current?.name || '',
        base_graph: candidate?.graph || (nodes.length ? { nodes, edges } : undefined),
        session_id: chatSessionTaskRef.current === (current?.id ?? null) ? chatSessionId || undefined : undefined,
        task_id: current?.id || undefined,
      }, start => {
        if (epoch !== chatEpoch.current) return;
        setChatSessionId(start.session_id || null);
        chatSessionTaskRef.current = current?.id ?? null;
      });
      if (!st || epoch !== chatEpoch.current) return;
      if (st.status !== 'done') {
        const partial = st.status === 'cancelled' && st.draft ? st.draft + '\n\n' : '';
        throw new Error(partial + (st.error || '本轮编排未完成'));
      }
      const applied = !!st.graph?.nodes?.length;
      setChatMsgs(prev => [...prev, { role: 'assistant', content: st.reply || '已处理。', applied }]);
      if (!applied) return;
      if (version !== graphVersion.current) {
        message.warning('生成期间画布已修改，已保留手动编辑，请基于新画布重新生成');
        return;
      }
      const suggested = scheduleHint(text);
      const schedule = !current?.id && !current?.enabled && !nodes.length
        ? suggested || candidate?.schedule || scheduleHint(current?.goal || '') : null;
      setProposal({ base: { nodes, edges }, graph: st.graph, title: text, version, schedule,
        structureOnly: files.length > 0, useSchedule: !!schedule && (!!suggested || candidate?.useSchedule !== false),
        scheduleLabel: schedule && scheduleText(schedule) });
      setCandidate(null);
    } catch (err) {
      if (epoch !== chatEpoch.current) return;
      setChatMsgs(prev => [...prev, { role: 'assistant', isErr: true, content: err.message || '编排失败' }]);
    }
  }, [chatBusy, chatMsgs, chatSessionId, current?.id, current?.name, current?.goal,
      nodes, edges, patchCurrent, message, candidate, current?.enabled, stream]);

  useEffect(() => {
    if (!seed) return;
    setSeed('');
    sendChat(seed, 'generate');
  }, [seed, sendChat]);

  const accept = () => {
    if (proposal.version !== graphVersion.current) {
      message.warning('画布已更新，请重新生成');
      setProposal(null);
      return;
    }
    if (!current.name.trim()) {
      patchCurrent({ name: (current.goal || proposal.title).split(/[，。\n]/)[0].slice(0, 24) || '新任务' });
    }
    if (proposal.useSchedule) patchCurrent({ schedule: proposal.schedule });
    handleGraphChange(proposal.graph.nodes, proposal.graph.edges);
    setSelectedId(null);
    setProposal(null);
    applyFold(true);
    message.success('已应用，可撤销本次修改');
  };

  /** 开一段新会话：旧的留在库里可回看，画布与输入立即清爽。 */
  const newChat = useCallback(async () => {
    setCandidate(null);
    const epoch = ++chatEpoch.current;
    try {
      const d = await api('POST', '/api/auto/chat/new',
                          { task_id: current?.id || undefined });
      if (epoch !== chatEpoch.current) return;
      setChatSessionId(d.session_id || null);
      chatSessionTaskRef.current = current?.id ?? null;
      chatLoadedRef.current = current?.id ?? null;
      setChatMsgs([]);
    } catch (err) {
      message.error(err.message || '新对话创建失败');
    }
  }, [current?.id, message]);

  const openChatSession = useCallback(async (sid) => {
    setCandidate(null);
    const epoch = ++chatEpoch.current;
    try {
      const d = await api('GET',
        `/api/auto/chat?task_id=${current?.id}&session_id=${sid}`);
      if (!d.session || epoch !== chatEpoch.current) return;
      setChatSessionId(d.session.id);
      chatSessionTaskRef.current = current?.id ?? null;
      chatLoadedRef.current = current?.id ?? null;
      setChatMsgs((d.messages || []).map((m) => ({
        role: m.role, content: m.content,
        applied: !!m.applied, isErr: !!m.is_err,
      })));
    } catch (err) {
      message.error(err.message || '载入历史会话失败');
    }
  }, [current?.id, message]);

  // ---------- 运行 / 任务管理 ----------

  const runNow = useCallback(async () => {
    if (!nodes.length) { message.warning('画布是空的，先加节点或生成流程'); return; }
    setStarting(true);
    try {
      // 运行读的是库里的任务——先把未保存的改动冲刷掉再启动
      const task = (current?.id && !dirty) ? current : await flushSave();
      if (!task?.id) { message.warning(current?.name?.trim() ? '保存未完成，请检查保存状态' : '先给任务起个名字'); return; }
      const res = await api('POST', '/api/auto/tasks/run', { id: task.id });
      setResultRun(null);
      setResultOpen(false);
      setActiveRun(null);
      setRunId(res.run_id);
    } catch (err) {
      message.error(err.message || '启动失败');
    } finally {
      setStarting(false);
    }
  }, [current, dirty, nodes.length, flushSave, message]);

  const stopActiveRun = useCallback(async () => {
    if (!activeRun?.id || stopping) return;
    setStopping(true);
    try {
      await api('POST', `/api/auto/runs/${activeRun.id}/stop`, {});
      message.info('已发送停止信号，正在收尾…');
    } catch (err) {
      message.error(err.message || '停止失败');
    } finally {
      setStopping(false);
    }
  }, [activeRun?.id, stopping, message]);

  const generateWebhookUrl = useCallback(async () => {
    if (webhookBusy) return;
    setWebhookBusy(true);
    try {
      const saved = (current?.id && !dirty) ? current : await flushSave();
      if (!saved?.id) {
        message.warning('请先给任务命名并保存后再生成 Webhook 地址');
        return;
      }
      const res = await api('POST', `/api/auto/tasks/${saved.id}/webhook-token`, {});
      const url = res.url || '';
      setWebhookUrl(url);
      if (res.task?.schedule) {
        setCurrent((c) => (c ? { ...c, schedule: res.task.schedule } : c));
      }
      if (url && navigator.clipboard?.writeText) {
        navigator.clipboard.writeText(url).catch(() => {});
        message.success('已生成新 Webhook 地址并复制到剪贴板');
      } else {
        message.success('已生成新 Webhook 地址');
      }
    } catch (err) {
      message.error(err.message || '生成 Webhook 地址失败');
    } finally {
      setWebhookBusy(false);
    }
  }, [current, dirty, flushSave, webhookBusy, message]);

  const cloneTask = useCallback(async (task) => {
    if (!task?.id) return;
    try {
      const res = await api('POST', `/api/auto/tasks/${task.id}/clone`, {});
      message.success('已克隆任务（默认停用并脱敏敏感凭据）');
      const list = await api('GET', '/api/auto/tasks');
      setTasks(list.tasks || []);
      if (res.task) openTask(res.task);
    } catch (err) {
      message.error(err.message || '克隆失败');
    }
  }, [message, openTask]);

  const exportTaskJson = useCallback(async (taskObj) => {
    const t = taskObj || current;
    if (!t) return;
    const sched = { ...(t.schedule || DAILY_SCHEDULE) };
    delete sched.token;
    delete sched.has_token;
    const deliv = { ...(t.deliver || {}) };
    delete deliv.headers;
    const payload = {
      format: 'daymark-auto-v1',
      exported_at: new Date().toISOString(),
      name: t.name || '未命名任务',
      goal: t.goal || '',
      schedule: sched,
      deliver: deliv,
      graph: taskObj ? (t.graph || EMPTY_GRAPH) : { nodes, edges },
    };
    const jsonText = JSON.stringify(payload, null, 2);
    const filename = `${(payload.name || 'auto-flow').replace(/[\\/:*?"<>|]/g, '_')}.json`;
    const desktop = window.pywebview?.api;
    if (desktop?.save_text_file) {
      try {
        const res = await desktop.save_text_file(jsonText, filename);
        if (res?.cancelled) return;
        if (!res?.ok) throw new Error(res?.error || '写入文件失败');
        message.success(`已导出到 ${res.path}（已自动脱敏敏感凭据）`);
      } catch (err) {
        message.error(err?.message || '导出失败');
      }
      return;
    }
    const blob = new Blob([jsonText], { type: 'application/json;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    a.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    message.success('已导出流程 JSON（已自动脱敏敏感凭据）');
  }, [current, nodes, edges, message]);

  const handleImportFile = useCallback(async (event) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    try {
      const text = await file.text();
      const parsed = JSON.parse(text);
      const graph = parsed?.graph;
      if (!graph || !Array.isArray(graph.nodes) || !graph.nodes.length) {
        throw new Error('JSON 中缺少有效的 graph.nodes 流程节点');
      }
      const sched = parsed.schedule && parsed.schedule.kind ? { ...parsed.schedule } : DAILY_SCHEDULE;
      delete sched.token;
      startDraft({
        name: String(parsed.name || file.name.replace(/\.json$/i, '')).slice(0, 120),
        goal: String(parsed.goal || '').slice(0, 2000),
        schedule: sched,
        deliver: {
          notify: parsed.deliver?.notify || 'failure',
          ai_diagnose: !!parsed.deliver?.ai_diagnose,
          timeout_sec: Number(parsed.deliver?.timeout_sec || 0),
        },
        graph,
      });
      message.success('已导入流程为草稿，检查后即可保存运行');
    } catch (err) {
      message.error(`导入失败：${err.message || 'JSON 格式错误'}`);
    }
  }, [startDraft, message]);

  const resumeFromHistory = useCallback(async (task, resumeRunId) => {
    if (!task?.id || !resumeRunId) return;
    try {
      const res = await api('POST', '/api/auto/tasks/run', { id: task.id, resume_run_id: resumeRunId });
      const full = tasks.find((t) => t.id === task.id) || task;
      if (view === 'browse') openTask(full);
      setResultRun(null);
      setResultOpen(false);
      setActiveRun(null);
      setRunId(res.run_id);
      applyFold(true);
      message.info('已从上次失败处继续执行');
    } catch (err) {
      message.error(err.message || '续跑失败');
    }
  }, [tasks, view, openTask, applyFold, message]);

  /** 固化自愈参数：把这次运行里 AI 修正过的参数回写进任务图（经过人手确认）。 */
  const applyRepair = useCallback(async () => {
    if (!resultRun?.id) return;
    try {
      const res = await api('POST', '/api/auto/tasks/apply-repair',
        { run_id: resultRun.id });
      message.success(`已固化 ${res.applied} 处自愈参数`);
      const list = await api('GET', '/api/auto/tasks');
      setTasks(list.tasks || []);
      if (current?.id && res.task?.id === current.id) applyTask(res.task);
    } catch (err) {
      message.error(err.message || '固化失败');
    }
  }, [resultRun, current?.id, applyTask, message]);

  const toggleTask = useCallback(async (task, enabled) => {
    try {
      await api('POST', '/api/auto/tasks/toggle', { id: task.id, enabled });
      setTasks((prev) => prev.map((t) => (t.id === task.id ? { ...t, enabled } : t)));
      if (current?.id === task.id) setCurrent((c) => (c ? { ...c, enabled } : c));
    } catch (err) {
      message.error(err.message || '操作失败');
    }
  }, [message, current?.id]);

  const removeTask = useCallback(async (task) => {
    try {
      await api('POST', '/api/auto/tasks/delete', { id: task.id });
      setTasks((prev) => prev.filter((t) => t.id !== task.id));
      message.success('已删除');
    } catch (err) {
      message.error(err.message || '删除失败');
    }
  }, [message]);

  const confirmDeleteCurrent = useCallback(() => {
    if (!current?.id) {
      message.info('草稿还没保存过，返回列表即可丢弃');
      return;
    }
    modal.confirm({
      title: `删除「${current.name || '未命名任务'}」？`,
      content: '执行记录会一并删除，不可恢复',
      okText: '删除', cancelText: '取消',
      okButtonProps: { danger: true },
      onOk: async () => {
        await api('POST', '/api/auto/tasks/delete', { id: current.id });
        message.success('已删除');
        leaveDetail();
      },
    });
  }, [current, modal, leaveDetail]);

  // ---------- 检查器回写 ----------

  const renderedVersion = graphVersion.current;
  const patchNode = patch => {
    if (renderedVersion !== graphVersion.current) {
      message.info('画布已更新，已跳过过期的参数修改');
      return false;
    }
    handleGraphChange(nodes.map(n => n.id === selectedId ? { ...n, ...patch } : n), edges, 'edit-' + selectedId);
    return true;
  };
  const deleteSelectedNode = () => {
    handleGraphChange(nodes.filter(n => n.id !== selectedId),
      edges.filter(e => e.from !== selectedId && e.to !== selectedId));
    setSelectedId(null);
  };

  const shownTasks = useMemo(() => filteredTasks(tasks, options.search, options.filter, options.sort), [tasks, options]);
  usePagePending(loading);
  if (loading) return <PageLoadingDeferred minHeight={280} />;
  if (loadError) return <PageError description={loadError} onRetry={() => loadAll(undefined, false)} />;

  // ==================== 列表页 ====================
  if (view === 'browse') {
    return (
      <div className="auto-screen auto-browse">
        <PageHead
          icon={<ThunderboltOutlined />}
          title="自动化任务"
          sub="编排流程，按计划执行"
          acts={(
            <>
              <input
                ref={importInputRef}
                type="file"
                accept=".json,application/json"
                style={{ display: 'none' }}
                onChange={handleImportFile}
              />
              <Tooltip title="刷新">
                <Button
                  icon={<ReloadOutlined spin={refreshing} />}
                  disabled={refreshing}
                  onClick={() => loadAll(undefined, true)}
                />
              </Tooltip>
              <Button icon={<UploadOutlined />} onClick={() => importInputRef.current?.click()}>
                导入流程
              </Button>
              <Button type="primary" icon={<PlusOutlined />} onClick={() => startDraft()}>
                新建任务
              </Button>
            </>
          )}
        />

        <TaskStart onDraft={startDraft} onPlan={text => startDraft({}, text)} />
        <TaskFilters tasks={tasks} options={options} setOptions={setOptions} />
        {!shownTasks.length ? (
          <div className="auto-browse-empty">
            <div className="auto-browse-empty-title">{tasks.length ? '没有匹配的任务' : '选择模板，或让 AI 生成第一个流程'}</div>
            {tasks.length
              ? <Button type="link" onClick={() => setOptions({ ...options, search: '', filter: 'all' })}>清除筛选</Button>
              : <div className="auto-browse-empty-sub">新任务默认仅手动运行，检查后可开启调度</div>}
          </div>
        ) : (
          <div className="auto-grid">
            {shownTasks.map((task) => (
              <div
                key={task.id}
                className="auto-card"
                role="button"
                tabIndex={0}
                onClick={() => openTask(task)}
                onKeyDown={(e) => { if (e.target === e.currentTarget && e.key === 'Enter') openTask(task); }}
              >
                <div className="auto-card-top">
                  <span className="auto-dot" style={{
                    background: task.last_status === 'ok' ? 'var(--green)'
                      : task.last_status === 'failed' ? 'var(--red)'
                        : task.last_status === 'skipped' ? 'var(--text3)'
                          : task.enabled ? 'var(--primary)' : 'var(--text3)',
                  }} />
                  <span className="auto-card-name" title={task.name}>{task.name}</span>
                  <span className="auto-card-switch"
                    role="switch"
                    tabIndex={0}
                    aria-checked={!!task.enabled}
                    onClick={(e) => e.stopPropagation()}
                    onKeyDown={(e) => e.stopPropagation()}
                  >
                    <Switch
                      size="small"
                      checked={!!task.enabled}
                      onChange={(checked) => toggleTask(task, checked)}
                    />
                  </span>
                </div>

                <div className="auto-card-meta">
                  <span>{scheduleText(task.schedule, tasks)}</span>
                  {task.last_run ? (
                    <span>· 上次{RUN_TEXT[task.last_status] || '运行'}
                      {' · '}{fmtAgo(task.last_run)}</span>
                  ) : <span>· 未运行过</span>}
                </div>

                <div className="au-next"><ClockCircleOutlined /> {dueLabel(task, clock)}
                  <span>{task.graph?.nodes?.length || 0} 个节点</span>
                </div>
                {(task.graph?.nodes?.length > 0) && (
                  <div className="auto-card-flow">
                    {task.graph.nodes.slice(0, 2).map((nd, idx) => (
                      <React.Fragment key={nd.id || idx}>
                        {idx > 0 && <span className="auto-card-arrow">→</span>}
                        <span className="auto-card-chip" title={nd.title}>
                          <span
                            className="auto-card-chip-dot"
                            style={{ background: typeToneMap[nd.type] || 'var(--primary)' }}
                          />
                          <span className="auto-card-chip-txt">{nd.title || nd.type}</span>
                        </span>
                      </React.Fragment>
                    ))}
                    {task.graph.nodes.length > 2 && (
                      <span className="auto-card-more">+{task.graph.nodes.length - 2}</span>
                    )}
                  </div>
                )}
                {task.goal ? <div className="auto-card-goal">{task.goal}</div> : null}

                {task.stats?.runs ? (
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                    <div className="auto-card-stats">
                      <b className={task.stats.ok_rate >= 80 ? 'is-ok' : 'is-warn'}>
                        {task.stats.ok_rate}%</b> 成功率
                      {task.stats.avg_ms
                        ? <span> · 均 {fmtDuration(task.stats.avg_ms)}</span> : null}
                      {task.stats.repairs
                        ? <span> · 自愈 {task.stats.repairs} 次</span> : null}
                    </div>
                    {(task.stats.recent?.length > 0) && (
                      <div className="auto-card-bars" title="最近 10 次执行记录（左旧右新）">
                        {task.stats.recent.map((r) => (
                          <span
                            key={r.id}
                            className={`auto-card-bar st-${r.status}`}
                            title={`#${r.id} · ${RUN_TEXT[r.status] || r.status}${r.ms ? ` · ${fmtDuration(r.ms)}` : ''}`}
                          />
                        ))}
                      </div>
                    )}
                  </div>
                ) : null}

                <div className="auto-card-foot">
                  <Tag
                    className="auto-card-status"
                    color={RUN_TAG[task.last_status] || 'default'}
                  >
                    {RUN_TEXT[task.last_status] || '未运行'}
                  </Tag>
                  <span className="auto-card-foot-gap" />
                  <div className="auto-card-actions">
                    <Button type="text" size="small" icon={<CopyOutlined />} title="克隆任务（默认停用并脱敏敏感凭据）"
                      aria-label="克隆任务" onClick={e => {
                        e.stopPropagation();
                        cloneTask(task);
                      }} />
                    <Button type="text" size="small" icon={<DownloadOutlined />} title="导出流程 JSON"
                      aria-label="导出流程" onClick={e => {
                        e.stopPropagation();
                        exportTaskJson(task);
                      }} />
                    <span className="auto-card-hist"
                      role="button"
                      tabIndex={-1}
                      title="查看执行历史"
                      onClick={(e) => { e.stopPropagation(); setHistoryTask(task); }}
                      onKeyDown={(e) => e.stopPropagation()}
                    >
                      <HistoryOutlined />
                    </span>
                    <Popconfirm
                      title={`删除「${task.name}」？`}
                      description="执行记录会一并删除，不可恢复"
                      okText="删除"
                      cancelText="取消"
                      okButtonProps={{ danger: true }}
                      onConfirm={(e) => { e?.stopPropagation?.(); removeTask(task); }}
                      onCancel={(e) => e?.stopPropagation?.()}
                    >
                      <span
                        className="auto-card-del"
                        role="button"
                        tabIndex={-1}
                        title="删除任务"
                        onClick={(e) => e.stopPropagation()}
                        onKeyDown={(e) => e.stopPropagation()}
                      >
                        <DeleteOutlined />
                      </span>
                    </Popconfirm>
                  </div>
                  <button
                    type="button"
                    className="auto-card-run"
                    disabled={!task.graph?.nodes?.length || starting}
                    onClick={async e => {
                      e.stopPropagation();
                      const key = workId.current;
                      setStarting(true);
                      try {
                        const res = await api('POST', '/api/auto/tasks/run', { id: task.id });
                        if (key === workId.current) { openTask(task); setRunId(res.run_id); applyFold(true); }
                      } catch (err) { message.error(err.message || '启动失败'); }
                      finally { setStarting(false); }
                    }}
                  >
                    <PlayCircleOutlined />
                    <span>运行</span>
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}

        <AutoHistoryModal
          task={historyTask}
          open={!!historyTask}
          onClose={() => setHistoryTask(null)}
          onResumeRun={resumeFromHistory}
        />
      </div>
    );
  }

  // ==================== 详情页：工作台 ====================
  const hasFlow = nodes.length > 0;
  const dotColor = activeRun?.status === 'running' ? 'var(--primary)'
    : STATUS_DOT[current?.lastStatus] || (current?.enabled ? 'var(--primary)' : 'var(--text3)');
  const lastText = current?.id
    ? (current.lastRun
      ? `上次${RUN_TEXT[current.lastStatus] || '运行'} · ${fmtAgo(current.lastRun)}`
      : '还没运行过')
    : '新任务草稿';
  const saveText = saveState === 'saving' ? '保存中…'
    : saveState === 'error' ? '保存失败，点此重试'
      : dirty ? '有改动未保存'
        : savedAt ? `已保存 ${fmtAgo(savedAt)}` : '';
  // 固化自愈参数 / 自愈失败建议：都从这次运行的 steps 里读痕迹
  const fixCount = (resultRun?.steps || []).filter((s) => s.fixed_params).length;
  const healFailed = resultRun?.status === 'failed'
    && (resultRun.steps || []).some((s) => (s.detail || '').includes('自愈'));

  const schedulePopover = (
    <div className="auto-sched-pop">
      <div className="auto-sched-row">
        <Segmented size="small" value={current?.schedule?.kind || 'daily'}
          options={[{ label: '每天', value: 'daily' },
            { label: '工作日', value: 'weekdays' },
            { label: '每周', value: 'weekly' },
            { label: '间隔', value: 'interval' },
            { label: 'Cron', value: 'cron' },
            { label: 'Webhook', value: 'webhook' },
            { label: '链式', value: 'chain' },
            { label: '事件', value: 'event' }]}
          onChange={(kind) => patchCurrent({
            schedule: kind === 'interval'
              ? { kind, hours: current?.schedule?.hours ?? 24 }
              : kind === 'cron'
                ? { kind: 'cron', expr: current?.schedule?.expr || '0 9 * * 1-5' }
                : kind === 'webhook'
                  ? { kind: 'webhook', has_token: !!current?.schedule?.has_token }
                  : kind === 'chain'
                    ? { kind, task_id: current?.schedule?.task_id ?? null }
                    : kind === 'event'
                      ? {
                        kind: 'event',
                        event: current?.schedule?.event || 'monitor.down',
                        match: current?.schedule?.match || '',
                        cooldown_sec: current?.schedule?.cooldown_sec ?? 60,
                      }
                      : { ...(current?.schedule || DAILY_SCHEDULE), kind },
          })} />
        {current?.schedule?.kind === 'cron' && (
          <Input
            size="small"
            style={{ width: '100%', fontFamily: 'ui-monospace, Consolas, monospace' }}
            placeholder="分 时 日 月 周（例如：*/15 * * * * 或 0 9 * * 1-5）"
            value={current?.schedule?.expr || ''}
            onChange={(e) => patchCurrent({
              schedule: { kind: 'cron', expr: e.target.value },
            })}
          />
        )}
        {current?.schedule?.kind === 'webhook' && (
          <div className="auto-webhook-box" style={{ width: '100%' }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
              <span>
                {current?.schedule?.has_token ? '已配置令牌（DPAPI 加密存储）' : '尚未生成触发地址'}
              </span>
              <Button size="small" type="primary" ghost icon={<LinkOutlined />}
                loading={webhookBusy} onClick={generateWebhookUrl}>
                {current?.schedule?.has_token ? '重置地址并复制' : '生成地址并复制'}
              </Button>
            </div>
            {webhookUrl && (
              <>
                <div className="auto-webhook-url">{webhookUrl}</div>
                <div style={{ fontSize: 11, color: 'var(--text3)' }}>
                  仅展示本次；POST JSON 载荷可在节点中通过 {'{{event.json.字段}}'} 读取。
                </div>
              </>
            )}
          </div>
        )}
        {current?.schedule?.kind === 'event' && (
          <>
            <Select size="small" className="auto-sched-field"
              value={current?.schedule?.event || 'monitor.down'}
              options={EVENT_OPTIONS}
              onChange={(event) => patchCurrent({
                schedule: { ...(current?.schedule || {}), kind: 'event', event },
              })} />
            <Input size="small" className="auto-sched-field"
              placeholder="可选关键字过滤（留空全部匹配）"
              value={current?.schedule?.match || ''}
              onChange={(e) => patchCurrent({
                schedule: { ...(current?.schedule || {}), kind: 'event', match: e.target.value },
              })} />
            <InputNumber size="small" className="auto-sched-hours" min={0} max={86400}
              addonBefore="冷却" addonAfter="秒"
              value={current?.schedule?.cooldown_sec ?? 60}
              onChange={(cooldown_sec) => patchCurrent({
                schedule: { ...(current?.schedule || {}), kind: 'event', cooldown_sec: cooldown_sec ?? 60 },
              })} />
          </>
        )}
        {current?.schedule?.kind === 'chain' && (
          <Select size="small" className="auto-sched-field"
            placeholder="选择上游任务"
            value={current?.schedule?.task_id || undefined}
            options={tasks.filter((t) => t.id !== current?.id)
              .map((t) => ({ label: t.name, value: t.id }))}
            onChange={(task_id) => patchCurrent({
              schedule: { kind: 'chain', task_id },
            })} />
        )}
        {current?.schedule?.kind === 'weekly' && (
          <Select size="small" className="auto-sched-field"
            value={current?.schedule?.day ?? 0}
            options={WEEKDAYS.map((label, value) => ({ label, value }))}
            onChange={(day) => patchCurrent({
              schedule: { ...(current?.schedule || DAILY_SCHEDULE), day },
            })} />
        )}
        {current?.schedule?.kind === 'interval' ? (
          <InputNumber size="small" className="auto-sched-hours" min={1} max={72}
            addonAfter="小时"
            value={current?.schedule?.hours ?? 24}
            onChange={(hours) => patchCurrent({
              schedule: { kind: 'interval', hours: hours || 24 },
            })} />
        ) : ['chain', 'event', 'cron', 'webhook'].includes(current?.schedule?.kind) ? null : (
          <TimePicker size="small" className="auto-sched-time" format="HH:mm"
            allowClear={false}
            value={dayjs('2000-01-01T' + (current?.schedule?.time || '09:00'))}
            onChange={(v) => patchCurrent({
              schedule: { ...(current?.schedule || DAILY_SCHEDULE),
                          time: (v || dayjs('09:00', 'HH:mm')).format('HH:mm') },
            })} />
        )}
      </div>
      {current?.schedule?.kind === 'cron' && cronPreview && (
        <div className={`auto-cron-preview${cronPreview.ok ? '' : ' is-err'}`}>
          {cronPreview.ok ? (
            <>
              <div>{cronPreview.desc || '有效 Cron 表达式'}</div>
              {cronPreview.next_runs?.length > 0 && (
                <div className="auto-cron-times">
                  {cronPreview.next_runs.map((ts) => <span key={ts}>{ts}</span>)}
                </div>
              )}
            </>
          ) : (
            <div>{cronPreview.error || '无效的 Cron 表达式'}</div>
          )}
        </div>
      )}
      <div className="auto-sched-row">
        <span className="auto-sched-label">跑完提醒</span>
        <Select size="small" className="auto-sched-field"
          value={current?.deliver?.notify || 'failure'}
          options={NOTIFY_OPTIONS}
          onChange={(notify) => patchCurrent({
            deliver: { ...(current?.deliver || {}), notify },
          })} />
      </div>
      <div className="auto-sched-row">
        <span className="auto-sched-label">运行超时</span>
        <InputNumber size="small" style={{ width: 140 }} min={0} max={3600}
          addonAfter="秒"
          value={Number(current?.deliver?.timeout_sec || 0)}
          onChange={(timeout_sec) => patchCurrent({
            deliver: { ...(current?.deliver || {}), timeout_sec: timeout_sec || 0 },
          })} />
        <span className="auto-sched-hint">0 表示不限；超时将自动中止任务</span>
      </div>
      <div className="auto-sched-row">
        <span className="auto-sched-label">失败诊断</span>
        <Switch size="small"
          checked={!!current?.deliver?.ai_diagnose}
          onChange={(ai_diagnose) => patchCurrent({
            deliver: { ...(current?.deliver || {}), ai_diagnose },
          })} />
        <span className="auto-sched-hint">失败时自动调用 AI 分析根因并附进通知</span>
      </div>
      <div className="auto-sched-row">
        <span className="auto-sched-label">启用</span>
        <Switch size="small"
          checked={!!current?.enabled}
          onChange={(enabled) => patchCurrent({ enabled })} />
        {!current?.enabled ? <span className="auto-sched-hint">停用后不再自动触发</span> : null}
      </div>
      {current?.enabled && <div className="auto-sched-note">{dueLabel(current, clock)} · 应用需保持运行</div>}
    </div>
  );

  return (
    <div className="auto-work">
      <header className="auto-work-top">
        <button type="button" className="auto-work-back" title="返回任务列表"
          onClick={backToList}>
          <ArrowLeftOutlined />
        </button>
        <span className="auto-work-dot" style={{ background: dotColor }} />
        <input
          className="auto-work-name"
          value={current?.name || ''}
          placeholder="任务名称" maxLength={120} aria-label="任务名称"
          size={Math.min(24, Math.max(6, (current?.name || '').length + 1))}
          onChange={(e) => patchCurrent({ name: e.target.value })}
        />
        <span className="auto-work-meta">{lastText}</span>
        <span className="auto-work-gap" />
        <Button type="text" size="small" title="撤销画布修改 (Ctrl+Z)" aria-label="撤销" icon={<UndoOutlined />}
          disabled={!undo.current.length} onClick={() => restore()} />
        <Button type="text" size="small" title="重做 (Ctrl+Shift+Z)" aria-label="重做" icon={<RedoOutlined />}
          disabled={!redo.current.length} onClick={() => restore(true)} />
        <span className={`auto-work-save${saveState === 'error' ? ' is-err' : ''}`}
          title={saveState === 'error' ? (saveErr || '保存失败，点击重试') : undefined}
          onClick={saveState === 'error' ? () => doSaveRef.current?.() : undefined}
          role={saveState === 'error' ? 'button' : undefined}
          tabIndex={saveState === 'error' ? 0 : undefined}>
          {saveText}
        </span>
        <span className="auto-work-sep" aria-hidden="true" />
        <Popover content={schedulePopover} trigger="click" placement="bottomRight"
          arrow={false}>
          <button type="button" className="auto-work-chip"
            title="调度与提醒设置">
            <ClockCircleOutlined />
            {scheduleText(current?.schedule, tasks)}
            {!current?.enabled ? <em>已停用</em> : null}
          </button>
        </Popover>
        <Button icon={<HistoryOutlined />} disabled={!current?.id}
          onClick={() => setHistoryTask({ id: current.id, name: current.name })}>
          历史
        </Button>
        <Button icon={<CheckCircleOutlined />} aria-label="检查流程" disabled={!hasFlow} loading={checking}
          title="校验参数并试读本地数据，不执行写入和外部请求" onClick={checkFlow}>检查流程</Button>
        <Button type="primary" icon={<PlayCircleOutlined />} aria-label="立即运行" disabled={!hasFlow || activeRun?.status === 'running'}
          loading={starting} onClick={runNow}>
          立即运行
        </Button>
        <Dropdown
          trigger={['click']}
          menu={{
            items: [
              ...(current?.id ? [{ key: 'clone', icon: <CopyOutlined />, label: '克隆为新任务' }] : []),
              { key: 'export', icon: <DownloadOutlined />, label: '导出流程 JSON' },
              { type: 'divider' },
              { key: 'del', danger: true, icon: <DeleteOutlined />, label: '删除任务' },
            ],
            onClick: ({ key }) => {
              if (key === 'clone') cloneTask(current);
              else if (key === 'export') exportTaskJson();
              else if (key === 'del') confirmDeleteCurrent();
            },
          }}
        >
          <Button icon={<MoreOutlined />} title="更多操作" />
        </Dropdown>
      </header>

      <div className="auto-work-stage">
        <div className="auto-canvas-wrap">
          <AutoCanvas
            nodes={nodes}
            edges={edges}
            types={types}
            fitKey={current?.id || workId.current}
            onChange={handleGraphChange}
            onSelect={setSelectedId}
            onOpenNode={(node) => setSelectedId(node.id)}
            selectedId={selectedId}
            statusById={statusById}
            stepsById={stepsById}
            onInspectStep={() => {
              if (resultRun) setResultOpen(true);
              else if (current?.id) setHistoryTask({ id: current.id, name: current.name });
            }}
            onDraggingChange={setCanvasDragging}
            onBlankPress={() => applyFold(true)}
          />

          {/* 运行 HUD：进度 x/y + 当前节点 + 一键停止 */}
          {activeRun?.status === 'running' && (
            <div className="auto-runhud">
              <span className="auto-runhud-dot" />
              <span className="auto-runhud-text">
                正在执行 {runStats.settled}/{runStats.total}
                {runStats.running ? ` · ${runStats.running.title}` : ' · 准备中'}
              </span>
              <span className="auto-runhud-bar">
                <i style={{
                  width: `${runStats.total
                    ? Math.round(((runStats.settled) / runStats.total) * 100)
                    : 0}%`,
                }} />
              </span>
              <Button
                size="small"
                danger
                type="text"
                icon={<StopOutlined />}
                loading={stopping}
                onClick={stopActiveRun}
              >
                停止
              </Button>
            </div>
          )}

          {/* 跑完的收尾条：画布顶部运行状态位（运行中是 HUD，跑完换它），「查看结果」进弹窗 */}
          {resultRun && (
            <section className="auto-runbar">
              <Tag color={RUN_TAG[resultRun.status] || 'default'}>
                {RUN_TEXT[resultRun.status] || resultRun.status}
              </Tag>
              <span className="auto-runbar-meta">
                {triggerText(resultRun.trigger)}执行
                {' · '}{fmtAgo(resultRun.started_at)}
                {resultRun.finished_at
                  ? ` · 耗时 ${fmtDuration(resultRun.finished_at - resultRun.started_at)}`
                  : ''}
              </span>
              {resultRun.error ? (
                <span className="auto-runbar-err">{resultRun.error}</span>
              ) : null}
              {healFailed ? (
                <span className="auto-runbar-hint">
                  AI 自愈也没修好，可在检查器里调整该节点或换数据来源
                </span>
              ) : null}
              <span className="auto-runbar-gap" />
              {fixCount > 0 && (
                <Button size="small" onClick={applyRepair}>
                  固化自愈参数（{fixCount}）
                </Button>
              )}
              {resultRun.status === 'failed' && (
                <>
                  <Button
                    size="small"
                    loading={diagnoseState.busy && diagnoseState.runId === resultRun.id}
                    onClick={() => runAiDiagnose(resultRun)}
                  >
                    AI 根因诊断
                  </Button>
                  <Button size="small" onClick={() => {
                    setChatInput(('请定位这次执行失败的原因，并给出最小修复方案。' + (resultRun.error || '')).slice(0, 2000));
                    applyFold(false);
                  }}>AI 排查</Button>
                </>
              )}
              <Button size="small" type="primary" onClick={() => setResultOpen(true)}>
                查看结果
              </Button>
              <button type="button" className="auto-runbar-close"
                title="收起" onClick={() => setResultRun(null)}>
                <CloseOutlined />
              </button>
            </section>
          )}

          <ChatDock key={workId.current} {...controls} taskId={current?.id}
            sessionId={chatSessionId} messages={chatMsgs} input={chatInput} setInput={setChatInput}
            onSend={sendChat} onNew={newChat} onOpen={openChatSession}
            folded={chatFolded} onFold={toggleFold} hasFlow={hasFlow} candidate={candidate}
            onReview={() => { setProposal(candidate); setCandidate(null); }}
            onDiscard={() => setCandidate(null)} />

          {/* 节点检查器：常驻以播放 180ms 纯 GPU 滑出退场动效，拖动画布/节点期间自动隐藏 */}
          <AutoNodePanel
            node={selectedNode}
            spec={selectedSpec}
            graph={{ nodes, edges }}
            goal={current?.goal || ''}
            hidden={canvasDragging}
            sourcesMeta={sourcesMeta}
            onClose={() => setSelectedId(null)}
            onPatch={patchNode}
            onDelete={deleteSelectedNode}
          />
        </div>
      </div>

      <FlowReview proposal={proposal} types={types} enabled={current?.enabled} onApply={accept}
        onSchedule={useSchedule => setProposal(prev => ({ ...prev, useSchedule }))}
        onClose={() => setProposal(null)} onRefine={() => {
          setCandidate(proposal);
          setChatInput('');
          setProposal(null);
          applyFold(false);
        }} />
      <CheckResult result={checkResult} onClose={() => setCheckResult(null)}
        onSelect={id => { setCheckResult(null); applyFold(true); setSelectedId(id); }}
        onAssist={errors => {
          setChatInput(('请分析以下检查问题，给出最小修改方案，保留其他节点。\n' +
            errors.map(e => e.title + ' · ' + e.error).join('\n')).slice(0, 2000));
          setCheckResult(null); applyFold(false);
        }} />
      {/* 最终结果弹窗：失败时可直接「从失败处继续」（复用已算出的节点产出） */}
      <Modal
        title={(
          <div className="auto-result-head">
            <span>执行结果</span>
            {resultRun ? (
              <span className="auto-result-sub">
                #{resultRun.id} · {triggerText(resultRun.trigger)}执行
              </span>
            ) : null}
          </div>
        )}
        open={resultOpen}
        width={760}
        centered
        footer={(
          <div className="auto-modal-foot">
            <span className="auto-result-note">
              {resultRun?.finished_at
                ? `耗时 ${fmtDuration(resultRun.finished_at - resultRun.started_at)}`
                : ''}
            </span>
            <div className="auto-modal-foot-right">
              {resultRun?.status === 'failed' ? (
                <>
                  <Button
                    loading={diagnoseState.busy && diagnoseState.runId === resultRun.id}
                    onClick={() => runAiDiagnose(resultRun)}
                  >
                    AI 根因诊断
                  </Button>
                  <Button icon={<RedoOutlined />} onClick={async () => {
                    if (!current?.id || !resultRun) return;
                    try {
                      const res = await api('POST', '/api/auto/tasks/run',
                        { id: current.id, resume_run_id: resultRun.id });
                      setResultOpen(false);
                      setResultRun(null);
                      setActiveRun(null);
                      setRunId(res.run_id);
                      message.info('已从上次失败处继续');
                    } catch (err) {
                      message.error(err.message || '续跑失败');
                    }
                  }}>
                    从失败处继续
                  </Button>
                </>
              ) : null}
              <Button type="primary" onClick={() => setResultOpen(false)}>关闭</Button>
            </div>
          </div>
        )}
        onCancel={() => setResultOpen(false)}
      >
        {resultRun?.id && diagnoseState.runId === resultRun.id && (diagnoseState.busy || diagnoseState.text) && (
          <div
            style={{
              marginBottom: 12, padding: '10px 12px', borderRadius: 10,
              border: '1px solid var(--border)', background: 'var(--surface-alt, rgba(59,130,246,0.06))',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 6 }}>
              <strong style={{ fontSize: 13 }}>AI 失败根因诊断</strong>
              {diagnoseState.text && (
                <Button
                  size="small"
                  onClick={() => {
                    setChatInput(`根据 AI 根因诊断修复当前流程：\n${diagnoseState.text}`.slice(0, 2000));
                    setResultOpen(false);
                    applyFold(false);
                  }}
                >
                  带入对话修复
                </Button>
              )}
            </div>
            {diagnoseState.busy ? (
              <div style={{ fontSize: 12.5, color: 'var(--ink-muted)' }}>正在结合失败步骤与错误栈生成诊断结论…</div>
            ) : (
              <pre style={{ margin: 0, whiteSpace: 'pre-wrap', fontSize: 12.5, lineHeight: 1.55, fontFamily: 'inherit' }}>
                {diagnoseState.text}
              </pre>
            )}
          </div>
        )}
        <AutoRunView run={resultRun} onCopy={(text) => {
          navigator.clipboard?.writeText(text)
            .then(() => message.success('已复制'))
            .catch(() => message.warning('复制失败，请手动选中'));
        }} />
      </Modal>

      <AutoHistoryModal
        task={historyTask}
        open={!!historyTask}
        onClose={() => setHistoryTask(null)}
        onResumeRun={resumeFromHistory}
      />
    </div>
  );
}
