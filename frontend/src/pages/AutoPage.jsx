/* 自动化任务页：一句话生成节点图 → 在画布上改节点 → 按图定时执行 → 看执行记录。
 *
 * 页面职责边界：
 *   · 画布交互（拖动/连线/缩放）全在 components/AutoCanvas.jsx；
 *   · 本页只管「任务」这层：选任务、改名字与调度、编译、保存、运行、看记录；
 *   · 节点参数表单按 GET /api/auto/node_types 的 schema 泛型渲染——
 *     后端加一个字段，这里不用改代码。
 */
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  App as AntApp, Button, Drawer, Empty, Input, InputNumber, Popconfirm,
  Segmented, Select, Switch, Tag, Tooltip,
} from 'antd';
import {
  CopyOutlined, DeleteOutlined, HistoryOutlined, PlusOutlined,
  ReloadOutlined, SaveOutlined, ThunderboltOutlined, PlayCircleOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { fmtAgo, fmtDuration } from '../lib/util.js';
import { PageError, PageLoadingDeferred } from '../lib/ui.jsx';
import PageHead from '../components/PageHead.jsx';
import AutoCanvas from '../components/AutoCanvas.jsx';

const POLL_MS = 2000;
const EMPTY_GRAPH = { nodes: [], edges: [] };
const WEEKDAYS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
const DAILY_SCHEDULE = { kind: 'daily', time: '09:00' };

const RUN_TAG = { ok: 'success', failed: 'error', running: 'processing' };
const RUN_TEXT = { ok: '成功', failed: '失败', running: '执行中' };
const NODE_TAG = { ok: 'success', failed: 'error', running: 'processing' };

function scheduleText(schedule) {
  const kind = schedule?.kind || 'daily';
  const time = schedule?.time || '09:00';
  if (kind === 'weekly') return `每周${WEEKDAYS[schedule?.day ?? 0]} ${time}`;
  return `每天 ${time}`;
}

/** 按 show_if 判断字段当前是否该显示（如 SQL 只在来源=sqlite 时出现）。 */
function fieldVisible(field, params) {
  if (!field?.show_if) return true;
  return Object.entries(field.show_if).every(([key, values]) =>
    (values || []).includes((params || {})[key]));
}

export default function AutoPage() {
  const { message, modal } = AntApp.useApp();

  const [types, setTypes] = useState([]);
  const [tasks, setTasks] = useState([]);
  const [current, setCurrent] = useState(null);
  const [nodes, setNodes] = useState([]);
  const [edges, setEdges] = useState([]);
  const [dirty, setDirty] = useState(false);
  const [selectedId, setSelectedId] = useState(null);
  const [notes, setNotes] = useState('');

  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [compiling, setCompiling] = useState(false);
  const [saving, setSaving] = useState(false);

  const [runOpen, setRunOpen] = useState(false);
  const [runs, setRuns] = useState([]);
  const [activeRun, setActiveRun] = useState(null);
  const [runId, setRunId] = useState(null);

  const applyTask = useCallback((task) => {
    setCurrent({
      id: task.id,
      name: task.name || '',
      goal: task.goal || '',
      schedule: task.schedule && task.schedule.kind ? task.schedule : DAILY_SCHEDULE,
      enabled: !!task.enabled,
    });
    const graph = task.graph && Array.isArray(task.graph.nodes) ? task.graph : EMPTY_GRAPH;
    setNodes(graph.nodes || []);
    setEdges(graph.edges || []);
    setDirty(false);
    setSelectedId(null);
    setNotes('');
  }, []);

  const startDraft = useCallback(() => {
    setCurrent({ id: null, name: '', goal: '', schedule: DAILY_SCHEDULE, enabled: true });
    setNodes([]);
    setEdges([]);
    setDirty(false);
    setSelectedId(null);
    setNotes('');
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
      const pick = keepId ? list.find((t) => t.id === keepId) : list[0];
      if (pick) applyTask(pick);
      else startDraft();
    } catch (err) {
      setLoadError(err.message || '加载失败');
    } finally {
      setLoading(false);
    }
  }, [applyTask, startDraft]);

  useEffect(() => { loadAll(); }, [loadAll]);

  // 运行中轮询：先让界面看到「正在跑哪个节点」，跑完再拉一次记录列表
  useEffect(() => {
    if (!runId) return undefined;
    let stopped = false;
    let timer = null;
    async function tick() {
      try {
        const res = await api('GET', `/api/auto/runs/${runId}`);
        if (stopped) return;
        setActiveRun(res.run);
        if (res.run.status === 'running') {
          timer = window.setTimeout(tick, POLL_MS);
        } else {
          api('GET', '/api/auto/tasks').then((t) => setTasks(t.tasks || [])).catch(() => {});
          if (current?.id) {
            api('GET', `/api/auto/runs?task_id=${current.id}&limit=30`)
              .then((r) => setRuns(r.runs || [])).catch(() => {});
          }
        }
      } catch {
        if (!stopped) timer = window.setTimeout(tick, POLL_MS * 2);
      }
    }
    tick();
    return () => { stopped = true; if (timer) window.clearTimeout(timer); };
  }, [runId, current?.id]);

  useEffect(() => {
    if (!runOpen || !current?.id) return;
    api('GET', `/api/auto/runs?task_id=${current.id}&limit=30`)
      .then((r) => setRuns(r.runs || []))
      .catch(() => setRuns([]));
  }, [runOpen, current?.id]);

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

  const patchCurrent = useCallback((fields) => {
    setCurrent((c) => (c ? { ...c, ...fields } : c));
    setDirty(true);
  }, []);

  const handleGraphChange = useCallback((nextNodes, nextEdges) => {
    setNodes(nextNodes);
    setEdges(nextEdges);
    setDirty(true);
  }, []);

  const askConfirm = useCallback((title) => new Promise((resolve) => {
    modal.confirm({
      title, okText: '继续', cancelText: '取消',
      onOk: () => resolve(true), onCancel: () => resolve(false),
    });
  }), [modal]);

  const compile = useCallback(async () => {
    const goal = (current?.goal || '').trim();
    if (!goal) { message.warning('先用一句话写下你想要什么'); return; }
    if (nodes.length && !(await askConfirm('生成流程会替换画布上现有的节点，继续？'))) return;
    setCompiling(true);
    try {
      const res = await api('POST', '/api/auto/compile',
        { goal, name: current?.name || '' });
      setNodes(res.graph.nodes || []);
      setEdges(res.graph.edges || []);
      setSelectedId(null);
      setNotes(res.notes || '');
      setDirty(true);
      message.success(res.notes ? `已生成：${res.notes}` : '已生成流程，检查一下再保存');
    } catch (err) {
      message.error(err.message || '生成失败');
    } finally {
      setCompiling(false);
    }
  }, [current?.goal, current?.name, nodes.length, askConfirm, message]);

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
      setRunOpen(true);
      setActiveRun(null);
      setRunId(res.run_id);
    } catch (err) {
      message.error(err.message || '启动失败');
    }
  }, [current?.id, dirty, nodes.length, message]);

  const toggleTask = useCallback(async (task, enabled) => {
    try {
      await api('POST', '/api/auto/tasks/toggle', { id: task.id, enabled });
      setTasks((prev) => prev.map((t) => (t.id === task.id ? { ...t, enabled } : t)));
      setCurrent((c) => (c && c.id === task.id ? { ...c, enabled } : c));
    } catch (err) {
      message.error(err.message || '操作失败');
    }
  }, [message]);

  const removeTask = useCallback(async (task) => {
    try {
      await api('POST', '/api/auto/tasks/delete', { id: task.id });
      const rest = tasks.filter((t) => t.id !== task.id);
      setTasks(rest);
      if (current?.id === task.id) {
        if (rest[0]) applyTask(rest[0]);
        else startDraft();
      }
      message.success('已删除');
    } catch (err) {
      message.error(err.message || '删除失败');
    }
  }, [tasks, current?.id, applyTask, startDraft, message]);

  function updateNode(patch) {
    setNodes((prev) => prev.map((n) => (n.id === selectedId ? { ...n, ...patch } : n)));
    setDirty(true);
  }

  function updateParam(key, value) {
    setNodes((prev) => prev.map((n) => (
      n.id === selectedId ? { ...n, params: { ...n.params, [key]: value } } : n)));
    setDirty(true);
  }

  if (loading) return <PageLoadingDeferred minHeight={280} />;
  if (loadError) return <PageError description={loadError} onRetry={() => loadAll()} />;

  const enabledCount = tasks.filter((t) => t.enabled).length;

  return (
    <div className="auto-screen">
      <aside className="auto-side">
        <div className="auto-side-head">
          <span className="auto-side-title">任务</span>
          <Tooltip title="刷新">
            <Button size="small" type="text" icon={<ReloadOutlined />}
              onClick={() => loadAll(current?.id)} />
          </Tooltip>
          <Tooltip title="新建任务">
            <Button size="small" type="text" icon={<PlusOutlined />} onClick={startDraft} />
          </Tooltip>
        </div>
        <div className="auto-list">
          {!tasks.length && (
            <div style={{ fontSize: 12, color: 'var(--text3)', padding: '12px 4px', lineHeight: 1.8 }}>
              还没有任务。<br />在右侧写下需求，让 AI 生成第一个流程。
            </div>
          )}
          {tasks.map((task) => (
            <div key={task.id}
              className={`auto-item${current?.id === task.id ? ' on' : ''}`}
              onClick={() => {
                if (dirty && current?.id !== task.id
                    && !window.confirm('当前任务有未保存的改动，确定切换？')) return;
                applyTask(task);
              }}>
              <div className="auto-item-top">
                <span className="auto-dot" style={{
                  background: task.last_status === 'ok' ? 'var(--green)'
                    : task.last_status === 'failed' ? 'var(--red)'
                      : task.enabled ? 'var(--primary)' : 'var(--text3)',
                }} />
                <span className="auto-item-name">{task.name}</span>
                <Switch size="small" checked={!!task.enabled}
                  onClick={(_, event) => event.stopPropagation()}
                  onChange={(checked) => toggleTask(task, checked)} />
              </div>
              <div className="auto-item-meta">
                <span>{scheduleText(task.schedule)}</span>
                {task.last_run ? <span>· {fmtAgo(task.last_run)}</span> : null}
              </div>
            </div>
          ))}
        </div>
      </aside>

      <main className="auto-main">
        <PageHead
          icon={<ThunderboltOutlined />}
          title="自动化任务"
          sub={current?.id ? `#${current.id}` : '未保存的草稿'}
          acts={(
            <>
              <Tooltip title="查看执行记录">
                <Button icon={<HistoryOutlined />} disabled={!current?.id}
                  onClick={() => setRunOpen(true)}>记录</Button>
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
        />

        <div className="auto-compile">
          <div style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: 8 }}>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
              <Input size="small" style={{ width: 190 }}
                placeholder="任务名称" value={current?.name || ''}
                onChange={(e) => patchCurrent({ name: e.target.value })} />
              <Segmented size="small" value={current?.schedule?.kind || 'daily'}
                options={[{ label: '每天', value: 'daily' }, { label: '每周', value: 'weekly' }]}
                onChange={(kind) => patchCurrent({
                  schedule: { ...(current?.schedule || DAILY_SCHEDULE), kind },
                })} />
              {current?.schedule?.kind === 'weekly' && (
                <Select size="small" style={{ width: 92 }}
                  value={current?.schedule?.day ?? 0}
                  options={WEEKDAYS.map((label, value) => ({ label, value }))}
                  onChange={(day) => patchCurrent({
                    schedule: { ...(current?.schedule || DAILY_SCHEDULE), day },
                  })} />
              )}
              <Input size="small" style={{ width: 78 }} placeholder="09:00"
                value={current?.schedule?.time || '09:00'}
                onChange={(e) => patchCurrent({
                  schedule: { ...(current?.schedule || DAILY_SCHEDULE), time: e.target.value },
                })} />
              <span style={{ fontSize: 12, color: 'var(--text3)' }}>
                启用
                <Switch size="small" style={{ marginLeft: 6 }}
                  checked={!!current?.enabled}
                  onChange={(enabled) => patchCurrent({ enabled })} />
              </span>
            </div>
            <Input.TextArea
              value={current?.goal || ''}
              onChange={(e) => patchCurrent({ goal: e.target.value })}
              placeholder="用一句话描述你想要什么，例如：把我这周在 vigil 项目里的提交整理成一份周报"
              autoSize={{ minRows: 1, maxRows: 4 }}
            />
          </div>
          <Button type="primary" ghost icon={<ThunderboltOutlined />}
            loading={compiling} onClick={compile}
            style={{ flex: '0 0 auto', alignSelf: 'stretch', height: 'auto' }}>
            AI 生成流程
          </Button>
        </div>

        {notes ? (
          <div style={{ fontSize: 12, color: 'var(--text3)', padding: '0 2px' }}>
            AI 说明：{notes}
          </div>
        ) : null}

        <div className="auto-stage">
          <div className="auto-canvas-wrap">
            <AutoCanvas
              nodes={nodes}
              edges={edges}
              types={types}
              onChange={handleGraphChange}
              onSelect={setSelectedId}
              selectedId={selectedId}
              statusById={statusById}
            />
          </div>

          {selectedNode && selectedSpec && (
            <div className="auto-inspector">
              <div className="auto-insp-title">
                {selectedSpec.label}
                <span style={{ fontWeight: 400, color: 'var(--text3)', marginLeft: 6 }}>
                  {selectedNode.id}
                </span>
              </div>
              <div className="auto-insp-sub">{selectedSpec.desc}</div>

              <div className="auto-field">
                <div className="auto-field-label">节点名称</div>
                <Input size="small" value={selectedNode.title || ''}
                  onChange={(e) => updateNode({ title: e.target.value })} />
              </div>

              {(selectedSpec.fields || [])
                .filter((field) => fieldVisible(field, selectedNode.params))
                .map((field) => (
                  <div className="auto-field" key={field.key}>
                    <div className="auto-field-label">
                      {field.label}
                      {field.required ? <span style={{ color: 'var(--red)' }}>*</span> : null}
                    </div>
                    {field.type === 'select' && (
                      <Select size="small" style={{ width: '100%' }}
                        value={selectedNode.params?.[field.key]}
                        options={(field.options || []).map((o) => (
                          { label: o.label, value: o.value }))}
                        onChange={(value) => updateParam(field.key, value)} />
                    )}
                    {field.type === 'number' && (
                      <InputNumber size="small" style={{ width: '100%' }}
                        min={field.min} max={field.max}
                        value={selectedNode.params?.[field.key]}
                        onChange={(value) => updateParam(field.key, value ?? 0)} />
                    )}
                    {field.type === 'textarea' && (
                      <Input.TextArea size="small" value={selectedNode.params?.[field.key] || ''}
                        placeholder={field.placeholder}
                        autoSize={{ minRows: 3, maxRows: 10 }}
                        onChange={(e) => updateParam(field.key, e.target.value)} />
                    )}
                    {field.type === 'text' && (
                      <Input size="small" value={selectedNode.params?.[field.key] || ''}
                        placeholder={field.placeholder}
                        onChange={(e) => updateParam(field.key, e.target.value)} />
                    )}
                    {field.help ? <div className="auto-field-help">{field.help}</div> : null}
                  </div>
                ))}

              <Popconfirm title="删除这个节点？" okText="删除" cancelText="取消"
                onConfirm={() => {
                  handleGraphChange(
                    nodes.filter((n) => n.id !== selectedNode.id),
                    edges.filter((e) => e.from !== selectedNode.id && e.to !== selectedNode.id),
                  );
                  setSelectedId(null);
                }}>
                <Button size="small" danger block icon={<DeleteOutlined />}>删除节点</Button>
              </Popconfirm>
            </div>
          )}
        </div>
      </main>

      <Drawer title={current ? `执行记录 · ${current.name || '未命名'}` : '执行记录'}
        width={560} open={runOpen} onClose={() => setRunOpen(false)}>
        {!current?.id ? (
          <Empty description="先保存任务" />
        ) : (
          <>
            <div className="auto-run-head">
              <span style={{ fontSize: 12, color: 'var(--text3)' }}>最近执行</span>
              <Select size="small" style={{ minWidth: 190 }}
                value={activeRun?.id ?? (runs[0]?.id ?? undefined)}
                placeholder="选择一次执行"
                options={runs.map((r) => ({
                  value: r.id,
                  label: `#${r.id} ${r.trigger === 'manual' ? '手动' : '定时'} `
                    + `${RUN_TEXT[r.status] || r.status} · ${fmtAgo(r.started_at)}`,
                }))}
                onChange={(id) => {
                  setRunId(null);
                  api('GET', `/api/auto/runs/${id}`)
                    .then((res) => setActiveRun(res.run)).catch(() => {});
                }} />
              <Button size="small" type="text" icon={<ReloadOutlined />}
                onClick={() => {
                  api('GET', `/api/auto/runs?task_id=${current.id}&limit=30`)
                    .then((r) => setRuns(r.runs || [])).catch(() => {});
                }} />
            </div>

            {!activeRun && !runs.length && <Empty description="还没有执行过" />}

            {activeRun && (
              <>
                <div className="auto-run-head">
                  <Tag color={RUN_TAG[activeRun.status] || 'default'}>
                    {RUN_TEXT[activeRun.status] || activeRun.status}
                  </Tag>
                  <span style={{ fontSize: 12, color: 'var(--text3)' }}>
                    {activeRun.trigger === 'manual' ? '手动触发' : '定时触发'} ·{' '}
                    {fmtAgo(activeRun.started_at)}
                    {activeRun.finished_at
                      ? ` · 耗时 ${fmtDuration(activeRun.finished_at - activeRun.started_at)}`
                      : ''}
                  </span>
                </div>

                {activeRun.error ? (
                  <div style={{ color: 'var(--red)', fontSize: 12.5, marginBottom: 12 }}>
                    {activeRun.error}
                  </div>
                ) : null}

                <div className="auto-steps">
                  {(activeRun.steps || []).map((step, index) => (
                    <div className="auto-step" key={`${step.node_id || 'x'}-${index}`}>
                      <div className="auto-step-head">
                        <Tag color={NODE_TAG[step.status] || 'default'}>
                          {RUN_TEXT[step.status] || step.status || '—'}
                        </Tag>
                        <span>{step.title || step.type || '步骤'}</span>
                        {step.ms ? (
                          <span style={{ fontWeight: 400, color: 'var(--text3)', fontSize: 11.5 }}>
                            {step.ms} ms
                          </span>
                        ) : null}
                      </div>
                      {(step.detail || step.result || step.error) && (
                        <div className="auto-step-body">
                          {step.detail ? (
                            <>
                              <span className="auto-step-key">输入</span>
                              <span className="auto-step-val">{step.detail}</span>
                            </>
                          ) : null}
                          {step.result ? (
                            <>
                              <span className="auto-step-key">产出</span>
                              <span className="auto-step-val">{step.result}</span>
                            </>
                          ) : null}
                          {step.error ? (
                            <>
                              <span className="auto-step-key" style={{ color: 'var(--red)' }}>错误</span>
                              <span className="auto-step-val" style={{ color: 'var(--red)' }}>
                                {step.error}
                              </span>
                            </>
                          ) : null}
                        </div>
                      )}
                    </div>
                  ))}
                </div>

                {activeRun.output_md ? (
                  <>
                    <div style={{ display: 'flex', alignItems: 'center', margin: '16px 0 8px' }}>
                      <span style={{ flex: 1, fontSize: 12.5, fontWeight: 600 }}>最终结果</span>
                      <Button size="small" type="text" icon={<CopyOutlined />}
                        onClick={() => {
                          navigator.clipboard?.writeText(activeRun.output_md)
                            .then(() => message.success('已复制'))
                            .catch(() => message.warning('复制失败，请手动选中'));
                        }}>复制</Button>
                    </div>
                    <div className="auto-out">{activeRun.output_md}</div>
                  </>
                ) : null}
              </>
            )}
          </>
        )}
      </Drawer>
    </div>
  );
}
