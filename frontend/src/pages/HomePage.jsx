import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { App as AntApp } from 'antd';
import {
  ArrowRightOutlined, CheckOutlined, CheckSquareOutlined,
  ClockCircleOutlined, FileTextOutlined, FundProjectionScreenOutlined,
  GithubOutlined, PictureOutlined, PlusOutlined, SendOutlined,
  SnippetsOutlined, ThunderboltOutlined, VideoCameraOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import isoWeek from 'dayjs/plugin/isoWeek';
import { api } from '../api.js';
import { fmtAgo } from '../util.js';
import { PageLoading, PageError } from '../ui.jsx';

dayjs.extend(isoWeek);

const WEEKDAY_CN = ['日', '一', '二', '三', '四', '五', '六'];
const SITE_HUES = [228, 24, 168, 266, 196, 322, 42, 108];

function atHour(day, h) {
  return dayjs().startOf('day').add(day, 'day').hour(h).minute(0).second(0).millisecond(0);
}

/* 默认截止：今天 18:00（已过则明天 18:00），与待办页快速添加同一套约定 */
function defaultDue() {
  const t = atHour(0, 18);
  return t.isAfter(dayjs()) ? t : atHour(1, 18);
}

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
  const [gitCommits, setGitCommits] = useState([]);
  const [dailyEntries, setDailyEntries] = useState([]);
  const [todos, setTodos] = useState([]);
  const [todoCounts, setTodoCounts] = useState(null);
  const [removingTodoId, setRemovingTodoId] = useState(null);
  const [qaInput, setQaInput] = useState('');
  const [quick, setQuick] = useState('');
  const [saving, setSaving] = useState(false);
  const [loadError, setLoadError] = useState(false);
  const [stats, setStats] = useState(null);
  const [ready, setReady] = useState(false);

  const now = dayjs();
  const monday = now.startOf('isoWeek');

  const load = useCallback(async () => {
    try {
      const [h, git, td, st, de] = await Promise.all([
        api('GET', '/api/home'),
        api('GET', '/api/report/entries?source=git&order=desc&page_size=8'),
        api('GET', '/api/todos?view=today&page_size=5').catch(() => null),
        api('GET', '/api/stats?range=week').catch(() => null),
        api('GET', `/api/report/entries?source=manual&day=${dayjs().format('YYYY-MM-DD')}&order=desc&page_size=4`).catch(() => null),
      ]);
      setHome(h);
      setGitCommits(git.entries);
      if (de) setDailyEntries(de.entries || []);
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
        title: content.slice(0, 100),
        content,
        day: now.format('YYYY-MM-DD'),
      });
      setQuick('');
      message.success('已写入今日日报');
      load();
    } catch (e) { message.error(e.message); }
    setSaving(false);
  };

  /* 快捷添加待办：回车即建，不跳转待办页；默认截止/提醒与待办页一致 */
  const quickAddTodo = async () => {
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
    } catch (e) { message.error(e.message || '添加失败'); }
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
  const incidentsWeek = week.incidents ?? 0;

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
    <div className={`home-v4${ready ? ' is-ready' : ''}`} data-ready={ready ? '1' : '0'}>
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
        <span className="v4-capture-hint">
          {todayCount > 0 ? `今日已记 ${todayCount} 条` : '今天还没记录'}
        </span>
        <button
          type="button"
          className="v4-btn primary sm"
          disabled={!quick.trim() || saving}
          onClick={saveQuick}
        >
          {saving ? '保存中…' : '记一笔'}
        </button>
      </div>

      {/* 一屏主体：左侧轨迹+提交两面板，右侧待办+状态/快捷合并面板 */}
      <div className="v4-body">
        <div className="v4-main">
          <section className="v4-panel v4-track enter" style={{ '--d': '100ms' }}>
            <div className="v4-panel-head">
              <div>
                <h2>本周轨迹</h2>
                <p>{stats?.start_day || monday.format('MM-DD')} ~ {stats?.end_day || now.format('MM-DD')}</p>
              </div>
              <button type="button" className="v4-link" onClick={() => go('#/generate')}>
                周报 <ArrowRightOutlined />
              </button>
            </div>

            <div className="v4-chart" aria-label="本周活跃度">
              {weekSeries.map((d, i) => {
                const future = i + 1 > weekOfDay;
                const n = d.entries + d.todos_done;
                const h = future ? 0 : Math.max(n ? 14 : 6, Math.round((n / maxBar) * 100));
                return (
                  <div key={d.day} className={`v4-bar${future ? ' future' : ''}`} title={`${d.day} · ${n}`}>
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
          </section>

          <section className="v4-panel v4-commits enter" style={{ '--d': '140ms' }}>
            <div className="v4-panel-head">
              <div>
                <h2><GithubOutlined /> 最近提交</h2>
              </div>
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
              ) : gitCommits.slice(0, 5).map((c) => (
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
            {gitCommits.length > 5 && (
              <button type="button" className="v4-commits-more v4-link" onClick={() => go('#/git')}>
                查看全部 {gitCommits.length} 条 <ArrowRightOutlined />
              </button>
            )}
          </section>
        </div>

        <div className="v4-side">
          <section className={`v4-panel v4-todo enter${overdue ? ' warn' : ''}`} style={{ '--d': '180ms' }}>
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
                <div className="v4-todo-empty">今天还没有待办</div>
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
            <div
              className="v4-todo-quick"
              title={`默认截止 ${defaultDue().format('M月D日 HH:mm')} · 提醒前 2 小时`}
            >
              <PlusOutlined />
              <input
                value={qaInput}
                onChange={(e) => setQaInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    quickAddTodo();
                  }
                }}
                placeholder="快速添加，回车创建…"
                maxLength={200}
              />
            </div>
          </section>

          <section className="v4-panel v4-sum enter" style={{ '--d': '220ms' }}>
            <div className="v4-sum-chips">
              <button type="button" className="v4-sum-chip" onClick={() => go('#/sites')}>
                <span className="k">服务</span>
                <strong className={hasAlert ? 'bad' : 'ok'}>
                  {hasAlert ? `${m.down || 0} 异常` : `${m.up ?? 0}/${m.total ?? 0}`}
                </strong>
              </button>
              <button type="button" className="v4-sum-chip" onClick={() => go('#/daily')}>
                <span className="k">日报</span>
                <strong className="c-blue">{todayCount}</strong>
              </button>
              <button type="button" className="v4-sum-chip" onClick={() => go('#/sites')}>
                <span className="k">故障</span>
                <strong className={incidentsWeek ? 'bad' : ''}>{incidentsWeek}</strong>
              </button>
              <button type="button" className="v4-sum-chip" onClick={() => go('#/git')}>
                <span className="k">提交</span>
                <strong className="c-orange">{gitCommits.length ? (gitCommits[0].project_name || 'Git') : '—'}</strong>
              </button>
            </div>
            <div className="v4-sum-log">
              <div className="v4-sum-log-title">
                <FileTextOutlined />
                <span>日报记录</span>
                <button type="button" className="v4-link" onClick={() => go('#/daily')}>
                  <ArrowRightOutlined />
                </button>
              </div>
              <div className="v4-sum-log-list">
                {dailyEntries.length === 0 ? (
                  <div className="v4-sum-log-empty">今天还没有记录</div>
                ) : dailyEntries.map((e) => (
                  <button
                    key={e.id}
                    type="button"
                    className="v4-sum-log-row"
                    onClick={() => go('#/daily')}
                  >
                    <span className="v4-sum-log-text">{e.title || e.content}</span>
                    <span className="v4-sum-log-time">{fmtAgo(e.created_at)}</span>
                  </button>
                ))}
              </div>
            </div>
            <div className="v4-quick-row">
              <button type="button" className="v4-quick" onClick={() => go('#/images')}>
                <PictureOutlined />
                <span>图片</span>
              </button>
              <button type="button" className="v4-quick" onClick={() => go('#/videos')}>
                <VideoCameraOutlined />
                <span>视频</span>
              </button>
              <button type="button" className="v4-quick" onClick={() => go('#/git')}>
                <GithubOutlined />
                <span>Git</span>
              </button>
              <button type="button" className="v4-quick" onClick={() => go('#/clipboard')}>
                <SnippetsOutlined />
                <span>剪贴板</span>
              </button>
              <button type="button" className="v4-quick" onClick={() => go('#/sites')}>
                <ThunderboltOutlined />
                <span>监听</span>
              </button>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
