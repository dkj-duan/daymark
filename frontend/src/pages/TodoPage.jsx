import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Button, Checkbox, DatePicker, Drawer, Empty, Input, Modal, Popconfirm,
  Segmented, Select, Tooltip,
} from 'antd';
import {
  CalendarOutlined, CheckOutlined, CheckSquareOutlined, ClearOutlined, ClockCircleOutlined,
  DeleteOutlined, EditOutlined, InfoCircleOutlined, PlusOutlined, PushpinFilled,
  PushpinOutlined, ReloadOutlined, RightOutlined, SearchOutlined, StopOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../lib/api.js';
import { fmtAgo } from '../lib/util.js';
import { PageLoadingDeferred, PageError, FreshAt, BackToTop } from '../lib/ui.jsx';
import SegTabs from '../components/SegTabs.jsx';
import SearchInput from '../components/SearchInput.jsx';
import PageHead from '../components/PageHead.jsx';
import { useInfiniteScroll, debounce } from '../hooks/index.js';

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

/* ---------- 截止/提醒默认值与快捷选择（与待办小窗同一套约定） ---------- */

function atHour(day, h) {
  return dayjs().startOf('day').add(day, 'day').hour(h).minute(0).second(0).millisecond(0);
}

/* 默认截止：今天 18:00（已过则明天 18:00），保证永远是未来时刻 */
function defaultDue() {
  const t = atHour(0, 18);
  return t.isAfter(dayjs()) ? t : atHour(1, 18);
}

/* 截止快捷项：只列未来的时刻，过点的自动消失 */
function duePresets() {
  const now = dayjs();
  const list = [{ label: '1 小时后', v: now.add(1, 'hour') }];
  const today18 = atHour(0, 18);
  if (today18.isAfter(now)) list.push({ label: '今天 18:00', v: today18 });
  list.push({ label: '明早 9:00', v: atHour(1, 9) });
  list.push({ label: '明天 18:00', v: atHour(1, 18) });
  const toMonday = (8 - now.day()) % 7 || 7;
  list.push({ label: '下周一 9:00', v: atHour(toMonday, 9) });
  return list;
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
  onEdit, onDetail, onSubToggle, onSubAdd, onSubDelete, onEndRepeat, busy, out }) {
  const subs = parseSubtasks(it);
  const subDone = subs.filter((s) => s.done).length;
  const open = expanded.has(it.id);
  const due = dueInfo(it, now);
  const pri = PRIORITY[it.priority] || PRIORITY[1];
  const priHigh = !it.done && it.priority === 2;
  return (
    <div className={`todo-row${it.pinned ? ' pinned' : ''}${it.done ? ' done' : ''}${priHigh ? ' pri-high' : ''}${out ? ' is-out' : ''}`}>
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
        {it.repeat && !it.done && (
          <Popconfirm
            title="结束这个重复任务？"
            content="将标记为已完成并停止重复，不会删除记录。"
            okText="结束重复"
            cancelText="取消"
            onConfirm={() => onEndRepeat(it)}
          >
            <Tooltip title="结束重复">
              <Button size="small" type="text" icon={<StopOutlined />} disabled={busy} />
            </Tooltip>
          </Popconfirm>
        )}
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
  /* 提醒跟随截止（默认截止前 2 小时）；手动改过提醒后为 false，不再跟随 */
  const [remindAuto, setRemindAuto] = useState(true);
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
      const du = editing.due_at ? dayjs(editing.due_at) : null;
      const rd = editing.remind_at ? dayjs(editing.remind_at) : null;
      setDue(du);
      setRemind(rd);
      setRemindAuto(
        (rd && du && du.diff(rd) === 2 * 60 * 60 * 1000)
        || (!rd && !du),
      );
      setRepeat(editing.repeat || '');
      setTagList((editing.tags || '').split(',').filter(Boolean));
      setSubs(parseSubtasks(editing));
    } else {
      setTitle(''); setNotes(''); setPriority(1);
      setDue(defaultDue()); setRemind(null); setRemindAuto(true);
      setRepeat(''); setTagList([]); setSubs([]);
    }
    setSubInput('');
  }, [open, editing]);

  /* 实际写入的提醒值：跟随模式 = 截止前 2 小时 */
  const remindVal = remindAuto && due ? due.subtract(2, 'hour') : remind;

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
        remind_at: remindVal ? remindVal.valueOf() : null,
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
      width={560}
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
            <Segmented
              block
              value={repeat}
              onChange={setRepeat}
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
        <div className="todo-form-item">
          <label>截止时间</label>
          <DatePicker
            showTime={{ format: 'HH:mm', minuteStep: 15 }}
            format="YYYY-MM-DD HH:mm"
            value={due}
            onChange={setDue}
            style={{ width: '100%' }}
            placeholder="不定时"
          />
          <div className="td-chips" role="group" aria-label="快捷截止时间">
            {duePresets().map((p) => (
              <button
                key={p.label}
                type="button"
                className={`td-chip${due && due.isSame(p.v, 'minute') ? ' on' : ''}`}
                onClick={() => setDue(p.v)}
              >
                {p.label}
              </button>
            ))}
            <button
              type="button"
              className={`td-chip${!due ? ' on' : ''}`}
              onClick={() => { setDue(null); setRemind(null); }}
            >
              不定时
            </button>
          </div>
        </div>
        <div className="todo-form-item">
          <label>提醒时间{remindAuto && due && <span className="td-chip-hint"> · 自动跟随截止</span>}</label>
          <DatePicker
            showTime={{ format: 'HH:mm', minuteStep: 15 }}
            format="YYYY-MM-DD HH:mm"
            value={remindVal}
            onChange={(d) => { setRemindAuto(false); setRemind(d); }}
            style={{ width: '100%' }}
            placeholder="不提醒"
          />
          <div className="td-chips" role="group" aria-label="快捷提醒时间">
            <button
              type="button"
              className={`td-chip${remindAuto && due ? ' on' : ''}`}
              disabled={!due}
              onClick={() => setRemindAuto(true)}
            >
              提前 2 小时
            </button>
            <button
              type="button"
              className={`td-chip${!remindAuto && remindVal && due && remindVal.isSame(due.subtract(1, 'hour'), 'minute') ? ' on' : ''}`}
              disabled={!due}
              onClick={() => { setRemindAuto(false); setRemind(due.subtract(1, 'hour')); }}
            >
              提前 1 小时
            </button>
            <button
              type="button"
              className={`td-chip${!remindAuto && remindVal && due && remindVal.isSame(due.subtract(30, 'minute'), 'minute') ? ' on' : ''}`}
              disabled={!due}
              onClick={() => { setRemindAuto(false); setRemind(due.subtract(30, 'minute')); }}
            >
              提前 30 分
            </button>
            <button
              type="button"
              className={`td-chip${!remindAuto && !remindVal ? ' on' : ''}`}
              onClick={() => { setRemindAuto(false); setRemind(null); }}
            >
              不提醒
            </button>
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

/* 到期相对时间：已逾期 / 距到期 */
function dueRelText(dueAt) {
  const diff = dueAt - Date.now();
  const abs = Math.abs(diff);
  const d = Math.floor(abs / 86400000);
  const h = Math.floor((abs % 86400000) / 3600000);
  const m = Math.floor((abs % 3600000) / 60000);
  const txt = d > 0 ? `${d} 天 ${h} 小时` : h > 0 ? `${h} 小时 ${m} 分` : `${m} 分钟`;
  return diff < 0 ? { cls: 'over', text: `已逾期 ${txt}` } : { cls: 'left', text: `距到期 ${txt}` };
}

/* 提醒相对截止的提前量标签（整除时才显示，否则只给绝对时间） */
function leadLabel(remindAt, dueAt) {
  if (!remindAt || !dueAt) return null;
  const lead = dueAt - remindAt;
  if (lead <= 0) return null;
  if (lead % 3600000 === 0) return `提前 ${lead / 3600000} 小时`;
  if (lead % 60000 === 0) return `提前 ${lead / 60000} 分钟`;
  return null;
}

function TodoDetailDrawer({ it, onClose, onToggle, onEdit, onDelete, onPin, onEndRepeat, onOpenSource, busy }) {
  if (!it) return null;
  const subs = parseSubtasks(it);
  const subDone = subs.filter((s) => s.done).length;
  const pri = PRIORITY[it.priority] || PRIORITY[1];
  const status = todoStatus(it);
  const fmt = (v) => (v ? dayjs(v).format('YYYY-MM-DD HH:mm') : '—');
  const rel = it.due_at && !it.done ? dueRelText(it.due_at) : null;
  const pct = subs.length ? Math.round((subDone / subs.length) * 100) : 0;
  const tags = (it.tags || '').split(',').filter(Boolean);
  const parts = [];
  if (it.due_at) parts.push(rel ? rel.text : (it.done ? `截止 ${fmt(it.due_at)}` : '已过截止'));
  if (it.remind_at) parts.push(`提醒 ${fmt(it.remind_at)}`);
  const sub = parts.join(' · ');
  const lead = leadLabel(it.remind_at, it.due_at);
  return (
    <Drawer
      open
      onClose={onClose}
      width={460}
      title="待办详情"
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
          {it.repeat && !it.done && (
            <Popconfirm
              title="结束这个重复任务？"
              content="将标记为已完成并停止重复，不会删除记录。"
              okText="结束重复"
              cancelText="取消"
              onConfirm={() => onEndRepeat(it)}
            >
              <Button icon={<StopOutlined />} disabled={busy}>结束重复</Button>
            </Popconfirm>
          )}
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
      <div className="tdd-status-row">
        <span className={`todo-detail-status ${status.cls}`}>{status.label}</span>
        <span className={`todo-pri ${pri.cls}`}>{pri.label}</span>
        {it.repeat && <span className="todo-repeat">{REPEAT_LABEL[it.repeat] || it.repeat}</span>}
        {it.pinned && <span className="tdd-pin"><PushpinFilled /> 置顶</span>}
      </div>

      <h2 className={`tdd-title${it.done ? ' done' : ''}`}>{it.title}</h2>

      <div className={`tdd-due${it.due_at ? '' : ' none'}${status.cls === 'overdue' ? ' over' : ''}`}>
        <ClockCircleOutlined className="tdd-due-ico" />
        <div className="tdd-due-main">
          <b>{it.due_at ? fmt(it.due_at) : '无截止时间'}</b>
          {sub && <span>{sub}</span>}
        </div>
        {lead && (
          <span className="tdd-remind"><ThunderboltOutlined /> {lead}</span>
        )}
      </div>

      {tags.length > 0 && (
        <div className="tdd-tags">
          {tags.map((t) => <span className="todo-tag" key={t}>#{t}</span>)}
        </div>
      )}

      {it.notes && (
        <DetailSec label="备注">
          <div className="todo-detail-notes">{it.notes}</div>
        </DetailSec>
      )}
      {it.source_note_uid && <DetailSec label="来源">
        <Button size="small" onClick={() => onOpenSource(it.source_note_uid)}>打开来源笔记</Button>
      </DetailSec>}

      {subs.length > 0 && (
        <DetailSec label={`子任务 ${subDone}/${subs.length}`}>
          <div className="tdd-progress"><i style={{ width: `${pct}%` }} /></div>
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

      <div className="tdd-meta">
        <span>创建 {fmt(it.created_at)}</span>
        {it.completed_at && <span>完成 {fmt(it.completed_at)}</span>}
        <span>更新 {fmt(it.updated_at)}</span>
      </div>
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

export default function TodoPage({ initialQ = '', openNew = false, focusId = '', go }) {
  const { message, modal } = AntApp.useApp();
  const [items, setItems] = useState(null);
  const [total, setTotal] = useState(0);
  const [counts, setCounts] = useState({ today: 0, overdue: 0, upcoming: 0, done: 0 });
  const [freshAt, setFreshAt] = useState(null);
  const [loadError, setLoadError] = useState(false);
  const [qInput, setQInput] = useState(initialQ);
  const [q, setQ] = useState(initialQ);
  const [qaInput, setQaInput] = useState('');
  const [view, setView] = useState('all');
  const [priority, setPriority] = useState('');
  const [tag, setTag] = useState('');
  const [busy, setBusy] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [detailId, setDetailId] = useState(null);
  const [linkedTodo, setLinkedTodo] = useState(null);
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
  useEffect(() => {
    if (!focusId) return undefined;
    const controller = new AbortController();
    api('GET', `/api/todos/${focusId}`, undefined, { signal: controller.signal }).then(({ item }) => {
      if (controller.signal.aborted) return;
      setLinkedTodo(item);
      setDetailId(item.id);
    }).catch((error) => {
      if (!controller.signal.aborted) message.error(error.message);
    });
    return () => controller.abort();
  }, [focusId, message]);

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
    () => (detailId == null ? null : (items || []).find((x) => x.id === detailId)
      || (linkedTodo?.id === detailId ? linkedTodo : null)),
    [detailId, items, linkedTodo],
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
    setLinkedTodo((current) => current?.id === it.id ? { ...current, ...fields } : current);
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
          if (items?.some((row) => row.id === it.id)) setTotal((t) => Math.max(0, t - 1));
          setLinkedTodo((current) => current?.id === it.id ? next : current);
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
      if (items?.some((row) => row.id === it.id)) setTotal((t) => Math.max(0, t - 1));
      setLinkedTodo((current) => current?.id === it.id ? null : current);
      // 顶部统计与页签计数是服务端真值，删完必须重拉——
      // 只本地过滤列表会留下旧计数（真实反馈：删光了还显示「1 未完成」）
      refreshCounts();
      loadRecentDone();
      loadWeek();
      message.success('已删除');
    } catch (e) {
      message.error(e.message || '删除失败');
    }
  };

  const endRepeatItem = async (it) => {
    try {
      const d = await api('POST', `/api/todos/${it.id}/end-repeat`, {});
      const next = d.item;
      if (next) {
        patchItem(it, next);
        message.success('已结束重复，该条标记为完成');
      }
      refreshCounts();
      loadRecentDone();
      load();
      if (detailId === it.id) setDetailId(null);
    } catch (e) {
      message.error(e.message || '操作失败');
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

  // 左侧视图轨：带计数；「今天」在有逾期时计数标红
  const viewItems = useMemo(() => VIEW_KEYS.map((v) => ({
    ...v,
    n: v.value === 'all' ? counts.today + counts.upcoming : counts[v.value] ?? 0,
    warn: v.value === 'today' && counts.overdue > 0,
  })), [counts]);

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

  const todayKey = dayjs().format('YYYY-MM-DD');
  const todayDone = week?.series?.find((s) => s.day === todayKey)?.todos_done ?? 0;
  const weekMax = useMemo(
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

  /* 快速添加：回车即建，套用与新建弹窗相同的默认截止/提醒 */
  const quickAdd = async () => {
    const t = qaInput.trim();
    if (!t) return;
    try {
      const due = defaultDue();
      await api('POST', '/api/todos', {
        title: t,
        due_at: due.valueOf(),
        remind_at: Math.max(Date.now(), due.subtract(2, 'hour').valueOf()),
        priority: 1,
      });
      setQaInput('');
      message.success(`已添加 · 截止 ${due.format('M月D日 HH:mm')}`);
      load();
      refreshCounts();
    } catch (e) {
      message.error(e.message || '添加失败');
    }
  };

  if (items === null && loadError) return <PageError onRetry={load} />;
  if (items === null) return <PageLoadingDeferred minHeight={200} />;

  return (
    <div className="page-screen todo-screen">
      <PageHead
        icon={<CheckSquareOutlined />}
        title="待办"
        sub="到点提醒 · 完成即滚动 · 专注每一天"
        stats={(
          <>
            <b>{counts.today + counts.upcoming}</b> 未完成
            {' · '}
            <b className={counts.overdue ? 'hot' : ''}>{counts.overdue}</b> 逾期
            {' · '}
            <b>{counts.done}</b> 累计完成
          </>
        )}
        acts={(
          <>
            <FreshAt time={freshAt} />
            <Button icon={<ReloadOutlined spin={busy} />} onClick={load} disabled={busy}>
              刷新
            </Button>
            <Button
              danger
              icon={<ClearOutlined />}
              disabled={!counts.done}
              onClick={clearDone}
            >
              清已完成
            </Button>
            <Button
              type="primary"
              icon={<PlusOutlined />}
              onClick={() => { setEditing(null); setModalOpen(true); }}
            >
              新建待办
            </Button>
          </>
        )}
      />

      <div className="td-body">
        <div className="td-panel">
          {/* 快速捕捉条：回车即建；默认截止/提醒标在条上，点它开完整表单。
             完整表单只留页头那一个「新建待办」入口——这里再放一个同名按钮是重复的 */}
          <div className="td-capture">
            <Input
              allowClear
              prefix={<PlusOutlined style={{ color: 'var(--primary)' }} />}
              placeholder="快速添加，回车创建…"
              value={qaInput}
              maxLength={200}
              onChange={(e) => setQaInput(e.target.value)}
              onPressEnter={quickAdd}
            />
            <button
              type="button"
              className="td-capture-def"
              title="新建默认时间，点此打开「新建待办」修改"
              onClick={() => { setEditing(null); setModalOpen(true); }}
            >
              截止 {defaultDue().format('M月D日 HH:mm')} · 提醒前 2 小时
            </button>
          </div>

          {/* 视图切换 + 筛选：视图走全站统一的分段控件（SegTabs），筛选留在右侧 */}
          <div className="td-tabs">
            <SegTabs
              items={viewItems.map((v) => ({
                value: v.value, label: v.label, badge: v.n, warn: v.warn,
              }))}
              value={view}
              onChange={setView}
              ariaLabel="待办视图"
              badgeTitle="条数"
            />
            <div className="td-tabs-filters">
              <Segmented
                value={priority === '' ? '' : String(priority)}
                onChange={(v) => setPriority(v === '' ? '' : String(v))}
                options={[
                  { value: '', label: '全部' },
                  { value: '2', label: '高' },
                  { value: '1', label: '中' },
                  { value: '0', label: '低' },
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
              <SearchInput
                placeholder="搜索标题或备注…"
                value={qInput}
                onChange={(e) => setQInput(e.target.value)}
                style={{ width: 160, maxWidth: '100%' }}
              />
              <span className="td-tabs-count">
                <b>{items.length}</b> / {total}
              </span>
            </div>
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
                    : 'great！没有待办。在上方输入回车创建，或点「新建待办」慢慢填。'}
              />
            ) : groups.map((g) => (
              <div key={g.key} className="todo-group">
                <div className={`todo-group-head${g.cls ? ` is-${g.cls}` : ''}`}>
                  <span>
                    {g.key === 'today' && <CalendarOutlined className="tg-ico" />}
                    {g.label}
                    {g.key === 'today' && <i className="tg-day">{dayjs().format('M月D日')}</i>}
                  </span>
                  <b>{g.items.length}</b>
                  {g.key === 'today' && todayDone > 0 && (
                    <i className="tg-today-n">今日已完成 {todayDone}</i>
                  )}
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
                    onEndRepeat={endRepeatItem}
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

          {/* 信息页脚：本周趋势 + 逾期入口 + 最近完成 + 累计 */}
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
            {recentDone.slice(0, 2).map((t) => (
              <span className="td-foot-recent" key={t.id} title={t.title}>
                <CheckOutlined /> {t.title}
                {t.completed_at && <i>· {fmtAgo(t.completed_at)}</i>}
              </span>
            ))}
            <span className="td-foot-note">
              累计完成 {counts.done} 条 · 用「清已完成」归档
            </span>
          </div>
          <BackToTop containerRef={listRef} />
        </div>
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
        onClose={() => { setDetailId(null); setLinkedTodo(null); }}
        onToggle={toggleItem}
        onEdit={(t) => { setEditing(t); setModalOpen(true); }}
        onDelete={deleteItem}
        onPin={pinItem}
        onEndRepeat={endRepeatItem}
        onOpenSource={async (uid) => {
          try { await api('GET', `/api/notes/${uid}`); go?.(`#/notes/${uid}`); }
          catch (e) { message.error(`无法打开来源笔记：${e.message}`); }
        }}
        busy={busy}
      />
    </div>
  );
}
