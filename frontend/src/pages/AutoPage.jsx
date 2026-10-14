/* 自动化任务——两级页面：
 *
 *   列表页（#/auto）     任务卡片：状态 / 调度 / 需求摘要，可启停、可删除；
 *                       点卡片进详情，「新建任务」开草稿也进详情。
 *   详情页              一句话编译（后台 job + 分步进度）→ 画布改节点 →
 *                       保存 → 定时执行 → 记录抽屉看留痕；顶部「返回」回列表。
 *
 * 节点编辑**只走弹窗**（AutoNodeModal，点一下节点卡即开，拖动 >4px 判为移动
 * 不触发）——右侧检查器那套「几个输入框」已删，别再引入第二套编辑入口。
 *
 * 画布交互在 components/AutoCanvas.jsx；样式全在 auto.css（设计令牌）。
 * AI 编译轮询连挂 3 次就收尾报错，绝不静默卡在「生成中」。
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Button, Input, Modal, Popconfirm, Segmented, Select,
  Spin, Switch, Tag, Tooltip,
} from 'antd';
import {
  ArrowLeftOutlined, CheckOutlined, CloseOutlined, DeleteOutlined,
  HistoryOutlined, PlusOutlined, RedoOutlined, ReloadOutlined, SaveOutlined,
  ThunderboltOutlined, PlayCircleOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { fmtAgo, fmtDuration } from '../lib/util.js';
import { PageError, PageLoadingDeferred } from '../lib/ui.jsx';
import PageHead from '../components/PageHead.jsx';
import AutoCanvas from '../components/AutoCanvas.jsx';
import AutoNodeModal from '../components/AutoNodeModal.jsx';
import AutoHistoryModal from '../components/AutoHistoryModal.jsx';
import AutoRunView, { triggerText } from '../components/AutoRunView.jsx';

const POLL_MS = 600;
const POLL_MAX_MISSES = 3;
const COMPILE_TIMEOUT_MS = 180000;
const RUN_POLL_MS = 2000;
const EMPTY_GRAPH = { nodes: [], edges: [] };
const WEEKDAYS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
const DAILY_SCHEDULE = { kind: 'daily', time: '09:00' };

const RUN_TAG = { ok: 'success', failed: 'error', running: 'processing' };
const RUN_TEXT = { ok: '成功', failed: '失败', running: '执行中' };
const NODE_TAG = { ok: 'success', failed: 'error', running: 'processing' };
// 跑完提醒（deliver.notify）：定时任务无人值守，成败得能推得到人
const NOTIFY_OPTIONS = [
  { value: 'failure', label: '失败时提醒' },
  { value: 'always', label: '每次都提醒' },
  { value: 'never', label: '不提醒' },
];
const PSTEP_MARK = {
  ok: <CheckOutlined />,
  failed: <CloseOutlined />,
};

function scheduleText(schedule) {
  const kind = schedule?.kind || 'daily';
  const time = schedule?.time || '09:00';
  if (kind === 'weekly') return `每周${WEEKDAYS[schedule?.day ?? 0]} ${time}`;
  return `每天 ${time}`;
}

const sleep = (ms) => new Promise((resolve) => { window.setTimeout(resolve, ms); });

export default function AutoPage() {
  const { message, modal, notification } = AntApp.useApp();

  const [view, setView] = useState('browse');       // browse 列表 / detail 详情
  const [types, setTypes] = useState([]);
  const [tasks, setTasks] = useState([]);
  const [current, setCurrent] = useState(null);
  const [nodes, setNodes] = useState([]);
  const [edges, setEdges] = useState([]);
  const [dirty, setDirty] = useState(false);
  const [notes, setNotes] = useState('');
  const [selectedId, setSelectedId] = useState(null);  // 画布高亮
  const [editingId, setEditingId] = useState(null);    // 节点编辑弹窗

  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [saving, setSaving] = useState(false);

  // AI 生成（编译 job）
  const [compiling, setCompiling] = useState(false);
  const [compileSteps, setCompileSteps] = useState([]);
  const [compileError, setCompileError] = useState('');
  const [compileElapsed, setCompileElapsed] = useState(0);
  const compileStartRef = useRef(0);

  const [activeRun, setActiveRun] = useState(null);   // 进行中/最近一次：驱动画布状态点
  const [runId, setRunId] = useState(null);
  const [resultRun, setResultRun] = useState(null);   // 跑完的那次：查看结果
  const [resultOpen, setResultOpen] = useState(false);
  const [historyTask, setHistoryTask] = useState(null);  // 历史弹窗对应的任务
  const notifyKeyRef = useRef('');

  const applyTask = useCallback((task) => {
    setCurrent({
      id: task.id,
      name: task.name || '',
      goal: task.goal || '',
      schedule: task.schedule && task.schedule.kind ? task.schedule : DAILY_SCHEDULE,
      deliver: task.deliver && typeof task.deliver === 'object' ? task.deliver : {},
      enabled: !!task.enabled,
    });
    const graph = task.graph && Array.isArray(task.graph.nodes) ? task.graph : EMPTY_GRAPH;
    setNodes(graph.nodes || []);
    setEdges(graph.edges || []);
    setDirty(false);
    setSelectedId(null);
    setEditingId(null);
    setNotes('');
    setCompileSteps([]);
    setCompileError('');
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

  // 编译耗时跳秒（进度面板右侧的「已用时」）
  useEffect(() => {
    if (!compiling) return undefined;
    const timer = window.setInterval(() => {
      setCompileElapsed(Date.now() - compileStartRef.current);
    }, 500);
    return () => window.clearInterval(timer);
  }, [compiling]);

  // 运行中轮询：驱动画布状态点（完成/推进动画）；同时用**固定 key 的通知卡**
  // 就地更新每一步进度（每完成一步提醒一次），跑完变成结果卡带「查看结果」。
  useEffect(() => {
    if (!runId) return undefined;
    const nKey = `auto-run-${runId}`;
    notifyKeyRef.current = nKey;
    let stopped = false;
    let timer = null;
    async function tick() {
      try {
        const res = await api('GET', `/api/auto/runs/${runId}`);
        if (stopped) return;
        setActiveRun(res.run);
        const steps = res.run.steps || [];
        const finished = steps.filter((s) => s.status !== 'running');
        const running = steps.find((s) => s.status === 'running');
        const lastDone = [...finished].reverse().find((s) => s.node_id);
        if (res.run.status === 'running') {
          notification.open({
            key: nKey,
            message: `自动化运行中 · 已完成 ${finished.length} 步`,
            description: running
              ? `${lastDone ? `刚完成：${lastDone.title}　` : ''}正在执行：${running.title}`
              : '准备中…',
            duration: 0,
            placement: 'topRight',
          });
          timer = window.setTimeout(tick, RUN_POLL_MS);
        } else {
          const ok = res.run.status === 'ok';
          const secs = res.run.finished_at
            ? Math.max(1, Math.round((res.run.finished_at - res.run.started_at) / 1000))
            : 0;
          notification.open({
            key: nKey,
            message: `${ok ? '执行成功' : '执行失败'} · ${current?.name || '自动化任务'}`,
            description: [
              `耗时 ${secs}s · ${finished.length} 步`,
              ok ? `产出 ${(res.run.output_md || '').length} 字`
                : String(res.run.error || '未知原因').slice(0, 120),
            ].join('　|　'),
            duration: 8,
            placement: 'topRight',
            btn: (
              <Button size="small" type="primary"
                onClick={() => { setResultRun(res.run); setResultOpen(true); }}>
                查看结果
              </Button>
            ),
          });
          setResultRun(res.run);
          api('GET', '/api/auto/tasks').then((t) => setTasks(t.tasks || [])).catch(() => {});
        }
      } catch {
        if (!stopped) timer = window.setTimeout(tick, RUN_POLL_MS * 2);
      }
    }
    tick();
    return () => { stopped = true; if (timer) window.clearTimeout(timer); };
  }, [runId, current?.name, notification]);

  useEffect(() => () => {
    if (notifyKeyRef.current) notification.destroy(notifyKeyRef.current);
  }, [notification]);

  const editingNode = useMemo(
    () => nodes.find((n) => n.id === editingId) || null, [nodes, editingId]);
  const editingSpec = useMemo(
    () => (editingNode ? types.find((t) => t.type === editingNode.type) : null),
    [editingNode, types]);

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
    const running = steps.find((s) => s.status === 'running');
    const total = Math.max(nodes.length, done + failed + (running ? 1 : 0));
    return { done, failed, running, total };
  }, [activeRun, nodes.length]);

  const askConfirm = useCallback((title) => new Promise((resolve) => {
    modal.confirm({
      title, okText: '继续', cancelText: '取消',
      onOk: () => resolve(true), onCancel: () => resolve(false),
    });
  }), [modal]);

  const patchCurrent = useCallback((fields) => {
    setCurrent((c) => (c ? { ...c, ...fields } : c));
    setDirty(true);
  }, []);

  const handleGraphChange = useCallback((nextNodes, nextEdges) => {
    setNodes(nextNodes);
    setEdges(nextEdges);
    setDirty(true);
  }, []);

  const openNode = useCallback((node) => {
    setSelectedId(node.id);
    setEditingId(node.id);
  }, []);

  // ---------- 列表 ↔ 详情 ----------

  /** 离开当前执行上下文：收掉那张就地更新的运行通知卡，别留在右上角。 */
  const clearRunNotice = useCallback(() => {
    if (notifyKeyRef.current) notification.destroy(notifyKeyRef.current);
    notifyKeyRef.current = '';
  }, [notification]);

  const openTask = useCallback((task) => {
    applyTask(task);
    setRunId(null);
    setActiveRun(null);
    setResultRun(null);
    setResultOpen(false);
    clearRunNotice();
    setView('detail');
  }, [applyTask, clearRunNotice]);

  const startDraft = useCallback(() => {
    setCurrent({ id: null, name: '', goal: '', schedule: DAILY_SCHEDULE,
                 deliver: { notify: 'failure' }, enabled: true });
    setNodes([]);
    setEdges([]);
    setDirty(false);
    setSelectedId(null);
    setEditingId(null);
    setNotes('');
    setCompileSteps([]);
    setCompileError('');
    setRunId(null);
    setActiveRun(null);
    setResultRun(null);
    setResultOpen(false);
    clearRunNotice();
    setView('detail');
  }, [clearRunNotice]);

  const backToList = useCallback(async () => {
    if (dirty && !(await askConfirm('当前任务有未保存的改动，返回列表会丢弃它们，继续？'))) {
      return;
    }
    setView('browse');
    setSelectedId(null);
    setEditingId(null);
    setRunId(null);
    setActiveRun(null);
    setResultRun(null);
    setResultOpen(false);
    clearRunNotice();
    loadAll();
  }, [dirty, askConfirm, loadAll, clearRunNotice]);

  // ---------- AI 生成（编译 job） ----------

  const compile = useCallback(async () => {
    const goal = (current?.goal || '').trim();
    if (!goal) { message.warning('先用一句话写下你想要什么'); return; }
    if (nodes.length && !(await askConfirm('生成流程会替换画布上现有的节点，继续？'))) return;

    setCompiling(true);
    setCompileSteps([]);
    setCompileError('');
    setNotes('');
    setCompileElapsed(0);
    compileStartRef.current = Date.now();
    try {
      const start = await api('POST', '/api/auto/compile',
        { goal, name: current?.name || '' });
      const jobId = start.job_id;
      let misses = 0;
      for (;;) {
        await sleep(POLL_MS);
        let st;
        try {
          st = await api('GET', `/api/auto/compile/status?job_id=${encodeURIComponent(jobId)}`);
          misses = 0;
        } catch (err) {
          misses += 1;
          if (misses >= POLL_MAX_MISSES) {
            setCompileError(`${err.message || '进度查询失败'}（生成可能仍在后台进行，稍后可重试）`);
            message.error('生成进度查询失败');
            return;
          }
          continue;
        }
        setCompileSteps(st.steps || []);
        setCompileElapsed(st.elapsed_ms ?? (Date.now() - compileStartRef.current));
        if (st.status === 'done') {
          setNodes(st.graph?.nodes || []);
          setEdges(st.graph?.edges || []);
          setSelectedId(null);
          setEditingId(null);
          setNotes(st.notes || '');
          setDirty(true);
          message.success(st.notes ? `已生成：${st.notes}` : '已生成流程，检查一下再保存');
          return;
        }
        if (st.status === 'error') {
          setCompileError(st.error || '生成失败');
          message.error(st.error || '生成失败');
          return;
        }
        if (Date.now() - compileStartRef.current > COMPILE_TIMEOUT_MS) {
          setCompileError('生成超时，请稍后重试');
          message.error('生成超时');
          return;
        }
      }
    } catch (err) {
      setCompileError(err.message || '生成失败');
      message.error(err.message || '生成失败');
    } finally {
      setCompiling(false);
    }
  }, [current?.goal, current?.name, nodes, askConfirm, message]);

  const dismissProgress = useCallback(() => {
    if (compiling) return;
    setCompileSteps([]);
    setCompileError('');
  }, [compiling]);

  // ---------- 保存 / 运行 / 任务管理 ----------

  const save = useCallback(async () => {
    const name = (current?.name || '').trim();
    if (!name) { message.warning('先给任务起个名字'); return; }
    setSaving(true);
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
      const list = await api('GET', '/api/auto/tasks');
      setTasks(list.tasks || []);
      applyTask(res.task);
      message.success('已保存');
    } catch (err) {
      message.error(err.message || '保存失败');
    } finally {
      setSaving(false);
    }
  }, [current, nodes, edges, applyTask, message]);

  const runNow = useCallback(async () => {
    if (!current?.id) { message.warning('先保存任务，再运行'); return; }
    if (dirty) { message.warning('有未保存的改动，先保存再运行'); return; }
    if (!nodes.length) { message.warning('画布是空的，先加节点或生成流程'); return; }
    try {
      const res = await api('POST', '/api/auto/tasks/run', { id: current.id });
      setResultRun(null);
      setResultOpen(false);
      setActiveRun(null);
      setRunId(res.run_id);
    } catch (err) {
      message.error(err.message || '启动失败');
    }
  }, [current?.id, dirty, nodes.length, message]);

  /** 失败续跑：复用上次已算出的节点产出，只接着跑没跑成的部分。 */
  const resumeRun = useCallback(async () => {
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
  }, [current?.id, resultRun, message]);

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

  // ---------- 节点弹窗回写 ----------

  const patchNode = useCallback((patch) => {
    setNodes((prev) => prev.map((n) => (
      n.id === editingId ? { ...n, ...patch } : n)));
    setDirty(true);
  }, [editingId]);

  const deleteEditingNode = useCallback(() => {
    setNodes((prev) => prev.filter((n) => n.id !== editingId));
    setEdges((prev) => prev.filter((e) => e.from !== editingId && e.to !== editingId));
    setSelectedId(null);
    setEditingId(null);
    setDirty(true);
  }, [editingId]);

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
                        : task.enabled ? 'var(--primary)' : 'var(--text3)',
                  }} />
                  <span className="auto-card-name" title={task.name}>{task.name}</span>
                  <span
                    role="switch"
                    tabIndex={0}
                    aria-checked={!!task.enabled}
                    className="auto-card-switch"
                    onClick={(e) => e.stopPropagation()}
                    onKeyDown={(e) => e.stopPropagation()}
                  >
                    <Switch
                      size="small"
                      checked={!!task.enabled}
                      onChange={(checked) => toggleTask(task, checked)}
                    />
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

                <div className="auto-card-meta">
                  {scheduleText(task.schedule)}
                  {task.last_run ? <span>· {fmtAgo(task.last_run)}</span> : null}
                </div>

                {task.goal ? <div className="auto-card-goal">{task.goal}</div> : null}

                <div className="auto-card-foot">
                  <Tag
                    className="auto-card-status"
                    color={RUN_TAG[task.last_status] || 'default'}
                  >
                    {RUN_TEXT[task.last_status] || '未运行'}
                  </Tag>
                  <span className="auto-card-hist"
                    role="button"
                    tabIndex={-1}
                    title="查看执行历史"
                    onClick={(e) => { e.stopPropagation(); setHistoryTask(task); }}
                    onKeyDown={(e) => e.stopPropagation()}
                  >
                    <HistoryOutlined /> 历史
                  </span>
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

  // ==================== 详情页 ====================
  const enabledCount = tasks.filter((t) => t.enabled).length;
  const progressTitle = compiling ? '正在生成流程'
    : compileError ? '生成失败' : '流程已生成';

  return (
    <div className="auto-screen auto-detail">
      <PageHead
        icon={<ThunderboltOutlined />}
        title={(
          <input
            className="auto-title-input"
            value={current?.name || ''}
            placeholder="任务名称"
            size={Math.min(28, Math.max(8, (current?.name || '').length + 2))}
            onChange={(e) => patchCurrent({ name: e.target.value })}
          />
        )}
        sub={current?.id ? `#${current.id}` : '未保存的草稿'}
        acts={(
          <>
            <Button icon={<ArrowLeftOutlined />} onClick={backToList}>返回</Button>
            <Tooltip title="查看这个任务的执行历史">
              <Button icon={<HistoryOutlined />} disabled={!current?.id}
                onClick={() => setHistoryTask({ id: current.id, name: current.name })}>
                历史
              </Button>
            </Tooltip>
            <Button icon={<PlayCircleOutlined />} disabled={!current?.id || dirty}
              onClick={runNow}>立即运行</Button>
            <Button type="primary" icon={<SaveOutlined />}
              loading={saving} onClick={save}>保存</Button>
          </>
        )}
        stats={(
          <>
            <span>{tasks.length} 个任务 · {enabledCount} 个启用</span>
            {dirty ? <span style={{ color: 'var(--orange)' }}>· 有未保存改动</span> : null}
          </>
        )}
        tools={(
          <>
            <Segmented size="small" value={current?.schedule?.kind || 'daily'}
              options={[{ label: '每天', value: 'daily' }, { label: '每周', value: 'weekly' }]}
              onChange={(kind) => patchCurrent({
                schedule: { ...(current?.schedule || DAILY_SCHEDULE), kind },
              })} />
            {current?.schedule?.kind === 'weekly' && (
              <Select size="small" className="auto-weekday"
                value={current?.schedule?.day ?? 0}
                options={WEEKDAYS.map((label, value) => ({ label, value }))}
                onChange={(day) => patchCurrent({
                  schedule: { ...(current?.schedule || DAILY_SCHEDULE), day },
                })} />
            )}
            <Input size="small" className="auto-time" placeholder="09:00"
              value={current?.schedule?.time || '09:00'}
              onChange={(e) => patchCurrent({
                schedule: { ...(current?.schedule || DAILY_SCHEDULE), time: e.target.value },
              })} />
            <span className="auto-enable">
              启用
              <Switch size="small"
                checked={!!current?.enabled}
                onChange={(enabled) => patchCurrent({ enabled })} />
            </span>
            <Select size="small" className="auto-notify"
              value={current?.deliver?.notify || 'failure'}
              options={NOTIFY_OPTIONS}
              title="跑完要不要提醒（走「设置 → 通知渠道」里的桌面弹窗/Toast/Webhook/邮件）"
              onChange={(notify) => patchCurrent({
                deliver: { ...(current?.deliver || {}), notify },
              })} />
          </>
        )}
      />

      {/* 编排框：提示词写作区 + 底部动作行（聊天式 prompt 盒） */}
      <section className="auto-composer">
        <div className="auto-composer-row">
          <ThunderboltOutlined className="auto-composer-ico" />
          <Input.TextArea
            className="auto-goal"
            value={current?.goal || ''}
            onChange={(e) => patchCurrent({ goal: e.target.value })}
            placeholder="用一句话描述你想要什么，例如：把我这周在 vigil 项目里的提交整理成一份周报"
            autoSize={{ minRows: 2, maxRows: 6 }}
          />
        </div>
        <div className="auto-composer-foot">
          <span className="auto-composer-hint">
            AI 会把它编译成一张可复用的节点图，生成后在画布上确认或修改再保存
          </span>
          <Button type="primary" icon={<ThunderboltOutlined />}
            loading={compiling} disabled={compiling}
            onClick={compile}>
            AI 生成流程
          </Button>
        </div>
      </section>

      {(compiling || compileSteps.length > 0) && (
        <section className="auto-progress">
          <div className="auto-progress-head">
            <span className={`auto-progress-title${compileError ? ' is-err' : ''}`}>
              {progressTitle}
            </span>
            <span className="auto-progress-elapsed">
              已用时 {(compileElapsed / 1000).toFixed(1)}s
            </span>
            {!compiling && (
              <button type="button" className="auto-progress-close"
                onClick={dismissProgress} title="收起">
                <CloseOutlined />
              </button>
            )}
          </div>
          <ul className="auto-psteps">
            {compileSteps.map((step) => (
              <li key={step.title} className={`auto-pstep ${step.status}`}>
                <span className="auto-pstep-mark">
                  {step.status === 'running'
                    ? <Spin size="small" />
                    : PSTEP_MARK[step.status] || null}
                </span>
                <span>{step.title}</span>
              </li>
            ))}
            {compiling && !compileSteps.length && (
              <li className="auto-pstep running">
                <span className="auto-pstep-mark"><Spin size="small" /></span>
                <span>准备中…</span>
              </li>
            )}
          </ul>
          {compileError && <div className="auto-progress-err">{compileError}</div>}
        </section>
      )}

      {notes ? <div className="auto-notes">AI 说明：{notes}</div> : null}

      {/* 跑完的收尾条：卡片动画播完后停在这，点「查看结果」看最终产出 */}
      {resultRun && (
        <section className="auto-runbar">
          <Tag color={RUN_TAG[resultRun.status] || 'default'}>
            {RUN_TEXT[resultRun.status] || resultRun.status}
          </Tag>
          <span className="auto-runbar-meta">
            {resultRun.trigger === 'manual' ? '手动执行' : '定时执行'}
            {' · '}{fmtAgo(resultRun.started_at)}
            {resultRun.finished_at
              ? ` · 耗时 ${fmtDuration(resultRun.finished_at - resultRun.started_at)}`
              : ''}
          </span>
          {resultRun.error ? (
            <span className="auto-runbar-err">{resultRun.error}</span>
          ) : null}
          <span className="auto-runbar-gap" />
          <Button size="small" type="primary" onClick={() => setResultOpen(true)}>
            查看结果
          </Button>
          <button type="button" className="auto-progress-close"
            title="收起" onClick={() => setResultRun(null)}>
            <CloseOutlined />
          </button>
        </section>
      )}

      <div className="auto-stage">
        <div className="auto-canvas-wrap">
          <AutoCanvas
            nodes={nodes}
            edges={edges}
            types={types}
            onChange={handleGraphChange}
            onSelect={setSelectedId}
            onOpenNode={openNode}
            selectedId={selectedId}
            statusById={statusById}
          />
          {/* 运行 HUD：进度 x/y + 当前节点，一只眼就能看出跑到哪了 */}
          {activeRun?.status === 'running' && (
            <div className="auto-runhud">
              <span className="auto-runhud-dot" />
              <span className="auto-runhud-text">
                正在执行 {runStats.done + runStats.failed}/{runStats.total}
                {runStats.running ? ` · ${runStats.running.title}` : ' · 准备中'}
              </span>
              <span className="auto-runhud-bar">
                <i style={{
                  width: `${runStats.total
                    ? Math.round(((runStats.done + runStats.failed) / runStats.total) * 100)
                    : 0}%`,
                }} />
              </span>
            </div>
          )}
        </div>
      </div>

      <AutoNodeModal
        node={editingNode}
        spec={editingSpec}
        graph={{ nodes, edges }}
        goal={current?.goal || ''}
        onClose={() => setEditingId(null)}
        onPatch={patchNode}
        onDelete={deleteEditingNode}
      />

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
                <Button icon={<RedoOutlined />} onClick={resumeRun}>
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
