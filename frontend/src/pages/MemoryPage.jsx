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
import { BackToTop } from '../ui.jsx';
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

/* OCR 状态小标 */
function OcrTag({ state }) {
  if (state === 'pending') return <span className="mem-ocr mem-ocr-pending">识别中</span>;
  if (state === 'game') return <span className="mem-ocr mem-ocr-off">全屏跳过</span>;
  if (state === 'off') return <span className="mem-ocr mem-ocr-off">未识别</span>;
  return null;
}

export default function MemoryPage() {
  const { message, modal } = AntApp.useApp();
  const [view, setView] = useState('search');
  const [status, setStatus] = useState(null);

  const refreshStatus = useCallback(async () => {
    try { setStatus(await api('GET', '/api/memory/status')); } catch { /* 服务未就绪 */ }
  }, []);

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
      : `每 ${cfg?.interval_sec ?? 60} 秒一帧 · 图片保留 ${cfg?.image_keep_days ?? 7} 天 · 数据只存本机`;

  const togglePause = async () => {
    try {
      const r = await api('POST', '/api/memory/pause', { paused: !paused });
      message.success(r.paused ? '已暂停采集（画面与时间都停止记录）' : '已恢复采集');
      refreshStatus();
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
          refreshStatus();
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

      {view === 'search'
        ? <SearchView status={status} />
        : <ActivityView />}
    </div>
  );
}

/* ---------------- 屏幕搜索 ---------------- */

function SearchView({ status }) {
  const { message } = AntApp.useApp();
  const [q, setQ] = useState('');
  const [days, setDays] = useState(7);
  const [app, setApp] = useState('');
  const [apps, setApps] = useState([]);
  const [items, setItems] = useState([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [detail, setDetail] = useState(null); // {open, id, frame}
  const timer = useRef(null);
  const seq = useRef(0);
  const listRef = useRef(null);

  useEffect(() => {
    api('GET', '/api/memory/apps?days=30')
      .then((d) => setApps((d.apps || []).map((a) => ({ value: a.app, label: `${a.app}（${a.n}）` }))))
      .catch(() => {});
  }, []);

  const load = useCallback(async (offset, append) => {
    const cur = ++seq.current;
    setLoading(true);
    try {
      const sp = new URLSearchParams({
        q, days: String(days), limit: String(PAGE_SIZE), offset: String(offset),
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
    } catch (e) {
      message.error(e.message);
    }
    setLoading(false);
  }, [q, days, app, message]);

  /* 检索条件变化 → 防抖重查（浏览模式也走这里：q 为空即按时间倒序） */
  useEffect(() => {
    if (timer.current) clearTimeout(timer.current);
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
  /* 首屏不满一屏时自动补页，避免无处可滚 */
  useEffect(() => {
    const el = listRef.current;
    if (!el || loading || !hasMore) return;
    if (el.scrollHeight <= el.clientHeight + 8) load(items.length, true);
  }, [items, loading, hasMore, load]);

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

  return (
    <div className="mem-view">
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
        {!searching && <span className="mem-count">{total ? `最近 ${total} 帧` : ''}</span>}
      </div>

      <div className="mem-scroll" ref={listRef}>
        {loading && !items.length ? (
          <div className="mem-loading card"><Spin /></div>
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

function ActivityView() {
  const [date, setDate] = useState(() => dayjs());
  const [data, setData] = useState(null);
  const [trend, setTrend] = useState(null);
  const [expanded, setExpanded] = useState(null);
  const scrollRef = useRef(null);
  const dayKey = date.format('YYYY-MM-DD');
  const isToday = date.isSame(dayjs(), 'day');

  useEffect(() => {
    setData(null);
    api('GET', `/api/memory/activity/day?date=${dayKey}`)
      .then(setData)
      .catch(() => setData({ apps: [], hourly: [], hourly_apps: {}, total_ms: 0 }));
  }, [dayKey]);

  useEffect(() => {
    api('GET', '/api/memory/activity/range?days=7')
      .then((d) => setTrend(d.days || []))
      .catch(() => setTrend([]));
  }, [dayKey]);

  const colorOf = useCallback((name) => {
    const i = (data?.apps || []).findIndex((a) => a.app === name);
    return APP_COLORS[(i >= 0 ? i : 0) % APP_COLORS.length];
  }, [data]);

  const maxHour = Math.max(1, ...(data?.hourly || [0]));
  const maxTrend = Math.max(1, ...(trend || []).map((d) => d.seconds));
  const trendSum = (trend || []).reduce((s, d) => s + (d.seconds || 0), 0);

  return (
    <div className="mem-view">
      <div className="mem-datebar">
        <Button size="small" type="text" icon={<LeftOutlined />} onClick={() => setDate(date.add(-1, 'day'))} aria-label="上一天" />
        <DatePicker size="small" variant="borderless" allowClear={false} value={date}
                    format="YYYY年MM月DD日 dddd"
                    onChange={(v) => v && setDate(v)}
                    disabledDate={(d) => d.isAfter(dayjs(), 'day')} />
        <Button size="small" type="text" icon={<RightOutlined />} disabled={isToday}
                onClick={() => setDate(date.add(1, 'day'))} aria-label="下一天" />
        {!isToday && <Button size="small" type="link" onClick={() => setDate(dayjs())}>今天</Button>}
      </div>

      <div className="mem-scroll" ref={scrollRef}>
        {!data ? (
          <div className="mem-loading card"><Spin /></div>
        ) : !data.total_ms ? (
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
