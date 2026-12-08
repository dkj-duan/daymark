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
import {
  App as AntApp, Button, Dropdown, Input, InputNumber, Modal, Popconfirm,
  Popover, Segmented, Select, Switch, Tag, TimePicker, Tooltip,
} from 'antd';
import dayjs from 'dayjs';
import {
  ArrowLeftOutlined, ArrowUpOutlined, ClockCircleOutlined, CloseOutlined,
  DeleteOutlined, DownOutlined, HistoryOutlined, MoreOutlined,
  PlayCircleOutlined, PlusOutlined, RedoOutlined, ReloadOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { fmtAgo, fmtDuration } from '../lib/util.js';
import { PageError, PageLoadingDeferred } from '../lib/ui.jsx';
import PageHead from '../components/PageHead.jsx';
import AiModelControl from '../components/AiModelControl.jsx';
import AutoCanvas from '../components/AutoCanvas.jsx';
import AiText from '../components/AiText.jsx';
import AutoNodePanel from '../components/AutoNodePanel.jsx';
import AutoHistoryModal from '../components/AutoHistoryModal.jsx';
import AutoRunView, { triggerText } from '../components/AutoRunView.jsx';

const POLL_MS = 600;
const POLL_MAX_MISSES = 3;
const CHAT_IDLE_MS = 120000;              // 编排「毫无进展」多久才算卡住
const CHAT_HARD_CAP_MS = 15 * 60 * 1000;  // 总上限：深度思考单轮实测就要 117~164 秒
const RUN_POLL_MS = 2000;
const RUN_POLL_FAIL_MAX = 3;                // 连续读不到 3 次就收尾
const RUN_POLL_MAX_MS = 30 * 60 * 1000;     // 单次执行最长等待 30 分钟
const AUTOSAVE_MS = 1200;
const EMPTY_GRAPH = { nodes: [], edges: [] };
const WEEKDAYS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
const DAILY_SCHEDULE = { kind: 'daily', time: '09:00' };

const RUN_TAG = { ok: 'success', failed: 'error', running: 'processing', skipped: 'default' };
const RUN_TEXT = { ok: '成功', failed: '失败', running: '执行中', skipped: '已跳过' };
const NODE_TAG = { ok: 'success', failed: 'error', running: 'processing', skipped: 'default' };
// 跑完提醒（deliver.notify）：定时任务无人值守，成败得能推得到人
const NOTIFY_OPTIONS = [
  { value: 'failure', label: '失败时提醒' },
  { value: 'always', label: '每次都提醒' },
  { value: 'never', label: '不提醒' },
];
const STATUS_DOT = {
  ok: 'var(--green)',
  failed: 'var(--red)',
  skipped: 'var(--text3)',
};

function scheduleText(schedule, tasks) {
  const kind = schedule?.kind || 'daily';
  if (kind === 'chain') {
    const ref = (tasks || []).find((t) => t.id === schedule?.task_id);
    return `接在「${ref?.name || `#${schedule?.task_id ?? '?'}`}」之后`;
  }
  if (kind === 'interval') return `每 ${schedule?.hours ?? 24} 小时`;
  const time = schedule?.time || '09:00';
  if (kind === 'weekly') return `每周${WEEKDAYS[schedule?.day ?? 0]} ${time}`;
  return `每天 ${time}`;
}

/** 今天这个时刻已经过去、而本周期还没跑过 → 今天不会再有定时执行。
 *  「新建任务不参与补跑」后这是正常状态（等明天/下周），但用户会以为
 *  「保存了怎么还没跑」，所以要在调度气泡里点明。（口径与
 *  `vigil/scheduler._missed_today` + `last_run >= due_ms` 一致。） */
function todayDuePassed(task) {
  const schedule = task?.schedule || {};
  const kind = schedule.kind || 'daily';
  if (kind !== 'daily' && kind !== 'weekly') return false;
  if (kind === 'weekly' && Number(schedule.day ?? 0) !== (new Date().getDay() + 6) % 7) {
    return false;                       // 今天不是它的星期几
  }
  const [hh, mm] = String(schedule.time || '09:00').split(':').map((n) => parseInt(n, 10));
  const due = new Date();
  due.setHours(hh || 0, mm || 0, 0, 0);
  if (Date.now() < due.getTime()) return false;
  const last = Number(task?.lastRun || 0);
  return !(last && last >= due.getTime());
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

  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');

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
  const [chatDraft, setChatDraft] = useState('');   // 模型本轮正在说的（流式草稿）
  const [chatSessionId, setChatSessionId] = useState(null); // 落库会话 id
  const chatSessionTaskRef = useRef(null);  // 当前会话归属的任务（跨任务别串线）
  const [chatThink, setChatThink] = useState('');   // 模型思考过程（流式展示）
  const [thinkOpen, setThinkOpen] = useState(false);
  const [chatFolded, setChatFolded] = useState(
    () => localStorage.getItem('vigil_auto_chat_fold') === '1');
  /** 折叠状态要落库（下次进详情跟随上次的选择），所以只有一个写入口。 */
  const applyFold = useCallback((next) => {
    setChatFolded(next);
    try { localStorage.setItem('vigil_auto_chat_fold', next ? '1' : '0'); } catch { /* ignore */ }
  }, []);
  const toggleFold = useCallback(() => applyFold(!chatFolded), [applyFold, chatFolded]);
  const [chatInput, setChatInput] = useState('');
  const [chatBusy, setChatBusy] = useState(false);
  const chatRef = useRef(null);

  const [activeRun, setActiveRun] = useState(null);   // 进行中/最近一次：驱动画布状态点
  const [runId, setRunId] = useState(null);
  const [starting, setStarting] = useState(false);
  const [canvasDragging, setCanvasDragging] = useState(false);  // 拖动期间隐藏检查器
  const [resultRun, setResultRun] = useState(null);   // 跑完的那次：runbar/结果弹窗
  const [resultOpen, setResultOpen] = useState(false);
  const [historyTask, setHistoryTask] = useState(null);  // 历史弹窗对应的任务

  const applyTask = useCallback((task) => {
    changeVerRef.current += 1;
    setCurrent({
      id: task.id || null,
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
  }, []);

  const loadAll = useCallback(async (keepId) => {
    setLoading(true);
    setLoadError('');
    try {
      const [taskRes, typeRes] = await Promise.all([
        api('GET', '/api/auto/tasks'),
        api('GET', '/api/auto/node_types').catch(() => ({ types: [] })),
      ]);
      setTypes(typeRes.types || []);
      const list = taskRes.tasks || [];
      setTasks(list);
      if (keepId) {
        const pick = list.find((t) => t.id === keepId);
        if (pick) applyTask(pick);
      }
    } catch (err) {
      setLoadError(err.message || '加载失败');
    } finally {
      setLoading(false);
    }
  }, [applyTask]);

  useEffect(() => { loadAll(); }, [loadAll]);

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

  const handleGraphChange = useCallback((nextNodes, nextEdges) => {
    setNodes(nextNodes);
    setEdges(nextEdges);
    changeVerRef.current += 1;
    setDirty(true);
    setSaveState('dirty');
  }, []);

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
    setSaveState('saving');
    try {
      const res = await api('POST', '/api/auto/tasks/save', {
        id: current.id || undefined,
        name,
        goal: current.goal || '',
        graph: { nodes, edges },
        schedule: current.schedule,
        // 只回传 notify：headers 等敏感字段不在前端，留空=保持原值（服务端合并）
        deliver: { notify: current?.deliver?.notify || 'failure' },
        enabled: current.enabled,
      });
      api('GET', '/api/auto/tasks').then((t) => setTasks(t.tasks || [])).catch(() => {});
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
  }, [current, nodes, edges, message]);
  doSaveRef.current = doSave;

  // 改动后防抖自动保存；没名字的草稿先不存（起名即存）
  useEffect(() => {
    if (!dirty) return undefined;
    if (!(current?.name || '').trim()) return undefined;
    const timer = window.setTimeout(() => { doSaveRef.current?.(true); }, AUTOSAVE_MS);
    return () => window.clearTimeout(timer);
  }, [dirty, nodes, edges, current]);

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
    setView('browse');
    setSelectedId(null);
    setRunId(null);
    setActiveRun(null);
    setResultRun(null);
    setResultOpen(false);
    loadAll();
  }, [loadAll, clearLinkedHash]);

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

  const startDraft = useCallback(() => {
    setCurrent({ id: null, name: '', goal: '', schedule: DAILY_SCHEDULE,
                 deliver: { notify: 'failure' }, enabled: true,
                 lastStatus: '', lastRun: 0 });
    setNodes([]);
    setEdges([]);
    setDirty(false);
    setSaveState('dirty');
    changeVerRef.current += 1;
    setSelectedId(null);
    setRunId(null);
    setActiveRun(null);
    setResultRun(null);
    setResultOpen(false);
    setChatMsgs([]);
    setChatInput('');
    setView('detail');
  }, []);

  const backToList = useCallback(async () => {
    if (dirty) {
      if ((current?.name || '').trim()) {
        const task = await flushSave();
        if (!task) return;                       // 保存失败：留在工作台，状态字已标红
      } else if (!(await askConfirm('这个草稿还没起名字，返回会丢弃已写的内容，继续？'))) {
        return;
      }
    }
    leaveDetail();
  }, [dirty, current, flushSave, askConfirm, leaveDetail]);

  // Esc 分层返回：先收检查器，再返回任务列表。
  // 弹窗/气泡/下拉打开时 Esc 归 antd；正在输入（输入框/文本域）时不触发。
  useEffect(() => {
    if (view !== 'detail') return undefined;
    function onKey(event) {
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
  }, [view, selectedId, backToList]);

  // ---------- AI 对话式编排 ----------

  /** 会话滚动到底（新消息/流式草稿/输入中跟读）。
   *  只在「本来就贴着底」时跟——用户往上翻看旧对话时，流式每 400ms 一次的
   *  草稿更新会把他一次次拽回底部；离底后给一枚「回到最新」自己决定何时下去。 */
  const chatStickRef = useRef(true);
  const [chatAtBottom, setChatAtBottom] = useState(true);
  const [chatAway, setChatAway] = useState(0);
  const chatSeenRef = useRef(0);
  const onChatScroll = useCallback(() => {
    const el = chatRef.current;
    if (!el) return;
    const near = el.scrollHeight - el.scrollTop - el.clientHeight < 48;
    chatStickRef.current = near;
    setChatAtBottom(near);
  }, []);
  useEffect(() => {
    const el = chatRef.current;
    if (el && chatStickRef.current) el.scrollTop = el.scrollHeight;
  }, [chatMsgs, chatBusy, chatDraft]);
  // 计数只统计「离开底部之后」的真新增：别把首屏载入的历史算成「N 条新消息」
  useEffect(() => {
    const cur = chatMsgs.length;
    const prev = chatSeenRef.current;
    chatSeenRef.current = cur;
    if (chatAtBottom) { setChatAway(0); return; }
    if (cur > prev) setChatAway((n) => n + (cur - prev));
  }, [chatMsgs.length, chatAtBottom]);
  const jumpToLatest = useCallback(() => {
    chatStickRef.current = true;
    setChatAtBottom(true);
    setChatAway(0);
    const el = chatRef.current;
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
  }, []);

  // 会话历史落库：进详情 / 切任务时载入该任务最近的编排会话。
  // 「刚保存出 task_id、会话还没挂上」的窗口期不拉取（保留内存里的，
  // 下一条消息会把归属补上）；没有会话就等首次发言再建。
  const chatLoadedRef = useRef(null);
  useEffect(() => {
    const tid = current?.id || null;
    if (chatLoadedRef.current === tid) return;
    chatLoadedRef.current = tid;
    if (!tid) { setChatSessionId(null); setChatMsgs([]); return; }
    let alive = true;
    api('GET', `/api/auto/chat?task_id=${tid}`).then((d) => {
      if (!alive || !d.session) return;
      setChatSessionId(d.session.id);
      chatSessionTaskRef.current = tid;
      setChatMsgs((d.messages || []).map((m) => ({
        role: m.role, content: m.content,
        applied: !!m.applied, isErr: !!m.is_err,
      })));
    }).catch(() => { /* 载不进来就先用内存那份，别挡住画布 */ });
    return () => { alive = false; };
  }, [current?.id]);

  const sendChat = useCallback(async (raw) => {
    // 允许直接传文本（「开始执行」快捷键）；事件对象/无参时用输入框内容
    const text = (typeof raw === 'string' ? raw : chatInput).trim();
    if (!text || chatBusy) return;
    const history = [...chatMsgs, { role: 'user', content: text }];
    const firstMsg = chatMsgs.length === 0;
    setChatMsgs(history);
    setChatInput('');
    setChatBusy(true);
    chatStickRef.current = true;   // 自己发的消息一定要看到，之后才按贴底状态决定跟不跟
    setChatAtBottom(true);
    setChatAway(0);
    const started = Date.now();
    try {
      // 首句话即任务目标（节点级「AI 帮你写」要拿它当上下文）
      if (firstMsg) patchCurrent({ goal: text });
      const start = await api('POST', '/api/auto/flow-chat', {
        messages: history,
        name: current?.name || '',
        base_graph: nodes.length ? { nodes, edges } : undefined,
        // 会话归属：只有「当前任务 == 会话归属的任务」才带 session_id，
        // 否则让后端按 task_id 另开/复用——别把 A 任务的对话接到 B 任务上
        session_id: chatSessionTaskRef.current === (current?.id ?? null)
          ? (chatSessionId || undefined) : undefined,
        task_id: current?.id || undefined,
      });
      setChatSessionId(start.session_id || null);
      chatSessionTaskRef.current = current?.id ?? null;
      const jobId = start.job_id;
      let misses = 0;
      let beatKey = '';
      let lastBeat = started;
      for (;;) {
        await sleep(POLL_MS);
        let st;
        try {
          st = await api('GET', `/api/auto/compile/status?job_id=${encodeURIComponent(jobId)}`);
          misses = 0;
        } catch (err) {
          misses += 1;
          if (misses >= POLL_MAX_MISSES) {
            setChatMsgs((prev) => [...prev, {
              role: 'assistant', isErr: true,
              content: `${err.message || '进度查询失败'}（编排可能仍在后台进行，稍后可重试）`,
            }]);
            return;
          }
          continue;
        }
        // 深度思考一轮实测 117~164 秒、整段对话可到 4 分钟以上：按「有没有新进展」
        // 判卡死，不按固定总时长——草稿/阶段/轮次任一变化都算还在动
        const beat = `${st.state}|${st.turn}|${(st.draft || '').length}|${st.reasoning_chars || 0}`;
        if (beat !== beatKey) {
          beatKey = beat;
          lastBeat = Date.now();
        }
        if (st.draft) setChatDraft(st.draft);
        setChatThink(st.reasoning || '');
        if (st.status === 'done') {
          setChatDraft('');
          setChatThink('');
          const applied = !!(st.graph && Array.isArray(st.graph.nodes)
                             && st.graph.nodes.length);
          setChatMsgs((prev) => [...prev, {
            role: 'assistant', content: st.reply || '已处理。', applied,
          }]);
          if (applied) {
            setNodes(st.graph.nodes || []);
            setEdges(st.graph.edges || []);
            setSelectedId(null);
            setDirty(true);
            setSaveState('dirty');
            message.success('流程已更新并通过试跑校验');
          }
          return;
        }
        if (st.status === 'error') {
          setChatDraft('');
          setChatThink('');
          setChatMsgs((prev) => [...prev, {
            role: 'assistant', isErr: true,
            content: st.error || '编排失败，请换个说法再试',
          }]);
          return;
        }
        if (Date.now() - lastBeat > CHAT_IDLE_MS || Date.now() - started > CHAT_HARD_CAP_MS) {
          setChatDraft('');
          setChatThink('');
          setChatMsgs((prev) => [...prev, {
            role: 'assistant', isErr: true,
            content: '编排长时间没有新进展，已停止等待（后台可能仍在跑，可稍后重试或换个说法）',
          }]);
          return;
        }
      }
    } catch (err) {
      setChatMsgs((prev) => [...prev, {
        role: 'assistant', isErr: true, content: err.message || '编排失败',
      }]);
    } finally {
      setChatBusy(false);
      setChatDraft('');
      setChatThink('');
    }
  }, [chatInput, chatBusy, chatMsgs, chatSessionId, current?.id, current?.name,
      nodes, edges, patchCurrent, message]);

  /** 「开始执行」快捷键：等价于说执行指令——模型必须交图并过试跑。 */
  const startExecute = useCallback(() => {
    sendChat('开始执行，按我们刚才讨论确认的方案提交完整流程图；'
             + '还没确认的细节用合理默认值补全，把待确认点写进 notes。');
  }, [sendChat]);

  /** 开一段新会话：旧的留在库里可回看，画布与输入立即清爽。 */
  const newChat = useCallback(async () => {
    try {
      const d = await api('POST', '/api/auto/chat/new',
                          { task_id: current?.id || undefined });
      setChatSessionId(d.session_id || null);
      chatSessionTaskRef.current = current?.id ?? null;
      chatLoadedRef.current = current?.id ?? null;
      setChatMsgs([]);
    } catch (err) {
      message.error(err.message || '新对话创建失败');
    }
  }, [current?.id, message]);

  /* 历史会话回看：「新对话」开新段后，旧段全靠这个列表找回（没有入口时
     旧会话等于丢了——2026-10 真实反馈「会话历史怎么看不到了」）。
     列表在弹层打开时才拉，切到某段即整段载入。 */
  const [histOpen, setHistOpen] = useState(false);
  const [chatSessions, setChatSessions] = useState(null);
  const loadChatSessions = useCallback(async () => {
    if (!current?.id) return;
    try {
      const d = await api('GET', `/api/auto/chats?task_id=${current.id}`);
      setChatSessions(d.sessions || []);
    } catch { setChatSessions([]); }
  }, [current?.id]);
  const openChatSession = useCallback(async (sid) => {
    try {
      const d = await api('GET',
        `/api/auto/chat?task_id=${current?.id}&session_id=${sid}`);
      if (!d.session) return;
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
      if (!task?.id) { message.warning('先给任务起个名字'); return; }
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

  const patchNode = useCallback((patch) => {
    setNodes((prev) => prev.map((n) => (
      n.id === selectedId ? { ...n, ...patch } : n)));
    changeVerRef.current += 1;
    setDirty(true);
    setSaveState('dirty');
  }, [selectedId]);

  const deleteSelectedNode = useCallback(() => {
    setNodes((prev) => prev.filter((n) => n.id !== selectedId));
    setEdges((prev) => prev.filter((e) => e.from !== selectedId && e.to !== selectedId));
    setSelectedId(null);
    changeVerRef.current += 1;
    setDirty(true);
    setSaveState('dirty');
  }, [selectedId]);

  if (loading) return <PageLoadingDeferred minHeight={280} />;
  if (loadError) return <PageError description={loadError} onRetry={() => loadAll()} />;

  // ==================== 列表页 ====================
  if (view === 'browse') {
    const enabledCount = tasks.filter((t) => t.enabled).length;
    return (
      <div className="auto-screen auto-browse">
        <PageHead
          icon={<ThunderboltOutlined />}
          title="自动化任务"
          sub="一句话编排 · 定时执行 · 逐节点留痕"
          acts={(
            <>
              <Tooltip title="刷新">
                <Button icon={<ReloadOutlined />} onClick={() => loadAll()} />
              </Tooltip>
              <Button type="primary" icon={<PlusOutlined />} onClick={startDraft}>
                新建任务
              </Button>
            </>
          )}
          stats={(
            <span>{tasks.length} 个任务 · {enabledCount} 个启用</span>
          )}
        />

        {!tasks.length ? (
          <div className="auto-browse-empty">
            <div className="auto-browse-empty-title">还没有自动化任务</div>
            <div className="auto-browse-empty-sub">
              用一句话描述你想要什么，AI 编译成节点图，之后每天按时替你跑
            </div>
            <Button type="primary" icon={<PlusOutlined />}
              onClick={startDraft}>新建第一个任务</Button>
          </div>
        ) : (
          <div className="auto-grid">
            {tasks.map((task) => (
              <div
                key={task.id}
                className="auto-card"
                role="button"
                tabIndex={0}
                onClick={() => openTask(task)}
                onKeyDown={(e) => { if (e.key === 'Enter') openTask(task); }}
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

                {task.goal ? <div className="auto-card-goal">{task.goal}</div> : null}

                {task.stats?.runs ? (
                  <div className="auto-card-stats">
                    <b className={task.stats.ok_rate >= 80 ? 'is-ok' : 'is-warn'}>
                      {task.stats.ok_rate}%</b> 成功率
                    {task.stats.avg_ms
                      ? <span> · 均 {fmtDuration(task.stats.avg_ms)}</span> : null}
                    {task.stats.repairs
                      ? <span> · 自愈 {task.stats.repairs} 次</span> : null}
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
                  <span className="auto-card-hist"
                    role="button"
                    tabIndex={-1}
                    title="查看执行历史"
                    onClick={(e) => { e.stopPropagation(); setHistoryTask(task); }}
                    onKeyDown={(e) => e.stopPropagation()}
                  >
                    <HistoryOutlined /> 历史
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
              </div>
            ))}
          </div>
        )}

        <AutoHistoryModal
          task={historyTask}
          open={!!historyTask}
          onClose={() => setHistoryTask(null)}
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
            { label: '每周', value: 'weekly' },
            { label: '间隔', value: 'interval' },
            { label: '链式', value: 'chain' }]}
          onChange={(kind) => patchCurrent({
            schedule: kind === 'interval'
              ? { kind, hours: current?.schedule?.hours ?? 24 }
              : kind === 'chain'
                ? { kind, task_id: current?.schedule?.task_id ?? null }
                : { ...(current?.schedule || DAILY_SCHEDULE), kind },
          })} />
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
        ) : (
          /* 时刻用选择器，别让人手敲「09:00」——手写框能存进任何字符串，
             还得靠后端 _valid_schedule 兜底报错 */
          <TimePicker size="small" className="auto-sched-time" format="HH:mm"
            allowClear={false}
            value={dayjs(current?.schedule?.time || '09:00', 'HH:mm')}
            onChange={(v) => patchCurrent({
              schedule: { ...(current?.schedule || DAILY_SCHEDULE),
                          time: (v || dayjs('09:00', 'HH:mm')).format('HH:mm') },
            })} />
        )}
      </div>
      <div className="auto-sched-row">
        <span className="auto-sched-label">跑完提醒</span>
        <Select size="small" className="auto-sched-field"
          value={current?.deliver?.notify || 'failure'}
          options={NOTIFY_OPTIONS}
          onChange={(notify) => patchCurrent({
            deliver: { ...(current?.deliver || {}), notify },
          })} />
        <span className="auto-sched-hint">走「设置 → 通知渠道」的弹窗/Toast/Webhook/邮件</span>
      </div>
      <div className="auto-sched-row">
        <span className="auto-sched-label">启用</span>
        <Switch size="small"
          checked={!!current?.enabled}
          onChange={(enabled) => patchCurrent({ enabled })} />
        {!current?.enabled ? <span className="auto-sched-hint">停用后不再定时执行</span> : null}
      </div>
      {current?.enabled && todayDuePassed(current) ? (
        <div className="auto-sched-note">
          今天 {current?.schedule?.time || '09:00'} 已经过了，这次不补跑——首次自动执行
          在明天这个时刻（想立刻验证就点「立即运行」）
        </div>
      ) : null}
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
          placeholder="任务名称"
          size={Math.min(24, Math.max(6, (current?.name || '').length + 1))}
          onChange={(e) => patchCurrent({ name: e.target.value })}
        />
        <span className="auto-work-meta">{lastText}</span>
        <span className="auto-work-gap" />
        <AiModelControl scene="auto" />
        <span className={`auto-work-save${saveState === 'error' ? ' is-err' : ''}`}
          title={saveState === 'error' ? (saveErr || '保存失败，点击重试') : undefined}
          onClick={saveState === 'error' ? () => doSaveRef.current?.() : undefined}
          role={saveState === 'error' ? 'button' : undefined}
          tabIndex={saveState === 'error' ? 0 : undefined}>
          {saveText}
        </span>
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
        <Button type="primary" icon={<PlayCircleOutlined />}
          loading={starting} onClick={runNow}>
          立即运行
        </Button>
        <Dropdown
          trigger={['click']}
          menu={{
            items: [{
              key: 'del', danger: true, icon: <DeleteOutlined />, label: '删除任务',
            }],
            onClick: ({ key }) => { if (key === 'del') confirmDeleteCurrent(); },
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
            onChange={handleGraphChange}
            onSelect={setSelectedId}
            onOpenNode={(node) => setSelectedId(node.id)}
            selectedId={selectedId}
            statusById={statusById}
            onDraggingChange={setCanvasDragging}
            onBlankPress={() => applyFold(true)}
          />

          {/* 运行 HUD：进度 x/y + 当前节点，一只眼就能看出跑到哪了 */}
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
              <Button size="small" type="primary" onClick={() => setResultOpen(true)}>
                查看结果
              </Button>
              <button type="button" className="auto-runbar-close"
                title="收起" onClick={() => setResultRun(null)}>
                <CloseOutlined />
              </button>
            </section>
          )}

          {/* AI 对话式编排：面板与折叠胶囊**同时挂载**，靠 .is-folded 切显隐——
              开合才有来有回的过渡动画，输入草稿也不会随折叠被重建。
              会话落库（切页/重启不丢）；思考过程流式可展开；点画布空白处自动收起。 */}
          <div className={`auto-dock${chatFolded ? ' is-folded' : ''}`}>
            <div className="auto-aibar">
              <div className="auto-aibar-head">
                <span className="auto-aibar-badge"><ThunderboltOutlined /></span>
                <span className="auto-aibar-title">AI 编排</span>
                {chatMsgs.length > 0 && (
                  <span className="auto-aibar-count">{chatMsgs.length} 条对话</span>
                )}
                <span className="auto-aibar-spacer" />
                {current?.id && (
                  <Popover key={`hist-${current.id}`} open={histOpen}
                    onOpenChange={(o) => { setHistOpen(o); if (o) loadChatSessions(); }}
                    trigger="click" placement="topRight"
                    content={
                      <div className="auto-chat-hist">
                        {chatSessions === null && (
                          <div className="auto-chat-hist-empty">加载中…</div>
                        )}
                        {chatSessions?.length === 0 && (
                          <div className="auto-chat-hist-empty">还没有历史会话</div>
                        )}
                        {(chatSessions || []).map((s) => (
                          <button type="button" key={s.id}
                            className={`auto-chat-hist-item${s.id === chatSessionId ? ' on' : ''}`}
                            onClick={() => { setHistOpen(false); openChatSession(s.id); }}>
                            <span className="auto-chat-hist-when">{fmtAgo(s.updated_at)}</span>
                            <span className="auto-chat-hist-n">{s.msg_count} 条</span>
                            <span className="auto-chat-hist-ex">{s.excerpt || '（空会话）'}</span>
                          </button>
                        ))}
                      </div>
                    }>
                    <Button type="text" size="small" icon={<HistoryOutlined />}
                            title="回看这个任务的历史编排会话">
                      历史
                    </Button>
                  </Popover>
                )}
                {chatMsgs.length > 0 && (
                  <Button type="text" size="small" onClick={newChat}
                          title="开一段新会话（旧的可在「历史」里回看）">
                    新对话
                  </Button>
                )}
                <Button type="text" size="small" className="auto-aibar-fold"
                        icon={<DownOutlined />} onClick={toggleFold}
                        title="收起成底部胶囊（对话自动保存）" />
              </div>

              {(chatMsgs.length > 0 || chatBusy) && (
                <div className="auto-chat" ref={chatRef} onScroll={onChatScroll}>
                  {chatMsgs.map((m, index) => (
                    <div key={index}
                      className={`auto-chat-msg ${m.role}${m.isErr ? ' is-err' : ''}`}>
                      {m.role === 'assistant' && (
                        <span className="auto-chat-ava"><ThunderboltOutlined /></span>
                      )}
                      {m.role === 'assistant' ? (
                        // AI 回复走全站共用 Markdown 渲染（**加粗**/列表/代码不再裸露）；
                        // 错误也装同一只气泡，只是红字——别出现第二种气泡
                        <span className="auto-chat-bubble">
                          {m.isErr ? m.content : (
                            <>
                              <AiText text={m.content} />
                              {m.applied ? (
                                <em className="auto-chat-tag">已更新画布 · 试跑通过</em>
                              ) : null}
                            </>
                          )}
                        </span>
                      ) : (
                        <span>{m.content}</span>
                      )}
                    </div>
                  ))}
                  {chatBusy && (
                    <div className="auto-chat-msg assistant pending">
                      <span className="auto-chat-ava"><ThunderboltOutlined /></span>
                      <span className="auto-chat-bubble">
                        {chatThink ? (
                          // 思考过程流式展示（默认折叠，点开看灰字原文）
                          <div className="auto-chat-think">
                            <button type="button" className="auto-chat-think-btn"
                                    onClick={() => setThinkOpen((v) => !v)}>
                              深度思考 · {chatThink.length} 字 {thinkOpen ? '▾' : '▸'}
                            </button>
                            {thinkOpen && (
                              <div className="auto-chat-think-body">{chatThink}</div>
                            )}
                          </div>
                        ) : null}
                        {chatDraft ? (
                          // 流式草稿：模型边想边说的正文实时打字
                          <AiText text={chatDraft} streaming />
                        ) : (
                          <span className="auto-chat-typing">
                            正在看图和讨论方案<i /><i /><i />
                          </span>
                        )}
                      </span>
                    </div>
                  )}
                  {!chatAtBottom && (
                    <button type="button" className="auto-chat-jump"
                            onClick={jumpToLatest} title="跳到最新一条">
                      <DownOutlined />
                      {chatAway > 0 ? `${chatAway} 条新消息 · 回到最新` : '回到最新'}
                    </button>
                  )}
                </div>
              )}

              <div className="auto-aibar-input">
                <Input.TextArea
                  value={chatInput}
                  placeholder={hasFlow
                    ? '先聊方案：说想怎么改，确认后再点「开始执行」'
                    : '描述你想要的流程：先和我对齐方案，确认后我一生成就把图画出来'}
                  autoSize={{ minRows: 1, maxRows: 5 }}
                  onChange={(e) => setChatInput(e.target.value)}
                  onPressEnter={(e) => {
                    if (!e.shiftKey) { e.preventDefault(); sendChat(); }
                  }}
                  disabled={chatBusy}
                />
              </div>
              <div className="auto-aibar-foot">
                <Button size="small" icon={<ThunderboltOutlined />} disabled={chatBusy}
                        onClick={startExecute}
                        title="让 AI 立即按讨论好的方案提交完整流程图（自动试跑）">
                  开始执行
                </Button>
                <span className="auto-aibar-tip">
                  Enter 发送 · Shift+Enter 换行 · 对话自动保存
                </span>
                <Button className="auto-aibar-send" shape="circle" type="primary"
                        icon={<ArrowUpOutlined />} loading={chatBusy}
                        disabled={!chatInput.trim()}
                        onClick={sendChat} title="发送（Enter）" />
              </div>
            </div>

            <button type="button" className="auto-aibar-collapsed" onClick={toggleFold}
                    title={chatBusy ? '正在编排…' : '展开 AI 编排对话'}>
              <ThunderboltOutlined className="auto-aibar-ico" />
              AI 编排{chatBusy ? ' · 正在编排'
                : (chatMsgs.length ? ` · ${chatMsgs.length} 条对话` : '')}
              {chatBusy && <i className="auto-aibar-dot" />}
            </button>
          </div>

          {/* 节点检查器：唯一编辑入口，选中即开、点空白处即关；
              悬浮在画布右缘，拖动画布/节点期间自动隐藏 */}
          {selectedNode && selectedSpec && (
            <AutoNodePanel
              node={selectedNode}
              spec={selectedSpec}
              graph={{ nodes, edges }}
              goal={current?.goal || ''}
              hidden={canvasDragging}
              onClose={() => setSelectedId(null)}
              onPatch={patchNode}
              onDelete={deleteSelectedNode}
            />
          )}
        </div>
      </div>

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
              ) : null}
              <Button type="primary" onClick={() => setResultOpen(false)}>关闭</Button>
            </div>
          </div>
        )}
        onCancel={() => setResultOpen(false)}
      >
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
      />
    </div>
  );
}
