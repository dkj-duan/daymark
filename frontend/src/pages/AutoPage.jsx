import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  App as AntApp, Button, Drawer, Empty, Form, Input, Modal, Popconfirm,
  Select, Space, Switch, Tag, TimePicker, Tooltip,
} from 'antd';
import {
  CaretRightOutlined, DeleteOutlined, EditOutlined, HistoryOutlined,
  PlusOutlined, ReloadOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../lib/api.js';
import PageHead from '../components/PageHead.jsx';

/**
 * 自动化任务：对话/表单创建任务，到点由 Scheduler 触发 AI 现场取数生成报告，
 * 按投递配置回传。这里负责任务管理与「执行步骤」查看。
 *
 * 现场编排的结果不可复现，所以执行步骤是唯一的事后凭据——运行中的任务
 * 每 2 秒拉一次步骤，让用户能看见 AI 正在查什么、拿到了什么。
 */

const WEEKDAYS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
const POLL_MS = 2000;

const MUTED = { color: 'var(--text-3, #8c8c8c)', fontSize: 12 };

function scheduleText(s) {
  const t = (s && s.time) || '09:00';
  if (s && s.kind === 'weekly') return `每周${WEEKDAYS[(Number(s.day) || 0) % 7]} ${t}`;
  return `每天 ${t}`;
}

/* header 值在后端是掩码的（***），原样回传表示「保持原值」——
   用户改 URL 时不必重填 token。 */
function headersToText(headers) {
  return Object.entries(headers || {}).map(([k, v]) => `${k}: ${v}`).join('\n');
}

function textToHeaders(text) {
  const out = {};
  for (const line of String(text || '').split('\n')) {
    const i = line.indexOf(':');
    if (i <= 0) continue;
    const key = line.slice(0, i).trim();
    const value = line.slice(i + 1).trim();
    if (key) out[key] = value;
  }
  return out;
}

function StatusTag({ status }) {
  if (!status) return <Tag>未运行</Tag>;
  if (status === 'running') return <Tag color="processing">执行中</Tag>;
  if (status === 'ok') return <Tag color="success">成功</Tag>;
  return <Tag color="error">失败</Tag>;
}

function StepList({ run }) {
  const steps = (run && run.steps) || [];
  if (!steps.length) return <div style={MUTED}>暂无步骤</div>;
  return (
    <div>
      {steps.map((s, i) => (
        <div key={i} style={{ display: 'flex', gap: 10, padding: '6px 0' }}>
          <div style={{
            flex: '0 0 22px', height: 22, borderRadius: 11, textAlign: 'center',
            lineHeight: '22px', fontSize: 12, background: 'var(--bg-2, #f0f0f0)',
          }}>{i + 1}</div>
          <div style={{ minWidth: 0, flex: 1 }}>
            <div style={{ fontWeight: 500 }}>{s.title}</div>
            {s.detail ? (
              <pre style={{
                margin: '4px 0 0', padding: '6px 8px', fontSize: 12,
                background: 'var(--bg-2, #f6f6f6)', borderRadius: 6,
                whiteSpace: 'pre-wrap', wordBreak: 'break-all',
              }}>{s.detail}</pre>
            ) : null}
            {s.result ? <div style={{ ...MUTED, marginTop: 4 }}>{s.result}</div> : null}
          </div>
        </div>
      ))}
    </div>
  );
}

export default function AutoPage() {
  const { message } = AntApp.useApp();
  const [form] = Form.useForm();
  const [tasks, setTasks] = useState([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [editOpen, setEditOpen] = useState(false);
  const [current, setCurrent] = useState(null);
  const [runsOpen, setRunsOpen] = useState(false);
  const [runsTask, setRunsTask] = useState(null);
  const [runs, setRuns] = useState([]);
  const [detail, setDetail] = useState(null);
  const detailIdRef = useRef(null);

  const load = useCallback(async () => {
    try {
      const d = await api('GET', '/api/auto/tasks');
      setTasks(d.tasks || []);
    } catch (e) {
      message.error(e.message);
    } finally {
      setLoading(false);
    }
  }, [message]);

  useEffect(() => { load(); }, [load]);

  const loadRuns = useCallback(async (task) => {
    const d = await api('GET', `/api/auto/runs?task_id=${task.id}`);
    setRuns(d.runs || []);
    return d.runs || [];
  }, []);

  const openRuns = useCallback(async (task) => {
    setRunsTask(task);
    setRunsOpen(true);
    setDetail(null);
    detailIdRef.current = null;
    try {
      await loadRuns(task);
    } catch (e) {
      message.error(e.message);
    }
  }, [loadRuns, message]);

  /* 有任务在跑就轮询：让「执行步骤」逐条长出来，而不是跑完才一次性出现 */
  const hasRunning = runs.some((r) => r.status === 'running');
  useEffect(() => {
    if (!runsOpen || !hasRunning || !runsTask) return undefined;
    const timer = setInterval(async () => {
      try {
        await loadRuns(runsTask);
        if (detailIdRef.current) {
          const d = await api('GET', `/api/auto/runs/${detailIdRef.current}`);
          setDetail(d.run);
        }
      } catch (e) {
        console.warn('轮询执行进度失败', e);   // 留痕，不静默吞掉
      }
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [runsOpen, hasRunning, runsTask, loadRuns]);

  const openEdit = (task) => {
    setCurrent(task || null);
    form.setFieldsValue(task ? {
      name: task.name,
      goal: task.goal,
      kind: (task.schedule && task.schedule.kind) || 'daily',
      time: dayjs((task.schedule && task.schedule.time) || '09:00', 'HH:mm'),
      day: (task.schedule && task.schedule.day) || 0,
      url: (task.deliver && task.deliver.url) || '',
      method: (task.deliver && task.deliver.method) || 'POST',
      headers: headersToText(task.deliver && task.deliver.headers),
    } : {
      name: '', goal: '', kind: 'daily', time: dayjs('09:00', 'HH:mm'),
      day: 0, url: '', method: 'POST', headers: '',
    });
    setEditOpen(true);
  };

  const submit = async () => {
    let v;
    try {
      v = await form.validateFields();
    } catch (e) {
      return;   // 校验失败 antd 已在字段上标红
    }
    const schedule = {
      kind: v.kind,
      time: (v.time || dayjs('09:00', 'HH:mm')).format('HH:mm'),
    };
    if (v.kind === 'weekly') schedule.day = Number(v.day) || 0;
    const body = {
      name: v.name,
      goal: v.goal,
      schedule,
      deliver: {
        type: v.url ? 'http' : 'none',
        url: v.url || '',
        method: v.method || 'POST',
        headers: textToHeaders(v.headers),
      },
    };
    if (current) body.id = current.id;
    setSaving(true);
    try {
      await api('POST', '/api/auto/tasks/save', body);
      message.success(current ? '已保存' : '任务已创建');
      setEditOpen(false);
      await load();
    } catch (e) {
      message.error(e.message);
    } finally {
      setSaving(false);
    }
  };

  const runNow = async (task) => {
    try {
      const d = await api('POST', '/api/auto/tasks/run', { id: task.id });
      message.success('已开始执行，正在显示步骤');
      await openRuns(task);
      detailIdRef.current = d.run_id;
      const r = await api('GET', `/api/auto/runs/${d.run_id}`);
      setDetail(r.run);
      load();
    } catch (e) {
      message.error(e.message);
    }
  };

  const toggle = async (task, enabled) => {
    try {
      await api('POST', '/api/auto/tasks/toggle', { id: task.id, enabled });
      await load();
    } catch (e) {
      message.error(e.message);
    }
  };

  const remove = async (task) => {
    try {
      await api('POST', '/api/auto/tasks/delete', { id: task.id });
      message.success('已删除');
      await load();
    } catch (e) {
      message.error(e.message);
    }
  };

  const openDetail = async (run) => {
    detailIdRef.current = run.id;
    try {
      const d = await api('GET', `/api/auto/runs/${run.id}`);
      setDetail(d.run);
    } catch (e) {
      message.error(e.message);
    }
  };

  return (
    <div className="auto-page">
      <PageHead
        icon={<ThunderboltOutlined />}
        title="自动化任务"
        sub="到点由 AI 查本应用数据、生成报告并提交到指定接口"
        acts={(
          <Space>
            <Button icon={<ReloadOutlined />} loading={loading} onClick={load}>刷新</Button>
            <Button type="primary" icon={<PlusOutlined />} onClick={() => openEdit(null)}>
              新建任务
            </Button>
          </Space>
        )}
      />

      {!loading && !tasks.length ? (
        <Empty description="还没有自动化任务">
          <Button type="primary" onClick={() => openEdit(null)}>新建第一个任务</Button>
        </Empty>
      ) : null}

      <div style={{ padding: '0 4px' }}>
        {tasks.map((task) => (
          <div key={task.id} style={{
            border: '1px solid var(--border-1, #eee)', borderRadius: 10,
            padding: '12px 14px', marginBottom: 10,
          }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
              <b style={{ fontSize: 14 }}>{task.name}</b>
              <Tag>{scheduleText(task.schedule)}</Tag>
              <StatusTag status={task.last_status} />
              {task.last_run ? (
                <span style={MUTED}>
                  上次 {dayjs(task.last_run).format('MM-DD HH:mm')}
                </span>
              ) : null}
              <span style={{ flex: 1 }} />
              <Tooltip title={task.enabled ? '点击暂停' : '点击启用'}>
                <Switch size="small" checked={task.enabled}
                  onChange={(v) => toggle(task, v)} />
              </Tooltip>
              <Button size="small" icon={<CaretRightOutlined />}
                onClick={() => runNow(task)}>立即运行</Button>
              <Button size="small" icon={<HistoryOutlined />}
                onClick={() => openRuns(task)}>执行记录</Button>
              <Button size="small" icon={<EditOutlined />}
                onClick={() => openEdit(task)}>编辑</Button>
              <Popconfirm title="删除这个任务？" description="执行记录会一并删除。"
                okText="删除" cancelText="取消" okButtonProps={{ danger: true }}
                onConfirm={() => remove(task)}>
                <Button size="small" danger type="text" icon={<DeleteOutlined />} />
              </Popconfirm>
            </div>
            <div style={{ ...MUTED, marginTop: 6 }}>{task.goal}</div>
            {task.deliver && task.deliver.url ? (
              <div style={{ ...MUTED, marginTop: 4 }}>
                提交到 {task.deliver.method || 'POST'} {task.deliver.url}
              </div>
            ) : (
              <div style={{ ...MUTED, marginTop: 4 }}>未配置提交接口，仅本地留档</div>
            )}
          </div>
        ))}
      </div>

      <Modal
        open={editOpen}
        title={current ? '编辑任务' : '新建任务'}
        onCancel={() => setEditOpen(false)}
        onOk={submit}
        confirmLoading={saving}
        okText={current ? '保存' : '创建'}
        width={560}
        destroyOnClose
      >
        <Form form={form} layout="vertical" preserve={false}>
          <Form.Item name="name" label="任务名称"
            rules={[{ required: true, message: '给任务起个名字' }]}>
            <Input placeholder="例如：每日开发进展汇总" maxLength={120} />
          </Form.Item>
          <Form.Item name="goal" label="任务目标"
            extra="用一句话说清要做什么，AI 按这句话决定查什么数据、怎么组织报告"
            rules={[{ required: true, message: '告诉 AI 要做什么' }]}>
            <Input.TextArea rows={3} maxLength={1000}
              placeholder="例如：汇总今天的开发进展，按项目分组，列出完成的待办" />
          </Form.Item>
          <Space size={12} align="start">
            <Form.Item name="kind" label="执行频率">
              <Select style={{ width: 110 }}
                options={[{ value: 'daily', label: '每天' },
                  { value: 'weekly', label: '每周' }]} />
            </Form.Item>
            <Form.Item noStyle shouldUpdate={(p, c) => p.kind !== c.kind}>
              {({ getFieldValue }) => getFieldValue('kind') === 'weekly' ? (
                <Form.Item name="day" label="星期">
                  <Select style={{ width: 110 }}
                    options={WEEKDAYS.map((label, value) => ({ value, label }))} />
                </Form.Item>
              ) : null}
            </Form.Item>
            <Form.Item name="time" label="执行时刻">
              <TimePicker format="HH:mm" minuteStep={5} allowClear={false} />
            </Form.Item>
          </Space>
          <Form.Item name="url" label="提交接口（留空则只本地留档）"
            extra="报告生成后以 JSON 提交到这个地址">
            <Input placeholder="https://example.com/hook" />
          </Form.Item>
          <Form.Item noStyle shouldUpdate={(p, c) => p.url !== c.url}>
            {({ getFieldValue }) => getFieldValue('url') ? (
              <Space size={12} align="start">
                <Form.Item name="method" label="请求方法">
                  <Select style={{ width: 110 }}
                    options={[{ value: 'POST', label: 'POST' },
                      { value: 'PUT', label: 'PUT' }]} />
                </Form.Item>
                <Form.Item name="headers" label="请求头（每行一条 Key: Value）"
                  extra="值为 *** 表示保持已存的密钥，不改动">
                  <Input.TextArea rows={2} style={{ width: 320 }}
                    placeholder={'Authorization: Bearer xxx'} />
                </Form.Item>
              </Space>
            ) : null}
          </Form.Item>
        </Form>
      </Modal>

      <Drawer
        open={runsOpen}
        title={runsTask ? `${runsTask.name} · 执行记录` : '执行记录'}
        width={720}
        onClose={() => setRunsOpen(false)}
        destroyOnClose
      >
        <div style={{ display: 'flex', gap: 16 }}>
          <div style={{ flex: '0 0 260px', overflow: 'auto', maxHeight: '70vh' }}>
            {runs.length ? runs.map((r) => (
              <div key={r.id} onClick={() => openDetail(r)} style={{
                padding: '8px 10px', borderRadius: 8, cursor: 'pointer',
                marginBottom: 6,
                background: detail && detail.id === r.id ? 'var(--bg-2, #f0f0f0)' : 'transparent',
              }}>
                <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                  <StatusTag status={r.status} />
                  <span style={MUTED}>{r.trigger === 'manual' ? '手动' : '定时'}</span>
                </div>
                <div style={MUTED}>{dayjs(r.started_at).format('MM-DD HH:mm:ss')}</div>
                <div style={MUTED}>{r.step_count} 步</div>
              </div>
            )) : <Empty description="暂无执行记录" image={Empty.PRESENTED_IMAGE_SIMPLE} />}
          </div>
          <div style={{ flex: 1, minWidth: 0, maxHeight: '70vh', overflow: 'auto' }}>
            {detail ? (
              <>
                <div style={{ marginBottom: 10 }}>
                  <StatusTag status={detail.status} />
                  {detail.error ? (
                    <div style={{ color: 'var(--danger, #d4380d)', marginTop: 6 }}>
                      {detail.error}
                    </div>
                  ) : null}
                  {detail.deliver_msg ? (
                    <div style={MUTED}>投递：{detail.deliver_msg}</div>
                  ) : null}
                </div>
                <StepList run={detail} />
                {detail.output_md ? (
                  <div style={{ marginTop: 16 }}>
                    <b>生成结果</b>
                    <pre style={{
                      marginTop: 6, padding: 10, fontSize: 12, borderRadius: 6,
                      background: 'var(--bg-2, #f6f6f6)', whiteSpace: 'pre-wrap',
                      wordBreak: 'break-word', maxHeight: 320, overflow: 'auto',
                    }}>{detail.output_md}</pre>
                  </div>
                ) : null}
              </>
            ) : <div style={MUTED}>选择左侧一次执行查看步骤</div>}
          </div>
        </div>
      </Drawer>
    </div>
  );
}
