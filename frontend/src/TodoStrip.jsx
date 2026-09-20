import React, { useEffect, useState } from 'react';
import { ClockCircleOutlined } from '@ant-design/icons';

async function loadSummary() {
  // 桌面小窗优先走 pywebview（免鉴权）；浏览器里降级 fetch（all 视图自带 counts + 最近一条）
  if (window.pywebview?.api?.todo_today_summary) {
    return window.pywebview.api.todo_today_summary();
  }
  const res = await fetch('/api/todos?view=all&page_size=1');
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const d = await res.json();
  const first = (d.items || [])[0];
  return {
    today: d.counts?.today || 0,
    overdue: d.counts?.overdue || 0,
    next: first ? { title: first.title, due_at: first.due_at } : null,
  };
}

/** 热键小窗顶部的今日待办速览条：没有未完成待办时整条隐藏 */
export default function TodoStrip() {
  const [s, setS] = useState(null);
  useEffect(() => {
    let alive = true;
    const run = async () => {
      try {
        const d = await loadSummary();
        if (alive && d && (d.today > 0 || d.overdue > 0)) setS(d);
        else if (alive) setS(null);
      } catch { /* 速览失败静默，不影响小窗主功能 */ }
    };
    run();
    const t = setInterval(run, 60000);
    return () => { alive = false; clearInterval(t); };
  }, []);
  if (!s) return null;
  return (
    <div className="todo-strip">
      <ClockCircleOutlined />
      <span>今日待办 <b>{s.today}</b></span>
      {s.overdue > 0 && <span className="overdue">逾期 <b>{s.overdue}</b></span>}
      {s.next?.title && <span className="next" title={s.next.title}>最近：{s.next.title}</span>}
    </div>
  );
}
