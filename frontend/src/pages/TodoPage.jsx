import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Button, Checkbox, DatePicker, Drawer, Empty, Input, Modal, Popconfirm,
  Segmented, Select, Tooltip,
} from 'antd';
import {
  CheckOutlined, CheckSquareOutlined, ClearOutlined, ClockCircleOutlined, DeleteOutlined,
  EditOutlined, InfoCircleOutlined, PlusOutlined, PushpinFilled, PushpinOutlined,
  ReloadOutlined, RightOutlined, SearchOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../api.js';
import { fmtAgo } from '../util.js';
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
  onEdit, onDetail, onSubToggle, onSubAdd, onSubDelete, busy, out }) {
  const subs = parseSubtasks(it);
  const subDone = subs.filter((s) => s.done).length;
  const open = expanded.has(it.id);
  const due = dueInfo(it, now);
  const pri = PRIORITY[it.priority] || PRIORITY[1];
  return (
    <div className={`todo-row${it.pinned ? ' pinned' : ''}${it.done ? ' done' : ''}${out ? ' is-out' : ''}`}>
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
            <span
              className={`todo-title${it.done ? ' done' : ''}`}
              title="点击查看详情"
              onClick={(e) => { e.stopPropagation(); onDetail(it); }}
            >
              {it.title}
            </span>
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
        <Tooltip title="详情">
          <Button size="small" type="text" icon={<InfoCircleOutlined />} onClick={() => onDetail(it)} />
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

/* ---------- 待办详情抽屉 ---------- */

function todoStatus(it) {
  if (it.done) return { label: '已完成', cls: 'done' };
  if (it.due_at && it.due_at < Date.now()) return { label: '已逾期', cls: 'overdue' };
  return { label: '进行中', cls: 'doing' };
}

function DetailSec({ label, children }) {
  return (
    <div className="todo-detail-sec">
      <div className="tds-label">{label}</div>
      {children}
    </div>
  );
}

function TodoDetailDrawer({ it, onClose, onToggle, onEdit, onDelete, onPin, busy }) {
  if (!it) return null;
  const subs = parseSubtasks(it);
  const subDone = subs.filter((s) => s.done).length;
  const pri = PRIORITY[it.priority] || PRIORITY[1];
  const status = todoStatus(it);
  const fmt = (v) => (v ? dayjs(v).format('YYYY-MM-DD HH:mm') : '—');
  return (
    <Drawer
      open
      onClose={onClose}
      width={440}
      title={(
        <span className="todo-detail-head">
          待办详情
          <span className={`todo-detail-status ${status.cls}`}>{status.label}</span>
        </span>
      )}
      footer={(
        <div className="todo-detail-acts">
          <Button
            type={it.done ? 'default' : 'primary'}
            icon={<CheckOutlined />}
            disabled={busy}
            onClick={() => onToggle(it)}
          >
            {it.done ? '标记未完成' : '完成'}
          </Button>
          <Button icon={<EditOutlined />} onClick={() => onEdit(it)}>编辑</Button>
          <Button
            icon={it.pinned ? <PushpinFilled style={{ color: 'var(--primary)' }} /> : <PushpinOutlined />}
            disabled={busy}
            onClick={() => onPin(it)}
          >
            {it.pinned ? '取消置顶' : '置顶'}
          </Button>
          <Popconfirm title="删除这条待办？" okText="删除" cancelText="取消" onConfirm={() => onDelete(it)}>
            <Button danger icon={<DeleteOutlined />}>删除</Button>
          </Popconfirm>
        </div>
      )}
    >
      <h2 className={`todo-detail-title${it.done ? ' done' : ''}`}>{it.title}</h2>

      <DetailSec label="属性">
        <div className="kv-rows">
          <div className="kv-row2"><span className="k">优先级</span><span className={`v todo-pri ${pri.cls}`}>{pri.label}</span></div>
          <div className="kv-row2"><span className="k">截止时间</span><span className="v">{fmt(it.due_at)}</span></div>
          {it.remind_at && (
            <div className="kv-row2"><span className="k">提醒时间</span><span className="v"><ThunderboltOutlined /> {fmt(it.remind_at)}</span></div>
          )}
          {it.repeat && (
            <div className="kv-row2"><span className="k">重复</span><span className="v">{REPEAT_LABEL[it.repeat] || it.repeat}</span></div>
          )}
          {it.tags && (
            <div className="kv-row2">
              <span className="k">标签</span>
              <span className="v">
                {it.tags.split(',').filter(Boolean).map((t) => (
                  <span className="todo-tag" key={t}>#{t}</span>
                ))}
              </span>
            </div>
          )}
          <div className="kv-row2"><span className="k">创建时间</span><span className="v">{fmt(it.created_at)}</span></div>
          {it.completed_at && (
            <div className="kv-row2"><span className="k">完成时间</span><span className="v">{fmt(it.completed_at)}</span></div>
          )}
          <div className="kv-row2"><span className="k">更新时间</span><span className="v">{fmt(it.updated_at)}</span></div>
        </div>
      </DetailSec>

      <DetailSec label={`备注${it.notes ? '' : '（无）'}`}>
        {it.notes && <div className="todo-detail-notes">{it.notes}</div>}
      </DetailSec>

      {subs.length > 0 && (
        <DetailSec label={`子任务（${subDone}/${subs.length}）`}>
          <div className="todo-detail-subs">
            {subs.map((s) => (
              <div key={s.id} className={`todo-detail-sub${s.done ? ' done' : ''}`}>
                <CheckOutlined className="tds-ico" />
                <span className="tds-title">{s.title}</span>
              </div>
            ))}
          </div>
        </DetailSec>
      )}
    </Drawer>
  );
}

/* ---------- 待办页 ---------- */

const VIEW_KEYS = [
  { value: 'all', label: '全部' },
  { value: 'today', label: '今天' },
  { value: 'upcoming', label: '即将到来' },
  { value: 'done', label: '已完成' },
];

export default function TodoPage({ initialQ = '', openNew = false }) {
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
  const [detailId, setDetailId] = useState(null);
  const [expanded, setExpanded] = useState(() => new Set());
  const [removing, setRemoving] = useState(() => new Set());
  const [now, setNow] = useState(() => Date.now());
  const [recentDone, setRecentDone] = useState([]);
  const [week, setWeek] = useState(null);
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
  // 主页「新建」入口（#/todo?new=1）：进入页面直接打开完整新建弹窗
  useEffect(() => {
    if (openNew) { setEditing(null); setModalOpen(true); }
  }, [openNew]);

  const loadMore = useCallback(async () => {
    if (loadingMore || pageRef.current * PAGE_SIZE >= total) return;
    setLoadingMore(true);
    await fetchPage(pageRef.current + 1);
    setLoadingMore(false);
  }, [fetchPage, loadingMore, total]);

  const loadRecentDone = useCallback(async () => {
    try {
      const d = await api('GET', '/api/todos?page=1&page_size=6&view=done');
      setRecentDone(d.items || []);
    } catch { /* 非关键，侧栏留空即可 */ }
  }, []);

  const loadWeek = useCallback(async () => {
    try {
      const d = await api('GET', '/api/stats?range=week');
      setWeek({ series: d.series || [], summary: d.summary || {}, start: d.start_day, end: d.end_day });
    } catch { /* 非关键 */ }
  }, []);

  useEffect(() => { loadRecentDone(); loadWeek(); }, [loadRecentDone, loadWeek]);

  const hasMore = useMemo(() => (items?.length || 0) < total, [items, total]);
  useInfiniteScroll(listRef, { onLoadMore: loadMore, hasMore, loading: loadingMore });

  // 详情抽屉：数据实时取自列表（完成/编辑后抽屉内容同步刷新；条目没了就关）
  const detail = useMemo(
    () => (detailId == null ? null : (items || []).find((x) => x.id === detailId) || null),
    [detailId, items],
  );
  useEffect(() => {
    if (detailId != null && !detail) setDetailId(null);
  }, [detailId, detail]);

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
      // 先播放退场动画（绿底→右滑淡出→高度收起），动画结束后再更新数据
      setRemoving((prev) => new Set(prev).add(it.id));
      setTimeout(() => {
        setRemoving((prev) => {
          const n = new Set(prev);
          n.delete(it.id);
          return n;
        });
        if (leave) {
          setItems((prev) => (prev || []).filter((x) => x.id !== it.id));
          setTotal((t) => Math.max(0, t - 1));
        } else {
          patchItem(it, next);
        }
        refreshCounts();
        loadRecentDone();
        loadWeek();
      }, 380);
      if (!it.done && it.repeat) message.success('已完成，该条已滚动到下一次');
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

  // 视图切换按钮直接带计数，不再单独放一排统计卡片
  const viewOptions = useMemo(() => VIEW_KEYS.map((v) => {
    const n = v.value === 'all' ? counts.today + counts.upcoming : counts[v.value] ?? 0;
    return {
      value: v.value,
      label: (
        <span>
          {v.label}
          <i className={`td-seg-n${v.value === 'today' && counts.overdue ? ' warn' : ''}`}>{n}</i>
        </span>
      ),
    };
  }), [counts]);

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

  const todayKey = dayjs().format('YYYY-MM-DD');  const weekMax = useMemo(
    () => Math.max(1, ...(week?.series || []).map((s) => s.todos_done)),
    [week],
  );
  const weekDone = week?.summary?.todos_done ?? 0;
  // counts.overdue 只统计「昨天及更早」到期，今天已过期时间点要取 stats 的实时口径
  const overdueNow = week?.summary?.todos_overdue ?? counts.overdue;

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
      <header className="td-head">
        <div className="td-head-top">
          <h1>
            待办
            <span className="sub">到点提醒 · 完成即滚动 · 专注每一天</span>
          </h1>
          <div className="td-head-acts">
            <FreshAt time={freshAt} />
            <button type="button" className="v4-btn ghost sm" onClick={load} disabled={busy}>
              <ReloadOutlined spin={busy} /> 刷新
            </button>
            <button
              type="button"
              className="v4-btn ghost sm"
              disabled={!counts.done}
              onClick={clearDone}
            >
              <ClearOutlined /> 清已完成
            </button>
            <button
              type="button"
              className="v4-btn primary sm"
              onClick={() => { setEditing(null); setModalOpen(true); }}
            >
              <PlusOutlined /> 新建
            </button>
          </div>
        </div>
      </header>

      <div className="td-body">
        <div className="td-panel">
          <div className="td-toolbar">
            <Input
              allowClear
              prefix={<SearchOutlined style={{ color: 'var(--text3)' }} />}
              placeholder="搜索标题或备注…"
              value={qInput}
              onChange={(e) => setQInput(e.target.value)}
              style={{ width: 150, maxWidth: '100%' }}
            />
            <Segmented value={view} onChange={setView} options={viewOptions} />
            <Select
              allowClear
              value={priority === '' ? undefined : priority}
              onChange={(v) => setPriority(v === undefined ? '' : String(v))}
              placeholder="优先级"
              style={{ width: 88 }}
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
            <span className="td-toolbar-count">
              <b>{items.length}</b> / {total}
            </span>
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
                    : 'great！没有待办。点右上角「新建」记一件要做的事。'}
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
                    out={removing.has(it.id)}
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
                    onDetail={(t) => setDetailId(t.id)}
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

          <div className="td-foot">
            <div className="td-foot-trend">
              <span className="td-foot-label">本周完成</span>
              <span className="td-bars">
                {(week?.series || []).map((s) => (
                  <i
                    key={s.day}
                    className={`td-bar${s.todos_done ? ' on' : ''}${s.day === todayKey ? ' today' : ''}`}
                    style={{ height: `${Math.max(3, Math.round((s.todos_done / weekMax) * 100))}%` }}
                    title={`${s.day} · 完成 ${s.todos_done} 项`}
                  />
                ))}
              </span>
              <b className="td-foot-num">{weekDone}</b>
              <span className="td-foot-unit">项</span>
            </div>
            {overdueNow > 0 && (
              <button type="button" className="td-foot-warn" onClick={() => setView('today')}>
                <ClockCircleOutlined /> {overdueNow} 项已逾期
              </button>
            )}
            <span className="td-foot-note">
              累计完成 {counts.done} 条 · 用「清已完成」归档
            </span>
          </div>
          <BackToTop containerRef={listRef} />
        </div>

        <aside className="td-side">
          <section className="td-side-card td-recent">
            <div className="td-side-title">
              <CheckOutlined /> 最近完成
              {counts.done > 0 && <i className="td-side-n">{counts.done}</i>}
            </div>
            {recentDone.length === 0 ? (
              <p className="td-side-hint">完成一条待办后会出现在这里。</p>
            ) : recentDone.map((t) => (
              <div key={t.id} className="td-recent-row">
                <CheckOutlined className="td-recent-ico" />
                <span className="td-recent-title" title={t.title}>{t.title}</span>
                {t.completed_at && (
                  <span className="td-recent-when">{fmtAgo(t.completed_at)}</span>
                )}
              </div>
            ))}
          </section>

        </aside>
      </div>

      <TodoModal
        open={modalOpen}
        editing={editing}
        tags={tags}
        onOk={submitModal}
        onCancel={() => { setModalOpen(false); setEditing(null); }}
      />

      <TodoDetailDrawer
        it={detail}
        onClose={() => setDetailId(null)}
        onToggle={toggleItem}
        onEdit={(t) => { setEditing(t); setModalOpen(true); }}
        onDelete={deleteItem}
        onPin={pinItem}
        busy={busy}
      />
    </div>
  );
}
