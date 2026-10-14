import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Button, DatePicker, Segmented } from 'antd';
import { BookOutlined, LeftOutlined, RightOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import isoWeek from 'dayjs/plugin/isoWeek';
import { api } from '../lib/api.js';
import PageHead from '../components/PageHead.jsx';
import TabSearch, { useFocusScroll } from '../components/TabSearch.jsx';
import { Hi, searchSnippet } from '../lib/search.jsx';
import DailyPage from './DailyPage.jsx';
import DevlogPage from './DevlogPage.jsx';
import GeneratePage from './GeneratePage.jsx';

dayjs.extend(isoWeek);

const TABS = [
  { value: 'daily', label: '日报' },
  { value: 'devlog', label: '开发日志' },
  { value: 'weekly', label: '周报' },
];
const TAB_KEY = 'vigil.records.tab';
const SEARCH_LABEL = {
  daily: '搜索日报记录',
  devlog: '搜索开发日志',
  weekly: '搜索周报归档',
};

/* 每个标签页的搜索接口与结果字段映射 */
const SEARCH_SOURCE = {
  daily: {
    url: (q) => `/api/report/entries?q=${q}&order=desc&page_size=60`,
    rows: (d) => d.entries,
    row: (e) => ({
      key: `entry-${e.id}`, day: e.day, focus: `entry-${e.id}`,
      // 纯内容条目（速记无标题）：首行兜底，别显示「无主题」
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
  weekly: {
    url: (q) => `/api/report/list?kind=weekly&limit=60&q=${q}`,
    rows: (d) => d.reports,
    row: (r) => ({
      key: `weekly-${r.period}`, day: r.period, focus: null,
      title: `周报 · ${r.period}`, sub: r.excerpt, tag: '归档',
    }),
  },
};

/* 把某天归到它所在周的周一，周报按周导航 */
const mondayOf = (d) => d.startOf('isoWeek');

export default function RecordsPage({ tab: tabProp, day: dayProp, focus: focusProp,
                                      hl: hlProp, openRefine }) {
  const [tab, setTab] = useState(() => {
    /* sessionStorage 可能残留「笔记」还是标签页时期的值，不在 TABS 里就回落日报 */
    const saved = tabProp || sessionStorage.getItem(TAB_KEY) || 'daily';
    return TABS.some((t) => t.value === saved) ? saved : 'daily';
  });
  const [day, setDay] = useState(() => (dayProp ? dayjs(dayProp) : dayjs()));
  const [q, setQ] = useState('');
  const [hits, setHits] = useState(null);
  const [hitBusy, setHitBusy] = useState(false);
  const [focusId, setFocusId] = useState(focusProp || null);
  /* 只用于正文/列表描色，不回填搜索框 */
  const [hlTerm, setHlTerm] = useState(hlProp || '');
  const hitTimer = useRef(null);

  const week = mondayOf(day);
  const dayKey = day.format('YYYY-MM-DD');
  const searching = !!q.trim();

  useEffect(() => { sessionStorage.setItem(TAB_KEY, tab); }, [tab]);

  /* 从首页卡片 / 全局搜索 / 命令面板再次进来时，跟随新的标签、日期与目标条目 */
  useEffect(() => {
    if (tabProp) setTab(tabProp);
    if (dayProp) setDay(dayjs(dayProp));
    setFocusId(focusProp || null);
    setHlTerm(hlProp || '');
  }, [tabProp, dayProp, focusProp, hlProp]);

  /* 标签页与日期同步进 hash，刷新、后退、复制链接都回到同一屏 */
  useEffect(() => {
    const sp = new URLSearchParams({ tab, day: dayKey });
    if (focusId) sp.set('focus', focusId);
    if (hlTerm) sp.set('hl', hlTerm);
    const hash = `#/records?${sp.toString()}`;
    if (location.hash !== hash) location.replace(hash);
  }, [tab, dayKey, focusId, hlTerm]);

  /* 高亮只在跳进来那一刻描一圈，之后交还给正常浏览 */
  useFocusScroll(focusId, [dayKey, tab]);
  useEffect(() => {
    if (!focusId) return undefined;
    const t = setTimeout(() => setFocusId(null), 6000);
    return () => clearTimeout(t);
  }, [focusId, hits]);

  /* 切走前问一下当前标签页（日志/周报有未保存改动时会静默自动保存再放行） */
  const guardRef = useRef(null);
  const setGuard = useCallback((fn) => { guardRef.current = fn; }, []);
  /* 周报按周锚定周一，但「天」视图的日期要单独记账：
     切去周报前记住，切回来还原，否则日期会停在周一 */
  const dayRef = useRef(day);
  dayRef.current = day;
  const lastDayRef = useRef(null);
  const proceed = useCallback((target) => {
    if (target.tab) {
      setTab(target.tab);
      if (target.tab === 'weekly') {
        lastDayRef.current = dayRef.current;
        setDay((d) => mondayOf(d));
      } else if (lastDayRef.current) {
        setDay(lastDayRef.current);
        lastDayRef.current = null;
      }
    }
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
  const step = (dir) => request({ day: day.add(dir, tab === 'weekly' ? 'week' : 'day') });
  const backToNow = () => request({ day: tab === 'weekly' ? mondayOf(dayjs()) : dayjs() });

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
  /* 换标签后旧关键词重新按新标签搜一遍，免得结果还停在上一页 */
  useEffect(() => { if (q.trim()) runSearch(q); /* eslint-disable-next-line */ }, [tab]);

  const pickHit = (it) => {
    setHlTerm(q.trim());          // 关键词只用于描色，搜索框本身清空
    setQ(''); setHits(null);
    setFocusId(it.focus);
    request({ tab, day: dayjs(it.day) });
  };

  const navLabel = `${week.format('MM-DD')} ~ ${week.add(6, 'day').format('MM-DD')}`;
  const isNow = tab === 'weekly' ? day.isSame(mondayOf(dayjs()), 'day') : day.isSame(dayjs(), 'day');

  return (
    <div className="page-screen records-page">
      <PageHead
        icon={<BookOutlined />}
        title="记录"
        sub="日报 / 开发日志 / 周报"
        tools={(
          <>
            <Segmented className="rec-tabs" options={TABS} value={tab} onChange={pickTab} />
            <div className="rec-nav">
              <Button size="small" type="text" icon={<LeftOutlined />} onClick={() => step(-1)} aria-label="上一天" />
              <DatePicker
                size="small" variant="borderless" allowClear={false} value={day}
                picker={tab === 'weekly' ? 'week' : 'date'}
                format={tab === 'weekly' ? 'YYYY-[W]WW' : 'YYYY-MM-DD'}
                onChange={(v) => v && request({ day: tab === 'weekly' ? mondayOf(v) : v })}
              />
              {tab === 'weekly' && <span className="rec-nav-text">{navLabel}</span>}
              <Button size="small" type="text" icon={<RightOutlined />} onClick={() => step(1)} aria-label="下一天" />
              {!isNow && <Button size="small" type="link" onClick={backToNow}>{tab === 'weekly' ? '本周' : '今天'}</Button>}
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
        {tab === 'daily' && <DailyPage embedded day={day} focus={focusId} hl={hlTerm} />}
        {tab === 'devlog' && (
          <DevlogPage day={day} setGuard={setGuard} onProceed={proceed}
                      focus={focusId} hl={hlTerm} />
        )}
        {tab === 'weekly' && (
          <GeneratePage embedded week={week} openRefine={!!openRefine} hl={hlTerm}
                        setGuard={setGuard} onProceed={proceed} />
        )}
      </div>
    </div>
  );
}
