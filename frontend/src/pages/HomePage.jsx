import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { App as AntApp } from 'antd';
import {
  ArrowRightOutlined, CheckOutlined, CheckSquareOutlined,
  ClockCircleOutlined, FileTextOutlined, FundProjectionScreenOutlined,
  GlobalOutlined, GithubOutlined, PlusOutlined, SendOutlined,
  SnippetsOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import isoWeek from 'dayjs/plugin/isoWeek';
import { api } from '../api.js';
import { fmtAgo, fmtLatency, STATE_TEXT } from '../util.js';
import { PageLoading, PageError } from '../ui.jsx';

dayjs.extend(isoWeek);

const WEEKDAY_CN = ['日', '一', '二', '三', '四', '五', '六'];
const SITE_HUES = [228, 24, 168, 266, 196, 322, 42, 108];

function greetingOf() {
  const h = new Date().getHours();
  if (h < 6) return '夜深了';
  if (h < 12) return '早上好';
  if (h < 14) return '中午好';
  if (h < 18) return '下午好';
  return '晚上好';
}

export default function HomePage({ profile, go }) {
  const { message } = AntApp.useApp();
  const [home, setHome] = useState(null);
  const [monitors, setMonitors] = useState([]);
  const [gitCommits, setGitCommits] = useState([]);
  const [todos, setTodos] = useState([]);
  const [todoCounts, setTodoCounts] = useState(null);
  const [removingTodoId, setRemovingTodoId] = useState(null);
  const [quick, setQuick] = useState('');
  const [saving, setSaving] = useState(false);
  const [loadError, setLoadError] = useState(false);
  const [stats, setStats] = useState(null);
  const [ready, setReady] = useState(false);

  const now = dayjs();
  const monday = now.startOf('isoWeek');

  const load = useCallback(async () => {
    try {
      const [h, ov, git, td, st] = await Promise.all([
        api('GET', '/api/home'),
        api('GET', '/api/overview'),
        api('GET', '/api/report/entries?source=git&order=desc&page_size=12'),
        api('GET', '/api/todos?view=today&page_size=5').catch(() => null),
        api('GET', '/api/stats?range=week').catch(() => null),
      ]);
      setHome(h);
      setMonitors(ov.monitors);
      setGitCommits(git.entries);
      if (td) {
        setTodos(td.items || []);
        setTodoCounts(td.counts || null);
      }
      setStats(st);
      setLoadError(false);
      setReady(true);
    } catch {
      setLoadError(true);
    }
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(() => { if (!document.hidden) load(); }, 12000);
    return () => clearInterval(t);
  }, [load]);

  const saveQuick = async () => {
    const content = quick.trim();
    if (!content || saving) return;
    setSaving(true);
    try {
      await api('POST', '/api/report/entries', {
        content,
        day: now.format('YYYY-MM-DD'),
      });
      setQuick('');
      message.success('已写入今日日报');
      load();
    } catch (e) { message.error(e.message); }
    setSaving(false);
  };

  const toggleTodo = async (t) => {
    try {
      await api('POST', `/api/todos/${t.id}/toggle`, {});
      if (!t.done && t.repeat) message.success('已完成，滚动到下一次');
      setRemovingTodoId(t.id);
      setTimeout(() => { setRemovingTodoId(null); load(); }, 340);
    } catch (e) { message.error(e.message); }
  };

  const series = stats?.series || [];
  const week = stats?.summary || {};
  // 始终铺满 7 天：周初只有一两天数据时不留空档
  const weekSeries = useMemo(() => {
    const byDay = new Map(series.map((d) => [d.day, d]));
    return Array.from({ length: 7 }, (_, i) => {
      const day = monday.add(i, 'day').format('YYYY-MM-DD');
      return byDay.get(day) || { day, entries: 0, todos_done: 0 };
    });
  }, [series, monday]);
  const maxBar = useMemo(
    () => Math.max(1, ...series.map((x) => x.entries + x.todos_done)),
    [series],
  );
  const todayCount = home ? home.today.manual + home.today.git : 0;
  const m = home?.monitors || {};
  const hasAlert = (m.down ?? 0) > 0 || (m.degraded ?? 0) > 0;
  const overdue = todoCounts?.overdue ?? 0;
  const todoToday = todoCounts?.today ?? 0;
  const monitorList = useMemo(() => [...monitors].sort((a, b) => {
    const rank = { down: 0, degraded: 1, pending: 2, up: 3, paused: 4 };
    return (rank[a.state] ?? 9) - (rank[b.state] ?? 9);
  }), [monitors]);

  if (!home && loadError) return <PageError onRetry={load} />;
  if (!home) return <PageLoading minHeight={240} />;

  const name = profile?.name || '';
  const g = greetingOf();
  const dayNum = now.date();
  const weekOfDay = Math.min(7, Math.max(1, now.diff(monday, 'day') + 1));
  const status = hasAlert
    ? `有服务异常，优先处理监听`
    : overdue > 0
      ? `${overdue} 项待办已逾期`
      : todoToday > 0
        ? `今日待办 ${todoToday} 项`
        : todayCount > 0
          ? `已记录 ${todayCount} 条`
          : '从记一笔开始今天';

  return (
    <div className={`home-screen home-v4${ready ? ' is-ready' : ''}`} data-ready={ready ? '1' : '0'}>
      {/* 顶栏：日期徽章 + 问候 + 主操作 */}
      <header className="v4-head enter" style={{ '--d': '0ms' }}>
        <div className="v4-date">
          <div className="v4-daynum">{String(dayNum).padStart(2, '0')}</div>
          <div className="v4-date-side">
            <div className="v4-date-top">
              <span>{now.month() + 1}月</span>
              <span className="v4-dot" />
              <span>周{WEEKDAY_CN[now.day()]}</span>
            </div>
            <div className="v4-weekpips" aria-label={`第 ${weekOfDay} / 7 天`}>
              {Array.from({ length: 7 }, (_, i) => (
                <i key={i} className={i + 1 <= weekOfDay ? 'on' : ''} />
              ))}
            </div>
          </div>
        </div>

        <div className="v4-greet">
          <h1>{g}{name ? `，${name}` : ''}</h1>
          <p>
            <span className={hasAlert ? 'tag-warn' : overdue ? 'tag-warn' : 'tag-ok'}>{status}</span>
            <span className="v4-greet-sep">·</span>
            <span>
              本周 {week.entries ?? 0} 记录 / {week.git ?? 0} 提交 / {week.todos_done ?? 0} 完成
            </span>
          </p>
        </div>

        <div className="v4-head-acts">
          <button type="button" className="v4-btn ghost" onClick={() => go('#/todo?new=1')}>
            <PlusOutlined />
            <span>待办</span>
          </button>
          <button type="button" className="v4-btn ghost" onClick={() => go('#/generate')}>
            <FundProjectionScreenOutlined />
            <span>周报</span>
          </button>
          <button type="button" className="v4-btn primary" onClick={() => go('#/daily')}>
            <FileTextOutlined />
            <span>日报</span>
          </button>
        </div>
      </header>

      {/* 速记条 */}
      <div className={`v4-capture enter${quick ? ' on' : ''}`} style={{ '--d': '60ms' }}>
        <div className="v4-capture-icon"><SendOutlined /></div>
        <input
          value={quick}
          onChange={(e) => setQuick(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              saveQuick();
            }
          }}
          placeholder="随手记一笔今天的工作，回车保存…"
          maxLength={2000}
        />
        <button
          type="button"
          className="v4-btn primary sm"
          disabled={!quick.trim() || saving}
          onClick={saveQuick}
        >
          {saving ? '保存中…' : '记一笔'}
        </button>
      </div>

      {/* 一屏主体：左侧轨迹+提交填满，右侧行动区 */}
      <div className="v4-body">
        <section className="v4-panel v4-track enter" style={{ '--d': '100ms' }}>
          <div className="v4-panel-head">
            <div>
              <h2>本周轨迹</h2>
              <p>
                {stats?.start_day || monday.format('MM-DD')} ~ {stats?.end_day || now.format('MM-DD')}
                <span className="v4-greet-sep"> · </span>
                记录 {week.entries ?? 0} · 提交 {week.git ?? 0} · 完成 {week.todos_done ?? 0}
              </p>
            </div>
            <button type="button" className="v4-link" onClick={() => go('#/generate')}>
              周报 <ArrowRightOutlined />
            </button>
          </div>

          <div className="v4-track-main">
            <div className="v4-chart" aria-label="本周活跃度">
              {weekSeries.map((d, i) => {
                const n = d.entries + d.todos_done;
                const h = Math.max(n ? 14 : 6, Math.round((n / maxBar) * 100));
                return (
                  <div key={d.day} className="v4-bar" title={`${d.day} · ${n}`}>
                    <span className="v4-bar-val">{n || ''}</span>
                    <div className="v4-bar-well">
                      <div
                        className={`v4-bar-fill${n ? ' on' : ''}${i + 1 === weekOfDay ? ' today' : ''}`}
                        style={{ height: `${h}%`, transitionDelay: `${120 + i * 40}ms` }}
                      />
                    </div>
                    <span className={`v4-bar-label${i + 1 === weekOfDay ? ' today' : ''}`}>
                      {d.day.slice(8)}
                    </span>
                  </div>
                );
              })}
            </div>

            <div className="v4-track-side">
              {[
                { k: 'e', label: '工作记录', value: week.entries ?? 0, tone: 'blue' },
                { k: 'g', label: 'Git 提交', value: week.git ?? 0, tone: 'orange' },
                { k: 't', label: '完成待办', value: week.todos_done ?? 0, tone: 'green' },
                { k: 'i', label: '故障事件', value: week.incidents ?? 0, tone: (week.incidents ?? 0) ? 'red' : 'mute' },
              ].map((x) => (
                <div key={x.k} className={`v4-kpi ${x.tone}`}>
                  <b>{x.value}</b>
                  <span>{x.label}</span>
                </div>
              ))}
            </div>
          </div>

          {/* 提交流填满左栏剩余高度，消除空白 */}
          <div className="v4-track-commits">
            <div className="v4-track-commits-head">
              <h3><GithubOutlined /> 最近提交</h3>
              <button type="button" className="v4-link" onClick={() => go('#/git')}>
                Git 项目 <ArrowRightOutlined />
              </button>
            </div>
            <div className="v4-commit-feed">
              {gitCommits.length === 0 ? (
                <button type="button" className="v4-empty-cta" onClick={() => go('#/git')}>
                  <PlusOutlined />
                  <span>添加本地仓库，提交会自动进日报</span>
                </button>
              ) : gitCommits.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  className="v4-commit"
                  onClick={() => go('#/git')}
                >
                  <span className="v4-commit-repo">{c.project_name || 'Git'}</span>
                  <span className="v4-commit-msg">{c.content}</span>
                  <span className="v4-commit-meta">
                    {(c.ref || '').slice(0, 7)} · {fmtAgo(c.committed_at || c.created_at)}
                  </span>
                </button>
              ))}
            </div>
          </div>
        </section>

        <div className="v4-side">
          <section className={`v4-panel v4-todo enter${overdue ? ' warn' : ''}`} style={{ '--d': '140ms' }}>
            <div className="v4-panel-head">
              <div>
                <h2>
                  <CheckSquareOutlined />
                  今日待办
                  {todoToday > 0 && <i className="v4-count">{todoToday}</i>}
                  {overdue > 0 && <i className="v4-count warn">{overdue}</i>}
                </h2>
              </div>
              <button type="button" className="v4-link" onClick={() => go('#/todo')}>
                管理 <ArrowRightOutlined />
              </button>
            </div>
            <div className="v4-todo-list">
              {todos.length === 0 ? (
                <button type="button" className="v4-empty-cta" onClick={() => go('#/todo?new=1')}>
                  <PlusOutlined />
                  <span>今天还没有待办，新建一条</span>
                </button>
              ) : todos.map((t) => {
                const isOverdue = !t.done && t.due_at && t.due_at < Date.now();
                const d = t.due_at ? dayjs(t.due_at) : null;
                return (
                  <div
                    key={t.id}
                    className={`v4-todo-row${t.done ? ' done' : ''}${removingTodoId === t.id ? ' out' : ''}`}
                  >
                    <button
                      type="button"
                      className="v4-check"
                      aria-label={t.done ? '取消完成' : '完成'}
                      onClick={() => toggleTodo(t)}
                    >
                      {t.done && <CheckOutlined />}
                    </button>
                    <div className="v4-todo-main">
                      <div className="v4-todo-title">{t.title}</div>
                      <div className="v4-todo-meta">
                        {t.priority === 2 && <em className="hi">高</em>}
                        {d && (
                          <span className={isOverdue ? 'bad' : ''}>
                            <ClockCircleOutlined />
                            {d.isSame(now, 'day') ? d.format('HH:mm') : d.format('M/D HH:mm')}
                          </span>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </section>

          <section className="v4-panel v4-mix enter" style={{ '--d': '180ms' }}>
            <div className="v4-mix-row">
              <div className="v4-mix-label">
                <GlobalOutlined />
                <span>服务</span>
              </div>
              <button type="button" className="v4-mix-val" onClick={() => go('#/sites')}>
                <strong className={hasAlert ? 'bad' : 'ok'}>
                  {hasAlert ? `${m.down || 0} 异常` : `${m.up ?? 0}/${m.total ?? 0}`}
                </strong>
                <span>{hasAlert ? '立即查看' : STATE_TEXT[monitorList[0]?.state] || '正常'}</span>
              </button>
            </div>
            <div className="v4-mix-row">
              <div className="v4-mix-label">
                <GithubOutlined />
                <span>提交</span>
              </div>
              <button type="button" className="v4-mix-val" onClick={() => go('#/git')}>
                <strong className="c-orange">{gitCommits.length ? (gitCommits[0].project_name || 'Git') : '—'}</strong>
                <span>
                  {gitCommits[0]?.content
                    ? gitCommits[0].content.slice(0, 18)
                    : '暂无收集'}
                </span>
              </button>
            </div>
            <div className="v4-mix-row">
              <div className="v4-mix-label">
                <SnippetsOutlined />
                <span>今日</span>
              </div>
              <button type="button" className="v4-mix-val" onClick={() => go('#/daily')}>
                <strong className="c-blue">{todayCount}</strong>
                <span>条日报 · 手动 {home.today.manual}</span>
              </button>
            </div>
          </section>

          <section className="v4-panel v4-foot enter" style={{ '--d': '220ms' }}>
            <button type="button" className="v4-quick" onClick={() => go('#/clipboard')}>
              <SnippetsOutlined />
              <span>剪贴板</span>
            </button>
            <button type="button" className="v4-quick" onClick={() => go('#/sites')}>
              <ThunderboltOutlined />
              <span>监听</span>
            </button>
            <button type="button" className="v4-quick" onClick={() => go('#/generate')}>
              <FundProjectionScreenOutlined />
              <span>生成周报</span>
            </button>
          </section>
        </div>
      </div>
    </div>
  );
}
