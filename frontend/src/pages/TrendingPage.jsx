import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, Button, DatePicker, Input, Modal, Select, Space, Tag, Tooltip } from 'antd';
import dayjs from 'dayjs';
import {
  AppstoreOutlined, CloudServerOutlined, GithubOutlined, HistoryOutlined, ReloadOutlined,
  RobotOutlined, SearchOutlined, StarFilled, StarOutlined, ThunderboltOutlined, ToolOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import PageHead from '../components/PageHead.jsx';
import SegTabs from '../components/SegTabs.jsx';
import AiModelControl from '../components/AiModelControl.jsx';
import { AiText } from '../components/AiText.jsx';
import { BackToTop, FreshAt, PageEmpty, useSkeleton } from '../lib/ui.jsx';
import '../styles/trending.css';

/* GitHub 热榜：多口径 + 语言维度 + 日环比，本地按天缓存。
 *
 * 口径与语言的**真源在后端**（vigil/trending.py 的 _SCOPE_SPECS / LANGS），随接口一起回，
 * 页签与下拉都由它渲染。AI 找项目与我的收藏是**前端合成的两个 tab**（后端注册表里
 * 没有它们——它们不是榜单，没有日期/语言参数，塞进注册表会污染 scopes 语义），
 * 用 `__ai__` / `__favs__` 前缀与榜单 scope 区分（scope 里已有 value='ai' 的 AI 主题榜，
 * 不能撞名）。
 *
 * 三个视图的卡片共用 RepoCard：榜单专属的 rank/环比/连续天数通过 props 传入，
 * AI 结果与收藏卡的解读走 search-summarize（结果缓存 key=search:<repo>，已收藏
 * 会同步回收藏行），榜单卡的解读走 item-summarize——入口不同，弹窗相同。 */

let metaCache = null;

/* AI 找项目空态：给「能问什么」直接可点的例子（点击即搜），比一句提示有用。
   分组只是入口示例，不是检索口径——真正翻译成什么条件由后端 AI 决定。 */
const AI_IDEAS = [
  { key: 'self', icon: <CloudServerOutlined />, title: '自托管', items: ['自托管网盘', '个人相册管理'] },
  { key: 'agent', icon: <RobotOutlined />, title: 'AI & Agent', items: ['AI 代码审查', '本地大模型客户端'] },
  { key: 'dev', icon: <ToolOutlined />, title: '开发工具', items: ['TypeScript 终端工具', '浏览器自动化'] },
  { key: 'app', icon: <AppstoreOutlined />, title: '效率应用', items: ['开源笔记', 'RSS 阅读器'] },
];
const AI_RECENT_KEY = 'vigil_trend_ai_q';
const AI_RECENT_MAX = 6;

const fmtStars = (n) => (n >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k` : String(n));

const fmtDelta = (n) => {
  const a = Math.abs(n);
  const s = a >= 1000 ? `${(a / 1000).toFixed(a >= 10000 ? 0 : 1)}k` : String(a);
  if (n > 0) return `+${s}`;
  return n < 0 ? `-${s}` : '0';
};

/* 列表骨架：与 RepoCard 同构（排名块 / 标题 / 描述 / 标签 / 右侧星标 + 按钮）。
   原先三条通栏灰块既不像卡片、也撑不满首屏，撤掉时整页会往下跳一截 */
function TrendSkeleton() {
  return (
    <div className="trend-skel" aria-hidden="true">
      {[0, 1, 2, 3, 4, 5].map((i) => (
        <div key={i} className="trend-skel-card card">
          <span className="trend-skel-rank skl" />
          <span className="trend-skel-main">
            <span className="trend-skel-name skl" />
            <span className="trend-skel-desc skl" />
            <span className="trend-skel-chips">
              <span className="skl" /><span className="skl" /><span className="skl" />
            </span>
          </span>
          <span className="trend-skel-side">
            <span className="trend-skel-stars skl" />
            <span className="trend-skel-btn skl" />
          </span>
        </div>
      ))}
    </div>
  );
}

/* AI 找项目的空态：灵感分组 + 本地最近搜索，点一下直接搜。
   空着只放一句提示时整页太空（2026-10 用户反馈），这里把「能问什么」摊开。 */
function AiSearchEmpty({ onPick, recent, onClearRecent }) {
  return (
    <div className="trend-ai-empty">
      <div className="trend-ai-lead">
        <span className="trend-ai-lead-ico"><ThunderboltOutlined /></span>
        <div>
          <h3>不用先想关键词</h3>
          <p>说清楚用途、语言或场景，AI 会翻译成 GitHub 检索条件（主题 / 语言 / 星标），再挑出值得看的项目。</p>
        </div>
      </div>

      <div className="trend-ai-ideas">
        {AI_IDEAS.map((g) => (
          <div className="trend-ai-idea" key={g.key}>
            <span className="trend-ai-idea-t">{g.icon}{g.title}</span>
            {g.items.map((q) => (
              <button type="button" key={q} className="trend-ai-pick"
                      onClick={() => onPick(q)}>
                {q}
              </button>
            ))}
          </div>
        ))}
      </div>

      {recent.length > 0 && (
        <div className="trend-ai-recent">
          <span className="trend-ai-recent-t"><HistoryOutlined /> 最近搜索</span>
          <div className="trend-ai-recent-list">
            {recent.map((q) => (
              <button type="button" key={q} className="trend-ai-pick recent"
                      onClick={() => onPick(q)}>
                {q}
              </button>
            ))}
          </div>
          <Button type="text" size="small" onClick={onClearRecent}>清空</Button>
        </div>
      )}

      <p className="trend-ai-foot">
        AI 会结合语言、主题、星标与活跃度筛选；没配 AI 时按原文关键词直搜，入口始终可用。
      </p>
    </div>
  );
}

function RepoCard({ it, index, fav, onToggleFav, aiBusy, onAi, extraTags = null,
  delta = null, createdLabel = '' }) {
  return (
    <div className="trend-card card">
      <div className="trend-row">
        <a className="trend-item" href={it.url || 'https://github.com'}
           target="_blank" rel="noreferrer">
          {index != null && <span className="trend-rank">{index}</span>}
          <span className="trend-main">
            <span className="trend-name">
              <GithubOutlined className="trend-gh" />
              {it.full_name}
            </span>
            {it.desc && <span className="trend-desc">{it.desc}</span>}
            <span className="trend-meta">
              {it.lang && <Tag className="trend-lang">{it.lang}</Tag>}
              {extraTags}
              {(it.topics || []).slice(0, 4).map((t) => (
                <Tag key={t} className="trend-topic">{t}</Tag>
              ))}
              {createdLabel
                ? <span className="trend-created">{createdLabel}</span>
                : (it.created_at && <span className="trend-created">{it.created_at} 创建</span>)}
            </span>
          </span>
        </a>
        <div className="trend-side">
          <div className="trend-stats">
            <span className="trend-stars" title={`${it.stars} stars`}>
              <StarOutlined /> {fmtStars(it.stars || 0)}
            </span>
            {delta}
          </div>
          <div className="trend-acts">
            {onAi && (
              <Button
                size="small"
                className="trend-ai-btn"
                icon={<ThunderboltOutlined />}
                loading={aiBusy}
                onClick={onAi}
              >
                {it.ai ? '查看解读' : 'AI 解读'}
              </Button>
            )}
            <Tooltip title={fav ? '取消收藏' : '收藏（我的收藏页随时回看）'}>
              <Button
                size="small"
                className={`trend-fav${fav ? ' on' : ''}`}
                icon={fav ? <StarFilled /> : <StarOutlined />}
                onClick={() => onToggleFav(it)}
              />
            </Tooltip>
          </div>
        </div>
      </div>
    </div>
  );
}

export default function TrendingPage({ initialDate = null, initialLang = null }) {
  const { message } = AntApp.useApp();
  const [meta, setMeta] = useState(metaCache);    // {scopes, langs}：后端注册表给的
  const [tab, setTab] = useState('board');        // board=榜单 | __ai__ | __favs__
  const [scope, setScope] = useState('hot');      // 榜单口径（仅 board 视图使用）
  const [lang, setLang] = useState(initialLang || '');
  const [date, setDate] = useState(() => initialDate || dayjs().format('YYYY-MM-DD'));
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);          // 刷新
  const [aiRepo, setAiRepo] = useState(null);       // 正在解读的 repo
  const [view, setView] = useState(null);           // 弹窗展示的项目（含 ai）
  const [aiQuery, setAiQuery] = useState('');       // AI 找项目：一句话需求
  const [aiRes, setAiRes] = useState(null);         // AI 搜索结果（__ai__ tab 展示）
  const [aiSearching, setAiSearching] = useState(false);
  const [recent, setRecent] = useState(() => {      // 最近搜过什么（本地便利项）
    try {
      const raw = JSON.parse(localStorage.getItem(AI_RECENT_KEY) || '[]');
      return Array.isArray(raw)
        ? raw.filter((x) => typeof x === 'string').slice(0, AI_RECENT_MAX) : [];
    } catch {
      return [];                                    // 历史损坏就当没有，不挡页面
    }
  });
  const [favs, setFavs] = useState(new Set());      // 已收藏 repo 集合（卡片标记）
  const [favItems, setFavItems] = useState([]);     // 收藏列表（__favs__ tab）
  const bodyRef = useRef(null);                     // 列表滚动容器（返回顶部监听它）
  const showSkeleton = useSkeleton(loading, { delay: 200, minShow: 260 });
  const today = useMemo(() => dayjs().format('YYYY-MM-DD'), []);
  const isToday = date === today;
  const scopeMeta = useMemo(
    () => (meta?.scopes || []).find((s) => s.value === scope) || null,
    [meta, scope]);

  const load = useCallback(async (s, d, l, force = false) => {
    setLoading(true);
    try {
      const sp = new URLSearchParams({ scope: s, date: d });
      if (l) sp.set('lang', l);
      if (force) sp.set('refresh', '1');
      const res = await api('GET', `/api/trending?${sp}`);
      setData(res);
      if (res.scopes?.length) {
        const m = { scopes: res.scopes, langs: res.langs || [] };
        metaCache = m;
        setMeta(m);
      }
      if (force && res.ok) message.success(res.cached ? '已读取缓存' : '榜单已刷新');
      if (res.stale_error) message.warning('刷新失败，已回退到当天缓存');
    } catch (e) {
      setData({
        ok: false, scope: s, date: d, lang: l, items: [], llm: '', error: e.message,
      });
    } finally {
      setLoading(false);
    }
  }, [message]);

  useEffect(() => { load(scope, date, lang); }, [scope, date, lang, load]);
  useEffect(() => { setView(null); }, [tab, scope, date, lang]); // 切视图/口径关弹窗
  // 搜索/启动器带 ?date=&lang= 跳进来：同步到本地状态（同页再点另一条会更新 prop）
  useEffect(() => {
    if (initialDate && initialDate !== date) setDate(initialDate);
    setLang(initialLang || '');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialDate, initialLang]);

  // 口径清单的真源在后端注册表：万一它改了自己的默认/键名，本地那个初值就作废，
  // 回落到接口给的第一项，别让页签和请求参数对不上
  useEffect(() => {
    const list = meta?.scopes;
    if (tab === 'board' && list?.length && !list.some((s) => s.value === scope)) {
      setScope(list[0].value);
    }
  }, [meta, scope, tab]);

  // 收藏集合：页面打开拉一次；收藏/取消动作只更新本地集合 + 列表，不再回源
  const loadFavs = useCallback(async () => {
    try {
      const d = await api('GET', '/api/trending/favs');
      setFavs(new Set(d.favs || []));
      setFavItems(d.items || []);
    } catch { /* 收藏拉不到不挡榜单，卡片少个星标而已 */ }
  }, []);

  useEffect(() => { loadFavs(); }, [loadFavs]);
  // 收藏会随云同步在后台变化：切到收藏页或回到窗口时重拉一次，避免旧列表一直挂着
  useEffect(() => {
    if (tab === '__favs__') loadFavs();
  }, [tab, loadFavs]);
  useEffect(() => {
    const refreshFavs = () => loadFavs();
    window.addEventListener('focus', refreshFavs);
    window.addEventListener('vigil-sync-done', refreshFavs);
    return () => {
      window.removeEventListener('focus', refreshFavs);
      window.removeEventListener('vigil-sync-done', refreshFavs);
    };
  }, [loadFavs]);

  const refresh = async () => {
    if (!isToday) return;                          // 历史只读，别覆盖
    setBusy(true);
    await load(scope, date, lang, true);
    setBusy(false);
  };

  const genAi = async (item, regen) => {
    const repo = item.full_name;
    if (!repo) return;
    setAiRepo(repo);
    try {
      const d = await api('POST', '/api/trending/item-summarize',
        { scope, lang, date, repo, ...(regen ? { regen: true } : {}) });
      const mine = (d.items || []).find((x) => x.full_name === repo);
      if (d.llm === 'no_key') {
        message.info('还没配置 AI：到热榜页面的 AI 设置中选择模型');
      } else if (mine?.ai) {
        setData((prev) => ({ ...(prev || {}), ...d }));
        setView(mine);                   // 生成成功 → 弹窗卡片展示
        if (regen) message.success('已重新解读');
      } else if (d.error) {
        message.error(d.error);
      }
    } catch (e) {
      message.error(e.message || 'AI 解读失败');
    }
    setAiRepo(null);
  };

  const toggleAi = async (item) => {
    if (!item.full_name) return;
    if (item.ai) {                       // 已解读：直接弹窗（重新解读在弹窗里）
      setView(item);
      return;
    }
    await genAi(item, false);
  };

  /* AI 找项目 / 收藏条目的解读：走 search-summarize（独立缓存 search:<repo>），
     与榜单解读（item-summarize）缓存互不相通——榜单缓存按天会换榜，搜索结果不会 */
  const summarizeSearch = async (repo, regen = false) => {
    if (!repo) return;
    setAiRepo(repo);
    try {
      const d = await api('POST', '/api/trending/search-summarize',
        { repo, ...(regen ? { regen: true } : {}) });
      if (d.llm === 'no_key') {
        message.info('还没配置 AI：到热榜页面的 AI 设置中选择模型');
      } else if (d.ok && d.item) {
        setView(d.item);
        // 解读结果就地更新：AI 结果列表与收藏列表同步，收藏行后端也已写入
        setAiRes((prev) => (prev ? {
          ...prev, items: (prev.items || []).map(
            (x) => (x.full_name === repo ? { ...x, ai: d.item.ai } : x)),
        } : prev));
        setFavItems((prev) => prev.map(
          (x) => (x.repo === repo ? { ...x, ai: d.item.ai } : x)));
        if (regen) message.success('已重新解读');
      } else if (d.error) {
        message.error(d.error);
      }
    } catch (e) {
      message.error(e.message || 'AI 解读失败');
    }
    setAiRepo(null);
  };

  const toggleFav = async (it) => {
    const repo = it.full_name || it.repo;
    if (!repo) return;
    const wasFav = favs.has(repo);
    try {
      if (wasFav) {
        await api('POST', '/api/trending/fav/remove', { repo });
        message.success('已取消收藏');
      } else {
        await api('POST', '/api/trending/fav', {
          repo,
          name: it.full_name || repo,
          desc: it.desc || '',
          url: it.url || `https://github.com/${repo}`,
          stars: it.stars || 0,
          lang: it.lang || '',
          topics: it.topics || [],
          ai: it.ai || '',
        });
        message.success('已收藏');
      }
      setFavs((prev) => {
        const next = new Set(prev);
        if (wasFav) next.delete(repo); else next.add(repo);
        return next;
      });
      if (wasFav) setFavItems((prev) => prev.filter((x) => x.repo !== repo));
      else setFavItems((prev) => [{ ...(it.repo ? it : { ...it, repo }), repo }, ...prev]);
    } catch (e) {
      message.error(e.message || '收藏操作失败');
    }
  };

  const copyAi = async () => {
    try {
      await navigator.clipboard.writeText(view?.ai || '');
      message.success('解读已复制');
    } catch {
      message.error('复制失败');
    }
  };

  /* AI 找项目：一句话 → 后端翻译成检索条件 → GitHub 结果（独立 tab，不再覆盖榜单）。
     没配 AI Key 后端自动降级为原文直搜，这条入口永远可用。
     arg 可以是点选示例带来的字符串；回车触发时传进来的是事件，回落到输入框。
     搜索历史只是便利项，localStorage 写不进去也不挡搜索。 */
  const rememberQuery = (q) => {
    const next = [q, ...recent.filter((x) => x !== q)].slice(0, AI_RECENT_MAX);
    setRecent(next);
    try { localStorage.setItem(AI_RECENT_KEY, JSON.stringify(next)); } catch { /* 忽略 */ }
  };
  const clearRecent = () => {
    setRecent([]);
    try { localStorage.removeItem(AI_RECENT_KEY); } catch { /* 忽略 */ }
  };

  const runAiSearch = async (arg) => {
    const q = (typeof arg === 'string' ? arg : aiQuery).trim();
    if (!q) {
      message.info('先描述一下想找什么，比如「自托管网盘」');
      return;
    }
    if (q !== aiQuery) setAiQuery(q);
    rememberQuery(q);
    setAiSearching(true);
    setAiRes(null);
    try {
      const d = await api('POST', '/api/trending/ai-search', { q, limit: 20 });
      setAiRes(d);
      if (d.llm === 'no_key') {
        message.info('还没配置 AI（请到热榜页面的 AI 设置中选择模型），本次按原文关键词直搜');
      } else if (d.ok && d.items?.length) {
        message.success(`命中 ${d.total} 个项目，展示前 ${d.items.length} 个`);
      }
    } catch (e) {
      setAiRes({ ok: false, items: [], error: e.message, plan: null });
      message.error(e.message || '搜索失败');
    }
    setAiSearching(false);
  };

  const items = data?.items || [];
  const aiItems = aiRes?.items || [];
  const sub = tab === '__ai__' ? 'AI 找项目 · 一句话描述，AI 去 GitHub 帮你检索'
    : tab === '__favs__' ? `我的收藏 · ${favItems.length} 个项目`
      : `${scopeMeta?.sub || 'GitHub 热门项目'} · ${date}`
        + `${isToday ? '（今天）' : '（历史）'}`
        + (lang ? ` · ${lang}` : '');

  // AI 找项目 / 我的收藏是前端合成的 tab（它们不是榜单，后端注册表里没有）。
  // value='ai' 已被后端「AI 主题榜」占用，所以用 __ 前缀避免撞名。
  const tabItems = [
    ...(meta?.scopes || []),
    { value: '__ai__', label: 'AI 找项目' },
    { value: '__favs__', label: '我的收藏' },
  ];
  const onTabChange = (v) => {
    if (v === '__ai__' || v === '__favs__') setTab(v);
    else { setTab('board'); setScope(v); }
  };
  const isBoard = tab === 'board';

  /** AI 结果与收藏共用的卡片回调：解读走 search-summarize */
  const searchCardAi = (it) => () => (
    it.ai ? setView(it) : summarizeSearch(it.full_name || it.repo)
  );

  return (
    <div className="page-screen trend-page">
      <PageHead
        icon={<GithubOutlined />}
        title="GitHub 热榜"
        sub={sub}
        tools={(
          <>
            {meta ? (
              <SegTabs items={tabItems} value={isBoard ? scope : tab}
                       onChange={onTabChange} ariaLabel="榜单口径" />
            ) : (
              <div className="trend-tabs-skel" aria-hidden="true"><i /><i /><i /></div>
            )}
            {isBoard && (meta?.langs?.length || 0) > 1 && (
              <Select
                className="trend-lang-select"
                value={lang}
                onChange={setLang}
                options={meta.langs.map((l) => ({ value: l.value, label: l.label }))}
              />
            )}
            {isBoard && (
              <DatePicker
                className="trend-date"
                value={dayjs(date)}
                allowClear={false}
                format="YYYY-MM-DD"
                placeholder="选择日期"
                disabledDate={(d) => !!(d && d.isAfter(dayjs(), 'day'))}
                onChange={(v) => { if (v) setDate(v.format('YYYY-MM-DD')); }}
              />
            )}
            {isBoard && !isToday && (
              <Button size="small" onClick={() => setDate(today)}>回到今天</Button>
            )}
          </>
        )}
        acts={(
          <>
            <AiModelControl scene="github" />
            <FreshAt time={isBoard ? (data?.fetched_at || 0) : 0} />
            {isBoard && (
              <Tooltip title={isToday ? '重新抓取今天的榜单（覆盖当天缓存与解读）'
                                      : '历史日期为只读，不能刷新'}>
                <span>
                  <Button icon={<ReloadOutlined />} disabled={!isToday}
                          loading={busy} onClick={refresh}>刷新</Button>
                </span>
              </Tooltip>
            )}
          </>
        )}
      />

      {tab === '__ai__' && (
        <>
          {/* AI 找项目：一句话描述 → 后端用 AI 翻译成检索条件 → GitHub 结果。
              没配 AI Key 后端自动降级为原文直搜，这条入口永远可用。 */}
          <div className="trend-ai-bar card">
            <SearchOutlined className="trend-ai-ico" />
            <Input
              className="trend-ai-input"
              value={aiQuery}
              placeholder="用一句话找项目：如「自托管网盘」「AI 代码审查 TypeScript」"
              maxLength={120}
              onChange={(e) => setAiQuery(e.target.value)}
              onPressEnter={runAiSearch}
              allowClear
            />
            <Button type="primary" icon={<ThunderboltOutlined />}
                    loading={aiSearching} onClick={runAiSearch}>
              AI 找项目
            </Button>
          </div>
          {aiSearching ? (
            <TrendSkeleton />
          ) : (
            <div className="trend-body switch-enter" ref={bodyRef}>
              {aiRes?.plan?.note && <div className="trend-note">🧭 {aiRes.plan.note}</div>}
              {aiRes?.llm === 'no_key' && (
                <div className="trend-note">未配置 AI（请到热榜页面的 AI 设置中选择模型），本次按原文关键词直搜</div>
              )}
              {!!aiRes?.error && <div className="trend-note">搜索失败：{aiRes.error}</div>}
              {aiItems.length ? (
                <section className="trend-list">
                  {aiItems.map((it) => (
                    <RepoCard key={it.full_name} it={it} fav={favs.has(it.full_name)}
                              onToggleFav={toggleFav} aiBusy={aiRepo === it.full_name}
                              onAi={searchCardAi(it)} />
                  ))}
                </section>
              ) : (
                <AiSearchEmpty onPick={runAiSearch} recent={recent}
                               onClearRecent={clearRecent} />
              )}
            </div>
          )}
        </>
      )}

      {tab === '__favs__' && (
        <div className="trend-body switch-enter" ref={bodyRef}>
          <section className="trend-list">
            {favItems.map((it) => (
              <RepoCard key={it.repo} it={{ ...it, full_name: it.repo, url: it.url }}
                        fav onToggleFav={toggleFav} aiBusy={aiRepo === it.repo}
                        createdLabel={it.created_at
                          ? `收藏于 ${dayjs(it.created_at).format('MM-DD HH:mm')}` : ''}
                        onAi={() => (it.ai ? setView({ ...it, full_name: it.repo }) : summarizeSearch(it.repo))} />
            ))}
            {!favItems.length && (
              <div className="trend-empty-wrap">
                <PageEmpty
                  description="还没有收藏。榜单或 AI 搜索结果里点星标收藏，这里随时回看"
                  minHeight={64}
                />
              </div>
            )}
          </section>
        </div>
      )}

      {isBoard && (
        showSkeleton ? (
          <TrendSkeleton />
        ) : (
          <div className="trend-body switch-enter" ref={bodyRef}>
            {/* 缺上一期榜单时后端会给一句 note：如实说明哪些字段算不出来，别默默少掉 */}
            {!!items.length && data?.note && (
              <div className="trend-note">{data.note}</div>
            )}
            <section className="trend-list">
              {items.map((it, i) => {
                const repo = it.full_name || '';
                const busyOne = aiRepo === repo;
                const hasDelta = typeof it.delta_stars === 'number';
                // 官方榜自带 gained（页面标注的「今日/本周/本月新增」），有就用它，
                // 没有再退回我们自己两次快照的差
                const gained = Number(it.gained || 0);
                const rank = Number(it.rank_change || 0);
                const streak = Number(it.streak_days || 0);
                const delta = (gained > 0 || hasDelta) ? (
                  <span className={`trend-delta${
                    gained > 0 || it.delta_stars > 0 ? ' up' : ' down'
                  }`}
                        title={gained > 0
                          ? `官方标注：${gained.toLocaleString()} stars ${it.gain_window || ''}`
                          : `与上一期相比 ${fmtDelta(it.delta_stars)} ★`}>
                    {gained > 0 ? `+${fmtStars(gained)}`
                      : (it.delta_stars === 0 ? '持平' : fmtDelta(it.delta_stars))}
                  </span>
                ) : null;
                return (
                  <RepoCard
                    key={repo || i} it={it} index={i + 1}
                    fav={favs.has(repo)} onToggleFav={toggleFav}
                    aiBusy={busyOne} onAi={() => toggleAi(it)}
                    delta={delta}
                    extraTags={(
                      <>
                        {it.new_entry ? <Tag className="trend-tag-new">新进榜</Tag> : null}
                        {rank > 0 ? (
                          <Tag className="trend-tag-up" title={`上一期第 ${i + 1 + rank} 位`}>
                            ↑{rank}
                          </Tag>
                        ) : null}
                        {rank < 0 ? (
                          <Tag className="trend-tag-down" title={`上一期第 ${i + 1 + rank} 位`}>
                            ↓{-rank}
                          </Tag>
                        ) : null}
                        {streak > 0 ? (
                          <Tag className="trend-topic" title={`连续 ${streak} 天都在榜`}>
                            连续 {streak} 天
                          </Tag>
                        ) : null}
                        {it.suspect ? (
                          <Tooltip title={`疑似刷星：${it.suspect}`}>
                            <Tag className="trend-tag-suspect">数据存疑</Tag>
                          </Tooltip>
                        ) : null}
                      </>
                    )}
                  />
                );
              })}
              {!items.length && !loading && (
                <div className="trend-empty-wrap">
                  <PageEmpty
                    description={data?.error || '榜单还没有数据'}
                    minHeight={64}
                  />
                  {isToday && data?.error && (
                    <div className="trend-empty-actions">
                      <Button onClick={refresh} loading={busy}>重试</Button>
                    </div>
                  )}
                </div>
              )}
            </section>
          </div>
        )
      )}

      {/* 解读弹窗卡片：生成成功与查看都从这里出 */}
      <Modal
        open={!!view}
        onCancel={() => setView(null)}
        width={680}
        title={view ? (
          <span className="trend-modal-title">
            <GithubOutlined />
            {view.full_name}
            <Tag className="trend-lang"><StarOutlined /> {fmtStars(view.stars || 0)}</Tag>
            {view.lang && <Tag className="trend-lang">{view.lang}</Tag>}
            {view.suspect ? (
              <Tooltip title={`疑似刷星：${view.suspect}`}>
                <Tag className="trend-tag-suspect">数据存疑</Tag>
              </Tooltip>
            ) : null}
          </span>
        ) : ''}
        footer={(
          <Space>
            {view?.url && (
              <Button href={view.url} target="_blank">在 GitHub 打开</Button>
            )}
            <Button onClick={copyAi}>复制解读</Button>
            <Button loading={aiRepo === view?.full_name}
                    onClick={() => {
                      const repo = view?.full_name;
                      const fromSearch = aiRes?.items?.some((x) => x.full_name === repo)
                        || favItems.some((x) => x.repo === repo);
                      if (fromSearch) summarizeSearch(repo, true);
                      else genAi(view, true);
                    }}>
              重新解读
            </Button>
            <Button type="primary" onClick={() => setView(null)}>关闭</Button>
          </Space>
        )}
      >
        <div className="trend-modal-body">
          <AiText text={view?.ai || ''} />
        </div>
      </Modal>

      {/* 全站统一返回顶部（ui.jsx）：监听列表容器滚动，绝对定位挂本页右下 */}
      <BackToTop containerRef={bodyRef} threshold={160} />
    </div>
  );
}
