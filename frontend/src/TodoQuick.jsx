import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Checkbox, Empty, Input, Spin } from 'antd';
import { CheckSquareOutlined, ClockCircleOutlined, PlusOutlined } from '@ant-design/icons';
import BrandMark from './BrandMark.jsx';

function closeWin() {
  if (window.pywebview?.api?.close_todo) {
    window.pywebview.api.close_todo();
  } else {
    window.close();
  }
}

function dueText(ms, now) {
  if (!ms) return '';
  const d = new Date(ms);
  const p = (n) => String(n).padStart(2, '0');
  const hm = `${p(d.getHours())}:${p(d.getMinutes())}`;
  if (d.toDateString() === new Date(now).toDateString()) return `今天 ${hm}`;
  if (d.toDateString() === new Date(now + 86400000).toDateString()) return `明天 ${hm}`;
  return `${d.getMonth() + 1}-${d.getDate()} ${hm}`;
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

function TodoRow({ it, now, busy, onToggle }) {
  const overdue = !it.done && it.due_at && it.due_at < now;
  return (
    <div className={`tq-row${it.done ? ' done' : ''}`}>
      <Checkbox checked={!!it.done} disabled={busy} onChange={() => onToggle(it)} />
      <span className="tq-title">{it.title}</span>
      {it.repeat && <span className="tq-repeat">循环</span>}
      {it.due_at && (
        <span className={`tq-due${overdue ? ' overdue' : ''}`}>
          <ClockCircleOutlined /> {dueText(it.due_at, now)}
        </span>
      )}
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
        const move = (arr) => {
          const found = arr.find((x) => x.id === it.id);
          if (!found) return arr;
          const flipped = { ...found, done: !found.done };
          // 完成后从列表移除（重复任务滚动到下一次，也会换截止时间）；取消完成则放回今天列表
          const others = arr.filter((x) => x.id !== it.id);
          return flipped.done ? others : [flipped, ...others];
        };
        return { items: move(prev.items), upcoming: move(prev.upcoming) };
      });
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
      await addApi(v);
      setTitle('');
      message.success('已添加');
      load();
    } catch (e) {
      message.error(e.message || '添加失败');
    }
  };

  if (data === null) return <Spin style={{ display: 'block', margin: '48px auto' }} size="small" />;

  return (
    <div className="cb-root">
      <div className="cb-shell">
        <header className="cb-header">
          <BrandMark size={32} />
          <div className="cb-brand">
            <span className="cb-title"><CheckSquareOutlined /> 待办</span>
            <span className="cb-sub">回车快速记录，勾选即完成</span>
          </div>
          <span className="cb-kbd">Esc 关闭</span>
        </header>

        <div className="cb-search">
          <Input
            ref={inputRef}
            allowClear
            className="cb-search-input"
            prefix={<PlusOutlined style={{ color: 'var(--text3)' }} />}
            placeholder="要做什么？回车添加…"
            value={title}
            maxLength={200}
            onChange={(e) => setTitle(e.target.value)}
            onPressEnter={add}
          />
        </div>

        <main className="cb-list">
          {data.items.length === 0 && data.upcoming.length === 0 ? (
            <Empty
              style={{ padding: '48px 0' }}
              imageStyle={{ height: 64 }}
              description="今天没有待办，赞！"
            />
          ) : (
            <>
              {data.items.map((it) => (
                <TodoRow key={it.id} it={it} now={now} busy={busy} onToggle={toggle} />
              ))}
              {data.upcoming.length > 0 && <div className="tq-sec">即将到来</div>}
              {data.upcoming.map((it) => (
                <TodoRow key={it.id} it={it} now={now} busy={busy} onToggle={toggle} />
              ))}
            </>
          )}
        </main>

        <footer className="cb-footer">
          <span className="cb-hint">完成重复任务会自动滚动到下一次</span>
        </footer>
      </div>
    </div>
  );
}
