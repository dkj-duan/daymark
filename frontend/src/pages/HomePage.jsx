import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { usePagePending } from '../components/PagePreparation.jsx';
import { App as AntApp } from 'antd';
import dayjs from 'dayjs';
import isoWeek from 'dayjs/plugin/isoWeek';
import { leftNumber, nextDayText } from '../features/countdown/dates.js';
import { api } from '../lib/api.js';
import { onDomainChange } from '../lib/bus.js';
import CalendarPanel from '../components/CalendarPanel.jsx';
import TimelineDrawer from '../components/TimelineDrawer.jsx';
import { PageError } from '../lib/ui.jsx';
import HomeHeader from '../features/home/HomeHeader.jsx';
import CaptureBar from '../features/home/CaptureBar.jsx';
import WeekTrackCard from '../features/home/WeekTrackCard.jsx';
import TodayFeedCard from '../features/home/TodayFeedCard.jsx';
import TodoFocusCard from '../features/home/TodoFocusCard.jsx';
import InboxFocusCard from '../features/home/InboxFocusCard.jsx';
import SystemPulseCard from '../features/home/SystemPulseCard.jsx';
import TimeScaleCard from '../features/home/TimeScaleCard.jsx';
import HomeSkeleton from '../features/home/HomeSkeleton.jsx';
import CloseoutDialog from '../features/home/CloseoutDialog.jsx';

dayjs.extend(isoWeek);

let homeMemoryCache = null;

function readHomeCache() {
  const today = dayjs().format('YYYY-MM-DD');
  return homeMemoryCache && homeMemoryCache.day === today ? homeMemoryCache.data : null;
}

function atHour(day, h) {
  return dayjs().startOf('day').add(day, 'day').hour(h).minute(0).second(0).millisecond(0);
}

/* 默认截止：今天 18:00（已过则明天 18:00），与待办页快速添加同一套约定 */
function defaultDue() {
  const t = atHour(0, 18);
  return t.isAfter(dayjs()) ? t : atHour(1, 18);
}

export default function HomePage({ profile, go, closeout }) {
  const { message } = AntApp.useApp();
  const cachedRef = useRef(undefined);
  if (cachedRef.current === undefined) cachedRef.current = readHomeCache();
  const initCache = cachedRef.current;
  const [home, setHome] = useState(() => initCache?.home ?? null);
  const [stats, setStats] = useState(() => initCache?.stats ?? null);
  const [todos, setTodos] = useState(() => initCache?.todos ?? []);
  const [todoCounts, setTodoCounts] = useState(() => initCache?.todoCounts ?? null);
  const [todoTotal, setTodoTotal] = useState(() => initCache?.todoTotal ?? 0);
  const [cDays, setCDays] = useState(() => initCache?.cDays ?? []);
  const [lifeData, setLifeData] = useState(() => initCache?.lifeData ?? null);
  const [autoTasks, setAutoTasks] = useState(() => initCache?.autoTasks ?? []);
  const [sshHosts, setSshHosts] = useState(() => initCache?.sshHosts ?? []);
  const [inboxItems, setInboxItems] = useState(() => initCache?.inboxItems ?? []);
  const [inboxTotal, setInboxTotal] = useState(() => initCache?.inboxTotal ?? 0);
  const [feedEntries, setFeedEntries] = useState(() => initCache?.feedEntries ?? []);
  const [feedLoading, setFeedLoading] = useState(() => !initCache);
  const [listsReady, setListsReady] = useState(() => !!initCache);
  const firstFeedEffectRef = useRef(true);

  /* selectedDay 为 null 时展示「近期动态」（跨天最近 40 条），点击周柱切到单日轨迹，再点复位 */
  const [selectedDay, setSelectedDay] = useState(null);
  const [captureMode, setCaptureMode] = useState('manual');
  const [captureText, setCaptureText] = useState('');
  const [saving, setSaving] = useState(false);
  const [removingTodoId, setRemovingTodoId] = useState(null);
  const [loadError, setLoadError] = useState(false);
  const [calOpen, setCalOpen] = useState(false);
  const [timelineOpen, setTimelineOpen] = useState(false);

  const captureInputRef = useRef(null);
  const homeRequest = useRef(null);
  const listRequest = useRef(null);
  const feedRequest = useRef(null);
  const refreshAfterToggle = useRef(null);
  const selectedDayRef = useRef(selectedDay);
  const lastLiveRefreshRef = useRef(0);
  selectedDayRef.current = selectedDay;

  const now = dayjs();
  const todayStr = now.format('YYYY-MM-DD');
  const closeoutDay = useMemo(() => closeout === '1' ? dayjs().format('YYYY-MM-DD') : closeout, [closeout]);
  const monday = now.startOf('isoWeek');
  const mondayKey = monday.format('YYYY-MM-DD');
  const weekOfDay = Math.min(7, Math.max(1, now.diff(monday, 'day') + 1));

  /* 倒数日计算统一走后端 days_left / features/countdown/dates.js */
  const nearestDays = useMemo(() => {
    const rows = [];
    for (const it of cDays) {
      if (it.days_left == null || it.days_left < 0) continue;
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
    return rows.slice(0, 5);
  }, [cDays]);

  const loadHome = useCallback(async () => {
    homeRequest.current?.abort();
    const controller = new AbortController();
    homeRequest.current = controller;
    try {
      const h = await api('GET', '/api/home', undefined, { signal: controller.signal });
      if (controller.signal.aborted) return;
      setHome(h);
      setLoadError(false);
    } catch {
      if (!controller.signal.aborted) setLoadError(true);
    }
  }, []);

  const loadFeed = useCallback(async (day, { silent = false } = {}) => {
    feedRequest.current?.abort();
    const controller = new AbortController();
    feedRequest.current = controller;
    if (!silent) setFeedLoading(true);
    try {
      const query = day
        ? `day=${encodeURIComponent(day)}&order=desc&page_size=60`
        : 'order=desc&page_size=40';
      const d = await api('GET', `/api/report/entries?${query}`, undefined, {
        signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      setFeedEntries(d.entries || []);
    } catch (error) {
      if (!controller.signal.aborted) console.warn('首页轨迹刷新失败', error.message);
    } finally {
      if (!controller.signal.aborted) setFeedLoading(false);
    }
  }, []);

  const loadLists = useCallback((includeSlow = true) => {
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
    const todos = read('/api/todos?view=today&page_size=8', (td) => {
      setTodos(td.items || []);
      setTodoCounts(td.counts || null);
      setTodoTotal(td.total ?? 0);
    });
    const inbox = read('/api/inbox?state=pending&page=1', (ib) => {
      setInboxItems(ib.items || []);
      setInboxTotal(ib.total ?? 0);
    });
    const summary = includeSlow ? [
      read('/api/stats?range=week', setStats),
      read('/api/countdowns', (d) => setCDays(d.items || [])),
      read('/api/life', setLifeData),
      read('/api/auto/tasks', (d) => setAutoTasks(d.tasks || [])),
      read('/api/ssh/hosts', (d) => setSshHosts(d.hosts || [])),
    ] : [];
    Promise.all([todos, inbox, ...summary]).then(() => {
      if (!controller.signal.aborted) setListsReady(true);
    });
  }, []);

  const loadAll = useCallback((opts) => {
    lastLiveRefreshRef.current = Date.now();
    loadHome();
    loadLists(true);
    loadFeed(selectedDayRef.current, opts);
  }, [loadHome, loadLists, loadFeed]);

  const refreshQuietly = useCallback((force = false, includeSlow = false) => {
    if (document.hidden) return;
    const nowMs = Date.now();
    if (!force && nowMs - lastLiveRefreshRef.current < 1500) return;
    lastLiveRefreshRef.current = nowMs;
    loadHome();
    loadLists(includeSlow);
    loadFeed(selectedDayRef.current, { silent: true });
  }, [loadHome, loadLists, loadFeed]);

  useEffect(() => {
    loadHome();
    loadLists(true);
    const timer = setInterval(() => { refreshQuietly(true, false); }, 15000);
    const onFocus = () => refreshQuietly(false, false);
    const onVis = () => { if (document.visibilityState === 'visible') refreshQuietly(false, false); };
    const offBus = onDomainChange(['todo', 'inbox', 'records', 'note'], () => refreshQuietly(true, false));
    window.addEventListener('focus', onFocus);
    document.addEventListener('visibilitychange', onVis);
    return () => {
      clearInterval(timer);
      offBus();
      window.removeEventListener('focus', onFocus);
      document.removeEventListener('visibilitychange', onVis);
      clearTimeout(refreshAfterToggle.current);
      homeRequest.current?.abort();
      listRequest.current?.abort();
      feedRequest.current?.abort();
    };
  }, [loadHome, loadLists, refreshQuietly]);

  useEffect(() => {
    const silent = !!homeMemoryCache && firstFeedEffectRef.current;
    firstFeedEffectRef.current = false;
    loadFeed(selectedDay, { silent });
  }, [selectedDay, loadFeed]);

  useEffect(() => {
    if (!home || !listsReady || feedLoading || loadError) return;
    homeMemoryCache = {
      day: todayStr,
      data: {
        home, stats, todos, todoCounts, todoTotal, cDays, lifeData, autoTasks, sshHosts,
        inboxItems, inboxTotal, feedEntries,
      },
    };
  }, [home, stats, todos, todoCounts, todoTotal, cDays, lifeData, autoTasks, sshHosts, inboxItems, inboxTotal, feedEntries, listsReady, feedLoading, loadError, todayStr]);

  /* 全局同步、命令面板速记、拖拽导入或任意角标变动时，首页立即静默同步最新数据 */
  useEffect(() => {
    const onExternalUpdate = () => refreshQuietly();
    window.addEventListener('vigil-sync-done', onExternalUpdate);
    window.addEventListener('vigil-badges-refresh', onExternalUpdate);
    return () => {
      window.removeEventListener('vigil-sync-done', onExternalUpdate);
      window.removeEventListener('vigil-badges-refresh', onExternalUpdate);
    };
  }, [refreshQuietly]);

  const submitCapture = async () => {
    const text = captureText.trim();
    if (!text || saving) return;
    setSaving(true);
    try {
      if (captureMode === 'manual') {
        await api('POST', '/api/report/entries', {
          title: '',
          content: text,
          day: todayStr,
        });
        message.success('已写入今日日报');
      } else if (captureMode === 'todo') {
        const due = defaultDue();
        await api('POST', '/api/todos', {
          title: text,
          due_at: due.valueOf(),
          remind_at: Math.max(Date.now(), due.subtract(2, 'hour').valueOf()),
          priority: 1,
        });
        message.success(`已添加待办 · 截止 ${due.format('M月D日 HH:mm')}`);
      } else {
        await api('POST', '/api/inbox', { source: 'quick', text });
        message.success('已存入统一收件箱');
      }
      setCaptureText('');
      loadAll({ silent: true });
      window.dispatchEvent(new Event('vigil-badges-refresh'));
    } catch (e) {
      message.error(e.message || '提交失败');
    }
    setSaving(false);
  };

  const autoSummary = useMemo(() => {
    const enabled = autoTasks.filter((t) => t.enabled !== false).length;
    const failedTasks = autoTasks.filter((t) => {
      const recent = t.stats?.recent;
      if (!recent || !recent.length) return false;
      const last = recent[recent.length - 1];
      return last?.status === 'failed' || last?.status === 'error';
    });
    return {
      total: autoTasks.length,
      enabled,
      failed: failedTasks.length,
      failedNames: failedTasks.map((t) => t.name || '未命名任务'),
    };
  }, [autoTasks]);

  const toggleTodo = async (t) => {
    try {
      await api('POST', `/api/todos/${t.id}/toggle`, {});
      if (!t.done && t.repeat) message.success('已完成，滚动到下一次');
      setRemovingTodoId(t.id);
      clearTimeout(refreshAfterToggle.current);
      refreshAfterToggle.current = setTimeout(() => {
        setRemovingTodoId(null);
        loadAll({ silent: true });
        window.dispatchEvent(new Event('vigil-badges-refresh'));
      }, 320);
    } catch (e) {
      message.error(e.message);
    }
  };

  const triageInbox = async (item, action) => {
    try {
      if (action === 'archive') {
        await api('POST', `/api/inbox/${item.id}/archive`, {});
        message.success('已归档');
      } else {
        await api('POST', `/api/inbox/${item.id}/convert`, { target: action });
        message.success(action === 'todo' ? '已转为待办' : '已转为笔记');
      }
      loadAll({ silent: true });
      window.dispatchEvent(new Event('vigil-badges-refresh'));
    } catch (e) {
      message.error(e.message || '操作失败');
    }
  };

  const focusCapture = (mode) => {
    if (mode) setCaptureMode(mode);
    requestAnimationFrame(() => captureInputRef.current?.focus());
  };

  const toggleSelectedDay = (day) => {
    setSelectedDay((prev) => (prev === day ? null : day));
  };

  usePagePending(!loadError && (!home || feedLoading || !listsReady));
  if (!home && loadError) return <PageError onRetry={loadAll} />;
  if (!home) return <HomeSkeleton />;

  const week = stats?.summary || {};
  const todayCount = (home.today?.manual || 0) + (home.today?.git || 0);
  const yest = home.yesterday || {};
  const yestCount = (yest.manual || 0) + (yest.git || 0);
  const m = home.monitors || {};
  const alertCount = (m.down ?? 0) + (m.degraded ?? 0) + (m.attention ?? 0);
  const hasAlert = alertCount > 0;
  const overdue = todoCounts?.overdue ?? 0;
  const todoToday = todoCounts?.today ?? 0;
  const hiddenTodos = Math.max(0, todoTotal - todos.length);
  const dueLabel = defaultDue().format('M月D日 HH:mm');

  const status = hasAlert
    ? `有 ${alertCount} 项监控需关注`
    : autoSummary.failed > 0
      ? `${autoSummary.failed} 个自动化运行异常`
      : overdue > 0
        ? `${overdue} 项待办已逾期`
        : todoToday > 0
          ? `今日待办 ${todoToday} 项`
          : todayCount > 0
            ? `已记录 ${todayCount} 条`
            : '从记一笔开始今天';

  return (
    <div className="home-v5 home-v6">
      <HomeHeader
        now={now}
        weekOfDay={weekOfDay}
        name={profile?.name || ''}
        status={status}
        hasAlert={hasAlert}
        alertCount={alertCount}
        autoFailed={autoSummary.failed}
        overdue={overdue}
        yest={yest}
        yestCount={yestCount}
        week={week}
        onOpenCalendar={() => setCalOpen(true)}
        onOpenTimeline={() => setTimelineOpen(true)}
        onOpenCloseout={() => go(`#/?closeout=${todayStr}`)}
        go={go}
      />

      <CalendarPanel open={calOpen} onClose={() => setCalOpen(false)} />
      <TimelineDrawer open={timelineOpen} onClose={() => setTimelineOpen(false)} initialDay={selectedDay} go={go} />
      {closeoutDay && <CloseoutDialog key={closeoutDay} day={closeoutDay} isToday={closeoutDay === todayStr}
        go={go} onClose={() => go('#/')} onChanged={() => {
          loadAll({ silent: true });
          window.dispatchEvent(new Event('vigil-badges-refresh'));
        }} />}

      <CaptureBar
        mode={captureMode}
        onModeChange={setCaptureMode}
        value={captureText}
        onChange={setCaptureText}
        onSubmit={submitCapture}
        saving={saving}
        todayCount={todayCount}
        inputRef={captureInputRef}
        defaultDueLabel={dueLabel}
      />

      <div className="hm6-body">
        <div className="hm6-col-action">
          <div className="hm6-action-split">
            <TodoFocusCard
              now={now}
              todos={todos}
              todoToday={todoToday}
              overdue={overdue}
              hiddenTodos={hiddenTodos}
              removingTodoId={removingTodoId}
              onFocusAdd={() => focusCapture('todo')}
              onToggle={toggleTodo}
              go={go}
            />
            <InboxFocusCard
              items={inboxItems}
              total={inboxTotal}
              now={now}
              onAction={triageInbox}
              go={go}
            />
          </div>
          <TodayFeedCard
            selectedDay={selectedDay}
            todayStr={todayStr}
            entries={feedEntries}
            loading={feedLoading}
            onClearDay={() => setSelectedDay(null)}
            onFocusCapture={() => focusCapture('manual')}
            go={go}
          />
        </div>

        <aside className="hm6-col-context">
          <SystemPulseCard
            hasAlert={hasAlert}
            alertCount={alertCount}
            monitors={m}
            autoSummary={autoSummary}
            sshHosts={sshHosts}
            go={go}
          />
          <WeekTrackCard
            stats={stats}
            mondayKey={mondayKey}
            weekOfDay={weekOfDay}
            selectedDay={selectedDay}
            onToggleDay={toggleSelectedDay}
            go={go}
          />
          <TimeScaleCard
            nearestDays={nearestDays}
            lifeData={lifeData}
            go={go}
          />
        </aside>
      </div>
    </div>
  );
}
