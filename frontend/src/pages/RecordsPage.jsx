import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Button, DatePicker, Segmented, Tooltip } from 'antd';
import { BookOutlined, LeftOutlined, RightOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../lib/api.js';
import PageHead from '../components/PageHead.jsx';
import TabSearch, { useFocusScroll } from '../components/TabSearch.jsx';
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

export default function RecordsPage({ tab: tabProp, day: dayProp, focus: focusProp, hl: hlProp }) {
  const [tab, setTab] = useState(() => {
    const saved = tabProp || sessionStorage.getItem(TAB_KEY) || 'daily';
    return TABS.some((t) => t.value === saved) ? saved : 'daily';
  });
  const [day, setDay] = useState(() => (dayProp ? dayjs(dayProp) : dayjs()));
  const [q, setQ] = useState('');
  const [hits, setHits] = useState(null);
  const [hitBusy, setHitBusy] = useState(false);
  const [focusId, setFocusId] = useState(focusProp || null);
  const [hlTerm, setHlTerm] = useState(hlProp || '');
  const [weekMarks, setWeekMarks] = useState({});
  const hitTimer = useRef(null);

  const dayKey = day.format('YYYY-MM-DD');
  const todayKey = dayjs().format('YYYY-MM-DD');
  const searching = !!q.trim();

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

  /* 7 天快跳带：展示当前选中日所在窗口（含今天时以今天为右端），并标记有活动的日期点 */
  const stripDays = useMemo(() => {
    const today = dayjs().startOf('day');
    const cur = day.startOf('day');
    const anchor = cur.isAfter(today.subtract(6, 'day')) && !cur.isAfter(today)
      ? today
      : cur.add(3, 'day').isAfter(today) ? today : cur.add(3, 'day');
    return Array.from({ length: 7 }, (_, i) => anchor.subtract(6 - i, 'day'));
  }, [day]);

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
    if (target.tab) setTab(target.tab);
    if (target.day) setDay(target.day);
  }, []);
  const request = useCallback((target) => {
    const guard = guardRef.current;
    if (!guard || guard(target) !== false) proceed(target);
  }, [proceed]);

  const pickTab = (next) => {
    if (next === tab) return;
    setQ(''); setHits(null); setHlTerm('');
    request({ tab: next });
  };
  const step = (dir) => request({ day: day.add(dir, 'day') });
  const backToNow = () => request({ day: dayjs() });

  const runSearch = useCallback((term) => {
    const t = String(term || '').trim();
    if (hitTimer.current) clearTimeout(hitTimer.current);
    if (!t) { setHits(null); setHitBusy(false); return; }
    const src = SEARCH_SOURCE[tab];
    setHitBusy(true);
    hitTimer.current = setTimeout(async () => {
      hitTimer.current = null;
      try {
        const d = await api('GET', src.url(encodeURIComponent(t)));
        setHits((src.rows(d) || []).map(src.row));
      } catch (e) { console.warn('页内搜索失败', e); setHits([]); }
      setHitBusy(false);
    }, 300);
  }, [tab]);

  useEffect(() => () => { if (hitTimer.current) clearTimeout(hitTimer.current); }, []);
  useEffect(() => { if (q.trim()) runSearch(q); /* eslint-disable-next-line */ }, [tab]);

  const pickHit = (it) => {
    setHlTerm(q.trim());
    setQ(''); setHits(null);
    setFocusId(it.focus);
    request({ tab, day: dayjs(it.day) });
  };

  const isNow = day.isSame(dayjs(), 'day');

  return (
    <div className="page-screen records-page">
      <PageHead
        icon={<BookOutlined />}
        title="记录"
        sub="日报随手记 · 开发日志沉淀"
        tools={(
          <>
            <Segmented className="rec-tabs" options={TABS} value={tab} onChange={pickTab} />
            <div className="rec-nav">
              <Tooltip title="上一天">
                <Button size="small" type="text" icon={<LeftOutlined />} onClick={() => step(-1)} aria-label="上一天" />
              </Tooltip>
              <DatePicker
                size="small" variant="borderless" allowClear={false} value={day}
                picker="date"
                format="YYYY-MM-DD"
                onChange={(v) => v && request({ day: v })}
              />
              <Tooltip title="下一天">
                <Button size="small" type="text" icon={<RightOutlined />} onClick={() => step(1)} aria-label="下一天" />
              </Tooltip>
              {!isNow && <Button size="small" type="link" onClick={backToNow}>回今天</Button>}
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
              onQ={(v) => { setQ(v); runSearch(v); }}
              onSearch={runSearch}
              items={hits}
              busy={hitBusy}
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
    </div>
  );
}
