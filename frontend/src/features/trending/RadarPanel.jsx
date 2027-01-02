import React, { useEffect, useState } from 'react';
import {
  Alert, App, Badge, Button, Empty, Form, Input, InputNumber, Modal, Popconfirm,
  Select, Space, Spin, Switch, Tag, TimePicker,
} from 'antd';
import {
  CheckSquareOutlined, PlusOutlined, RadarChartOutlined, ReloadOutlined,
  SearchOutlined, StarFilled, StarOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../../lib/api.js';
import { fmtTime } from '../../lib/util.js';
import { AI_MODE_OPTIONS } from './AiSearchPanel.jsx';
import './RadarPanel.css';

const TASKS = '/api/trending/radars';
const HITS = '/api/trending/radar-hits';
const WEEKDAYS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
const SCHEDULES = [
  { value: 'daily', label: '每天' },
  { value: 'weekly', label: '每周' },
  { value: 'manual', label: '仅手动' },
];
const PRESETS = [
  ['自托管工具', '好部署、适合个人或小团队的自托管工具', 'balanced'],
  ['AI Agent', '能在本机运行的开源 AI Agent 与工作流工具', 'active'],
  ['开源替代', '可离线使用的 Notion 开源替代品', 'alternative'],
  ['前端效率组件', '有文档和示例的前端交互组件与开发效率工具', 'rising'],
];
const DEFAULT_TASK = {
  name: '', goal: '', mode: 'balanced', language: '', min_stars: 50,
  max_stale_months: 12, exclude_keywords: [], schedule: 'daily', run_time: '09:30',
  run_weekday: 1, enabled: true, notify_inbox: true, notify_desktop: true,
};

function scheduleLabel(task) {
  if (task.schedule === 'manual') return '仅手动';
  const frequency = task.schedule === 'weekly' ? `每${WEEKDAYS[task.run_weekday - 1]}` : '每天';
  return `${frequency} ${task.run_time}`;
}

function RadarEditor({ task, saving, onSave, onClose }) {
  const [form] = Form.useForm();
  const schedule = Form.useWatch('schedule', form);
  const initial = {
    ...task,
    run_time: dayjs(`2000-01-01T${task.run_time}`),
    enabled: Boolean(task.enabled),
    notify_inbox: Boolean(task.notify_inbox),
    notify_desktop: Boolean(task.notify_desktop),
  };
  return (
    <Modal
      open title={task.id ? '编辑寻宝雷达' : '新建寻宝雷达'}
      okText="保存" cancelText="取消" confirmLoading={saving}
      onOk={() => form.submit()} onCancel={onClose}
    >
      <Form
        form={form} layout="vertical" initialValues={initial} disabled={saving}
        onFinish={(values) => onSave(task.id, {
          ...values, run_time: values.run_time?.format('HH:mm') || task.run_time,
        })}
      >
        <Space wrap className="trend-radar-presets">
          {PRESETS.map(([name, goal, mode]) => (
            <Button size="small" key={name} onClick={() => form.setFieldsValue({ name, goal, mode })}>
              {name}
            </Button>
          ))}
        </Space>
        <Form.Item name="name" label="雷达名称" rules={[{ required: true, whitespace: true, message: '请输入名称' }]}>
          <Input maxLength={100} />
        </Form.Item>
        <Form.Item name="goal" label="寻宝目标" rules={[{ required: true, whitespace: true, message: '请描述想找的项目' }]}>
          <Input.TextArea rows={3} maxLength={2000} placeholder="例如：能跨设备同步、支持离线阅读的自托管 RSS 阅读器" />
        </Form.Item>
        <div className="trend-radar-fields">
          <Form.Item name="mode" label="推荐模式"><Select options={AI_MODE_OPTIONS} /></Form.Item>
          <Form.Item name="language" label="编程语言"><Input maxLength={80} placeholder="留空不限" /></Form.Item>
          <Form.Item name="min_stars" label="最低 Star 数" rules={[{ required: true }]}>
            <InputNumber min={0} max={1000000000} precision={0} />
          </Form.Item>
          <Form.Item name="max_stale_months" label="最近活跃月数" extra="填 0 则不限" rules={[{ required: true }]}>
            <InputNumber min={0} max={1200} precision={0} />
          </Form.Item>
        </div>
        <Form.Item name="exclude_keywords" label="排除关键词" extra="按回车添加，匹配仓库名、描述与主题标签">
          <Select mode="tags" maxCount={50} tokenSeparators={[',', '，']} />
        </Form.Item>
        <div className="trend-radar-fields">
          <Form.Item name="schedule" label="寻宝频率"><Select options={SCHEDULES} /></Form.Item>
          {schedule !== 'manual' && (
            <Form.Item name="run_time" label="本地运行时间" rules={[{ required: true, message: '请选择运行时间' }]}>
              <TimePicker format="HH:mm" />
            </Form.Item>
          )}
          {schedule === 'weekly' && (
            <Form.Item name="run_weekday" label="每周运行日">
              <Select options={WEEKDAYS.map((label, i) => ({ value: i + 1, label }))} />
            </Form.Item>
          )}
        </div>
        <Space wrap>
          <Form.Item name="enabled" label="定时启用" valuePropName="checked"><Switch /></Form.Item>
          <Form.Item name="notify_inbox" label="收件箱通知" valuePropName="checked"><Switch /></Form.Item>
          <Form.Item name="notify_desktop" label="桌面通知" valuePropName="checked"><Switch /></Form.Item>
        </Space>
      </Form>
    </Modal>
  );
}

function RadarTaskCard({ task, busy, onEdit, onEnable, onRun, onDelete }) {
  const mode = AI_MODE_OPTIONS.find(({ value }) => value === task.mode)?.label;
  return (
    <article className="card trend-radar-card">
      <div className="trend-radar-row">
        <h3>{task.name}</h3>
        <Switch
          aria-label={`启用 ${task.name} 的定时寻宝`} checked={Boolean(task.enabled)}
          size="small" onChange={onEnable} disabled={busy}
        />
      </div>
      <p className="trend-radar-goal">{task.goal}</p>
      <Space wrap size={[2, 5]}>
        <Tag color="blue">{scheduleLabel(task)}</Tag>
        <Tag>{mode}</Tag>
        {task.language && <Tag>{task.language}</Tag>}
        <Tag>≥ {task.min_stars} Stars</Tag>
        {task.max_stale_months > 0 && <Tag>{task.max_stale_months} 个月内活跃</Tag>}
      </Space>
      <div className="trend-radar-meta">
        {task.last_run_at ? (
          <>
            <span>{fmtTime(task.last_run_at)}</span>
            <span>{task.last_status === 'error' ? '运行失败' : `新增 ${task.last_new_count} 个`}</span>
          </>
        ) : <span>尚未运行</span>}
        {task.unread_count > 0 && <span>{task.unread_count} 个未读</span>}
      </div>
      {task.last_error && <Alert type="warning" showIcon message={task.last_error} />}
      <Space wrap>
        <Button size="small" loading={busy} icon={<SearchOutlined />} onClick={onRun}>立即寻宝</Button>
        <Button size="small" type="text" disabled={busy} onClick={onEdit}>编辑</Button>
        <Popconfirm
          title="删除这项寻宝雷达？" description="该雷达的发现记录也会删除。"
          okText="删除" cancelText="取消" onConfirm={onDelete}
        >
          <Button size="small" type="text" danger disabled={busy}>删除</Button>
        </Popconfirm>
      </Space>
    </article>
  );
}

function RadarHit({ hit, taskName, fav, onOpen, onFav, onTodo, onEval, onIgnore, onRead }) {
  return (
    <article className="trend-radar-hit">
      <div className="trend-radar-hit-main">
        <div className="trend-radar-hit-title">
          {!hit.seen && <Badge status="processing" title="未读" />}
          <button type="button" className="trend-name trend-radar-repo" onClick={onOpen}>{hit.repo}</button>
          {hit.tag && <Tag color="geekblue">{hit.tag}</Tag>}
        </div>
        <div className="trend-radar-meta">
          <span><StarOutlined /> {Number(hit.stars).toLocaleString()}</span>
          {hit.lang && <span>{hit.lang}</span>}
          {hit.pushed_at && <span>最近活跃 {hit.pushed_at.slice(0, 10)}</span>}
          {taskName && <span>{taskName}</span>}
        </div>
        {(hit.reason || hit.desc) && <p>{hit.reason || hit.desc}</p>}
      </div>
      <Space wrap size={4}>
        <Button size="small" type="text" onClick={onOpen}>详情</Button>
        <Button size="small" type="text" icon={fav ? <StarFilled /> : <StarOutlined />} onClick={onFav}>
          {fav ? '取消收藏' : '收藏'}
        </Button>
        <Button size="small" type="text" onClick={onTodo}>加入试用待办</Button>
        {onEval && <Button size="small" type="text" onClick={onEval}>Agent 评测</Button>}
        {!hit.seen && <Button size="small" type="text" onClick={onRead}>标为已读</Button>}
        <Button size="small" type="text" onClick={onIgnore}>忽略</Button>
      </Space>
    </article>
  );
}

export default function RadarPanel({ favs, onToggleFav, onOpenDetail, onCreateTodo, onEval, onRefreshFavs }) {
  const { message } = App.useApp();
  const [tasks, setTasks] = useState([]);
  const [hits, setHits] = useState([]);
  const [filter, setFilter] = useState(null);
  const [cursors, setCursors] = useState([]);
  const [nextCursor, setNextCursor] = useState(null);
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [editing, setEditing] = useState(null);
  const [saving, setSaving] = useState(false);
  const [marking, setMarking] = useState(false);
  const [running, setRunning] = useState({});
  const before = cursors.at(-1);

  useEffect(() => {
    const abort = new AbortController();
    const options = { signal: abort.signal };
    const params = new URLSearchParams({ limit: '24' });
    if (filter) params.set('task_id', filter);
    if (before) params.set('before_id', before);
    setLoading(true);
    setError('');
    Promise.all([api('GET', TASKS, undefined, options), api('GET', `${HITS}?${params}`, undefined, options)])
      .then(([taskResult, hitResult]) => {
        if (abort.signal.aborted) return;
        setTasks(taskResult.tasks);
        setHits(hitResult.hits);
        setNextCursor(hitResult.next_before_id);
      })
      .catch((e) => { if (!abort.signal.aborted) setError(e.message); })
      .finally(() => { if (!abort.signal.aborted) setLoading(false); });
    return () => abort.abort();
  }, [filter, before, revision]);

  const refresh = () => setRevision((prev) => prev + 1);
  const refreshAll = async () => {
    setCursors([]);
    refresh();
    try {
      await onRefreshFavs?.();
    } catch (e) {
      message.error(e.message);
    }
  };

  const save = async (id, fields) => {
    setSaving(true);
    try {
      await api(id ? 'PUT' : 'POST', id ? `${TASKS}/${id}` : TASKS, fields);
      setEditing(null);
      refresh();
    } catch (e) {
      message.error(e.message);
    } finally {
      setSaving(false);
    }
  };

  const run = async (task) => {
    setRunning((prev) => ({ ...prev, [task.id]: true }));
    try {
      const result = await api('POST', `${TASKS}/${task.id}/run`);
      if (result.ok) {
        message.success(result.new_hits.length ? `发现 ${result.new_hits.length} 个新项目` : '本次没有发现新项目');
        setCursors([]);
      } else {
        message.error(result.error);
      }
    } catch (e) {
      message.error(e.message);
    } finally {
      setRunning((prev) => ({ ...prev, [task.id]: false }));
      refresh();
    }
  };

  const mutate = async (method, path, body) => {
    try {
      await api(method, path, body);
      refresh();
      return true;
    } catch (e) {
      message.error(e.message);
      return false;
    }
  };

  const markAll = async () => {
    setMarking(true);
    try {
      await mutate('POST', `${HITS}/mark-read`);
    } finally {
      setMarking(false);
    }
  };

  const markHit = (hit, patch) => mutate('POST', `${HITS}/${hit.id}/state`, patch);
  const taskNames = new Map(tasks.map((task) => [task.id, task.name]));
  const unread = tasks.reduce((total, task) => total + task.unread_count, 0);

  return (
    <div className="trend-radar">
      <header className="trend-radar-row">
        <h2><RadarChartOutlined /> 寻宝雷达</h2>
        <Space wrap>
          <Button icon={<ReloadOutlined />} onClick={refreshAll} loading={loading}>刷新</Button>
          <Button icon={<CheckSquareOutlined />} disabled={!unread} loading={marking} onClick={markAll}>
            全部标为已读{unread ? ` (${unread})` : ''}
          </Button>
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setEditing(DEFAULT_TASK)}>新建寻宝雷达</Button>
        </Space>
      </header>

      {error && <Alert type="error" showIcon message={error} />}
      {tasks.length > 0 && (
        <div className="trend-radar-tasks">
          {tasks.map((task) => (
            <RadarTaskCard
              key={task.id} task={task} busy={running[task.id]}
              onRun={() => run(task)} onEdit={() => setEditing(task)}
              onEnable={(enabled) => mutate('PUT', `${TASKS}/${task.id}`, { enabled })}
              onDelete={async () => {
                if (await mutate('DELETE', `${TASKS}/${task.id}`)) {
                  if (filter === task.id) setFilter(null);
                  setCursors([]);
                }
              }}
            />
          ))}
        </div>
      )}

      <section className="card trend-radar-feed" aria-label="雷达发现记录">
        <div className="trend-radar-row trend-radar-feed-head">
          <h3>发现记录</h3>
          {(tasks.length > 1 || filter !== null) && (
            <Select
              size="small" aria-label="按雷达筛选发现记录" value={filter ?? undefined}
              placeholder="全部雷达" allowClear popupMatchSelectWidth={false}
              options={tasks.map((task) => ({ label: task.name, value: task.id }))}
              onChange={(value) => { setFilter(value ?? null); setCursors([]); }}
            />
          )}
        </div>
        <Spin spinning={loading}>
          {!hits.length && !error && !loading && (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={tasks.length ? '暂无发现记录' : '新建雷达后即可开始寻宝'} />
          )}
          {hits.map((hit) => {
            const item = { ...hit, full_name: hit.repo, ai_reason: hit.reason, ai_tag: hit.tag };
            return (
              <RadarHit
                key={hit.id} hit={hit} taskName={taskNames.get(hit.task_id)} fav={favs?.has(hit.repo)}
                onOpen={() => { onOpenDetail(hit.repo, item); if (!hit.seen) markHit(hit, { seen: true }); }}
                onFav={() => onToggleFav(item)} onTodo={() => onCreateTodo(item)}
                onEval={onEval ? () => onEval(item) : undefined}
                onRead={() => markHit(hit, { seen: true })}
                onIgnore={() => markHit(hit, { dismissed: true })}
              />
            );
          })}
        </Spin>
        {(before || nextCursor) && (
          <Space className="trend-radar-pages">
            <Button size="small" disabled={!before || loading} onClick={() => setCursors(cursors.slice(0, -1))}>上一页</Button>
            <Button size="small" disabled={!nextCursor || loading} onClick={() => setCursors([...cursors, nextCursor])}>下一页</Button>
          </Space>
        )}
      </section>
      {editing && <RadarEditor task={editing} saving={saving} onSave={save} onClose={() => { if (!saving) setEditing(null); }} />}
    </div>
  );
}
