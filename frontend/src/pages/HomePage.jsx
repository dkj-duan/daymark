import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp } from 'antd';
import {
  ArrowRightOutlined, CalendarOutlined, CheckOutlined, CheckSquareOutlined,
  ClockCircleOutlined, FileTextOutlined, FundProjectionScreenOutlined,
  GithubOutlined, HourglassOutlined, PictureOutlined, PlusOutlined, SendOutlined,
  SnippetsOutlined, ThunderboltOutlined, VideoCameraOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { leftNumber, nextDayText } from '../features/countdown/dates.js';
import { fmtDays, fmtPct } from '../features/life/format.js';
import LifeBar from '../features/life/LifeBar.jsx';
import isoWeek from 'dayjs/plugin/isoWeek';
import { api } from '../lib/api.js';
import FlipClock from '../components/FlipClock.jsx';
import CalendarPanel from '../components/CalendarPanel.jsx';
import { fmtAgo } from '../lib/util.js';
import { PageLoadingDeferred, PageError } from '../lib/ui.jsx';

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

function dayLabel(day) {
  const d = dayjs(day);
  return `${d.format('M/D')} 周${WEEKDAY_CN[d.day()]}`;
}

/* 柱高标尺：把本周峰值抬到「好读的档位」。
   直接用峰值当满格会让「全周每天都只记 1 条」的七根柱顶格、看起来像满勤 */
function niceMax(v) {
  const steps = [4, 6, 8, 10, 12, 16, 20, 30, 40, 60, 80, 120, 160, 240, 400];
  const n = Math.max(4, Math.ceil(v));
  return steps.find((s) => s >= n) || Math.ceil(n / 100) * 100;
}

export default function HomePage({ profile, go }) {
  const { message } = AntApp.useApp();
  const [home, setHome] = useState(null);
  const [gitCommits, setGitCommits] = useState([]);
  const [gitTotal, setGitTotal] = useState(0);
  const [dailyEntries, setDailyEntries] = useState([]);
  const [todos, setTodos] = useState([]);
  const [todoCounts, setTodoCounts] = useState(null);
  const [todoTotal, setTodoTotal] = useState(0);
  const [hoverDay, setHoverDay] = useState(null);
  const [removingTodoId, setRemovingTodoId] = useState(null);
  const [qaInput, setQaInput] = useState('');
  const [quick, setQuick] = useState('');
  const [saving, setSaving] = useState(false);
  const [loadError, setLoadError] = useState(false);
  const [stats, setStats] = useState(null);
  const [ready, setReady] = useState(false);
  const [calOpen, setCalOpen] = useState(false);
  const [cDays, setCDays] = useState([]);          // 倒数日：最近要到的几个
  const [lifeData, setLifeData] = useState(null);  // 人生进度：迷你那一条
  const homeRequest = useRef(null);
  const listRequest = useRef(null);
  const refreshAfterToggle = useRef(null);

  const now = dayjs();
  const monday = now.startOf('isoWeek');

  /* 首页只放「接下来要发生的三个」：今天到的排最前，其余按剩余天数。
     排序与天数都用后端给的 days_left——循环条目（每周/每月/农历生日）在那边已经
     折算成「下次发生日」，前端再算一遍会漏掉农历与月末夹取。 */
  const nearestDays = useMemo(() => {
    const rows = [];
    for (const it of cDays) {
      if (it.days_left == null || it.days_left < 0) continue;   // 一次性且已过的不进榜
      const { big, unit } = leftNumber(it);
      rows.push({
        uid: it.uid,
        title: it.title,
        big,
        unit,
        today: it.days_left === 0,
        left: it.days_left,
        dateStr: nextDayText(it),
      });
    }
    rows.sort((a, b) => (Number(b.today) - Number(a.today)) || (a.left - b.left));
    return rows.slice(0, 3);
  }, [cDays]);

  /* /api/home 是首页的硬依赖（失败＝整页错误）；列表类数据慢变，单独拉、失败只降级 */
  const loadHome = useCallback(async () => {
    homeRequest.current?.abort();
    const controller = new AbortController();
    homeRequest.current = controller;
    try {
      const h = await api('GET', '/api/home', undefined, { signal: controller.signal });
      if (controller.signal.aborted) return;
      setHome(h);
      setLoadError(false);
      setReady(true);
    } catch {
      if (!controller.signal.aborted) setLoadError(true);
    }
  }, []);

  const loadLists = useCallback(() => {
    listRequest.current?.abort();
    const controller = new AbortController();
    listRequest.current = controller;
    const read = async (path, update) => {
      try {
        const result = await api('GET', path, undefined, { signal: controller.signal });
        if (!controller.signal.aborted) update(result);
      } catch (error) {
        if (!controller.signal.aborted) console.warn('首页卡片刷新失败', path, error.message);
      }
    };
    // 首页各卡片只依赖各自的数据，慢接口返回前其他卡片可以先显示。
    read('/api/report/entries?source=git&order=desc&page_size=40', (git) => {
      setGitCommits(git.entries || []);
      setGitTotal(git.total ?? 0);
    });
    read('/api/todos?view=today&page_size=5', (td) => {
      setTodos(td.items || []);
      setTodoCounts(td.counts || null);
      setTodoTotal(td.total ?? 0);
    });
    read('/api/stats?range=week', setStats);
    read(`/api/report/entries?source=manual&day=${dayjs().format('YYYY-MM-DD')}&order=desc&page_size=30`,
      (entries) => setDailyEntries(entries.entries || []));
    read('/api/countdowns', (countdowns) => setCDays(countdowns.items || []));
    read('/api/life', setLifeData);
  }, []);

  /* 用户操作后要立刻看到结果：两类都刷新一次 */
  const load = useCallback(() => { loadHome(); loadLists(); }, [loadHome, loadLists]);

  useEffect(() => {
    load();
    /* 监听状态值得高频看；列表/统计 60s 一轮就够，别每 12 秒打五个接口 */
    const fast = setInterval(() => { if (!document.hidden) loadHome(); }, 12000);
    const slow = setInterval(() => { if (!document.hidden) loadLists(); }, 60000);
    return () => {
      clearInterval(fast);
      clearInterval(slow);
      clearTimeout(refreshAfterToggle.current);
      homeRequest.current?.abort();
      listRequest.current?.abort();
    };
  }, [load, loadHome, loadLists]);

  /* 顶栏全局同步拉下来的倒数日/记录，回到首页时立即反映 */
  useEffect(() => {
    const onSyncDone = () => loadLists();
    window.addEventListener('vigil-sync-done', onSyncDone);
    return () => window.removeEventListener('vigil-sync-done', onSyncDone);
  }, [loadLists]);

  const saveQuick = async () => {
    const content = quick.trim();
    if (!content || saving) return;
    setSaving(true);
    try {
      await api('POST', '/api/report/entries', {
        title: '',            // 纯内容速记：不写主题（与启动器同一口径，列表首行兜底显示）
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
      clearTimeout(refreshAfterToggle.current);
      refreshAfterToggle.current = setTimeout(() => { setRemovingTodoId(null); load(); }, 340);
    } catch (e) { message.error(e.message); }
  };

  const series = stats?.series || [];
  const week = stats?.summary || {};
  /* 依赖只放字符串键：monday 是每次渲染新建的 dayjs 对象，放进去 useMemo 恒失效 */
  const mondayKey = monday.format('YYYY-MM-DD');
  const weekOfDay = Math.min(7, Math.max(1, now.diff(monday, 'day') + 1));

  // 始终铺满 7 天：周初只有一两天数据时不留空档
  const weekSeries = useMemo(() => {
    const byDay = new Map(series.map((d) => [d.day, d]));
    const base = dayjs(mondayKey);
    return Array.from({ length: 7 }, (_, i) => {
      const day = base.add(i, 'day').format('YYYY-MM-DD');
      const hit = byDay.get(day) || {};
      const manual = hit.manual || 0;
      const git = hit.git || 0;
      const done = hit.todos_done || 0;
      return { day, manual, git, done, total: manual + git + done };
    });
  }, [series, mondayKey]);

  const scaleMax = useMemo(
    () => niceMax(weekSeries.reduce((mx, x) => Math.max(mx, x.total), 0)),
    [weekSeries],
  );
  const weekTotal = useMemo(() => weekSeries.reduce((s, x) => s + x.total, 0), [weekSeries]);

  /* 图表底部那行：默认本周概览，鼠标停在某根柱上换成当天的拆解 */
  const chartHint = useMemo(() => {
    const hit = hoverDay ? weekSeries.find((x) => x.day === hoverDay) : null;
    if (hit) {
      return `${dayLabel(hit.day)} · 随手记 ${hit.manual} · 提交 ${hit.git} · 待办 ${hit.done} · 共 ${hit.total}`;
    }
    if (!weekTotal) return '本周还没有记录 · 在上面速记条写一笔';
    const peak = weekSeries.reduce((a, b) => (b.total > a.total ? b : a));
    const avg = Math.round((weekTotal / Math.max(1, weekOfDay)) * 10) / 10;
    return `本周 ${weekTotal} 项 · 日均 ${avg} · 峰值 ${dayLabel(peak.day)} ${peak.total}`;
  }, [hoverDay, weekSeries, weekTotal, weekOfDay]);

  const todayCount = home ? home.today.manual + home.today.git : 0;
  const yest = home?.yesterday || {};
  const yestCount = (yest.manual || 0) + (yest.git || 0);
  const m = home?.monitors || {};
  const alertCount = (m.down ?? 0) + (m.degraded ?? 0) + (m.attention ?? 0);
  const hasAlert = alertCount > 0;
  const overdue = todoCounts?.overdue ?? 0;
  const todoToday = todoCounts?.today ?? 0;
  const incidentsWeek = week.incidents ?? 0;
  const weekGit = stats ? (week.git ?? 0) : null;
  const hiddenTodos = Math.max(0, todoTotal - todos.length);

  if (!home && loadError) return <PageError onRetry={load} />;
  if (!home) return <PageLoadingDeferred minHeight={240} />;

  const name = profile?.name || '';
  const g = greetingOf();
  const dayNum = now.date();

  /* 倒数日在两种布局里各挂一次：常规/宽屏在右栏，矮而宽的 1K 屏幕挪到图表右侧
     （见 home.css 的 main+cd 媒体查询）。同一份 JSX 渲染两处，靠 display:none
     二选一——纯 CSS 切换，拖窗口时不需要 JS 监听 resize。 */
  const countdownCard = nearestDays.length ? (
    <section className="v4-panel v4-cd enter" style={{ '--d': '150ms' }}>
      <div className="v4-panel-head">
        <div>
          <h2>
            <CalendarOutlined />
            倒数日
          </h2>
        </div>
        <button type="button" className="v4-link" onClick={() => go('#/countdown')}>
          全部 <ArrowRightOutlined />
        </button>
      </div>
      <div className="v4-cd-list">
        {nearestDays.map((d) => (
          <button key={d.uid} type="button" className={`v4-cd-row${d.today ? ' today' : ''}`}
            onClick={() => go('#/countdown')}>
            <span className="v4-cd-num">
              <b>{d.big}</b>
              <em>{d.unit}</em>
            </span>
            <span className="v4-cd-main">
              <span className="v4-cd-title">{d.title}</span>
              <span className="v4-cd-date">{d.dateStr}</span>
            </span>
          </button>
        ))}
      </div>
    </section>
  ) : (
    <section className="v4-panel v4-cd v4-cd-empty enter" style={{ '--d': '150ms' }}>
      <div className="v4-panel-head">
        <div>
          <h2>
            <CalendarOutlined />
            倒数日
          </h2>
        </div>
        <button type="button" className="v4-link" onClick={() => go('#/countdown')}>
          新增 <PlusOutlined />
        </button>
      </div>
      <button
        type="button"
        className="v4-cd-empty-cta"
        onClick={() => go('#/countdown')}
        title="去倒数日页新增"
      >
        <span className="v4-cd-empty-ico"><PlusOutlined /></span>
        <b>还没有倒数日</b>
        <span>生日、纪念日、发薪日，记下一个</span>
      </button>
    </section>
  );
  const status = hasAlert
    ? `有 ${alertCount} 项监控需关注`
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
        <div
          className="v4-date"
          role="button"
          tabIndex={0}
          title="打开日历"
          onClick={() => setCalOpen(true)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') {
              e.preventDefault();
              setCalOpen(true);
            }
          }}
        >
          {/* 左侧：实色翻页时钟（自带 1s 定时器，只它自己重渲染） */}
          <FlipClock />
          <div className="v4-date-side">
            <div className="v4-date-top">
              <span>{now.month() + 1}月{dayNum}日</span>
              <span className="v4-dot" />
              <span>周{WEEKDAY_CN[now.day()]}</span>
              <CalendarOutlined className="v4-cal-ico" />
            </div>
            <div className="v4-weekpips" aria-label={`本周第 ${weekOfDay} 天，共 7 天`}>
              {Array.from({ length: 7 }, (_, i) => (
                <i
                  key={i}
                  style={{ '--i': i }}
                  className={i + 1 < weekOfDay ? 'on' : (i + 1 === weekOfDay ? 'on today' : '')}
                />
              ))}
            </div>
          </div>
        </div>

        <div className="v4-greet">
          <h1>{g}{name ? `，${name}` : ''}</h1>
          <p>
            <span className={hasAlert ? 'tag-warn' : overdue ? 'tag-warn' : 'tag-ok'}>{status}</span>
            {yestCount > 0 && (
              <span
                className="v4-delta"
                title={`昨日全天 ${yestCount} 条（随手记 ${yest.manual || 0} / 提交 ${yest.git || 0}）`}
              >
                昨日 {yestCount}
              </span>
            )}
            <span className="v4-greet-sep">·</span>
            <span>
              本周 {week.entries ?? 0} 记录 / {week.git ?? 0} 提交 / {week.todos_done ?? 0} 完成
            </span>
          </p>
        </div>

        <div className="v4-head-acts">
          <button type="button" className="v4-btn ghost" onClick={() => go('#/reports')}>
            <FundProjectionScreenOutlined />
            <span>报告</span>
          </button>
          <button type="button" className="v4-btn primary" onClick={() => go('#/daily')}>
            <FileTextOutlined />
            <span>日报</span>
          </button>
        </div>
      </header>

      {/* 日历弹窗：点日期徽章打开（做了什么 / 要做什么 总览 + 节假日与黄历，只读） */}
      <CalendarPanel open={calOpen} onClose={() => setCalOpen(false)} />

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
          <div className="v4-main-cd">{countdownCard}</div>
          <section className="v4-panel v4-track enter" style={{ '--d': '100ms' }}>
            <div className="v4-panel-head">
              <div>
                <h2>本周轨迹</h2>
                <p>
                  <span className="v4-range">
                    {stats?.start_day || monday.format('MM-DD')} ~ {stats?.end_day || now.format('MM-DD')}
                  </span>
                  <span className="v4-legend">
                    <i className="v4-lg manual" />随手记
                    <i className="v4-lg git" />提交
                    <i className="v4-lg todo" />待办
                  </span>
                </p>
              </div>
              <button type="button" className="v4-link" onClick={() => go('#/reports?kind=weekly&current=1')}>
                报告 <ArrowRightOutlined />
              </button>
            </div>

            <div className="v4-chart" aria-label="本周活跃度（鼠标停在柱上或点击进当天日报）">
              {weekSeries.map((d, i) => {
                const isToday = i + 1 === weekOfDay;
                const future = i + 1 > weekOfDay;
                const h = d.total ? Math.max(10, (d.total / scaleMax) * 100) : 0;
                return (
                  <button
                    key={d.day}
                    type="button"
                    disabled={future}
                    className={`v4-bar${future ? ' future' : ''}${isToday ? ' today' : ''}`}
                    onMouseEnter={() => setHoverDay(d.day)}
                    onMouseLeave={() => setHoverDay((v) => (v === d.day ? null : v))}
                    onFocus={() => setHoverDay(d.day)}
                    onBlur={() => setHoverDay((v) => (v === d.day ? null : v))}
                    onClick={() => go(`#/daily?day=${d.day}`)}
                    title={future
                      ? `${dayLabel(d.day)}`
                      : `${dayLabel(d.day)} · 随手记 ${d.manual} · 提交 ${d.git} · 待办 ${d.done} · 共 ${d.total}｜点击看当天日报`}
                  >
                    <span className={`v4-bar-val${isToday ? ' today' : ''}`}>{d.total || ''}</span>
                    <span className="v4-bar-well">
                      {d.total ? (
                        <span
                          className="v4-bar-stack"
                          style={{ height: `${h}%`, transitionDelay: `${120 + i * 40}ms` }}
                        >
                          {d.done > 0 && <i className="v4-seg todo" style={{ flex: d.done }} />}
                          {d.git > 0 && <i className="v4-seg git" style={{ flex: d.git }} />}
                          {d.manual > 0 && <i className="v4-seg manual" style={{ flex: d.manual }} />}
                        </span>
                      ) : (!future && <i className="v4-bar-stub" />)}
                    </span>
                    <span className={`v4-bar-label${isToday ? ' today' : ''}`}>
                      {d.day.slice(8)}
                    </span>
                  </button>
                );
              })}
            </div>
            <div className={`v4-chart-hint${hoverDay ? ' on' : ''}`}>{chartHint}</div>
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
            {gitTotal > gitCommits.length && (
              <button type="button" className="v4-commits-more v4-link" onClick={() => go('#/git')}>
                查看全部 {gitTotal} 条 <ArrowRightOutlined />
              </button>
            )}
          </section>
        </div>

        {/* 宽屏（≥1680）拆三栏：左＝轨迹+提交，中＝今日待办+日报状态，右＝时间（倒数日/人生）。
            窄屏由 .v4-rail 把中/右两组合并成一条右栏，顺序仍是「时间在前、今天在后」。 */}
        <div className="v4-rail">
        <div className="v4-side">
          {countdownCard}
          <section className="v4-panel v4-life enter" style={{ '--d': '165ms' }}>
            <div className="v4-panel-head">
              <div>
                <h2>
                  <HourglassOutlined />
                  人生进度
                </h2>
              </div>
              <button type="button" className="v4-link" onClick={() => go('#/life')}>
                细看 <ArrowRightOutlined />
              </button>
            </div>
            {lifeData?.life?.ok ? (
              <>
                <div className="v4-life-num">
                  <b>{fmtPct(lifeData.life.pct)}</b>
                  <span>{lifeData.life.age} 岁 · 走过 {fmtDays(lifeData.life.lived_days)} 天</span>
                </div>
                <LifeBar pct={lifeData.life.pct} tone="primary" thin showPct={false} />
                <div className="v4-life-foot">
                  <span>还剩 {fmtDays(lifeData.life.left_days)} 天</span>
                  <span>距 {lifeData.life.milestone.label} 还有 {lifeData.life.milestone.text}</span>
                </div>
              </>
            ) : (
              <button type="button" className="v4-life-set" onClick={() => go('#/life')}>
                填一个出生日期，看看这一生长度走到了哪儿
              </button>
            )}
          </section>
        </div>
        <div className="v4-mid">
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
            {hiddenTodos > 0 && (
              <button type="button" className="v4-todo-more" onClick={() => go('#/todo')}>
                还有 {hiddenTodos} 项未显示 <ArrowRightOutlined />
              </button>
            )}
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
                  {hasAlert ? `${alertCount} 需关注` : `${m.up ?? 0}/${m.total ?? 0}`}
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
              <button
                type="button"
                className="v4-sum-chip"
                title="本周 Git 提交数"
                onClick={() => go('#/git')}
              >
                <span className="k">提交</span>
                <strong className="c-orange">{weekGit ?? '—'}</strong>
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
    </div>
  );
}
