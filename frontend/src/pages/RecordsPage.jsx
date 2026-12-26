import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Button, DatePicker, Segmented, Tooltip } from 'antd';
import { BookOutlined, LeftOutlined, RightOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../lib/api.js';
import PageHead from '../components/PageHead.jsx';
import TabSearch, { useFocusScroll } from '../components/TabSearch.jsx';
import CloseoutDialog from '../features/home/CloseoutDialog.jsx';
import { Hi, searchSnippet } from '../lib/search.jsx';
import DailyPage from './DailyPage.jsx';
import DevlogPage from './DevlogPage.jsx';

const TABS = [
  { value: 'daily', label: '日报' },
  { value: 'devlog', label: '开发日志' },
];
const TAB_KEY = 'vigil.records.tab';
const WEEKDAYS = ['日', '一', '二', '三', '四', '五', '六'];
const SEARCH_LABEL = {
  daily: '搜索日报记录',
  devlog: '搜索开发日志',
};

const SEARCH_SOURCE = {
  daily: {
    url: (q) => `/api/report/entries?q=${q}&order=desc&page_size=60`,
    rows: (d) => d.entries,
    row: (e) => ({
      key: `entry-${e.id}`, day: e.day, focus: `entry-${e.id}`,
      title: e.title || (e.content || '').split('\n')[0] || '（无主题）',
      sub: e.content,
      tag: e.source === 'git' ? 'Git' : '记录',
    }),
  },
  devlog: {
    url: (q) => `/api/devlogs?q=${q}&page_size=60`,
    rows: (d) => d.entries,
    row: (v) => ({
      key: `devlog-${v.id}`, day: v.day, focus: `devlog-${v.id}`,
      title: v.title || '（无标题）', sub: v.excerpt,
      tag: `${v.word_count} 字`,
    }),
  },
};

export default function RecordsPage({ tab: tabProp, day: dayProp, focus: focusProp, hl: hlProp, go }) {
  const [tab, setTab] = useState(() => {
    const saved = tabProp || sessionStorage.getItem(TAB_KEY) || 'daily';
    return TABS.some((t) => t.value === saved) ? saved : 'daily';
  });
  const [day, setDay] = useState(() => (dayProp ? dayjs(dayProp) : dayjs()));
  const [q, setQ] = useState('');
  const [searchResult, setSearchResult] = useState(null);
  const [searchAttempt, setSearchAttempt] = useState(0);
  const [focusId, setFocusId] = useState(focusProp || null);
  const [hlTerm, setHlTerm] = useState(hlProp || '');
  const [weekMarks, setWeekMarks] = useState({});
  const [closeoutDay, setCloseoutDay] = useState(null);
  const searchRequest = useRef(null);

  const dayKey = day.format('YYYY-MM-DD');
  const todayKey = dayjs().format('YYYY-MM-DD');
  const searchTerm = q.trim();
  const searching = !!searchTerm;
  const searchKey = JSON.stringify([tab, searchTerm, searchAttempt]);
  const currentSearch = searching && searchResult?.key === searchKey ? searchResult : null;
  const hits = currentSearch?.items ?? null;

  useEffect(() => { sessionStorage.setItem(TAB_KEY, tab); }, [tab]);

  useEffect(() => {
    if (tabProp && TABS.some((t) => t.value === tabProp)) setTab(tabProp);
    if (dayProp) setDay(dayjs(dayProp));
    setFocusId(focusProp || null);
    setHlTerm(hlProp || '');
  }, [tabProp, dayProp, focusProp, hlProp]);

  useEffect(() => {
    const sp = new URLSearchParams({ tab, day: dayKey });
    if (focusId) sp.set('focus', focusId);
    if (hlTerm) sp.set('hl', hlTerm);
    const hash = `#/records?${sp.toString()}`;
    if (location.hash !== hash) location.replace(hash);
  }, [tab, dayKey, focusId, hlTerm]);

  useFocusScroll(focusId, [dayKey, tab]);
  useEffect(() => {
    if (!focusId) return undefined;
    const t = setTimeout(() => setFocusId(null), 6000);
    return () => clearTimeout(t);
  }, [focusId, hits]);

  /* 以今天为右端划分连续的七天窗口，同一组内切换日期时不移动日期格。 */
  const stripDays = useMemo(() => {
    const today = dayjs(todayKey);
    const daysBack = today.diff(dayjs(dayKey), 'day');
    const anchor = today.subtract(7 * Math.floor(daysBack / 7), 'day');
    return Array.from({ length: 7 }, (_, i) => anchor.subtract(6 - i, 'day'));
  }, [dayKey, todayKey]);

  const stripStart = stripDays[0].format('YYYY-MM-DD');
  const stripEnd = stripDays[6].format('YYYY-MM-DD');

  useEffect(() => {
    let alive = true;
    api('GET', `/api/stats?range=custom&start=${stripStart}&end=${stripEnd}`)
      .then((d) => {
        if (!alive) return;
        const map = {};
        for (const s of d?.series || []) {
          const total = (s.entries || 0) + (s.commits || 0) + (s.todos_done || 0);
          map[s.day] = {
            total,
            entries: s.entries || 0,
            commits: s.commits || 0,
            todos: s.todos_done || 0,
          };
        }
        setWeekMarks(map);
      })
      .catch(() => { /* 非关键 */ });
    return () => { alive = false; };
  }, [stripStart, stripEnd, tab]);

  const guardRef = useRef(null);
  const setGuard = useCallback((fn) => { guardRef.current = fn; }, []);
  const proceed = useCallback((target) => {
    if (target.tab && target.tab !== tab) {
      searchRequest.current?.abort();
      setQ('');
      setHlTerm('');
      setSearchResult(null);
      setTab(target.tab);
    }
    if (target.hit) {
      searchRequest.current?.abort();
      setQ('');
      setSearchResult(null);
      setFocusId(target.hit.focus);
      setHlTerm(target.hit.term);
    }
    if (target.day) setDay(target.day);
  }, [tab]);
  const request = useCallback((target) => {
    const guard = guardRef.current;
    if (!guard || guard(target) !== false) proceed(target);
  }, [proceed]);

  const pickTab = (next) => {
    if (next === tab) return;
    request({ tab: next });
  };
  const step = (dir) => request({ day: day.add(dir, 'day') });
  const backToNow = () => request({ day: dayjs() });

  useEffect(() => {
    if (!searchTerm) return undefined;
    const src = SEARCH_SOURCE[tab];
    const controller = new AbortController();
    searchRequest.current = controller;
    const timer = setTimeout(async () => {
      try {
        const d = await api('GET', src.url(encodeURIComponent(searchTerm)), undefined, { signal: controller.signal });
        if (!controller.signal.aborted) setSearchResult({ key: searchKey, items: (src.rows(d) || []).map(src.row) });
      } catch (e) {
        if (!controller.signal.aborted) setSearchResult({ key: searchKey, items: [], error: e.message || '搜索失败' });
      }
    }, 300);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [searchKey, searchTerm, tab]);

  const runSearch = () => {
    searchRequest.current?.abort();
    setSearchAttempt((value) => value + 1);
  };

  const pickHit = (it) => request({ day: dayjs(it.day), hit: { focus: it.focus, term: searchTerm } });

  const isNow = dayKey === todayKey;

  return (
    <div className="page-screen records-page">
      <PageHead
        className="rec-page-head"
        icon={<BookOutlined />}
        title="记录"
        sub="日报随手记 · 开发日志沉淀"
        tools={(
          <>
            <Segmented className="rec-tabs" options={TABS} value={tab} onChange={pickTab} />
            <div className="rec-nav" role="group" aria-label="日期导航">
              <Tooltip title="上一天">
                <Button size="small" type="text" icon={<LeftOutlined />} onClick={() => step(-1)} aria-label="上一天" />
              </Tooltip>
              <DatePicker
                className="rec-date-picker"
                aria-label="选择日期"
                size="small" variant="borderless" allowClear={false} value={day}
                picker="date"
                format="YYYY-MM-DD"
                onChange={(v) => v && request({ day: v })}
              />
              <Tooltip title="下一天">
                <Button size="small" type="text" icon={<RightOutlined />} onClick={() => step(1)} aria-label="下一天" />
              </Tooltip>
              <Button className="rec-back-today" size="small" type="text" disabled={isNow} onClick={backToNow}>回到今天</Button>
            </div>

            <div className="rec-day-strip" role="group" aria-label="近期日期快跳">
              {stripDays.map((d) => {
                const k = d.format('YYYY-MM-DD');
                const active = k === dayKey;
                const isToday = k === todayKey;
                const mark = weekMarks[k];
                const tip = mark?.total
                  ? `${k} · ${mark.entries} 条记录 / ${mark.commits} 次提交 / ${mark.todos} 项待办`
                  : `${k}（暂无活动记录）`;
                return (
                  <Tooltip key={k} title={tip}>
                    <button
                      type="button"
                      aria-label={isToday ? `${k}，今天` : k}
                      aria-pressed={active}
                      aria-current={isToday ? 'date' : undefined}
                      className={`rec-day-pill${active ? ' active' : ''}${isToday ? ' is-today' : ''}${mark?.total ? ' has-data' : ''}`}
                      onClick={() => !active && request({ day: d })}
                    >
                      <span className="rdp-wk">{isToday ? '今' : WEEKDAYS[d.day()]}</span>
                      <span className="rdp-num">{d.format('DD')}</span>
                      <i className="rdp-dot" aria-hidden="true" />
                    </button>
                  </Tooltip>
                );
              })}
            </div>

            <TabSearch
              q={q}
              onQ={setQ}
              onSearch={runSearch}
              items={hits}
              busy={searching && !currentSearch}
              error={currentSearch?.error}
              align="right"
              placeholder={`${SEARCH_LABEL[tab]}（空格分词）`}
              hint={searching ? ' · 点一条跳到那天' : ''}
              renderItem={(it) => (
                <>
                  <span className="tss-day">{String(it.day).slice(5)}</span>
                  <span className="tss-main">
                    <span className="tss-t"><Hi text={it.title} q={q} /></span>
                    <span className="tss-sub"><Hi text={searchSnippet(it.sub, q, 80)} q={q} /></span>
                  </span>
                  <span className="tss-tag">{it.tag}</span>
                </>
              )}
              onPick={pickHit}
            />
          </>
        )}
      />

      <div className="rec-body">
        {tab === 'daily' && (
          <DailyPage
            embedded
            day={day}
            focus={focusId}
            hl={hlTerm}
            onGoDevlog={() => pickTab('devlog')}
            onOpenCloseout={() => setCloseoutDay(dayKey)}
          />
        )}
        {tab === 'devlog' && (
          <DevlogPage
            day={day}
            setGuard={setGuard}
            onProceed={proceed}
            focus={focusId}
            hl={hlTerm}
          />
        )}
      </div>
      {closeoutDay && <CloseoutDialog key={closeoutDay} day={closeoutDay} isToday={closeoutDay === todayKey}
        onClose={() => setCloseoutDay(null)}
        go={(href) => { setCloseoutDay(null); go(href); }}
        onChanged={() => window.dispatchEvent(new Event('vigil-badges-refresh'))} />}
    </div>
  );
}
