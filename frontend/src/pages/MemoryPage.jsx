import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  App as AntApp, Button, DatePicker, Dropdown, Input, Modal, Segmented,
  Select, Spin, Tag,
} from 'antd';
import {
  CameraOutlined, CopyOutlined, DownOutlined, FieldTimeOutlined,
  HistoryOutlined, LeftOutlined, PauseCircleOutlined, PlayCircleOutlined,
  RightOutlined, SearchOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../api.js';
import { useInfiniteScroll } from '../hooks.js';
import { BackToTop, FreshAt, useSkeleton } from '../ui.jsx';
import { Hi } from '../search.jsx';
import '../styles/memory.css';

/* 前台应用在图表里的固定配色（按活跃排行分配） */
const APP_COLORS = ['#2563eb', '#7c3aed', '#16a34a', '#f59e0b', '#e11d48', '#0891b2', '#64748b'];

const MODES = [
  { key: 'search', label: '屏幕搜索', icon: <CameraOutlined /> },
  { key: 'activity', label: '时间分布', icon: <FieldTimeOutlined /> },
];

const DAY_OPTIONS = [
  { value: 1, label: '今天' },
  { value: 3, label: '近 3 天' },
  { value: 7, label: '近 7 天' },
  { value: 30, label: '近 30 天' },
  { value: 0, label: '全部' },
];
const PAGE_SIZE = 40;

const fmtDur = (ms) => {
  const m = Math.max(1, Math.round((ms || 0) / 60000));
  const h = Math.floor(m / 60);
  return h ? `${h} 小时 ${m % 60} 分` : `${m} 分钟`;
};
const fmtClock = (ts) => (ts ? dayjs(ts).format('HH:mm:ss') : '');
/* 采集间隔文案：整分钟用「每 N 分钟」，否则「每 N 秒」 */
const fmtInterval = (sec) => (sec >= 60 && sec % 60 === 0 ? `每 ${sec / 60} 分钟` : `每 ${sec} 秒`);

/* OCR 状态小标 */
function OcrTag({ state }) {
  if (state === 'pending') return <span className="mem-ocr mem-ocr-pending">识别中</span>;
  if (state === 'game') return <span className="mem-ocr mem-ocr-off">全屏跳过</span>;
  if (state === 'off') return <span className="mem-ocr mem-ocr-off">未识别</span>;
  return null;
}

/* ---------------- 加载骨架（出入由 useSkeleton 把关：淡入 + 最短停留，不闪） ---------------- */

function MemListSkeleton({ rows = 4 }) {
  return (
    <div className="mem-skel" aria-hidden="true">
      {Array.from({ length: rows }, (_, i) => (
        <div className="mem-skel-item" key={i}>
          <span className="mem-skel-thumb" />
          <span className="mem-skel-lines">
            <span className="mem-skel-bar" style={{ width: '34%' }} />
            <span className="mem-skel-bar" style={{ width: '68%' }} />
            <span className="mem-skel-bar" style={{ width: '52%' }} />
          </span>
        </div>
      ))}
    </div>
  );
}

function MemActivitySkeleton() {
  return (
    <div className="mem-skel" aria-hidden="true">
      <div className="mem-skel-cards">
        {[0, 1, 2].map((i) => (
          <div className="mem-skel-card" key={i}>
            <span className="mem-skel-bar" style={{ width: '56%' }} />
            <span className="mem-skel-bar sm" style={{ width: '34%' }} />
          </div>
        ))}
      </div>
      <div className="mem-skel-panel">
        <span className="mem-skel-bar" style={{ width: '22%' }} />
        <div className="mem-skel-hours">
          {Array.from({ length: 24 }, (_, i) => <span key={i} />)}
        </div>
      </div>
      <div className="mem-skel-panel">
        <span className="mem-skel-bar" style={{ width: '18%' }} />
        {[0, 1, 2, 3].map((i) => <span key={i} className="mem-skel-bar wide" />)}
      </div>
    </div>
  );
}

export default function MemoryPage() {
  const { message, modal } = AntApp.useApp();
  const [view, setView] = useState('search');
  const [status, setStatus] = useState(null);
  const [reloadKey, setReloadKey] = useState(0);

  const refreshStatus = useCallback(async () => {
    try { setStatus(await api('GET', '/api/memory/status')); } catch { /* 服务未就绪 */ }
  }, []);

  /* 数据版本号：清空/暂停/恢复后 bump 一次，两个视图立刻静默重拉——
     不等切 tab 才更新（视图常驻，切 tab 本来也不重挂） */
  const reloadAll = useCallback(() => {
    setReloadKey((k) => k + 1);
    refreshStatus();
  }, [refreshStatus]);

  useEffect(() => {
    refreshStatus();
    const t = setInterval(() => { if (!document.hidden) refreshStatus(); }, 15000);
    return () => clearInterval(t);
  }, [refreshStatus]);

  const cfg = status?.config;
  const runtime = status?.runtime;
  const paused = !!cfg?.paused;
  const running = !!(runtime?.screen_running || runtime?.activity_running);
  const liveText = !running ? '未启用'
    : paused ? '已暂停' : '正在采集';
  const liveHint = !running ? '可在 设置 → 屏幕记忆 开启'
    : paused ? '画面与时间记录都已停下，恢复后继续'
      : `${fmtInterval(cfg?.interval_sec ?? 120)}一帧 · 图片保留 ${cfg?.image_keep_days ?? 1} 天 · 数据只存本机`;

  const togglePause = async () => {
    try {
      const r = await api('POST', '/api/memory/pause', { paused: !paused });
      message.success(r.paused ? '已暂停采集（画面与时间都停止记录）' : '已恢复采集');
      reloadAll();
    } catch (e) { message.error(e.message); }
  };

  const doClear = ({ key }) => {
    const names = { frames: '全部画面帧（含识别文字）', activity: '全部时间追踪记录', all: '画面帧与时间追踪的全部记录' };
    modal.confirm({
      title: `清空${names[key]}？`,
      content: '清空后不可恢复。保留期设置不受影响，之后的采集照常进行。',
      okText: '清空',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          const r = await api('POST', '/api/memory/clear', { scope: key });
          message.success(`已清空 ${r.frames || 0} 帧画面、${r.activity || 0} 条时间记录`);
          reloadAll();   // 列表/时间分布立刻刷新，不用切 tab
        } catch (e) { message.error(e.message); }
      },
    });
  };

  return (
    <div className="page page-screen has-back-top mem-screen">
      <header className="mem-head">
        <div className="mem-head-main">
          <h3>
            <span className="mem-head-icon"><HistoryOutlined /></span>
            屏幕记忆
          </h3>
          <p className="mem-sub">截存画面全文可搜 · 时间分布统计 · 数据只存本机</p>
        </div>
        <div className="mem-head-meta">
          <Tag className="mem-meta-tag" color={status?.frames?.count ? 'blue' : 'default'}>
            {status ? `${status.frames.count} 帧` : '…'}
          </Tag>
          <Tag className="mem-meta-tag" color={status?.ocr_available ? 'green' : 'orange'}>
            {status?.ocr_available ? '识别引擎就绪' : '识别引擎未装'}
          </Tag>
        </div>
      </header>

      <div className="mem-live">
        <span className={`mem-live-dot ${running && !paused ? 'on' : 'off'}`} />
        <b>{liveText}</b>
        <span className="mem-live-hint">{liveHint}</span>
        <span className="mem-live-spacer" />
        <Button size="small"
          icon={paused ? <PlayCircleOutlined /> : <PauseCircleOutlined />}
          disabled={!status}
          onClick={togglePause}>
          {paused ? '恢复采集' : '暂停采集'}
        </Button>
        <Dropdown
          menu={{
            items: [
              { key: 'frames', label: '清空画面帧…' },
              { key: 'activity', label: '清空时间记录…' },
              { type: 'divider' },
              { key: 'all', label: '全部清空…', danger: true },
            ],
            onClick: doClear,
          }}
        >
          <Button size="small" danger>清空 <DownOutlined /></Button>
        </Dropdown>
      </div>

      <div className="mem-modes" role="tablist" aria-label="视图切换">
        {MODES.map((m) => (
          <button key={m.key} type="button" role="tab"
            aria-selected={view === m.key}
            className={`mem-mode ${view === m.key ? 'on' : ''}`}
            onClick={() => setView(m.key)}>
            <span className="mem-mode-icon">{m.icon}</span>
            <span>{m.label}</span>
          </button>
        ))}
      </div>

      {/* 两个视图常驻（隐藏用 display:none）：切 tab 零重挂零闪烁，数据也不靠切 tab 刷新 */}
      <SearchView status={status} reloadKey={reloadKey} active={view === 'search'}
                  hidden={view !== 'search'} />
      <ActivityView reloadKey={reloadKey} active={view === 'activity'}
                    hidden={view !== 'activity'} />
    </div>
  );
}

/* ---------------- 屏幕搜索 ---------------- */

function SearchView({ status, reloadKey, active, hidden }) {
  const { message } = AntApp.useApp();
  const [q, setQ] = useState('');
  const [days, setDays] = useState(7);
  const [app, setApp] = useState('');
  const [apps, setApps] = useState([]);
  const [items, setItems] = useState([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);   // 后台静默刷新指示
  const [freshAt, setFreshAt] = useState(0);
  const [ready, setReady] = useState(false);             // 首份数据到手过（空态在此之前不露面）
  const [detail, setDetail] = useState(null); // {open, id, frame}
  const timer = useRef(null);
  const booted = useRef(false);
  const seq = useRef(0);
  const listRef = useRef(null);
  const itemsLenRef = useRef(0);
  itemsLenRef.current = items.length;

  const refreshApps = useCallback(() => {
    api('GET', '/api/memory/apps?days=30')
      .then((d) => setApps((d.apps || []).map((a) => ({ value: a.app, label: `${a.app}（${a.n}）` }))))
      .catch(() => {});
  }, []);

  useEffect(() => { refreshApps(); }, [refreshApps]);

  /* silent=后台刷新：不转圈、失败不弹错，只悄悄换数据（防闪的关键） */
  const load = useCallback(async (offset, append, opts = {}) => {
    const silent = !!opts.silent;
    const limit = opts.limit || PAGE_SIZE;
    const cur = ++seq.current;
    if (silent) setRefreshing(true); else setLoading(true);
    try {
      const sp = new URLSearchParams({
        q, days: String(days), limit: String(limit), offset: String(offset),
      });
      if (app) sp.set('app', app);
      const d = await api('GET', `/api/memory/search?${sp.toString()}`);
      if (cur !== seq.current) return; // 已有更新的查询，丢弃慢响应
      setTotal(d.total || 0);
      if (append) {
        const more = d.items || [];
        if (!more.length) return;  // 空页不更新引用：防首屏自动补页死循环
        setItems((old) => [...old, ...more]);
      } else {
        setItems(d.items || []);
      }
      setFreshAt(Date.now());
    } catch (e) {
      if (!silent) message.error(e.message);
    } finally {
      if (cur === seq.current) {
        setLoading(false);
        setRefreshing(false);
        if (!append) setReady(true);   // 首份数据到手：空态从此才允许显示
      }
    }
  }, [q, days, app, message]);

  /* 检索条件变化 → 防抖重查（浏览模式也走这里：q 为空即按时间倒序）。
     首次进来不防抖立刻拉：不然骨架要多等 350ms，期间还会露出空态 */
  useEffect(() => {
    if (timer.current) clearTimeout(timer.current);
    if (!booted.current) {
      booted.current = true;
      load(0, false);
      return undefined;
    }
    timer.current = setTimeout(() => load(0, false), 350);
    return () => { if (timer.current) clearTimeout(timer.current); };
  }, [load]);

  const hasMore = items.length < total;
  /* 滚动到底自动翻页（复用剪贴板/待办页同一 hook） */
  useInfiniteScroll(listRef, {
    onLoadMore: () => load(items.length, true),
    hasMore,
    loading,
  });
  /* 首屏不满一屏时自动补页，避免无处可滚。隐藏视图必须跳过：
     display:none 时 scrollHeight<=clientHeight 恒成立，会在后台把所有页刷完 */
  useEffect(() => {
    const el = listRef.current;
    if (hidden || !el || loading || !hasMore) return;
    if (el.scrollHeight <= el.clientHeight + 8) load(items.length, true);
  }, [items, loading, hasMore, load, hidden]);

  /* 清空/暂停/恢复 → 立刻静默重拉（按当前深度，不把已翻的页截断） */
  useEffect(() => {
    if (!reloadKey) return;
    const depth = Math.max(PAGE_SIZE, Math.min(itemsLenRef.current || PAGE_SIZE, 200));
    load(0, false, { silent: itemsLenRef.current > 0, limit: depth });
    refreshApps();
    /* load/refreshApps 刻意不进依赖：取当下最新闭包即可，
       进了依赖会跟防抖重查重复触发 */
  }, [reloadKey]);

  /* 实时：15 秒静默刷一次。只在贴着列表顶部时刷（翻深处不打扰），看详情不打断 */
  useEffect(() => {
    if (!active || hidden) return undefined;
    const t = setInterval(() => {
      if (document.hidden || detail?.open) return;
      const el = listRef.current;
      const nearTop = !el || el.scrollTop < 240 || el.scrollHeight <= el.clientHeight + 8;
      if (!nearTop) return;
      const depth = Math.max(PAGE_SIZE, Math.min(itemsLenRef.current || PAGE_SIZE, 200));
      load(0, false, { silent: true, limit: depth });
    }, 15000);
    return () => clearInterval(t);
  }, [active, hidden, load, detail]);

  const openDetail = async (id) => {
    setDetail({ open: true, id, frame: null });
    try {
      const d = await api('GET', `/api/memory/frame/${id}`);
      setDetail({ open: true, id, frame: d.frame });
    } catch (e) {
      message.error(e.message);
      setDetail(null);
    }
  };

  const copyText = async () => {
    const text = detail?.frame?.text || '';
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      message.success('识别文字已复制');
    } catch { message.error('复制失败，请手动选择复制'); }
  };

  const searching = !!q.trim();
  /* 骨架的进出由 useSkeleton 把关：立刻铺结构 + 最短停留 + 淡入（不闪）。
     「还没拿到首份数据」（!ready）也算加载中——否则进场会先露
     「还没有画面帧」再换内容；空态只在真的查完且为 0 时出现 */
  const showSkel = useSkeleton(!items.length && (loading || !ready), { delay: 0, minShow: 460 });

  return (
    <div className="mem-view" style={hidden ? { display: 'none' } : undefined}>
      <div className="mem-filters">
        <Input
          className="mem-q search-input"
          placeholder="搜索画面里的文字、窗口标题或应用名（空格分词）"
          allowClear
          prefix={<SearchOutlined />}
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <Segmented options={DAY_OPTIONS} value={days} onChange={setDays} />
        <Select
          className="mem-app"
          options={[{ value: '', label: '全部应用' }, ...apps]}
          value={app}
          onChange={setApp}
          popupMatchSelectWidth={false}
          showSearch
          optionFilterProp="label"
        />
        {/* 计数与「更新于」定宽常驻（内容没到也只是空占位）：
            数据到了只换字，输入框不会被挤得抖一下 */}
        <span className="mem-count">{searching ? '' : (total ? `最近 ${total} 帧` : '')}</span>
        <span className="mem-fresh">
          <span className="mem-spin-slot">{refreshing && <Spin size="small" />}</span>
          <FreshAt time={freshAt} />
        </span>
      </div>

      <div className="mem-scroll" ref={listRef}>
        {showSkel ? (
          <MemListSkeleton />
        ) : !items.length ? (
          <div className="card mem-empty">
            <span className="mem-empty-ico"><SearchOutlined /></span>
            <p>{searching ? '没搜到相关画面' : '还没有画面帧'}</p>
            <span>{searching
              ? '试试更换关键词或放宽时间范围'
              : (status?.frames?.count
                ? '所选范围内没有画面帧'
                : '开启采集后，看过的屏幕内容都会留档可搜')}</span>
          </div>
        ) : (
          <div className="mem-list">
            {items.map((it) => (
              <button type="button" key={it.id} className="mem-item"
                      onClick={() => openDetail(it.id)}>
                <span className="mem-thumb">
                  {it.has_image
                    ? <img loading="lazy" src={`/api/memory/frame/${it.id}.jpg`} alt="" />
                    : <span className="mem-thumb-none">图片已过保留期</span>}
                </span>
                <span className="mem-info">
                  <span className="mem-meta">
                    <span className="mem-time">{dayjs(it.ts).format('MM-DD HH:mm:ss')}</span>
                    {it.app && <span className="mem-app-tag">{it.app}</span>}
                    <OcrTag state={it.ocr_state} />
                  </span>
                  {it.title && <span className="mem-title"><Hi text={it.title} q={q} /></span>}
                  <span className="mem-snippet">
                    {it.snippet ? <Hi text={it.snippet} q={q} /> : <span className="dim">（无识别文字）</span>}
                  </span>
                </span>
              </button>
            ))}
            {loading && items.length > 0 && (
              <div className="scroll-load-end"><span className="scroll-load-text">加载中…</span></div>
            )}
            {!loading && hasMore && (
              <div className="scroll-load-end"><span className="scroll-load-text">下拉加载更多…</span></div>
            )}
            {!loading && !hasMore && items.length > PAGE_SIZE && (
              <div className="scroll-load-end"><span className="scroll-load-text">已显示全部 {items.length} 帧</span></div>
            )}
          </div>
        )}
      </div>
      <BackToTop containerRef={listRef} />

      <Modal
        open={!!detail?.open}
        onCancel={() => setDetail(null)}
        width={880}
        title={detail?.frame
          ? `${dayjs(detail.frame.ts).format('YYYY-MM-DD HH:mm:ss')} · ${detail.frame.app || '未知应用'}`
          : '画面详情'}
        footer={detail?.frame?.text ? [
          <Button key="copy" icon={<CopyOutlined />} onClick={copyText}>复制识别文字</Button>,
          <Button key="ok" type="primary" onClick={() => setDetail(null)}>关闭</Button>,
        ] : [
          <Button key="ok" type="primary" onClick={() => setDetail(null)}>关闭</Button>,
        ]}
      >
        {!detail?.frame ? (
          <div className="mem-loading"><Spin /></div>
        ) : (
          <div className="mem-detail">
            {detail.frame.has_image ? (
              <img className="mem-detail-img" src={`/api/memory/frame/${detail.frame.id}.jpg`} alt="画面帧" />
            ) : (
              <div className="mem-detail-noimg">图片已超过保留期被清理（可在设置里调整保留天数）</div>
            )}
            {detail.frame.title && <div className="mem-detail-title">{detail.frame.title}</div>}
            <pre className="mem-detail-text">{detail.frame.text || '（这帧没有识别出文字）'}</pre>
          </div>
        )}
      </Modal>
    </div>
  );
}

/* ---------------- 时间分布 ---------------- */

function ActivityView({ reloadKey, active, hidden }) {
  const [date, setDate] = useState(() => dayjs());
  const [data, setData] = useState(null);
  const [trend, setTrend] = useState(null);
  const [expanded, setExpanded] = useState(null);
  const [loading, setLoading] = useState(true);        // 当前日期数据在途
  const [refreshing, setRefreshing] = useState(false); // 后台静默刷新指示
  const [freshAt, setFreshAt] = useState(0);
  const scrollRef = useRef(null);
  const seq = useRef(0);
  const dayKey = date.format('YYYY-MM-DD');
  const isToday = date.isSame(dayjs(), 'day');

  /* silent=后台刷新：旧画面留着，数据到了直接换，不闪空白 */
  const loadDay = useCallback(async (silent) => {
    const cur = ++seq.current;
    if (silent) setRefreshing(true); else setLoading(true);
    try {
      const d = await api('GET', `/api/memory/activity/day?date=${dayKey}`);
      if (cur !== seq.current) return;
      setData(d);
      setFreshAt(Date.now());
    } catch {
      if (cur === seq.current) setData({ apps: [], hourly: [], hourly_apps: {}, total_ms: 0 });
    } finally {
      if (cur === seq.current) { setLoading(false); setRefreshing(false); }
    }
  }, [dayKey]);

  const loadTrend = useCallback(async () => {
    try {
      const d = await api('GET', '/api/memory/activity/range?days=7');
      setTrend(d.days || []);
    } catch { setTrend([]); }
  }, []);

  /* 切日期：旧数据变淡顶一会儿，新数据到了直接换（不回空白） */
  useEffect(() => { loadDay(false); }, [loadDay]);
  useEffect(() => { loadTrend(); }, [loadTrend]);

  /* 清空/暂停/恢复 → 两块数据立刻静默重拉，不等切 tab */
  useEffect(() => {
    if (!reloadKey) return;
    loadDay(true);
    loadTrend();
  }, [reloadKey]);

  /* 实时：「今天」的视图 15 秒静默刷一次（过去的日期不会变，不白跑） */
  useEffect(() => {
    if (!active || hidden || !isToday) return undefined;
    const t = setInterval(() => {
      if (document.hidden) return;
      loadDay(true);
      loadTrend();
    }, 15000);
    return () => clearInterval(t);
  }, [active, hidden, isToday, loadDay, loadTrend]);

  const colorOf = useCallback((name) => {
    const i = (data?.apps || []).findIndex((a) => a.app === name);
    return APP_COLORS[(i >= 0 ? i : 0) % APP_COLORS.length];
  }, [data]);

  const maxHour = Math.max(1, ...(data?.hourly || [0]));
  const maxTrend = Math.max(1, ...(trend || []).map((d) => d.seconds));
  const trendSum = (trend || []).reduce((s, d) => s + (d.seconds || 0), 0);
  /* 骨架只管「还没拿到第一份数据」这段；切日期走变淡，不回空白 */
  const showSkel = useSkeleton(loading && !data, { delay: 0, minShow: 460 });

  return (
    <div className="mem-view" style={hidden ? { display: 'none' } : undefined}>
      <div className="mem-datebar">
        <Button size="small" type="text" icon={<LeftOutlined />} onClick={() => setDate(date.add(-1, 'day'))} aria-label="上一天" />
        <DatePicker size="small" variant="borderless" allowClear={false} value={date}
                    format="YYYY年MM月DD日 dddd"
                    onChange={(v) => v && setDate(v)}
                    disabledDate={(d) => d.isAfter(dayjs(), 'day')} />
        <Button size="small" type="text" icon={<RightOutlined />} disabled={isToday}
                onClick={() => setDate(date.add(1, 'day'))} aria-label="下一天" />
        {!isToday && <Button size="small" type="link" onClick={() => setDate(dayjs())}>今天</Button>}
        <span className="mem-fresh mem-fresh-right">
          <span className="mem-spin-slot">
            {(refreshing || (loading && !!data)) && <Spin size="small" />}
          </span>
          <FreshAt time={freshAt} />
        </span>
      </div>

      <div className={`mem-scroll${loading && data ? ' mem-busy' : ''}`} ref={scrollRef}>
        {showSkel ? (
          <MemActivitySkeleton />
        ) : !data ? null : !data.total_ms ? (
          <div className="card mem-empty">
            <span className="mem-empty-ico"><FieldTimeOutlined /></span>
            <p>这一天没有时间追踪数据</p>
            <span>未开启、已暂停或整天空闲时都不会产生记录</span>
          </div>
        ) : (
          <>
            <div className="mem-cards">
              <div className="mem-card">
                <div className="mem-card-num">{fmtDur(data.total_ms)}</div>
                <div className="mem-card-label">活跃时长</div>
              </div>
              <div className="mem-card">
                <div className="mem-card-num">{data.apps?.length ?? 0}</div>
                <div className="mem-card-label">使用应用</div>
              </div>
              <div className="mem-card">
                <div className="mem-card-num">{fmtClock(data.first_ts)} - {fmtClock(data.last_ts)}</div>
                <div className="mem-card-label">活跃时段</div>
              </div>
            </div>

            <div className="mem-panel card">
              <div className="mem-panel-head">
                <span className="mem-panel-title">24 小时分布</span>
              </div>
              <div className="mem-hours">
                {Array.from({ length: 24 }, (_, h) => {
                  const segs = Object.entries(data.hourly_apps || {})
                    .map(([name, arr]) => ({ name, ms: arr[h] || 0 }))
                    .filter((s) => s.ms > 0);
                  const ms = data.hourly?.[h] || 0;
                  return (
                    <span key={h} className={`mem-hour${ms ? ' has' : ''}`}
                          title={ms
                            ? `${String(h).padStart(2, '0')}:00 · ${fmtDur(ms)}${
                                segs.length ? `\n${segs.map((s) => `${s.name} ${fmtDur(s.ms)}`).join('\n')}` : ''}`
                            : `${String(h).padStart(2, '0')}:00 无活动`}>
                      {segs.map((s) => (
                        <span key={s.name} className="mem-hour-seg"
                              style={{ height: `${(s.ms / maxHour) * 100}%`, background: colorOf(s.name) }} />
                      ))}
                    </span>
                  );
                })}
              </div>
              <div className="mem-hours-axis">
                {[0, 4, 8, 12, 16, 20, 23].map((h) => <span key={h}>{h}</span>)}
              </div>
            </div>

            <div className="mem-panel card">
              <div className="mem-panel-head">
                <span className="mem-panel-title">应用排行</span>
              </div>
              <div className="mem-apps">
                {(data.apps || []).map((a) => (
                  <div key={a.app} className="mem-app-row">
                    <button type="button" className="mem-app-line"
                            onClick={() => setExpanded(expanded === a.app ? null : a.app)}>
                      <span className="mem-app-dot" style={{ background: colorOf(a.app) }} />
                      <span className="mem-app-name">{a.app}</span>
                      <span className="mem-app-bar">
                        <span style={{ width: `${a.pct}%`, background: colorOf(a.app) }} />
                      </span>
                      <span className="mem-app-dur">{fmtDur(a.ms)}</span>
                      <span className="mem-app-pct">{a.pct}%</span>
                    </button>
                    {expanded === a.app && (
                      <div className="mem-app-titles">
                        {a.titles.map((t) => (
                          <div key={t.title} className="mem-app-title">
                            <span className="mem-app-title-t" title={t.title}>{t.title}</span>
                            <span className="mem-app-title-d">{fmtDur(t.ms)}</span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>

            {trend && trendSum > 0 && (
              <div className="mem-panel card">
                <div className="mem-panel-head">
                  <span className="mem-panel-title">近 7 天活跃</span>
                </div>
                <div className="mem-trend">
                  {(trend).map((d) => (
                    <button type="button" key={d.day}
                            className={`mem-trend-col${d.day === dayKey ? ' cur' : ''}`}
                            title={`${d.day}${d.seconds ? ` · ${fmtDur(d.seconds * 1000)}${d.top_app ? ` · 主要是 ${d.top_app}` : ''}` : ' · 无数据'}`}
                            onClick={() => setDate(dayjs(d.day))}>
                      <span className="mem-trend-bar" style={{ height: `${Math.max(3, (d.seconds / maxTrend) * 100)}%` }} />
                      <span className="mem-trend-label">{d.day.slice(5)}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </>
        )}
      </div>
      <BackToTop containerRef={scrollRef} />
    </div>
  );
}
