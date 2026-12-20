import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, DatePicker, Empty, Spin } from 'antd';
import { CheckOutlined, ClockCircleOutlined, PlusOutlined, BellOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import PopupHeader from './PopupHeader.jsx';
import { isComposing } from '../lib/popupWindow.js';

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

/* 小窗里不用原生 datetime-local：它的日历+时分面板约 430px 宽，
   在 480px 的窗口里会被裁掉一半；改用 antd 的日期时间选择器，
   日期与时间合在同一个面板里选。 */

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
  // 默认「不定时」：输入框回车＝一条干净的待办，不静默带上 18:00 截止与提醒（时间是点一下才有的选择）
  const [dueMs, setDueMs] = useState(null);
  const [priority, setPriority] = useState(1);
  const [remind, setRemind] = useState(true);
  const [showOpts, setShowOpts] = useState(false);   // 高级项默认收起：常用路径已经在常驻那一行里
  const inputRef = useRef(null);
  const listRef = useRef(null);
  const request = useRef(0);
  const [adding, setAdding] = useState(false);
  const [pendingOnly, setPendingOnly] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);

  const load = useCallback(async () => {
    const id = ++request.current;
    try {
      const next = await loadAll();
      if (id === request.current) setData(next);
    } catch (e) {
      if (id !== request.current) return;
      setData({ items: [], upcoming: [] });
      message.error(e.message || '读取待办失败');
    }
  }, [message]);

  useEffect(() => { load(); }, [load]);

  // 窗口关闭改成隐藏复用：组件不再重新挂载，呼出时要自己复位
  useEffect(() => {
    const onReshow = () => {
      setTitle('');
      setNow(Date.now());
      setPendingOnly(false);
      setPickerOpen(false);
      inputRef.current?.focus();
      // 截止/优先级/折叠状态也一起复位——小窗每次呼出都是「干净的一笔」，不会把上一次
      // 选的「明天 9:00」静默带到这一条上（选项常驻可见，但复位更不容易出错）
      setDueMs(null); setPriority(1); setRemind(true); setShowOpts(false);
      if (listRef.current) listRef.current.scrollTop = 0;
      load();                                          // 勾掉/新加的待办要立刻看见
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
    const onReady = () => setTimeout(focus, 50);
    window.addEventListener('pywebviewready', onReady);
    // 窗口被呼出抢到前台时（OS 焦点就绪晚于首次聚焦）重新聚焦搜索框
    const onFocus = () => setTimeout(focus, 30);
    window.addEventListener('focus', onFocus);
    const t = setTimeout(focus, 200);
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

  const toggle = async (it) => {
    setBusy(true);
    try {
      await toggleApi(it.id);
      // 小窗是效率入口：勾完立刻重拉，不播退场动画（重复任务的分组也要即时反映）
      load();
      if (!it.done && it.repeat) message.success('已完成，已生成下一次待办');
    } catch (e) {
      message.error(e.message || '操作失败');
    }
    setBusy(false);
  };

  const add = async () => {
    const v = title.trim();
    if (!v || adding) return;
    setAdding(true);
    try {
      const remindAt = remind && dueMs ? Math.max(Date.now(), dueMs - 2 * 60 * 60 * 1000) : null;
      await addApi({
        title: v,
        due_at: dueMs,
        priority,
        remind_at: remindAt,
      });
      setTitle(previous => previous.trim() === v ? '' : previous);
      inputRef.current?.focus();
      message.success(dueMs ? '已添加（含截止时间）' : '已添加');
      load();
    } catch (e) {
      message.error(e.message || '添加失败');
    } finally { setAdding(false); }
  };

  const todayCount = data ? data.items.length : 0;
  const completed = data?.items.filter(it => it.done).length || 0;
  const visible = items => pendingOnly ? items.filter(it => !it.done) : items;
  const today = visible(data?.items || []);
  const upcoming = visible(data?.upcoming || []);
  const overdueCount = data
    ? data.items.filter((x) => !x.done && x.due_at && x.due_at < now).length
    : 0;

  /* 当前截止时间在常驻 chips 里对应哪一枚（复用列表徽标的同一套「今天/明天 HH:MM」口径）。
     自定义时间（不在三枚预设里）会落到 moreSummary，收起面板也看得见。 */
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
        detail={data ? `已完成 ${completed} / ${todayCount}` : '加载中…'}>
        <button type="button" className="popup-tool" aria-pressed={pendingOnly}
          onClick={() => setPendingOnly(value => !value)}>仅未完成</button>
      </PopupHeader>
      <div className="tqw-progress" aria-hidden="true">
        <span style={{ width: todayCount ? `${100 * completed / todayCount}%` : 0 }} />
      </div>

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
              if (e.key === 'Enter' && !e.repeat && !isComposing(e)) add();
            }}
          />
          <button type="button" className="tqw-add-btn" disabled={!title.trim() || adding} onClick={add}>
            添加
          </button>
        </div>

        {/* 常用路径常驻一行：不定时 / 今天 18:00 / 明天 9:00 / 明天 18:00 —— 一次点击选定，
            不必先展开面板（这是"新增"里最常走的岔路）。默认＝不定时：输入框回车就是一条
            干净的待办，不会静默带上 18:00 截止与提醒。 */}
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
          <Spin style={{ display: 'block', margin: '48px auto' }} size="small" />
        ) : !today.length && !upcoming.length ? (
          <Empty
            style={{ padding: '52px 0' }}
            imageStyle={{ height: 64 }}
            description={pendingOnly ? "没有未完成的待办" : "今天没有待办，去记录一件想做的事吧"}
          />
        ) : (
          <>
            {!!today.length && <div className="tqw-sec">
              <span>今日安排 · {today.length}</span>
              {overdueCount > 0 && <span className="tqw-overdue-num">{overdueCount} 项逾期</span>}
            </div>}
            {today.map((it) => (
              <Row key={it.id} it={it} now={now} busy={busy} onToggle={toggle} />
            ))}
            {upcoming.length > 0 && (
              <div className="tqw-sec"><span>即将到来</span></div>
            )}
            {upcoming.map((it) => (
              <Row key={it.id} it={it} now={now} busy={busy} onToggle={toggle} />
            ))}
          </>
        )}
      </main>

      <footer className="tqw-foot">Enter 添加　·　Esc {showOpts ? '收起更多选项' : '关闭'}</footer>
    </div>
  );
}
