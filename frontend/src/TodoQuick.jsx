import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Empty, Spin } from 'antd';
import { CheckOutlined, ClockCircleOutlined, PlusOutlined } from '@ant-design/icons';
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

async function addApi(title) {
  if (window.pywebview?.api?.todo_add) {
    const r = await window.pywebview.api.todo_add(title);
    if (!r || !r.ok) throw new Error((r && r.error) || '添加失败');
    return;
  }
  const res = await fetch('/api/todos', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title }),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
}

function Row({ it, now, busy, onToggle }) {
  const chip = dueChip(it, now);
  return (
    <div className={`tqw-row${it.done ? ' is-done' : ''}`}>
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
      setData((prev) => {
        if (!prev) return prev;
        const drop = (arr) => arr.filter((x) => x.id !== it.id);
        // 勾选完成：从未完成列表移除；取消勾选：放回今天列表
        return it.done
          ? { items: [it, ...prev.items], upcoming: prev.upcoming }
          : { items: drop(prev.items), upcoming: drop(prev.upcoming) };
      });
      load(); // 重新拉取，保证分组与滚动后的重复任务准确
    } catch (e) {
      message.error(e.message || '操作失败');
    }
    setBusy(false);
  };

  const add = async () => {
    const v = title.trim();
    if (!v) return;
    try {
      await addApi(v);
      setTitle('');
      message.success('已添加');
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

      <div className="tqw-add">
        <PlusOutlined className="tqw-add-ico" />
        <input
          ref={inputRef}
          value={title}
          maxLength={200}
          placeholder="要做什么？回车添加…"
          onChange={(e) => setTitle(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') add(); }}
        />
        <button type="button" className="tqw-add-btn" disabled={!title.trim()} onClick={add}>
          添加
        </button>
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
              <Row key={it.id} it={it} now={now} busy={busy} onToggle={toggle} />
            ))}
            {data.upcoming.length > 0 && (
              <div className="tqw-sec"><span>即将到来</span></div>
            )}
            {data.upcoming.map((it) => (
              <Row key={it.id} it={it} now={now} busy={busy} onToggle={toggle} />
            ))}
          </>
        )}
      </main>

      <footer className="tqw-foot">完成重复任务会自动滚动到下一次</footer>
    </div>
  );
}
