import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Empty, Spin } from 'antd';
import { CheckOutlined, ClockCircleOutlined, PlusOutlined, BellOutlined } from '@ant-design/icons';

const PRIORITY = [
  { v: 0, label: '低' },
  { v: 1, label: '中' },
  { v: 2, label: '高' },
];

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

/** 默认截止：今天 18:00（已过则明天 18:00） */
function defaultDueMs() {
  const now = Date.now();
  let t = atTime(0, 18, 0);
  if (t <= now) t = atTime(1, 18, 0);
  return t;
}

function toLocalInput(ms) {
  if (!ms) return '';
  const d = new Date(ms);
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

function parseLocalInput(v) {
  if (!v) return null;
  const t = new Date(v).getTime();
  return Number.isFinite(t) ? t : null;
}
import BrandMark from './BrandMark.jsx';

function closeWin() {
  if (window.pywebview?.api?.close_todo) {
    window.pywebview.api.close_todo();
  } else {
    window.close();
  }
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

async function loadAll() {
  if (window.pywebview?.api?.todo_list_today) {
    const r = await window.pywebview.api.todo_list_today();
    return { items: (r && r.items) || [], upcoming: (r && r.upcoming) || [] };
  }
  const res = await fetch('/api/todos?view=today&page_size=50');
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const items = (await res.json()).items || [];
  let upcoming = [];
  try {
    const res2 = await fetch('/api/todos?view=upcoming&page_size=10');
    if (res2.ok) upcoming = (await res2.json()).items || [];
  } catch { /* 非关键 */ }
  return { items, upcoming };
}

async function toggleApi(id) {
  if (window.pywebview?.api?.todo_toggle) {
    const r = await window.pywebview.api.todo_toggle(id);
    if (!r || !r.ok) throw new Error((r && r.error) || '操作失败');
    return;
  }
  const res = await fetch(`/api/todos/${id}/toggle`, { method: 'POST' });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
}

async function addApi(payload) {
  const body = typeof payload === 'string' ? { title: payload } : payload;
  if (window.pywebview?.api?.todo_add) {
    const r = await window.pywebview.api.todo_add(
      body.title, body.due_at, body.priority, body.remind_at, body.notes || '',
    );
    if (!r || !r.ok) throw new Error((r && r.error) || '添加失败');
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
}

function Row({ it, now, busy, out, onToggle }) {
  const chip = dueChip(it, now);
  return (
    <div className={`tqw-row${it.done ? ' is-done' : ''}${out ? ' is-out' : ''}`}>
      <button
        type="button"
        className="tqw-check"
        aria-label={it.done ? '标记未完成' : '标记完成'}
        disabled={busy}
        onClick={() => onToggle(it)}
      >
        {it.done && <CheckOutlined />}
      </button>
      <div className="tqw-row-body">
        <span className="tqw-row-title">{it.title}</span>
        <div className="tqw-row-meta">
          {chip && (
            <span className={`tqw-due${chip.overdue ? ' is-overdue' : ''}`}>
              <ClockCircleOutlined /> {chip.overdue ? '逾期 · ' : ''}{chip.text}
            </span>
          )}
          {it.repeat && <span className="tqw-loop">循环</span>}
        </div>
      </div>
    </div>
  );
}

/** 全局热键呼出的待办小窗：快速记录 + 勾选完成今日待办 */
export default function TodoQuick() {
  const { message } = AntApp.useApp();
  const [data, setData] = useState(null);
  const [title, setTitle] = useState('');
  const [busy, setBusy] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const [removingId, setRemovingId] = useState(null);
  const [dueMs, setDueMs] = useState(() => defaultDueMs());
  const [priority, setPriority] = useState(1);
  const [remind, setRemind] = useState(true);
  const [showOpts, setShowOpts] = useState(true);
  const inputRef = useRef(null);

  const load = useCallback(async () => {
    try {
      setData(await loadAll());
    } catch (e) {
      setData({ items: [], upcoming: [] });
      message.error(e.message || '读取待办失败');
    }
  }, [message]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 60000);
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    const focus = () => inputRef.current?.focus?.();
    window.addEventListener('pywebviewready', () => setTimeout(focus, 50));
    const onFocus = () => setTimeout(focus, 30);
    window.addEventListener('focus', onFocus);
    const t = setTimeout(focus, 200);
    return () => {
      window.removeEventListener('focus', onFocus);
      clearTimeout(t);
    };
  }, []);

  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') closeWin(); };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, []);

  const toggle = async (it) => {
    setBusy(true);
    try {
      await toggleApi(it.id);
      // 先播退场动画，结束后重新拉取，保证分组与滚动后的重复任务准确
      setRemovingId(it.id);
      setTimeout(() => { setRemovingId(null); load(); }, 380);
      if (!it.done && it.repeat) message.success('已完成，已生成下一次待办');
    } catch (e) {
      message.error(e.message || '操作失败');
    }
    setBusy(false);
  };

  const add = async () => {
    const v = title.trim();
    if (!v) return;
    try {
      const remindAt = remind && dueMs ? Math.max(Date.now(), dueMs - 15 * 60 * 1000) : null;
      await addApi({
        title: v,
        due_at: dueMs,
        priority,
        remind_at: remindAt,
      });
      setTitle('');
      message.success(dueMs ? '已添加（含截止时间）' : '已添加');
      load();
    } catch (e) {
      message.error(e.message || '添加失败');
    }
  };

  const todayCount = data ? data.items.length : 0;
  const overdueCount = data
    ? data.items.filter((x) => !x.done && x.due_at && x.due_at < now).length
    : 0;

  return (
    <div className="tqw">
      <header className="tqw-head">
        <span className="tqw-brand"><BrandMark size={34} /></span>
        <div className="tqw-head-text">
          <b>待办</b>
          <span className="tqw-head-sub">
            {data
              ? (todayCount > 0
                ? <>今日 {todayCount}{overdueCount > 0 && <i className="tqw-overdue-num"> · 逾期 {overdueCount}</i>}</>
                : '今天没有安排')
              : '加载中…'}
          </span>
        </div>
        <span className="tqw-esc">Esc 关闭</span>
      </header>

      <div className="tqw-compose">
        <div className="tqw-add">
          <PlusOutlined className="tqw-add-ico" />
          <input
            ref={inputRef}
            value={title}
            maxLength={200}
            placeholder="要做什么？回车添加…"
            onChange={(e) => setTitle(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.nativeEvent.isComposing) add();
            }}
          />
          <button type="button" className="tqw-add-btn" disabled={!title.trim()} onClick={add}>
            添加
          </button>
        </div>

        <div className="tqw-opts" data-open={showOpts || undefined}>
          <button
            type="button"
            className="tqw-opt-toggle"
            onClick={() => setShowOpts((v) => !v)}
            aria-expanded={showOpts}
          >
            {showOpts ? '收起选项' : '时间 / 优先级'}
          </button>

          {showOpts && (
            <>
              <div className="tqw-opt-row" role="group" aria-label="快捷截止时间">
                <button type="button" className={`tqw-chip${dueMs && new Date(dueMs).toDateString() === new Date().toDateString() && new Date(dueMs).getHours() === 18 ? ' on' : ''}`}
                  onClick={() => setDueMs(atTime(0, 18, 0))}>今天 18:00</button>
                <button type="button" className={`tqw-chip${dueMs && new Date(dueMs).getDate() === new Date().getDate() + 1 && new Date(dueMs).getHours() === 9 ? ' on' : ''}`}
                  onClick={() => setDueMs(atTime(1, 9, 0))}>明天 9:00</button>
                <button type="button" className={`tqw-chip${dueMs && new Date(dueMs).getDate() === new Date().getDate() + 1 && new Date(dueMs).getHours() === 18 ? ' on' : ''}`}
                  onClick={() => setDueMs(atTime(1, 18, 0))}>明天 18:00</button>
                <button type="button" className={`tqw-chip${!dueMs ? ' on' : ''}`}
                  onClick={() => setDueMs(null)}>不定时</button>
              </div>

              <div className="tqw-opt-row">
                <label className="tqw-field">
                  <ClockCircleOutlined />
                  <input
                    type="datetime-local"
                    value={toLocalInput(dueMs)}
                    onChange={(e) => setDueMs(parseLocalInput(e.target.value))}
                  />
                </label>
                <button
                  type="button"
                  className={`tqw-remind${remind && dueMs ? ' on' : ''}`}
                  disabled={!dueMs}
                  onClick={() => setRemind((v) => !v)}
                  title="截止前 15 分钟提醒"
                >
                  <BellOutlined /> 提醒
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
            </>
          )}
        </div>
      </div>

      <main className="tqw-list">
        {data === null ? (
          <Spin style={{ display: 'block', margin: '48px auto' }} size="small" />
        ) : todayCount === 0 && data.upcoming.length === 0 ? (
          <Empty
            style={{ padding: '52px 0' }}
            imageStyle={{ height: 64 }}
            description="今天没有待办，去记录一件想做的事吧"
          />
        ) : (
          <>
            <div className="tqw-sec">
              <span>今日{overdueCount > 0 ? `（逾期 ${overdueCount}）` : ''}</span>
            </div>
            {data.items.map((it) => (
              <Row key={it.id} it={it} now={now} busy={busy} out={removingId === it.id} onToggle={toggle} />
            ))}
            {data.upcoming.length > 0 && (
              <div className="tqw-sec"><span>即将到来</span></div>
            )}
            {data.upcoming.map((it) => (
              <Row key={it.id} it={it} now={now} busy={busy} out={removingId === it.id} onToggle={toggle} />
            ))}
          </>
        )}
      </main>

      <footer className="tqw-foot">完成重复任务会自动滚动到下一次</footer>
    </div>
  );
}
