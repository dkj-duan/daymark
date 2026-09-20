import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Button, Checkbox, DatePicker, Empty, Input, Modal, Popconfirm,
  Segmented, Select, Tooltip,
} from 'antd';
import {
  CheckOutlined, CheckSquareOutlined, ClearOutlined, ClockCircleOutlined, DeleteOutlined,
  EditOutlined, PlusOutlined, PushpinFilled, PushpinOutlined,
  ReloadOutlined, RightOutlined, SearchOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../api.js';
import { PageLoading, PageError, FreshAt, BackToTop } from '../ui.jsx';
import { useInfiniteScroll, debounce } from '../hooks.js';

const PAGE_SIZE = 50;
const REPEAT_LABEL = { daily: '每天', weekly: '每周', weekdays: '工作日', monthly: '每月' };
const PRIORITY = {
  2: { label: '高', cls: 'high' },
  1: { label: '中', cls: 'mid' },
  0: { label: '低', cls: 'low' },
};

function parseSubtasks(item) {
  try {
    const arr = JSON.parse(item.subtasks || '[]');
    return Array.isArray(arr) ? arr : [];
  } catch {
    return [];
  }
}

function dueInfo(it, now) {
  if (!it.due_at) return null;
  const d = dayjs(it.due_at);
  const overdue = !it.done && it.due_at < now;
  const today = d.isSame(dayjs(), 'day');
  const hm = d.format('HH:mm');
  let text;
  if (d.isSame(now, 'day') || (it.due_at < now && d.isSame(dayjs(now - 86400000), 'day'))) {
    text = `今天 ${hm}`;
  } else if (d.isSame(dayjs().add(1, 'day'), 'day')) {
    text = `明天 ${hm}`;
  } else {
    text = d.format('M月D日 HH:mm');
  }
  return { text, overdue, today };
}

/* ---------- 子任务行 ---------- */

function SubtaskRow({ it, disabled, onToggle, onDelete }) {
  return (
    <div className="todo-sub">
      <Checkbox
        checked={!!it.done}
        disabled={disabled}
        onChange={() => onToggle(it.id)}
      />
      <span className={`todo-sub-title${it.done ? ' done' : ''}`}>{it.title}</span>
      <Button
        size="small"
        type="text"
        danger
        icon={<DeleteOutlined />}
        disabled={disabled}
        onClick={() => onDelete(it.id)}
      />
    </div>
  );
}

/* ---------- 单条待办 ---------- */

function TodoRow({ it, now, expanded, onToggleExpand, onToggle, onPin, onDelete,
  onEdit, onSubToggle, onSubAdd, onSubDelete, busy }) {
  const subs = parseSubtasks(it);
  const subDone = subs.filter((s) => s.done).length;
  const open = expanded.has(it.id);
  const due = dueInfo(it, now);
  const pri = PRIORITY[it.priority] || PRIORITY[1];
  return (
    <div className={`todo-row${it.pinned ? ' pinned' : ''}${it.done ? ' done' : ''}`}>
      <div className="todo-row-main">
        <button
          type="button"
          className="todo-check-btn"
          aria-label={it.done ? '标记未完成' : '标记完成'}
          disabled={busy}
          onClick={() => onToggle(it)}
        >
          {it.done && <CheckOutlined />}
        </button>
        <div className="todo-row-body" onClick={() => onToggleExpand(it.id)} title="点击展开子任务">
          <div className="todo-title-line">
            <span className={`todo-title${it.done ? ' done' : ''}`}>{it.title}</span>
            {it.priority !== 1 && (
              <span className={`todo-pri ${pri.cls}`}>{pri.label}</span>
            )}
            {it.repeat && <span className="todo-repeat">{REPEAT_LABEL[it.repeat] || it.repeat}</span>}
            {subs.length > 0 && (
              <span className={`todo-sub-count${subDone === subs.length ? ' all' : ''}`}>
                {subDone}/{subs.length}
              </span>
            )}
            <span className={`todo-expand-arrow${open ? ' open' : ''}`}><RightOutlined /></span>
          </div>
          <div className="todo-meta-line">
            {due && (
              <span className={`todo-due${due.overdue ? ' overdue' : due.today ? ' today' : ''}`}>
                <ClockCircleOutlined /> {due.overdue ? '已逾期 · ' : ''}{due.text}
              </span>
            )}
            {it.tags && it.tags.split(',').filter(Boolean).map((t) => (
              <span className="todo-tag" key={t}>#{t}</span>
            ))}
            {it.remind_at && !it.done && (
              <span className="todo-remind"><ThunderboltOutlined /> 提醒 {dayjs(it.remind_at).format('M月D日 HH:mm')}</span>
            )}
            {it.notes && <span className="todo-notes" title={it.notes}>{it.notes}</span>}
          </div>
          {open && (
            <div className="todo-subs" onClick={(e) => e.stopPropagation()}>
              {subs.map((s) => (
                <SubtaskRow
                  key={s.id}
                  it={s}
                  disabled={busy}
                  onToggle={(sid) => onSubToggle(it, sid)}
                  onDelete={(sid) => onSubDelete(it, sid)}
                />
              ))}
              <Input
                size="small"
                className="todo-sub-add"
                placeholder="添加子任务，回车确认…"
                prefix={<PlusOutlined style={{ color: 'var(--text3)' }} />}
                disabled={busy}
                onPressEnter={(e) => {
                  const v = e.target.value.trim();
                  if (v) { onSubAdd(it, v); e.target.value = ''; }
                }}
              />
            </div>
          )}
        </div>
      </div>
      <div className="todo-row-acts" onClick={(e) => e.stopPropagation()}>
        <Tooltip title={it.pinned ? '取消置顶' : '置顶'}>
          <Button
            size="small"
            type="text"
            icon={it.pinned ? <PushpinFilled style={{ color: 'var(--primary)' }} /> : <PushpinOutlined />}
            onClick={() => onPin(it)}
          />
        </Tooltip>
        <Tooltip title="编辑">
          <Button size="small" type="text" icon={<EditOutlined />} onClick={() => onEdit(it)} />
        </Tooltip>
        <Popconfirm
          title="删除这条待办？"
          okText="删除"
          cancelText="取消"
          onConfirm={() => onDelete(it)}
        >
          <Tooltip title="删除">
            <Button size="small" type="text" danger icon={<DeleteOutlined />} />
          </Tooltip>
        </Popconfirm>
      </div>
    </div>
  );
}

/* ---------- 新建/编辑弹窗 ---------- */

function TodoModal({ open, editing, tags, onOk, onCancel }) {
  const [title, setTitle] = useState('');
  const [notes, setNotes] = useState('');
  const [priority, setPriority] = useState(1);
  const [due, setDue] = useState(null);
  const [remind, setRemind] = useState(null);
  const [repeat, setRepeat] = useState('');
  const [tagList, setTagList] = useState([]);
  const [subs, setSubs] = useState([]);
  const [subInput, setSubInput] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!open) return;
    if (editing) {
      setTitle(editing.title || '');
      setNotes(editing.notes || '');
      setPriority(editing.priority ?? 1);
      setDue(editing.due_at ? dayjs(editing.due_at) : null);
      setRemind(editing.remind_at ? dayjs(editing.remind_at) : null);
      setRepeat(editing.repeat || '');
      setTagList((editing.tags || '').split(',').filter(Boolean));
      setSubs(parseSubtasks(editing));
    } else {
      setTitle(''); setNotes(''); setPriority(1); setDue(null);
      setRemind(null); setRepeat(''); setTagList([]); setSubs([]);
    }
    setSubInput('');
  }, [open, editing]);

  const addSub = () => {
    const v = subInput.trim();
    if (!v) return;
    setSubs((prev) => [...prev, { id: Date.now() + Math.random(), title: v, done: false }]);
    setSubInput('');
  };

  const ok = async () => {
    if (!title.trim()) return;
    setSaving(true);
    try {
      await onOk({
        title: title.trim(),
        notes: notes.trim(),
        priority,
        due_at: due ? due.valueOf() : null,
        remind_at: remind ? remind.valueOf() : null,
        repeat,
        tags: tagList.join(','),
        subtasks: subs,
      });
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open={open}
      title={editing ? '编辑待办' : '新建待办'}
      width={520}
      okText={editing ? '保存' : '创建'}
      cancelText="取消"
      confirmLoading={saving}
      okButtonProps={{ disabled: !title.trim() }}
      onOk={ok}
      onCancel={onCancel}
      destroyOnClose
    >
      <div className="todo-form">
        <Input
          autoFocus
          placeholder="要做什么？"
          value={title}
          maxLength={200}
          onChange={(e) => setTitle(e.target.value)}
          onPressEnter={ok}
        />
        <Input.TextArea
          placeholder="备注（可留空）"
          value={notes}
          maxLength={2000}
          autoSize={{ minRows: 2, maxRows: 5 }}
          onChange={(e) => setNotes(e.target.value)}
        />
        <div className="todo-form-grid">
          <div className="todo-form-item">
            <label>优先级</label>
            <Segmented
              value={priority}
              onChange={(v) => setPriority(v)}
              options={[{ label: '低', value: 0 }, { label: '中', value: 1 }, { label: '高', value: 2 }]}
            />
          </div>
          <div className="todo-form-item">
            <label>重复</label>
            <Select
              value={repeat}
              onChange={setRepeat}
              style={{ width: '100%' }}
              options={[
                { value: '', label: '不重复' },
                { value: 'daily', label: '每天' },
                { value: 'weekly', label: '每周' },
                { value: 'weekdays', label: '工作日' },
                { value: 'monthly', label: '每月' },
              ]}
            />
          </div>
        </div>
        <div className="todo-form-grid">
          <div className="todo-form-item">
            <label>截止时间</label>
            <DatePicker
              showTime={{ format: 'HH:mm' }}
              format="YYYY-MM-DD HH:mm"
              value={due}
              onChange={setDue}
              style={{ width: '100%' }}
            />
          </div>
          <div className="todo-form-item">
            <label>提醒时间</label>
            <DatePicker
              showTime={{ format: 'HH:mm' }}
              format="YYYY-MM-DD HH:mm"
              value={remind}
              onChange={setRemind}
              style={{ width: '100%' }}
              placeholder="不提醒"
            />
          </div>
        </div>
        <div className="todo-form-item">
          <label>标签</label>
          <Select
            mode="tags"
            value={tagList}
            onChange={setTagList}
            placeholder="回车添加，如：工作"
            style={{ width: '100%' }}
            options={tags.map((t) => ({ value: t, label: `#${t}` }))}
            maxTagCount={5}
          />
        </div>
        <div className="todo-form-item">
          <label>子任务{subs.length > 0 && `（${subs.filter((s) => s.done).length}/${subs.length}）`}</label>
          <div className="todo-form-subs">
            {subs.map((s, i) => (
              <div className="todo-form-sub" key={s.id}>
                <Checkbox
                  checked={!!s.done}
                  onChange={(e) => setSubs((prev) => prev.map(
                    (x, j) => (j === i ? { ...x, done: e.target.checked } : x)))}
                />
                <span className={`todo-sub-title${s.done ? ' done' : ''}`}>{s.title}</span>
                <Button
                  size="small"
                  type="text"
                  danger
                  icon={<DeleteOutlined />}
                  onClick={() => setSubs((prev) => prev.filter((_, j) => j !== i))}
                />
              </div>
            ))}
            <Input
              size="small"
              placeholder="添加子任务，回车确认…"
              prefix={<PlusOutlined style={{ color: 'var(--text3)' }} />}
              value={subInput}
              onChange={(e) => setSubInput(e.target.value)}
              onPressEnter={addSub}
              onBlur={addSub}
            />
          </div>
        </div>
      </div>
    </Modal>
  );
}

/* ---------- 待办页 ---------- */

const VIEWS = [
  { label: '全部', value: 'all' },
  { label: '今天', value: 'today' },
  { label: '即将到来', value: 'upcoming' },
  { label: '已完成', value: 'done' },
];

export default function TodoPage({ initialQ = '' }) {
  const { message, modal } = AntApp.useApp();
  const [items, setItems] = useState(null);
  const [total, setTotal] = useState(0);
  const [counts, setCounts] = useState({ today: 0, overdue: 0, upcoming: 0, done: 0 });
  const [freshAt, setFreshAt] = useState(null);
  const [loadError, setLoadError] = useState(false);
  const [qInput, setQInput] = useState(initialQ);
  const [q, setQ] = useState(initialQ);
  const [view, setView] = useState('all');
  const [priority, setPriority] = useState('');
  const [tag, setTag] = useState('');
  const [busy, setBusy] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [expanded, setExpanded] = useState(() => new Set());
  const [now, setNow] = useState(() => Date.now());
  const pageRef = useRef(1);
  const reqRef = useRef(0);
  const listRef = useRef(null);

  const debouncedQ = useRef(debounce((v) => setQ(v), 300)).current;
  useEffect(() => () => debouncedQ.cancel(), [debouncedQ]);
  useEffect(() => { debouncedQ(qInput.trim()); }, [qInput, debouncedQ]);
  // 全局搜索跳转带入关键词（#/todo?q=...）
  useEffect(() => {
    if (initialQ) { setQInput(initialQ); setQ(initialQ); }
  }, [initialQ]);
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 60000); // 逾期态随时间刷新
    return () => clearInterval(t);
  }, []);

  const fetchPage = useCallback(async (page, { reset = false } = {}) => {
    const rid = ++reqRef.current;
    const params = new URLSearchParams();
    params.set('page', String(page));
    params.set('page_size', String(PAGE_SIZE));
    params.set('view', view);
    if (q) params.set('q', q);
    if (priority !== '') params.set('priority', priority);
    if (tag) params.set('tag', tag);
    try {
      const d = await api('GET', `/api/todos?${params.toString()}`);
      if (rid !== reqRef.current) return;
      const list = d.items || [];
      setTotal(d.total || 0);
      setCounts(d.counts || { today: 0, overdue: 0, upcoming: 0, done: 0 });
      setItems((prev) => (reset || page === 1 ? list : [...(prev || []), ...list]));
      pageRef.current = page;
      setFreshAt(Date.now());
      setLoadError(false);
    } catch (e) {
      if (rid !== reqRef.current) return;
      if (page === 1) {
        setLoadError(true);
        message.error(e.message);
      }
    }
  }, [view, q, priority, tag, message]);

  const load = useCallback(async () => {
    setBusy(true);
    await fetchPage(1, { reset: true });
    setBusy(false);
  }, [fetchPage]);

  useEffect(() => { load(); }, [load]);

  const loadMore = useCallback(async () => {
    if (loadingMore || pageRef.current * PAGE_SIZE >= total) return;
    setLoadingMore(true);
    await fetchPage(pageRef.current + 1);
    setLoadingMore(false);
  }, [fetchPage, loadingMore, total]);

  const hasMore = useMemo(() => (items?.length || 0) < total, [items, total]);
  useInfiniteScroll(listRef, { onLoadMore: loadMore, hasMore, loading: loadingMore });

  const tags = useMemo(() => {
    const set = new Set();
    (items || []).forEach((it) => String(it.tags || '').split(',')
      .forEach((t) => { if (t.trim()) set.add(t.trim()); }));
    return [...set];
  }, [items]);

  const patchItem = (it, fields) => {
    setItems((prev) => (prev || []).map((x) => (x.id === it.id ? { ...x, ...fields } : x)));
  };

  const refreshCounts = useCallback(async () => {
    // 计数永远是服务端真值：视图桶（今天/逾期/即将到来）依赖本地时区与当前时刻，
    // 前端自行加减极易算错（如把"明天到期"的完成错算进"今天"）
    try {
      const d = await api('GET', '/api/todos?page=1&page_size=1&view=all');
      if (d.counts) setCounts(d.counts);
    } catch { /* 非关键，下次刷新会校正 */ }
  }, []);

  const toggleItem = async (it) => {
    try {
      const d = await api('POST', `/api/todos/${it.id}/toggle`, {});
      const next = d.item;
      if (!next) return;
      // 视图感知：当前视图不再容纳该条目时将其移出列表
      // （全部/今天/即将到来 只显示未完成；已完成视图只显示完成的）
      const showsDone = view === 'done';
      const leave = next.done !== showsDone;
      if (leave) {
        setItems((prev) => (prev || []).filter((x) => x.id !== it.id));
        setTotal((t) => Math.max(0, t - 1));
      } else {
        patchItem(it, next);
      }
      refreshCounts();
      if (!it.done && it.repeat) message.success('已完成，已生成下一次待办');
    } catch (e) {
      message.error(e.message || '操作失败');
    }
  };

  const pinItem = async (it) => {
    try {
      await api('POST', `/api/todos/${it.id}/pin`, { pinned: !it.pinned });
      patchItem(it, { pinned: !it.pinned });
      load();
    } catch (e) {
      message.error(e.message || '操作失败');
    }
  };

  const deleteItem = async (it) => {
    try {
      await api('DELETE', `/api/todos/${it.id}`);
      setItems((prev) => (prev || []).filter((x) => x.id !== it.id));
      setTotal((t) => Math.max(0, t - 1));
      message.success('已删除');
    } catch (e) {
      message.error(e.message || '删除失败');
    }
  };

  const saveSubs = async (it, subs) => {
    try {
      const d = await api('PUT', `/api/todos/${it.id}`, { subtasks: subs });
      patchItem(it, d.item || { subtasks: JSON.stringify(subs) });
    } catch (e) {
      message.error(e.message || '子任务保存失败');
    }
  };

  const onSubToggle = (it, sid) => {
    const subs = parseSubtasks(it).map((s) => (s.id === sid ? { ...s, done: !s.done } : s));
    saveSubs(it, subs);
  };
  const onSubDelete = (it, sid) => {
    saveSubs(it, parseSubtasks(it).filter((s) => s.id !== sid));
  };
  const onSubAdd = (it, title) => {
    saveSubs(it, [...parseSubtasks(it), { id: Date.now() + Math.random(), title, done: false }]);
  };

  const submitModal = async (fields) => {
    try {
      if (editing) {
        const d = await api('PUT', `/api/todos/${editing.id}`, fields);
        patchItem(editing, d.item || fields);
        message.success('已保存');
      } else {
        await api('POST', '/api/todos', fields);
        message.success('已创建');
      }
      setModalOpen(false);
      setEditing(null);
      load();
    } catch (e) {
      message.error(e.message || '保存失败');
    }
  };

  const [quickInput, setQuickInput] = useState('');
  const [quickSaving, setQuickSaving] = useState(false);
  const quickAdd = async () => {
    const v = quickInput.trim();
    if (!v) return;
    setQuickSaving(true);
    try {
      await api('POST', '/api/todos', { title: v });
      setQuickInput('');
      message.success('已添加');
      load();
    } catch (e) {
      message.error(e.message || '添加失败');
    }
    setQuickSaving(false);
  };

  // 列表分组：全部/今天视图下按 逾期→今天→即将到来 分组展示
  const groups = useMemo(() => {
    if (view === 'done') return [{ key: 'done', label: '已完成', items: items || [] }];
    if (!items) return [];
    const dayStart = dayjs().startOf('day').valueOf();
    const dayEnd = dayjs().add(1, 'day').startOf('day').valueOf();
    const out = [];
    const push = (key, label, cls, items2) => {
      if (items2.length) out.push({ key, label, cls, items: items2 });
    };
    if (view === 'upcoming') {
      push('upcoming', '即将到来', '', items);
      return out;
    }
    push('overdue', '已逾期', 'overdue', items.filter((t) => t.due_at && t.due_at < dayStart));
    push('today', '今天', 'today', items.filter(
      (t) => t.due_at && t.due_at >= dayStart && t.due_at < dayEnd));
    push('upcoming', '稍后 / 无日期', '', items.filter((t) => !t.due_at || t.due_at >= dayEnd));
    return out;
  }, [items, view]);

  const clearDone = () => {
    modal.confirm({
      title: '清除全部已完成待办？',
      width: 440,
      content: `将删除 ${counts.done} 条已完成的待办，未完成的不受影响。`,
      okText: '清除',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: async () => {
        try {
          const d = await api('POST', '/api/todos/clear-done', {});
          message.success(`已清除 ${d.removed || 0} 条`);
          load();
        } catch (e) {
          message.error(e.message || '清除失败');
        }
      },
    });
  };

  if (items === null && loadError) return <PageError onRetry={load} />;
  if (items === null) return <PageLoading minHeight={200} />;

  return (
    <div className="page-screen todo-screen">
      <header className="fit-none clip-head">
        <div className="clip-head-top">
          <div className="clip-head-title">
            <span className="clip-head-ico"><CheckSquareOutlined /></span>
            <h1 className="page-title" style={{ margin: 0 }}>
              待办
              <span className="sub">要做什么记下来，到点提醒、完成即滚动，专注每一天</span>
            </h1>
          </div>
          <FreshAt time={freshAt} />
          <Button icon={<ReloadOutlined spin={busy} />} loading={busy} onClick={load}>
            刷新
          </Button>
          <Button danger icon={<ClearOutlined />} disabled={!counts.done} onClick={clearDone}>
            清除已完成
          </Button>
          <Button
            type="primary"
            icon={<PlusOutlined />}
            onClick={() => { setEditing(null); setModalOpen(true); }}
          >
            新建待办
          </Button>
        </div>

        <div className="clip-metrics todo-grid" aria-label="待办概览">
          <button type="button" className={`clip-metric todo-metric${view === 'all' ? ' on' : ''}`}
            onClick={() => setView('all')}>
            <b>{counts.today + counts.upcoming}</b><span>未完成</span>
          </button>
          <button type="button" className={`clip-metric todo-metric${view === 'today' ? ' on' : ''}`}
            onClick={() => setView('today')}>
            <b>{counts.today}</b><span>今天（含逾期 {counts.overdue}）</span>
          </button>
          <button type="button" className={`clip-metric todo-metric${view === 'upcoming' ? ' on' : ''}`}
            onClick={() => setView('upcoming')}>
            <b>{counts.upcoming}</b><span>即将到来</span>
          </button>
          <button type="button" className={`clip-metric todo-metric${view === 'done' ? ' on' : ''}`}
            onClick={() => setView('done')}>
            <b>{counts.done}</b><span>已完成</span>
          </button>
        </div>
      </header>

      <div className="clip-body card">
        <div className="todo-quickadd">
          <PlusOutlined className="tqa-ico" />
          <input
            value={quickInput}
            maxLength={200}
            placeholder="添加待办，回车确认…"
            onChange={(e) => setQuickInput(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') quickAdd(); }}
          />
          <Button
            type="primary"
            size="small"
            disabled={!quickInput.trim()}
            loading={quickSaving}
            onClick={quickAdd}
          >
            添加
          </Button>
        </div>

        <div className="clip-toolbar">
          <Input
            allowClear
            prefix={<SearchOutlined style={{ color: 'var(--text3)' }} />}
            placeholder="搜索标题或备注…"
            value={qInput}
            onChange={(e) => setQInput(e.target.value)}
          />
          <Segmented value={view} onChange={setView} options={VIEWS} />
          <Select
            allowClear
            value={priority === '' ? undefined : priority}
            onChange={(v) => setPriority(v === undefined ? '' : String(v))}
            placeholder="优先级"
            style={{ width: 110 }}
            options={[
              { value: 2, label: '仅高' },
              { value: 1, label: '仅中' },
              { value: 0, label: '仅低' },
            ]}
          />
          <Select
            allowClear
            value={tag || undefined}
            onChange={(v) => setTag(v || '')}
            placeholder="标签"
            style={{ width: 130 }}
            options={tags.map((t) => ({ value: t, label: `#${t}` }))}
          />
        </div>

        <div className="todo-list" ref={listRef}>
          {groups.length === 0 ? (
            <Empty
              style={{ padding: '56px 0' }}
              imageStyle={{ height: 72 }}
              description={q || priority !== '' || tag
                ? '没有匹配的待办'
                : view === 'done'
                  ? '还没有已完成的待办'
                  : 'great！没有待办。在上方输入框快速记一件要做的事。'}
            />
          ) : groups.map((g) => (
            <div key={g.key} className="todo-group">
              <div className={`todo-group-head${g.cls ? ` is-${g.cls}` : ''}`}>
                <span>{g.label}</span>
                <b>{g.items.length}</b>
              </div>
              {g.items.map((it) => (
                <TodoRow
                  key={it.id}
                  it={it}
                  now={now}
                  busy={busy}
                  expanded={expanded}
                  onToggleExpand={(id) => setExpanded((prev) => {
                    const next = new Set(prev);
                    if (next.has(id)) next.delete(id);
                    else next.add(id);
                    return next;
                  })}
                  onToggle={toggleItem}
                  onPin={pinItem}
                  onDelete={deleteItem}
                  onEdit={(t) => { setEditing(t); setModalOpen(true); }}
                  onSubToggle={onSubToggle}
                  onSubAdd={onSubAdd}
                  onSubDelete={onSubDelete}
                />
              ))}
            </div>
          ))}
          {hasMore && !loadingMore && <div className="scroll-load-end"><span className="scroll-load-text">下拉加载更多…</span></div>}
          {loadingMore && <div className="scroll-load-end"><span className="scroll-load-text">加载中…</span></div>}
          {!hasMore && items.length > 0 && (
            <div className="scroll-load-end"><span className="scroll-load-text">已显示全部 {items.length} 条</span></div>
          )}
        </div>
        <BackToTop containerRef={listRef} />
      </div>

      <TodoModal
        open={modalOpen}
        editing={editing}
        tags={tags}
        onOk={submitModal}
        onCancel={() => { setModalOpen(false); setEditing(null); }}
      />
    </div>
  );
}
