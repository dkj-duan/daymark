import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, DatePicker, Empty, Tooltip } from 'antd';
import {
  BellOutlined, CheckOutlined, ClockCircleOutlined, ExportOutlined, PlusOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import PopupHeader from './PopupHeader.jsx';
import { isComposing } from '../lib/popupWindow.js';
import { emitDomainChange } from '../lib/bus.js';

const CACHE_KEY = 'vigil_tqw_cache_v1';
const PRIORITY = [
  { v: 0, label: '低' },
  { v: 1, label: '中' },
  { v: 2, label: '高' },
];

function readCache() {
  try {
    const raw = localStorage.getItem(CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (parsed && Array.isArray(parsed.items) && Array.isArray(parsed.upcoming)) {
      return parsed;
    }
  } catch { /* ignore */ }
  return null;
}

function writeCache(next) {
  try {
    localStorage.setItem(CACHE_KEY, JSON.stringify({
      items: (next.items || []).slice(0, 50),
      upcoming: (next.upcoming || []).slice(0, 15),
    }));
  } catch { /* ignore */ }
}

function startOfDay(base = new Date()) {
  const d = new Date(base);
  d.setHours(0, 0, 0, 0);
  return d;
}

function atTime(dayOffset, hh, mm) {
  const d = startOfDay();
  d.setDate(d.getDate() + dayOffset);
  d.setHours(hh, mm, 0, 0);
  return d.getTime();
}

function closeWin() {
  if (window.pywebview?.api?.close_todo) {
    window.pywebview.api.close_todo();
  } else {
    window.close();
  }
}

async function openTodoPage() {
  if (window.pywebview?.api?.nav_main) {
    const r = await window.pywebview.api.nav_main('#/todo');
    if (r?.ok) closeWin();
    return;
  }
  window.open('/#/todo', '_blank');
}

function dueChip(it, now) {
  if (!it.due_at) return null;
  const d = new Date(it.due_at);
  const p = (n) => String(n).padStart(2, '0');
  const hm = `${p(d.getHours())}:${p(d.getMinutes())}`;
  const sameDay = d.toDateString() === new Date(now).toDateString();
  const tomorrow = d.toDateString() === new Date(now + 86400000).toDateString();
  const overdue = !it.done && it.due_at < now;
  const text = sameDay ? `今天 ${hm}` : tomorrow ? `明天 ${hm}` : `${d.getMonth() + 1}-${d.getDate()} ${hm}`;
  return { text, overdue };
}

function parseTags(raw) {
  if (!raw) return [];
  if (Array.isArray(raw)) return raw.filter(Boolean);
  return String(raw).split(/[,，\s]+/).map((s) => s.replace(/^#/, '').trim()).filter(Boolean);
}

/** 支持在快速输入里写 !高 / !低 自动识别优先级 */
function parseQuickTitle(raw, fallbackPriority) {
  let text = String(raw || '').trim();
  let pri = fallbackPriority;
  if (/(?:^|\s)[!！](?:高|high|p0|p1)(?=\s|$)/i.test(text)) {
    pri = 2;
    text = text.replace(/(?:^|\s)[!！](?:高|high|p0|p1)(?=\s|$)/ig, ' ').trim();
  } else if (/(?:^|\s)[!！](?:低|low|p3)(?=\s|$)/i.test(text)) {
    pri = 0;
    text = text.replace(/(?:^|\s)[!！](?:低|low|p3)(?=\s|$)/ig, ' ').trim();
  }
  return { text: text || String(raw || '').trim(), pri };
}

async function loadAll() {
  if (window.pywebview?.api?.todo_list_today) {
    const r = await window.pywebview.api.todo_list_today();
    return { items: (r && r.items) || [], upcoming: (r && r.upcoming) || [] };
  }
  const [res1, res2] = await Promise.all([
    fetch('/api/todos?view=today&page_size=50'),
    fetch('/api/todos?view=upcoming&page_size=12').catch(() => null),
  ]);
  if (!res1.ok) throw new Error(`HTTP ${res1.status}`);
  const items = (await res1.json()).items || [];
  let upcoming = [];
  if (res2 && res2.ok) {
    try { upcoming = (await res2.json()).items || []; } catch { /* ignore */ }
  }
  return { items, upcoming };
}

async function toggleApi(id) {
  if (window.pywebview?.api?.todo_toggle) {
    const r = await window.pywebview.api.todo_toggle(id);
    if (!r || !r.ok) throw new Error((r && r.error) || '操作失败');
    emitDomainChange('todo', { id, action: 'toggle' });
    return;
  }
  const res = await fetch(`/api/todos/${id}/toggle`, { method: 'POST' });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  emitDomainChange('todo', { id, action: 'toggle' });
}

async function addApi(payload) {
  const body = typeof payload === 'string' ? { title: payload } : payload;
  if (window.pywebview?.api?.todo_add) {
    const r = await window.pywebview.api.todo_add(
      body.title, body.due_at, body.priority, body.remind_at, body.notes || '',
    );
    if (!r || !r.ok) throw new Error((r && r.error) || '添加失败');
    emitDomainChange('todo', { action: 'add' });
    return;
  }
  const res = await fetch('/api/todos', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try { msg = (await res.json()).error || msg; } catch { /* ignore */ }
    throw new Error(msg);
  }
  emitDomainChange('todo', { action: 'add' });
}

function TodoSkeleton() {
  return (
    <div className="tqw-skel" aria-label="加载待办中">
      {[0, 1, 2, 3].map((i) => (
        <div key={i} className="tqw-skel-row">
          <span className="tqw-skel-dot" />
          <span className="tqw-skel-lines">
            <i className="t" style={{ width: `${52 + (i * 13) % 34}%` }} />
            <i className="s" style={{ width: `${28 + (i * 9) % 24}%` }} />
          </span>
        </div>
      ))}
    </div>
  );
}

function Row({ it, now, pending, onToggle }) {
  const chip = dueChip(it, now);
  const tags = parseTags(it.tags);
  const pri = Number(it.priority ?? 1);
  return (
    <div className={`tqw-row pri-${pri}${it.done ? ' is-done' : ''}${pending ? ' is-pending' : ''}`}>
      <button
        type="button"
        className="tqw-check"
        aria-label={it.done ? '标记未完成' : '标记完成'}
        onClick={() => onToggle(it)}
      >
        {it.done && <CheckOutlined />}
      </button>
      <div className="tqw-row-body" onClick={() => onToggle(it)}>
        <span className="tqw-row-title">{it.title}</span>
        {it.notes && <span className="tqw-row-note">{it.notes}</span>}
        <div className="tqw-row-meta">
          {pri === 2 && !it.done && <span className="tqw-pri-tag high">高优</span>}
          {chip && (
            <span className={`tqw-due${chip.overdue ? ' is-overdue' : ''}`}>
              <ClockCircleOutlined /> {chip.overdue ? '逾期 · ' : ''}{chip.text}
            </span>
          )}
          {it.repeat && <span className="tqw-loop">循环</span>}
          {tags.slice(0, 3).map((tag) => (
            <span key={tag} className="tqw-tag">#{tag}</span>
          ))}
        </div>
      </div>
    </div>
  );
}

/** 全局热键呼出的待办小窗：SWR 秒开 + 0ms 乐观打卡 + 快速录入 */
export default function TodoQuick() {
  const { message } = AntApp.useApp();
  const [data, setData] = useState(readCache);
  const [refreshing, setRefreshing] = useState(false);
  const [title, setTitle] = useState('');
  const [pendingIds, setPendingIds] = useState(() => new Set());
  const [now, setNow] = useState(() => Date.now());
  const [dueMs, setDueMs] = useState(null);
  const [priority, setPriority] = useState(1);
  const [remind, setRemind] = useState(true);
  const [showOpts, setShowOpts] = useState(false);
  const inputRef = useRef(null);
  const listRef = useRef(null);
  const request = useRef(0);
  const [adding, setAdding] = useState(false);
  const [pendingOnly, setPendingOnly] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);

  const load = useCallback(async (silent = false) => {
    const id = ++request.current;
    let slowTimer = null;
    if (!silent) {
      slowTimer = setTimeout(() => {
        if (id === request.current) setRefreshing(true);
      }, 150);
    }
    try {
      const next = await loadAll();
      if (id === request.current) {
        setData(next);
        writeCache(next);
      }
    } catch (e) {
      if (id !== request.current) return;
      setData((prev) => prev || { items: [], upcoming: [] });
      message.error(e.message || '读取待办失败');
    } finally {
      if (slowTimer) clearTimeout(slowTimer);
      if (id === request.current) setRefreshing(false);
    }
  }, [message]);

  useEffect(() => { load(false); }, [load]);

  useEffect(() => {
    const onReshow = () => {
      setTitle('');
      setNow(Date.now());
      setPickerOpen(false);
      setDueMs(null);
      setPriority(1);
      setRemind(true);
      setShowOpts(false);
      if (listRef.current) listRef.current.scrollTop = 0;
      inputRef.current?.focus();
      load(true);
    };
    window.addEventListener('vigil-reshow', onReshow);
    return () => window.removeEventListener('vigil-reshow', onReshow);
  }, [load]);

  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 60000);
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    const focus = () => inputRef.current?.focus?.();
    const onReady = () => setTimeout(focus, 40);
    window.addEventListener('pywebviewready', onReady);
    const onFocus = () => setTimeout(focus, 20);
    window.addEventListener('focus', onFocus);
    const t = setTimeout(focus, 140);
    return () => {
      window.removeEventListener('pywebviewready', onReady);
      window.removeEventListener('focus', onFocus);
      clearTimeout(t);
    };
  }, []);

  useEffect(() => {
    const onKey = (e) => {
      if (isComposing(e) || e.defaultPrevented || e.key !== 'Escape' || pickerOpen) return;
      if (showOpts) { setShowOpts(false); inputRef.current?.focus(); }
      else closeWin();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [showOpts, pickerOpen]);

  /* 0ms 乐观打卡：立即切换完成状态与进度条，后台静默落库并校准 */
  const toggle = async (it) => {
    if (pendingIds.has(it.id)) return;
    const prevSnapshot = data;
    const flip = (arr) => (arr || []).map((row) => (
      row.id === it.id ? { ...row, done: row.done ? 0 : 1 } : row
    ));
    setData((prev) => {
      if (!prev) return prev;
      const next = { items: flip(prev.items), upcoming: flip(prev.upcoming) };
      writeCache(next);
      return next;
    });
    setPendingIds((s) => { const n = new Set(s); n.add(it.id); return n; });
    try {
      await toggleApi(it.id);
      if (!it.done && it.repeat) message.success('已完成，已生成下一次待办');
      load(true);
    } catch (e) {
      setData(prevSnapshot);
      if (prevSnapshot) writeCache(prevSnapshot);
      message.error(e.message || '操作失败');
    } finally {
      setPendingIds((s) => { const n = new Set(s); n.delete(it.id); return n; });
    }
  };

  const add = async () => {
    const raw = title.trim();
    if (!raw || adding) return;
    const { text: v, pri } = parseQuickTitle(raw, priority);
    setAdding(true);
    try {
      const remindAt = remind && dueMs ? Math.max(Date.now(), dueMs - 2 * 60 * 60 * 1000) : null;
      await addApi({
        title: v,
        due_at: dueMs,
        priority: pri,
        remind_at: remindAt,
      });
      setTitle((previous) => (previous.trim() === raw ? '' : previous));
      inputRef.current?.focus();
      message.success(dueMs ? '已添加（含截止时间）' : '已添加');
      load(true);
    } catch (e) {
      message.error(e.message || '添加失败');
    } finally { setAdding(false); }
  };

  const allToday = data?.items || [];
  const allUpcoming = data?.upcoming || [];
  const todayCount = allToday.length;
  const completed = allToday.filter((it) => it.done).length;
  const openUpcoming = allUpcoming.filter((it) => !it.done).length;
  const totalPool = todayCount + allUpcoming.length;
  const totalDone = completed + allUpcoming.filter((it) => it.done).length;
  const visible = (items) => (pendingOnly ? items.filter((it) => !it.done) : items);
  const today = visible(allToday);
  const upcoming = visible(allUpcoming);
  const overdueCount = allToday.filter((x) => !x.done && x.due_at && x.due_at < now).length;

  const headDetail = !data
    ? '同步中…'
    : todayCount > 0
      ? `今日 ${completed}/${todayCount}${openUpcoming ? ` · 即将到来 ${openUpcoming}` : ''}`
      : (openUpcoming > 0 ? `待处理 ${openUpcoming} 项` : '今日已清空');

  const progressPct = todayCount > 0
    ? (100 * completed) / todayCount
    : (totalPool > 0 ? (100 * totalDone) / totalPool : 0);

  const curDue = dueMs ? (dueChip({ due_at: dueMs }, now)?.text || '') : '';
  const isPresetDue = curDue === '今天 18:00' || curDue === '明天 9:00' || curDue === '明天 18:00';
  const moreSummary = [
    dueMs && !isPresetDue ? curDue : null,
    priority !== 1 ? `优先级 ${(PRIORITY.find((p) => p.v === priority) || {}).label || ''}` : null,
    dueMs && remind ? '提醒' : null,
  ].filter(Boolean).join(' · ');

  const resetOpts = () => { setDueMs(null); setPriority(1); setRemind(true); };

  return (
    <div className="tqw">
      <PopupHeader feature="todo" title="今日待办" icon={<CheckOutlined />} onClose={closeWin}
        detail={headDetail}>
        <button type="button" className="popup-tool" aria-pressed={pendingOnly}
          onClick={() => setPendingOnly((value) => !value)}>仅未完成</button>
      </PopupHeader>

      <div className={`tqw-progress${refreshing ? ' is-loading' : ''}`} aria-hidden="true">
        <span style={{ width: `${progressPct}%` }} />
      </div>

      <div className="tqw-compose">
        <div className="tqw-add">
          <PlusOutlined className="tqw-add-ico" />
          <input
            ref={inputRef}
            value={title}
            maxLength={200}
            placeholder="要做什么？回车添加（支持 !高 / !低）…"
            onChange={(e) => setTitle(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.repeat && !isComposing(e)) add();
            }}
          />
          <button type="button" className="tqw-add-btn" disabled={!title.trim() || adding} onClick={add}>
            添加
          </button>
        </div>

        <div className="tqw-quick" role="group" aria-label="截止时间">
          <button type="button" className={`tqw-chip${!dueMs ? ' on' : ''}`}
            onClick={() => setDueMs(null)}>不定时</button>
          <button type="button" className={`tqw-chip${curDue === '今天 18:00' ? ' on' : ''}`}
            onClick={() => setDueMs(atTime(0, 18, 0))}>今天 18:00</button>
          <button type="button" className={`tqw-chip${curDue === '明天 9:00' ? ' on' : ''}`}
            onClick={() => setDueMs(atTime(1, 9, 0))}>明天 9:00</button>
          <button type="button" className={`tqw-chip${curDue === '明天 18:00' ? ' on' : ''}`}
            onClick={() => setDueMs(atTime(1, 18, 0))}>明天 18:00</button>
          <span className="tqw-grow" />
          <button
            type="button"
            className={`tqw-more${showOpts ? ' on' : ''}`}
            onClick={() => setShowOpts((v) => !v)}
            aria-expanded={showOpts}
            title="自定义时间 · 提醒 · 优先级"
          >
            更多{moreSummary ? ` · ${moreSummary}` : ''}
          </button>
        </div>

        {showOpts && (
          <div className="tqw-opts">
            <div className="tqw-opt-row">
              <DatePicker
                size="small"
                className="tqw-due-picker"
                onOpenChange={setPickerOpen}
                placeholder="自定义时间"
                format="YYYY-MM-DD HH:mm"
                showTime={{ format: 'HH:mm', minuteStep: 15 }}
                value={dueMs ? dayjs(dueMs) : null}
                onChange={(d) => setDueMs(d ? d.valueOf() : null)}
              />
              <button
                type="button"
                className={`tqw-remind${remind && dueMs ? ' on' : ''}`}
                disabled={!dueMs}
                onClick={() => setRemind((v) => !v)}
                title="截止前 2 小时提醒"
              >
                <BellOutlined /> 提醒
              </button>
              <span className="tqw-grow" />
              <button
                type="button"
                className="tqw-reset"
                onClick={resetOpts}
                title="回到默认：不定时 · 中优先级"
              >
                重置
              </button>
            </div>

            <div className="tqw-opt-row" role="group" aria-label="优先级">
              <span className="tqw-opt-label">优先级</span>
              {PRIORITY.map((p) => (
                <button
                  key={p.v}
                  type="button"
                  className={`tqw-pri pri-${p.v}${priority === p.v ? ' on' : ''}`}
                  onClick={() => setPriority(p.v)}
                >
                  {p.label}
                </button>
              ))}
            </div>
          </div>
        )}
      </div>

      <main className="tqw-list" ref={listRef}>
        {data === null ? (
          <TodoSkeleton />
        ) : !today.length && !upcoming.length ? (
          <Empty
            style={{ padding: '48px 0' }}
            imageStyle={{ height: 58 }}
            description={pendingOnly ? '没有未完成的待办' : '今天没有待办，去记录一件想做的事吧'}
          />
        ) : (
          <>
            {!!today.length && (
              <div className="tqw-sec">
                <span>今日安排</span>
                <em className="tqw-sec-n">{today.length}</em>
                {overdueCount > 0 && <span className="tqw-overdue-num">{overdueCount} 项逾期</span>}
              </div>
            )}
            {today.map((it) => (
              <Row key={it.id} it={it} now={now} pending={pendingIds.has(it.id)} onToggle={toggle} />
            ))}
            {upcoming.length > 0 && (
              <div className="tqw-sec">
                <span>即将到来 / 待处理</span>
                <em className="tqw-sec-n">{upcoming.length}</em>
              </div>
            )}
            {upcoming.map((it) => (
              <Row key={it.id} it={it} now={now} pending={pendingIds.has(it.id)} onToggle={toggle} />
            ))}
          </>
        )}
      </main>

      <footer className="tqw-foot">
        <span>Enter 添加 · 点击行即可完成 · Esc {showOpts ? '收起' : '关闭'}</span>
        <Tooltip title="在主窗口打开完整待办页">
          <button type="button" className="tqw-foot-link" onClick={openTodoPage}>
            <ExportOutlined /> 全部待办
          </button>
        </Tooltip>
      </footer>
    </div>
  );
}
