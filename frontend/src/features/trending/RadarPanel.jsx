import React, { useEffect, useId, useState } from 'react';
import {
  Alert, App, Button, Empty, Form, Input, InputNumber, Modal, Popconfirm,
  Segmented, Select, Space, Spin, Switch, TimePicker, Tooltip,
} from 'antd';
import {
  CheckOutlined, CheckSquareOutlined, ClockCircleOutlined, CloseOutlined, DeleteOutlined,
  EditOutlined, ExperimentOutlined, EyeInvisibleOutlined, GithubOutlined, PlusOutlined,
  ReloadOutlined, RobotOutlined, SearchOutlined, StarFilled, StarOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../../lib/api.js';
import { AI_MODE_OPTIONS } from './AiSearchPanel.jsx';
import { fmtStars, langColor } from './langColors.js';
import './RadarPanel.css';

const TASKS = '/api/trending/radars';
const HITS = '/api/trending/radar-hits';
const WEEKDAYS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
const SCHEDULES = [
  { value: 'daily', label: '每天' },
  { value: 'weekly', label: '每周' },
  { value: 'manual', label: '仅手动' },
];
const SORTS = [
  { value: 'found', label: '最新发现' },
  { value: 'stars', label: '星标 ↓' },
  { value: 'activity', label: '最近活跃 ↓' },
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

function sortHits(hits, sort) {
  const newestFirst = (a, b) => b.found_at - a.found_at || b.id - a.id;
  if (sort === 'stars') return hits.sort((a, b) => b.stars - a.stars || newestFirst(a, b));
  if (sort === 'activity') {
    return hits.sort((a, b) => (b.pushed_at || '').localeCompare(a.pushed_at || '') || newestFirst(a, b));
  }
  return hits.sort(newestFirst);
}

function RadarLanguage({ lang }) {
  return (
    <span className="trend-radar-language">
      <i aria-hidden="true" style={{ backgroundColor: langColor(lang) }} />
      {lang}
    </span>
  );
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

function RadarTaskCard({ task, busy, selected, onSelect, onEdit, onEnable, onRun, onDelete }) {
  const mode = AI_MODE_OPTIONS.find(({ value }) => value === task.mode)?.label;
  const scheduling = Boolean(task.enabled && task.schedule !== 'manual');
  const status = task.schedule === 'manual' ? '仅手动' : scheduling ? '定时开启' : '已暂停';
  const failed = task.last_status === 'error';
  return (
    <article className={`card trend-radar-card${selected ? ' is-selected' : ''}`} onClick={onSelect}>
      <div className="trend-radar-card-body">
        <div className="trend-radar-card-head">
          <h3>
            <button
              type="button" className="trend-radar-task-name" aria-pressed={selected}
              onClick={(event) => { event.stopPropagation(); onSelect(); }} title={task.name}
            >
              {task.name}
            </button>
          </h3>
          <div className="trend-radar-task-controls" onClick={(event) => event.stopPropagation()}>
            <span className={`trend-radar-chip trend-radar-status${scheduling ? ' is-scheduled' : ''}`}>
              <i aria-hidden="true" />{status}
            </span>
            <Switch
              aria-label={`启用 ${task.name} 的定时寻宝`} checked={Boolean(task.enabled)}
              size="small" onChange={onEnable} disabled={busy}
            />
          </div>
        </div>
        <p className="trend-radar-goal" title={task.goal}>{task.goal}</p>
        <div className="trend-radar-chips">
          {task.schedule !== 'manual' && (
            <span className="trend-radar-chip trend-radar-chip-accent"><ClockCircleOutlined />{scheduleLabel(task)}</span>
          )}
          {mode && <span className="trend-radar-chip">{mode}</span>}
          {task.language && <span className="trend-radar-chip"><RadarLanguage lang={task.language} /></span>}
          <span className="trend-radar-chip" title={`至少 ${task.min_stars} 颗星`}>≥ {fmtStars(task.min_stars)}★</span>
          {task.max_stale_months > 0 && <span className="trend-radar-chip">{task.max_stale_months} 月内</span>}
        </div>
      </div>
      <footer className="trend-radar-card-footer">
        <div className="trend-radar-last-run">
          {task.last_run_at ? (
            <>
              <time dateTime={dayjs(task.last_run_at).toISOString()} title={dayjs(task.last_run_at).format('YYYY-MM-DD HH:mm')}>
                {dayjs(task.last_run_at).format('MM-DD HH:mm')}
              </time>
              <span className={failed ? 'trend-radar-run-error' : undefined} title={task.last_error || undefined}>
                {failed ? '寻宝失败' : `新增 ${task.last_new_count} 个`}
              </span>
            </>
          ) : <span>尚未寻宝</span>}
          {task.unread_count > 0 && <span className="trend-radar-chip trend-radar-chip-accent">{task.unread_count} 条未读</span>}
        </div>
        <div className="trend-radar-task-actions" onClick={(event) => event.stopPropagation()}>
          <Button size="small" loading={busy} className="trend-radar-run" onClick={onRun}>立即寻宝</Button>
          <Tooltip title="编辑">
            <Button size="small" type="text" icon={<EditOutlined />} aria-label="编辑雷达" onClick={onEdit} disabled={busy} />
          </Tooltip>
          <Popconfirm
            title="删除这项寻宝雷达？" description="该雷达的发现记录也会删除。"
            okText="删除" cancelText="取消" onConfirm={onDelete} disabled={busy}
          >
            <Tooltip title="删除">
              <Button size="small" type="text" danger icon={<DeleteOutlined />} aria-label="删除雷达" disabled={busy} />
            </Tooltip>
          </Popconfirm>
        </div>
      </footer>
      {task.last_error && <div className="trend-radar-card-warning"><Alert type="warning" showIcon message={task.last_error} /></div>}
    </article>
  );
}

function RadarHit({ hit, taskName, fav, onOpen, onFav, onTodo, onEval, onIgnore, onRead }) {
  const descriptionId = useId();
  const favLabel = fav ? '取消收藏' : '收藏';
  const reason = hit.reason || hit.desc;
  const found = hit.found_at ? dayjs(hit.found_at) : null;
  return (
    <article className={`trend-radar-hit${hit.seen ? ' is-read' : ' is-unread'}`}>
      <button
        type="button" className="trend-radar-hit-main" onClick={onOpen}
        aria-label={`查看 ${hit.repo} 详情${hit.seen ? '' : '，未读'}`}
        aria-describedby={reason ? `${descriptionId}-reason ${descriptionId}-meta` : `${descriptionId}-meta`}
      >
        <span className="trend-radar-hit-title">
          <i className="trend-radar-hit-dot" aria-hidden="true" />
          <GithubOutlined />
          <strong className="trend-radar-repo">{hit.repo}</strong>
          {hit.tag && <span className="trend-radar-chip trend-radar-chip-accent">{hit.tag}</span>}
          {taskName && <span className="trend-radar-chip" title={taskName}>{taskName}</span>}
        </span>
        {reason && (
          <span className="trend-radar-reason" id={`${descriptionId}-reason`}>
            <RobotOutlined />
            <span>{reason}</span>
          </span>
        )}
        <span className="trend-radar-meta" id={`${descriptionId}-meta`}>
          {hit.lang && <RadarLanguage lang={hit.lang} />}
          {hit.pushed_at && <span>最近活跃 <time dateTime={hit.pushed_at}>{hit.pushed_at.slice(0, 10)}</time></span>}
          {found && <span>发现于 <time dateTime={found.toISOString()}>{found.format('MM-DD HH:mm')}</time></span>}
        </span>
      </button>
      <div className="trend-radar-hit-side">
        <span className="trend-radar-stars" title={`${Number(hit.stars).toLocaleString()} 颗星`}>
          <StarFilled />{fmtStars(hit.stars)}
        </span>
        <div className="trend-radar-hit-actions">
          <div className="trend-radar-secondary-actions">
            <Tooltip title="加入试用待办">
              <Button size="small" type="text" aria-label="加入试用待办" icon={<CheckSquareOutlined />} onClick={onTodo} />
            </Tooltip>
            {!hit.seen && (
              <Tooltip title="标为已读">
                <Button size="small" type="text" aria-label="标为已读" icon={<CheckOutlined />} onClick={onRead} />
              </Tooltip>
            )}
            <Tooltip title="忽略">
              <Button size="small" type="text" aria-label="忽略" icon={<EyeInvisibleOutlined />} onClick={onIgnore} />
            </Tooltip>
          </div>
          <div className="trend-radar-key-actions">
            {onEval && <Button size="small" icon={<ExperimentOutlined />} onClick={onEval}>Agent 评测</Button>}
            <Button size="small" onClick={onOpen}>详情</Button>
            <Tooltip title={favLabel}>
              <Button
                size="small" type={fav ? 'primary' : 'default'} ghost={fav} aria-label={favLabel}
                aria-pressed={Boolean(fav)} icon={fav ? <StarFilled /> : <StarOutlined />} onClick={onFav}
              />
            </Tooltip>
          </div>
        </div>
      </div>
    </article>
  );
}

export default function RadarPanel({ favs, onToggleFav, onOpenDetail, onCreateTodo, onEval, onRefreshFavs }) {
  const { message } = App.useApp();
  const [tasks, setTasks] = useState([]);
  const [hits, setHits] = useState([]);
  const [filter, setFilter] = useState(null);
  const [readFilter, setReadFilter] = useState('all');
  const [search, setSearch] = useState('');
  const [sort, setSort] = useState('found');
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
  const selectRadar = (id) => {
    setFilter(id);
    setCursors([]);
  };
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
  const selectedTask = taskNames.get(filter);
  const pageHits = filter === null ? hits : hits.filter((hit) => hit.task_id === filter);
  const pageUnread = pageHits.filter((hit) => !hit.seen).length;
  const query = search.trim().toLowerCase();
  const visibleHits = sortHits(pageHits.filter((hit) => (
    (readFilter === 'all' || !hit.seen)
    && (!query || [hit.repo, hit.reason || hit.desc, hit.lang].some((value) => value?.toLowerCase().includes(query)))
  )), sort);

  return (
    <div className="trend-radar">
      <header className="trend-toolbar card trend-radar-toolbar">
        <div className="trend-radar-summary">
          <strong>{tasks.length} 个雷达</strong>
          <span className={`trend-radar-chip${unread ? ' trend-radar-chip-accent' : ''}`}>{unread} 条未读</span>
          {selectedTask && (
            <button type="button" className="trend-radar-chip trend-radar-filter-pill"
              aria-label={`清除 ${selectedTask} 筛选`} title={`清除 ${selectedTask} 筛选`} onClick={() => selectRadar(null)}
            >
              <span>{selectedTask}</span><CloseOutlined />
            </button>
          )}
        </div>
        <div className="trend-radar-toolbar-actions">
          <Button size="small" type="text" icon={<ReloadOutlined />} onClick={refreshAll} loading={loading}>刷新</Button>
          <Button size="small" icon={<CheckOutlined />} disabled={!unread} loading={marking} onClick={markAll}>
            全部已读
          </Button>
          <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => setEditing(DEFAULT_TASK)}>新建寻宝雷达</Button>
        </div>
      </header>

      {error && <Alert type="error" showIcon message={error} />}
      {tasks.length > 0 && (
        <div className="trend-radar-tasks">
          {tasks.map((task) => (
            <RadarTaskCard
              key={task.id} task={task} busy={running[task.id]}
              selected={filter === task.id} onSelect={() => selectRadar(filter === task.id ? null : task.id)}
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
        <div className="trend-radar-feed-head">
          <div className="trend-radar-feed-title">
            <h3>发现记录</h3>
            <Segmented
              size="small" aria-label="筛选本页已读状态" name="radar-read-filter" value={readFilter}
              options={[{ value: 'all', label: '全部' }, { value: 'unread', label: `未读 (${pageUnread})` }]}
              onChange={setReadFilter}
            />
          </div>
          <div className="trend-radar-feed-controls">
            <Input
              size="small" className="trend-radar-search" prefix={<SearchOutlined />} allowClear
              value={search} aria-label="筛选本页发现记录" placeholder="筛仓库 / 推荐理由 / 语言…"
              onChange={(event) => setSearch(event.target.value)}
            />
            {tasks.length > 1 && (
              <Select
                size="small" className="trend-radar-select" aria-label="按雷达筛选发现记录" value={filter ?? 'all'}
                popupMatchSelectWidth={false}
                options={[{ label: '全部雷达', value: 'all' }, ...tasks.map((task) => ({ label: task.name, value: task.id }))]}
                onChange={(value) => selectRadar(value === 'all' ? null : value)}
              />
            )}
            <Select
              size="small" className="trend-radar-sort" aria-label="排序本页发现记录" value={sort}
              options={SORTS} onChange={setSort}
            />
          </div>
        </div>
        <Spin spinning={loading}>
          {!visibleHits.length && !error && !loading && (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={pageHits.length ? '本页没有符合筛选条件的记录' : '暂无发现记录'}
            />
          )}
          {visibleHits.map((hit) => {
            const item = { ...hit, full_name: hit.repo, ai_reason: hit.reason, ai_tag: hit.tag };
            return (
              <RadarHit
                key={hit.id} hit={hit} taskName={filter === null ? taskNames.get(hit.task_id) : undefined}
                fav={favs?.has(hit.repo)}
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
