import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { TrendSkeleton } from '../features/trending/TrendSkeleton.jsx';
import { usePagePending } from '../components/PagePreparation.jsx';
import {
  App as AntApp, Button, DatePicker, Dropdown, Input, Modal, Segmented, Select,
  Space, Tag, Tooltip,
} from 'antd';
import dayjs from 'dayjs';
import {
  BarsOutlined, BellOutlined, CheckSquareOutlined, CompassOutlined,
  CopyOutlined, DiffOutlined, DownloadOutlined, ExperimentOutlined,
  EyeInvisibleOutlined, FileTextOutlined, GithubOutlined, KeyOutlined,
  LinkOutlined, LoadingOutlined, PlusOutlined, ReloadOutlined, RobotOutlined, SearchOutlined,
  StarFilled, StarOutlined, StopOutlined, SyncOutlined, TagOutlined,
  UnorderedListOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import PageHead from '../components/PageHead.jsx';
import SegTabs from '../components/SegTabs.jsx';
import AiModelControl from '../components/AiModelControl.jsx';
import { BackToTop, FreshAt, PageEmpty } from '../lib/ui.jsx';
import { Sparkline } from '../features/trending/Sparkline.jsx';
import { createBoardRequests } from '../features/trending/boardRequests.js';
import RepoDetailDrawer from '../features/trending/RepoDetailDrawer.jsx';
import CompareModal from '../features/trending/CompareModal.jsx';
import PrefsModal from '../features/trending/PrefsModal.jsx';
import DigestModal from '../features/trending/DigestModal.jsx';
import GithubAuthDrawer from '../features/trending/GithubAuthDrawer.jsx';
import MyReposPanel from '../features/trending/MyReposPanel.jsx';
import AiSearchPanel from '../features/trending/AiSearchPanel.jsx';
import RadarPanel from '../features/trending/RadarPanel.jsx';
import CommunityBoardsPanel from '../features/trending/CommunityBoardsPanel.jsx';
import RepoEvalModal from '../features/trending/RepoEvalModal.jsx';
import {
  cloneCmd, FAV_STATUS_OPTIONS, favStatusMeta, fmtDelta, fmtStars,
  langColor, matchBlockedReason, matchSubKeywords,
} from '../features/trending/langColors.js';
import '../styles/trending.css';

let metaCache = null;

const AI_RECENT_KEY = 'vigil_trend_ai_q';
const AI_RECENT_MAX = 6;

function fmtRelativePush(dateStr) {
  if (!dateStr) return '';
  const d = dayjs(dateStr);
  if (!d.isValid()) return '';
  const days = dayjs().diff(d, 'day');
  if (days <= 0) return '今日活跃';
  if (days <= 7) return `${days}天前活跃`;
  if (days <= 30) return `${Math.max(1, Math.floor(days / 7))}周前活跃`;
  if (days <= 365) return `${Math.max(1, Math.floor(days / 30))}个月前活跃`;
  return `${d.format('YYYY-MM')} 推送`;
}

function resolveInitialTab(initialTab, initialRepo) {
  if (initialTab === 'my-repos' || initialRepo) return '__repos__';
  if (initialTab === 'radar') return '__radar__';
  if (initialTab === 'community') return '__community__';
  if (initialTab === 'ai') return '__ai__';
  if (initialTab === 'favs') return '__favs__';
  return 'board';
}

export default function TrendingPage({ initialTab = null, initialRepo = null, initialRepoSection = null, go }) {
  const { message } = AntApp.useApp();
  const today = useMemo(() => dayjs().format('YYYY-MM-DD'), []);

  // 我的仓库 / 社区热榜 / 寻宝雷达各自独立加载，和榜单、收藏的数据分开。
  const [mainTab, setMainTab] = useState(() => resolveInitialTab(initialTab, initialRepo));
  useEffect(() => {
    if (initialTab || initialRepo) setMainTab(resolveInitialTab(initialTab, initialRepo));
  }, [initialTab, initialRepo]);
  const [meta, setMeta] = useState(metaCache);
  const [scope, setScope] = useState('hot');
  const [lang, setLang] = useState('');
  const [date, setDate] = useState(today);
  const [data, setData] = useState(null);
  usePagePending(mainTab === 'board' && !data);
  const [boardKey, setBoardKey] = useState('');
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const boardRequests = useMemo(() => createBoardRequests(), []);

  // 视图与二次筛选状态
  const [viewMode, setViewMode] = useState(() => localStorage.getItem('vigil_trend_view') || 'card');
  const [transMode, setTransMode] = useState('orig'); // orig | both | zh
  const [transMap, setTransMap] = useState({});
  const [translating, setTranslating] = useState(false);
  const [filterText, setFilterText] = useState('');
  const [sortBy, setSortBy] = useState('default'); // default | gained | stars | created
  const [onlyNew, setOnlyNew] = useState(false);
  const [onlyUnread, setOnlyUnread] = useState(false);
  const [hideSuspect, setHideSuspect] = useState(false);
  const [hideFav, setHideFav] = useState(false);
  const [showBlocked, setShowBlocked] = useState(false);
  const [showStaleBoard, setShowStaleBoard] = useState(false);

  // 用户状态：收藏 / 已读 / 账号 Star / 屏蔽与订阅偏好
  const [favItems, setFavItems] = useState([]);
  const [favs, setFavs] = useState(() => new Set());
  const [readSet, setReadSet] = useState(() => new Set());
  const readSetRef = useRef(readSet);
  readSetRef.current = readSet;
  const [starredSet, setStarredSet] = useState(() => new Set());
  const [prefs, setPrefs] = useState(null);

  // 收藏夹筛选、排序与备注编辑弹窗
  const [favStatusFilter, setFavStatusFilter] = useState('all');
  const [favTagFilter, setFavTagFilter] = useState('');
  const [favLangFilter, setFavLangFilter] = useState('');
  const [favSortBy, setFavSortBy] = useState('created'); // created | pushed | stars | name
  const [hideStaleFavs, setHideStaleFavs] = useState(true);
  const [favSearch, setFavSearch] = useState('');
  const [checkingReleases, setCheckingReleases] = useState(false);
  const [syncingStars, setSyncingStars] = useState(false);
  const [editingFav, setEditingFav] = useState(null);
  const [favTagsDraft, setFavTagsDraft] = useState('');
  const [favNoteDraft, setFavNoteDraft] = useState('');
  const [favStatusDraft, setFavStatusDraft] = useState('');

  // AI 找项目
  const [aiQuery, setAiQuery] = useState('');
  const [aiMode, setAiMode] = useState('balanced');
  const [aiRerank, setAiRerank] = useState(true);
  const [aiExclArchived, setAiExclArchived] = useState(true);
  const [aiExclAwesome, setAiExclAwesome] = useState(true);
  const [aiExclStarred, setAiExclStarred] = useState(false);
  const [aiExclStale, setAiExclStale] = useState(true);
  const [aiLimit, setAiLimit] = useState(20);
  const [aiRes, setAiRes] = useState(null);
  const [aiSearching, setAiSearching] = useState(false);
  const [recent, setRecent] = useState(() => {
    try {
      const arr = JSON.parse(localStorage.getItem(AI_RECENT_KEY) || '[]');
      return Array.isArray(arr) ? arr.slice(0, AI_RECENT_MAX) : [];
    } catch { return []; }
  });

  // 抽屉与弹窗
  const [drawerRepo, setDrawerRepo] = useState('');
  const [drawerExtraItem, setDrawerExtraItem] = useState(null);
  const [evalTarget, setEvalTarget] = useState(null);
  const [compareRepos, setCompareRepos] = useState([]);
  const [compareOpen, setCompareOpen] = useState(false);
  const [prefsOpen, setPrefsOpen] = useState(false);
  const [digestOpen, setDigestOpen] = useState(false);
  const [authOpen, setAuthOpen] = useState(false);
  const [authRevision, setAuthRevision] = useState(0);

  const bodyRef = useRef(null);
  const isToday = date === today;
  const activeBoardKey = `${scope}|${lang}|${date}`;
  const isBoardLoading = loading || boardKey !== activeBoardKey;
  const scopeMeta = useMemo(
    () => (meta?.scopes || []).find((s) => s.value === scope),
    [meta, scope],
  );

  // 后端「今天还没抓到就先回上一期快照、后台刷新」：拿到 refreshing 就静默再拉，
  // 直到新榜落地。两次拉取间隔 5 秒，最多追 2 分钟，之后交给用户手动刷新。
  useEffect(() => boardRequests.cancel, [boardRequests]);

  const loadBoard = useCallback(async (opts = {}) => {
    const sc = opts.scope ?? scope;
    const lg = opts.lang ?? lang;
    const dt = opts.date ?? date;
    const force = Boolean(opts.refresh);
    const silent = Boolean(opts.silent);
    const request = boardRequests.begin(silent);
    if (force) setBusy(true);
    else if (!silent) setLoading(true);
    try {
      const qs = new URLSearchParams({ scope: sc, date: dt });
      if (lg) qs.set('lang', lg);
      if (force) qs.set('refresh', '1');
      const res = await api('GET', `/api/trending?${qs.toString()}`);
      if (!request.current()) return;
      const polling = res.refreshing && !force && request.repoll(
        () => loadBoard({ scope: sc, lang: lg, date: dt, silent: true }),
      );
      setData(res.refreshing && !polling ? { ...res, refreshing: false } : res);
      setBoardKey(`${sc}|${lg}|${dt}`);
      if (res.scopes && res.langs) {
        metaCache = { scopes: res.scopes, langs: res.langs };
        setMeta(metaCache);
      }
      if (Array.isArray(res.read_repos)) setReadSet(new Set(res.read_repos));
      if (Array.isArray(res.starred_repos)) setStarredSet(new Set(res.starred_repos));
      if (res.prefs) setPrefs(res.prefs);
      if (force && res.ok && !res.stale_error) message.success('榜单已刷新');
    } catch (e) {
      if (!request.current()) return;
      if (!force && !silent) {
        setData({ items: [], error: e.message || '加载热榜失败' });
        setBoardKey(`${sc}|${lg}|${dt}`);
      } else {
        setData((prev) => (prev?.refreshing ? { ...prev, refreshing: false } : prev));
      }
      message.error(e.message || '加载热榜失败');
    } finally {
      if (request.current()) {
        setLoading(false);
        setBusy(false);
      }
    }
  }, [scope, lang, date, message, boardRequests]);

  const loadFavs = useCallback(async () => {
    try {
      const res = await api('GET', '/api/trending/favs');
      setFavItems(res.items || []);
      setFavs(new Set(res.favs || []));
    } catch {
      // 忽略辅助加载失败
    }
  }, []);

  useEffect(() => { loadFavs(); }, [loadFavs]);
  useEffect(() => {
    bodyRef.current?.scrollTo?.({ top: 0 });
    loadBoard();
  }, [loadBoard]);
  useEffect(() => {
    const onSyncDone = () => {
      loadFavs();
      loadBoard({ scope, lang, date, silent: true });
    };
    window.addEventListener('vigil-sync-done', onSyncDone);
    return () => window.removeEventListener('vigil-sync-done', onSyncDone);
  }, [loadFavs, loadBoard, scope, lang, date]);

  // 翻译逻辑：切到 both / zh 时自动批量翻译当前可见列表中未缓存的描述
  const translateItems = useCallback(async (itemsList) => {
    const pending = (itemsList || []).filter((it) => {
      const r = it.full_name || it.repo;
      return r && it.desc && !transMap[r];
    }).map((it) => ({ repo: it.full_name || it.repo, desc: it.desc }));
    if (!pending.length) return;
    setTranslating(true);
    try {
      const res = await api('POST', '/api/trending/translate', { items: pending });
      if (res.ok && res.translations) {
        setTransMap((prev) => ({ ...prev, ...res.translations }));
        if (res.warning) message.warning(res.warning);
      } else if (res.error) {
        message.error(`翻译失败：${res.error}`);
      }
    } catch (e) {
      message.error(e.message || '翻译请求失败');
    } finally {
      setTranslating(false);
    }
  }, [transMap, message]);

  const changeTransMode = (mode) => {
    setTransMode(mode);
    if (mode !== 'orig') {
      const activeList = mainTab === '__ai__'
        ? (aiRes?.items || [])
        : mainTab === '__favs__'
          ? favItems
          : (data?.items || []);
      translateItems(activeList);
    }
  };

  useEffect(() => {
    if (transMode === 'orig') return;
    const activeList = mainTab === '__ai__'
      ? (aiRes?.items || [])
      : mainTab === '__favs__'
        ? favItems
        : (data?.items || []);
    if (activeList.length) translateItems(activeList);
  }, [data?.items, mainTab, aiRes?.items]);

  // 切双视图记忆
  const changeViewMode = (mode) => {
    setViewMode(mode);
    try { localStorage.setItem('vigil_trend_view', mode); } catch { /* ignore */ }
  };

  // ---------- 筛选与排序 ----------
  const staleMonths = Number.isFinite(Number(prefs?.stale_months)) ? Number(prefs.stale_months) : 12;
  const staleCutoff = useMemo(
    () => (staleMonths > 0 ? dayjs().subtract(staleMonths, 'month').format('YYYY-MM-DD') : ''),
    [staleMonths],
  );
  const isItemStale = useCallback((it) => {
    if (!staleCutoff) return false;
    const actDate = String(it.pushed_at || it.release_at || it.updated_at || '').slice(0, 10);
    return Boolean(actDate && actDate.length === 10 && actDate < staleCutoff);
  }, [staleCutoff]);

  const rawBoardItems = data?.items || [];
  const { visibleItems, blockedCount, staleBoardCount } = useMemo(() => {
    const q = filterText.trim().toLowerCase();
    let blocked = 0;
    let staleCnt = 0;
    const list = [];
    rawBoardItems.forEach((it, idx) => {
      const repo = it.full_name || '';
      const bReason = matchBlockedReason(it, prefs);
      if (bReason) {
        blocked += 1;
        if (!showBlocked) return;
      }
      const stale = isItemStale(it);
      if (stale) {
        staleCnt += 1;
        if (!showStaleBoard) return;
      }
      if (onlyNew && !it.new_entry) return;
      if (onlyUnread && readSet.has(repo)) return;
      if (hideSuspect && it.suspect) return;
      if (hideFav && favs.has(repo)) return;
      if (q) {
        const hay = `${repo} ${it.desc || ''} ${transMap[repo] || ''} ${it.lang || ''} ${(it.topics || []).join(' ')}`.toLowerCase();
        if (!hay.includes(q)) return;
      }
      list.push({ ...it, _origRank: idx + 1, _blockedReason: bReason, _isStale: stale });
    });

    if (sortBy === 'gained') {
      list.sort((a, b) => (Number(b.gained || b.delta_stars || 0) - Number(a.gained || a.delta_stars || 0)));
    } else if (sortBy === 'stars') {
      list.sort((a, b) => Number(b.stars || 0) - Number(a.stars || 0));
    } else if (sortBy === 'pushed') {
      list.sort((a, b) => String(b.pushed_at || b.updated_at || b.created_at || '').localeCompare(String(a.pushed_at || a.updated_at || a.created_at || '')));
    } else if (sortBy === 'created') {
      list.sort((a, b) => String(b.created_at || '').localeCompare(String(a.created_at || '')));
    }
    return { visibleItems: list, blockedCount: blocked, staleBoardCount: staleCnt };
  }, [rawBoardItems, prefs, showBlocked, showStaleBoard, isItemStale, onlyNew, onlyUnread, hideSuspect, hideFav, filterText, transMap, sortBy, readSet, favs]);

  // 收藏夹全部标签、语言、排序与过时折叠
  const allFavTags = useMemo(() => {
    const s = new Set();
    favItems.forEach((f) => (f.tags || []).forEach((t) => s.add(t)));
    return Array.from(s).sort();
  }, [favItems]);

  const allFavLangs = useMemo(() => {
    const s = new Set();
    favItems.forEach((f) => { if (f.lang) s.add(f.lang); });
    return Array.from(s).sort();
  }, [favItems]);

  const { visibleFavs, staleFavCount } = useMemo(() => {
    const q = favSearch.trim().toLowerCase();
    let staleCnt = 0;
    const out = [];
    for (const f of favItems) {
      if (favStatusFilter !== 'all' && (f.status || '') !== favStatusFilter) continue;
      if (favTagFilter && !(f.tags || []).includes(favTagFilter)) continue;
      if (favLangFilter && (f.lang || '') !== favLangFilter) continue;
      if (q) {
        const hay = `${f.repo} ${f.desc || ''} ${f.note || ''} ${(f.tags || []).join(' ')} ${f.lang || ''}`.toLowerCase();
        if (!hay.includes(q)) continue;
      }
      const stale = isItemStale(f);
      if (stale) {
        staleCnt += 1;
        if (hideStaleFavs) continue;
      }
      out.push({ ...f, _isStale: stale });
    }
    if (favSortBy === 'pushed') {
      out.sort((a, b) => String(b.pushed_at || b.release_at || '').localeCompare(String(a.pushed_at || a.release_at || '')));
    } else if (favSortBy === 'stars') {
      out.sort((a, b) => Number(b.stars || 0) - Number(a.stars || 0));
    } else if (favSortBy === 'name') {
      out.sort((a, b) => String(a.repo || '').localeCompare(String(b.repo || '')));
    } else {
      out.sort((a, b) => Number(b.created_at || 0) - Number(a.created_at || 0));
    }
    return { visibleFavs: out, staleFavCount: staleCnt };
  }, [favItems, favStatusFilter, favTagFilter, favLangFilter, favSearch, favSortBy, hideStaleFavs, isItemStale]);

  const digestBoardItems = useMemo(
    () => visibleItems.map((it) => ({ ...it, desc_zh: transMap[it.full_name] || '' })),
    [visibleItems, transMap],
  );
  const digestFavItems = useMemo(
    () => favItems.map((it) => ({ ...it, desc_zh: transMap[it.repo] || '' })),
    [favItems, transMap],
  );

  // 抽屉上/下一个切换列表
  const activeNavList = mainTab === '__ai__'
    ? (aiRes?.items || []).map((x) => x.full_name)
    : mainTab === '__favs__'
      ? visibleFavs.map((x) => x.repo)
      : visibleItems.map((x) => x.full_name);
  const drawerIdx = drawerRepo ? activeNavList.indexOf(drawerRepo) : -1;
  const drawerInitialItem = useMemo(() => {
    if (!drawerRepo) return null;
    const pool = [
      ...(data?.items || []),
      ...(aiRes?.items || []),
      ...favItems,
    ];
    const found = pool.find((x) => (x.full_name || x.repo) === drawerRepo);
    if (found) return found;
    if (drawerExtraItem && (drawerExtraItem.full_name || drawerExtraItem.repo) === drawerRepo) {
      return drawerExtraItem;
    }
    return null;
  }, [drawerRepo, data?.items, aiRes?.items, favItems, drawerExtraItem]);

  const openRepoDetail = useCallback((repo, item = null) => {
    if (!repo) return;
    setDrawerExtraItem(item);
    setDrawerRepo(repo);
  }, []);

  const openEvalModal = useCallback((it) => {
    const repo = typeof it === 'string' ? it : (it?.full_name || it?.repo || '');
    if (!repo) return;
    setEvalTarget({ repo, meta: typeof it === 'object' ? it : null });
  }, []);

  // ---------- 操作动作 ----------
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
          pushed_at: it.pushed_at || it.updated_at || '',
        });
        message.success('已加入收藏');
      }
      await loadFavs();
    } catch (e) {
      message.error(e.message || '收藏操作失败');
    }
  };

  const markRead = useCallback(async (repo, read = true) => {
    if (!repo) return;
    const already = readSetRef.current.has(repo);
    if (read ? already : !already) return;
    setReadSet((prev) => {
      if (read ? prev.has(repo) : !prev.has(repo)) return prev;
      const next = new Set(prev);
      if (read) next.add(repo); else next.delete(repo);
      readSetRef.current = next;
      return next;
    });
    try {
      await api('POST', '/api/trending/read', { repo, read });
    } catch { /* ignore */ }
  }, []);

  const handleMarkedRead = useCallback((r) => markRead(r, true), [markRead]);

  const toggleCompare = (repo) => {
    setCompareRepos((prev) => {
      if (prev.includes(repo)) return prev.filter((x) => x !== repo);
      if (prev.length >= 4) {
        message.info('最多同时对比 4 个项目');
        return prev;
      }
      message.success(`已加入对比（${prev.length + 1}/4）`);
      return [...prev, repo];
    });
  };

  const blockRepo = async (repo) => {
    const cur = prefs?.blocked_repos || [];
    if (cur.includes(repo)) return;
    try {
      const res = await api('POST', '/api/trending/prefs', {
        blocked_repos: [...cur, repo],
      });
      setPrefs(res.prefs);
      message.success(`已屏蔽 ${repo}（可在「订阅与屏蔽」中撤销）`);
    } catch (e) {
      message.error(e.message || '屏蔽失败');
    }
  };

  const copyText = async (txt, label) => {
    try {
      await navigator.clipboard.writeText(txt);
      message.success(label);
    } catch {
      message.error('复制失败');
    }
  };

  const sendToTodo = async (it) => {
    const repo = it.full_name || it.repo;
    try {
      await api('POST', '/api/trending/to-todo', {
        repo,
        desc: transMap[repo] || it.desc || '',
        url: it.url || `https://github.com/${repo}`,
        lang: it.lang || '',
      });
      message.success(`已加入待办：试用 ${repo}`);
    } catch (e) {
      message.error(e.message || '加入待办失败');
    }
  };

  const sendToNote = async (it) => {
    const repo = it.full_name || it.repo;
    try {
      await api('POST', '/api/trending/to-note', {
        repo,
        desc: transMap[repo] || it.desc || '',
        url: it.url || `https://github.com/${repo}`,
        stars: it.stars || 0,
        lang: it.lang || '',
        ai: it.ai || '',
        note: it.note || '',
        readme: it.readme || '',
      });
      message.success(`已存为笔记「调研：${repo}」（GitHub 分组）`);
    } catch (e) {
      message.error(e.message || '保存笔记失败');
    }
  };

  const openEditFav = (fav) => {
    setEditingFav(fav);
    setFavTagsDraft((fav.tags || []).join(', '));
    setFavNoteDraft(fav.note || '');
    setFavStatusDraft(fav.status || '');
  };

  const saveFavMeta = async () => {
    if (!editingFav) return;
    const tags = favTagsDraft.split(/[,，;\s]+/).map((x) => x.trim()).filter(Boolean);
    try {
      const res = await api('POST', '/api/trending/fav/meta', {
        repo: editingFav.repo,
        tags,
        note: favNoteDraft,
        status: favStatusDraft,
      });
      setFavItems(res.items || []);
      setEditingFav(null);
      message.success('收藏备注与标签已保存');
    } catch (e) {
      message.error(e.message || '保存失败');
    }
  };

  const checkReleases = async () => {
    setCheckingReleases(true);
    try {
      const res = await api('POST', '/api/trending/fav/check-releases');
      if (res.items) setFavItems(res.items);
      if (res.ok) message.success(`巡检完成：检测 ${res.checked} 个，发现 ${res.updated} 个新版本`);
      else message.warning(res.error || '部分检查未完成');
    } catch (e) {
      message.error(e.message || '检查 Release 失败');
    } finally {
      setCheckingReleases(false);
    }
  };

  const syncStars = async (importToFavs = false) => {
    setSyncingStars(true);
    try {
      const res = await api('POST', '/api/trending/github-stars/sync', { import_to_favs: importToFavs });
      if (!res.ok) {
        message.warning(res.error || '同步 Star 失败');
      } else {
        setStarredSet(new Set(res.starred_repos || []));
        if (importToFavs) {
          await loadFavs();
          message.success(`已同步 ${res.count} 个 Star，新导入 ${res.imported} 个到收藏夹`);
        } else {
          message.success(`已同步账号 ${res.count} 个已 Star 项目`);
        }
      }
    } catch (e) {
      message.error(e.message || '同步失败');
    } finally {
      setSyncingStars(false);
    }
  };

  const handleAiSaved = useCallback((repo, text) => {
    setData((prev) => {
      if (!prev?.items) return prev;
      return {
        ...prev,
        items: prev.items.map((x) => (x.full_name === repo ? { ...x, ai: text } : x)),
      };
    });
    setFavItems((prev) => prev.map((x) => (x.repo === repo ? { ...x, ai: text } : x)));
  }, []);

  // AI 找项目
  const rememberQuery = (q) => {
    const next = [q, ...recent.filter((x) => x !== q)].slice(0, AI_RECENT_MAX);
    setRecent(next);
    try { localStorage.setItem(AI_RECENT_KEY, JSON.stringify(next)); } catch { /* ignore */ }
  };

  const runAiSearch = async (arg, opts = {}) => {
    const q = (typeof arg === 'string' ? arg : aiQuery).trim();
    const overrides = opts.overrides || null;
    if (!q && !overrides?.q) {
      message.info('先描述一下想找什么，比如「自托管网盘」');
      return;
    }
    const nextMode = opts.mode ?? aiMode;
    const nextRerank = opts.rerank ?? aiRerank;
    const nextArchived = opts.excludeArchived ?? aiExclArchived;
    const nextAwesome = opts.excludeAwesome ?? aiExclAwesome;
    const nextStarred = opts.excludeStarred ?? aiExclStarred;
    const nextStale = opts.excludeStale ?? aiExclStale;
    const nextLimit = opts.limit ?? aiLimit;

    if (q && q !== aiQuery) setAiQuery(q);
    if (nextMode !== aiMode) setAiMode(nextMode);
    if (q && !overrides) rememberQuery(q);

    setAiSearching(true);
    setAiRes(null);
    try {
      const payload = {
        q,
        limit: nextLimit,
        mode: nextMode,
        rerank: nextRerank,
        exclude_archived: nextArchived,
        exclude_awesome: nextAwesome,
        exclude_starred: nextStarred,
        max_stale_months: nextStale ? staleMonths : 0,
      };
      if (overrides) payload.overrides = overrides;
      const d = await api('POST', '/api/trending/ai-search', payload);
      setAiRes(d);
      if (d.llm === 'no_key') {
        message.info('还没配置 AI，本次按原文关键词直搜');
      } else if (d.ok && d.items?.length) {
        const engineTag = d.engine === 'graphql' ? 'GraphQL 增强' : 'REST';
        const rerankTag = d.reranked ? ' · 已 AI 精排' : '';
        message.success(`命中 ${Number(d.total || d.items.length).toLocaleString()} 个项目，展示前 ${d.items.length} 个（${engineTag}${rerankTag}）`);
      } else if (d.ok && !(d.items || []).length) {
        message.info('当前条件下暂无命中，可尝试微调关键词或放宽筛选');
      }
    } catch (e) {
      setAiRes({ ok: false, items: [], error: e.message, plan: null });
      message.error(e.message || '搜索失败');
    }
    setAiSearching(false);
  };

  const findSimilarRepo = (it) => {
    const repo = it.full_name || it.repo || '';
    if (!repo) return;
    const descHint = it.desc ? `（${String(it.desc).slice(0, 48)}）` : '';
    const prompt = `类似 ${repo} 的开源替代项目${descHint}`;
    setMainTab('__ai__');
    runAiSearch(prompt, { mode: 'alternative' });
  };

  const renderDesc = (repo, origDesc) => {
    if (!origDesc) return null;
    const zh = transMap[repo];
    if (transMode === 'zh' && zh) return <span className="trend-desc">{zh}</span>;
    if (transMode === 'both' && zh && zh !== origDesc) {
      return (
        <span className="trend-desc-both">
          <span className="trend-desc-zh">{zh}</span>
          <span className="trend-desc-orig">{origDesc}</span>
        </span>
      );
    }
    return <span className="trend-desc">{origDesc}</span>;
  };

  const renderCard = (it, { showRank = false, isFavView = false, isAiView = false } = {}) => {
    const repo = it.full_name || it.repo || '';
    const isFav = favs.has(repo);
    const isRead = readSet.has(repo);
    const isStarred = starredSet.has(repo);
    const inCmp = compareRepos.includes(repo);
    const gained = Number(it.gained || 0);
    const hasDelta = typeof it.delta_stars === 'number';
    const rankChg = Number(it.rank_change || 0);
    const streak = Number(it.streak_days || 0);
    const subHits = matchSubKeywords(it, prefs);
    const statusInfo = isFavView ? favStatusMeta(it.status) : null;
    const pushLabel = isAiView ? fmtRelativePush(it.pushed_at || it.updated_at) : '';

    if (viewMode === 'compact' && !isFavView) {
      return (
        <div
          key={repo}
          className={`trend-crow${isRead ? ' is-read' : ''}${it._blockedReason ? ' is-blocked' : ''}`}
          onClick={() => setDrawerRepo(repo)}
        >
          <span className="trend-crow-rank">
            {showRank && (
              <b className={it._origRank <= 3 ? 'top' : ''}>{it._origRank}</b>
            )}
            {it.new_entry ? <em className="new">新</em>
              : rankChg > 0 ? <em className="up">↑{rankChg}</em>
                : rankChg < 0 ? <em className="down">↓{-rankChg}</em> : null}
          </span>
          <div className="trend-crow-main">
            <div className="trend-crow-name-row">
              <span className="trend-name">{repo}</span>
              {it.ai_tag && <Tag color={it.ai_fit === 'high' ? 'geekblue' : 'default'} className="trend-mini-tag">{it.ai_tag}</Tag>}
              {isStarred && <Tag color="gold" className="trend-mini-tag">已 Star</Tag>}
              {it.archived && <Tag color="default" className="trend-mini-tag">已归档</Tag>}
              {subHits.length > 0 && <Tag color="blue" className="trend-mini-tag">订阅:{subHits[0]}</Tag>}
              {it.suspect && <Tooltip title={`疑似刷星：${it.suspect}`}><Tag className="trend-tag-suspect">存疑</Tag></Tooltip>}
              {it._blockedReason && <Tag className="trend-mini-tag">{it._blockedReason}</Tag>}
            </div>
            <div className="trend-crow-desc">
              {it.ai_reason ? (
                <span className="trend-crow-reason">{it.ai_reason}</span>
              ) : transMode === 'both' && transMap[repo] && transMap[repo] !== it.desc ? (
                <span className="trend-crow-both">
                  <span className="trend-crow-zh">{transMap[repo]}</span>
                  <span className="trend-crow-orig">{it.desc || ''}</span>
                </span>
              ) : (
                (transMode === 'zh' && transMap[repo]) ? transMap[repo] : (it.desc || '暂无简介')
              )}
            </div>
          </div>
          <span className="trend-crow-lang">
            {it.lang && (
              <>
                <i className="trend-lang-dot" style={{ background: langColor(it.lang) }} />
                <span>{it.lang}</span>
              </>
            )}
          </span>
          <span className="trend-crow-spark">
            <Sparkline points={it.spark} width={62} height={18} />
          </span>
          <span className="trend-crow-stars">
            <StarOutlined /> {fmtStars(it.stars || 0)}
          </span>
          <span className="trend-crow-gain">
            {(gained > 0 || hasDelta) ? (
              <span className={`trend-delta${gained > 0 || it.delta_stars > 0 ? ' up' : ' down'}`}>
                {gained > 0 ? `+${fmtStars(gained)}` : fmtDelta(it.delta_stars)}
              </span>
            ) : '-'}
          </span>
          <span className="trend-crow-acts" onClick={(e) => e.stopPropagation()}>
            <Tooltip title="复制 git clone"><Button size="small" type="text" icon={<CopyOutlined />} onClick={() => copyText(cloneCmd(repo), '已复制 git clone')} /></Tooltip>
            <Tooltip title={inCmp ? '移出对比' : '加入趋势对比'}><Button size="small" type="text" style={inCmp ? { color: 'var(--primary)' } : undefined} icon={<DiffOutlined />} onClick={() => toggleCompare(repo)} /></Tooltip>
            <Tooltip title={isFav ? '取消收藏' : '收藏'}><Button size="small" type="text" style={isFav ? { color: '#faad14' } : undefined} icon={isFav ? <StarFilled /> : <StarOutlined />} onClick={() => toggleFav(it)} /></Tooltip>
            <Button size="small" className="trend-ai-btn" icon={<RobotOutlined />} onClick={() => setDrawerRepo(repo)}>解读</Button>
          </span>
        </div>
      );
    }

    return (
      <div
        key={repo}
        className={`trend-card card${isRead && !isFavView ? ' is-read' : ''}${it._blockedReason ? ' is-blocked' : ''}`}
      >
        <div className="trend-row">
          <div className="trend-item" onClick={() => setDrawerRepo(repo)} role="button" tabIndex={0}
            onKeyDown={(e) => { if (e.key === 'Enter') setDrawerRepo(repo); }}>
            {showRank && (
              <span className="trend-rank-col">
                <span className={`trend-rank${it._origRank <= 3 ? ' top' : ''}`}>{it._origRank}</span>
                {it.new_entry ? <span className="trend-rank-badge new">新</span>
                  : rankChg > 0 ? <span className="trend-rank-badge up">↑{rankChg}</span>
                    : rankChg < 0 ? <span className="trend-rank-badge down">↓{-rankChg}</span> : null}
              </span>
            )}
            <span className="trend-main">
              <span className="trend-name-line">
                <GithubOutlined className="trend-gh" />
                <span className="trend-name">{repo}</span>
                {it.ai_tag && (
                  <Tag color={it.ai_fit === 'high' ? 'geekblue' : 'processing'} className="trend-mini-tag">
                    {it.ai_tag}
                  </Tag>
                )}
                {isStarred && <Tag color="gold" className="trend-mini-tag">已 Star</Tag>}
                {it.archived && <Tag className="trend-mini-tag">已归档</Tag>}
                {subHits.length > 0 && <Tag color="blue" className="trend-mini-tag">订阅: {subHits[0]}</Tag>}
                {isFavView && statusInfo?.value && (
                  <Tag color={statusInfo.color} className="trend-mini-tag">{statusInfo.label}</Tag>
                )}
                {it.latest_release && (
                  <Tag color="cyan" className="trend-mini-tag"><TagOutlined /> {it.latest_release}</Tag>
                )}
                {it.hit_count > 1 && (
                  <Tooltip title={`多路检索交叉命中：${(it.hit_labels || []).join(' + ')}`}>
                    <Tag color="green" className="trend-mini-tag">{it.hit_count} 路命中</Tag>
                  </Tooltip>
                )}
                {it.suspect && (
                  <Tooltip title={`疑似刷星：${it.suspect}`}>
                    <Tag className="trend-tag-suspect">数据存疑</Tag>
                  </Tooltip>
                )}
                {it._blockedReason && <Tag className="trend-mini-tag">{it._blockedReason}</Tag>}
              </span>
              {it.ai_reason && (
                <div className="trend-ai-reason">
                  <RobotOutlined />
                  <span>{it.ai_reason}</span>
                </div>
              )}
              {renderDesc(repo, it.desc)}
              {isFavView && it.note && (
                <div className="trend-fav-note">备注：{it.note}</div>
              )}
              <span className="trend-meta">
                {it.lang && (
                  <span className="trend-lang-dot-wrap">
                    <i className="trend-lang-dot" style={{ background: langColor(it.lang) }} />
                    <span>{it.lang}</span>
                  </span>
                )}
                {it.license && <span className="trend-meta-chip">{it.license}</span>}
                {pushLabel && <span className="trend-meta-chip">{pushLabel}</span>}
                {isFavView && (it.tags || []).map((t) => (
                  <Tag key={t} color="processing" className="trend-mini-tag">{t}</Tag>
                ))}
                {(it.topics || []).slice(0, 4).map((t) => (
                  <Tag key={t} className="trend-topic">{t}</Tag>
                ))}
                {streak > 1 && <span className="trend-created">连续 {streak} 天</span>}
                {isFavView && it.created_at
                  ? <span className="trend-created">收藏于 {dayjs(it.created_at).format('MM-DD')}</span>
                  : (it.created_at && <span className="trend-created">{it.created_at} 创建</span>)}
              </span>
            </span>
          </div>

          <div className="trend-side">
            <div className="trend-stats">
              <Sparkline points={it.spark} width={68} height={20} />
              <span className="trend-stars" title={`${Number(it.stars || 0).toLocaleString()} stars`}>
                <StarOutlined /> {fmtStars(it.stars || 0)}
              </span>
              {(gained > 0 || hasDelta) && (
                <span className={`trend-delta${gained > 0 || it.delta_stars > 0 ? ' up' : ' down'}`}
                  title={gained > 0 ? `官方标注：+${gained.toLocaleString()} ${it.gain_window || ''}` : `较上期 ${fmtDelta(it.delta_stars)}`}>
                  {gained > 0 ? `+${fmtStars(gained)}` : (it.delta_stars === 0 ? '持平' : fmtDelta(it.delta_stars))}
                </span>
              )}
            </div>
            <div className="trend-acts">
              <div className="trend-hover-acts">
                <Tooltip title="复制 git clone">
                  <Button size="small" type="text" icon={<CopyOutlined />}
                    onClick={() => copyText(cloneCmd(repo), '已复制 git clone')} />
                </Tooltip>
                <Tooltip title="在 GitHub 打开">
                  <Button size="small" type="text" icon={<LinkOutlined />}
                    href={it.url || `https://github.com/${repo}`} target="_blank" />
                </Tooltip>
                <Tooltip title="加入趋势对比">
                  <Button size="small" type="text"
                    style={inCmp ? { color: 'var(--primary)' } : undefined}
                    icon={<DiffOutlined />} onClick={() => toggleCompare(repo)} />
                </Tooltip>
                <Tooltip title="找类似 / 开源替代">
                  <Button size="small" type="text" icon={<CompassOutlined />} onClick={() => findSimilarRepo(it)} />
                </Tooltip>
                <Tooltip title="Agent 自动化评测">
                  <Button size="small" type="text" icon={<ExperimentOutlined />} onClick={() => openEvalModal(it)} />
                </Tooltip>
                <Tooltip title="加入待办试用">
                  <Button size="small" type="text" icon={<CheckSquareOutlined />} onClick={() => sendToTodo(it)} />
                </Tooltip>
                <Tooltip title="存为调研笔记">
                  <Button size="small" type="text" icon={<FileTextOutlined />} onClick={() => sendToNote(it)} />
                </Tooltip>
                {!isFavView && (
                  <Tooltip title="屏蔽此仓库">
                    <Button size="small" type="text" icon={<StopOutlined />} onClick={() => blockRepo(repo)} />
                  </Tooltip>
                )}
                {isFavView && (
                  <Tooltip title="编辑标签与备注">
                    <Button size="small" type="text" icon={<PlusOutlined />} onClick={() => openEditFav(it)} />
                  </Tooltip>
                )}
              </div>
              <Button
                size="small"
                className="trend-ai-btn"
                icon={<RobotOutlined />}
                onClick={() => setDrawerRepo(repo)}
              >
                {it.ai ? '查看解读' : '解读'}
              </Button>
              <Tooltip title={isFav ? '取消收藏' : '收藏'}>
                <Button
                  size="small"
                  type={isFav ? 'primary' : 'default'}
                  ghost={isFav}
                  icon={isFav ? <StarFilled /> : <StarOutlined />}
                  onClick={() => toggleFav(it)}
                />
              </Tooltip>
            </div>
          </div>
        </div>
      </div>
    );
  };

  const ruleBadgeCount = (prefs?.blocked_repos?.length || 0)
    + (prefs?.blocked_owners?.length || 0)
    + (prefs?.blocked_keywords?.length || 0)
    + (prefs?.sub_keywords?.length || 0);

  const managingRepos = mainTab === '__repos__';
  const showTransControl = mainTab === 'board' || mainTab === '__ai__' || mainTab === '__favs__';
  const subText = managingRepos
    ? '管理 GitHub 个人仓库'
    : mainTab === '__community__'
      ? 'Hacker News / Show HN / Hugging Face 热门榜单与 AI 口碑提炼'
      : mainTab === '__ai__'
        ? '自然语言检索 GitHub 项目'
        : mainTab === '__radar__'
          ? '定时按目标寻宝，新发现自动推送收件箱与桌面通知'
          : mainTab === '__favs__'
            ? `我的收藏 · ${favItems.length} 个项目`
            : `${scopeMeta?.sub || 'GitHub 热门项目'} · ${date}${lang ? ` · ${lang}` : ''}`;

  const moreSyncMenu = {
    items: [
      { key: 'sync', label: '同步账号已 Star 标记' },
      { key: 'import', label: '同步并导入我的收藏夹' },
    ],
    onClick: ({ key }) => syncStars(key === 'import'),
  };

  return (
    <div className="page-screen trend-page">
      <PageHead
        icon={<GithubOutlined />}
        title="GitHub 热榜"
        sub={subText}
        acts={managingRepos ? (
          <Button icon={<KeyOutlined />} onClick={() => setAuthOpen(true)}>授权设置</Button>
        ) : (
          <>
            <AiModelControl scene="github" />
            <Button
              icon={<KeyOutlined style={prefs?.has_token ? { color: 'var(--green)' } : undefined} />}
              onClick={() => setAuthOpen(true)}
            >
              {prefs?.has_token ? '已授权' : '授权'}
            </Button>
            <Button icon={<BellOutlined />} onClick={() => setPrefsOpen(true)}>
              订阅/屏蔽{ruleBadgeCount > 0 ? ` (${ruleBadgeCount})` : ''}
            </Button>
            <Button icon={<DownloadOutlined />} onClick={() => setDigestOpen(true)}>简报</Button>
            <Dropdown menu={moreSyncMenu} trigger={['click']}>
              <Button icon={<SyncOutlined spin={syncingStars} />}>Star 同步</Button>
            </Dropdown>
            <FreshAt time={mainTab === 'board' ? (data?.fetched_at || 0) : 0} />
            {mainTab === 'board' && (
              <Button type="primary" icon={<ReloadOutlined />} disabled={!isToday || isBoardLoading}
                loading={busy} onClick={() => loadBoard({ refresh: true })}>
                刷新
              </Button>
            )}
          </>
        )}
        tools={(
          <>
            <SegTabs
              items={[
                { value: 'board', label: '热门榜单' },
                { value: '__community__', label: '社区热榜' },
                { value: '__ai__', label: 'AI 找项目' },
                { value: '__radar__', label: '寻宝雷达' },
                { value: '__favs__', label: `我的收藏 (${favItems.length})` },
                { value: '__repos__', label: '我的仓库' },
              ]}
              value={mainTab}
              onChange={setMainTab}
              ariaLabel="主视图"
            />
            {!managingRepos && <Space size={8} wrap>
              {compareRepos.length > 0 && (
                <Button size="small" type="primary" ghost icon={<DiffOutlined />} onClick={() => setCompareOpen(true)}>
                  趋势对比 ({compareRepos.length})
                </Button>
              )}
              {showTransControl && (
                <Segmented
                  size="small"
                  value={transMode}
                  onChange={changeTransMode}
                  options={[
                    { value: 'orig', label: '原文' },
                    { value: 'both', label: translating ? '译中…' : '双语' },
                    { value: 'zh', label: '中文' },
                  ]}
                />
              )}
              {mainTab === 'board' && (
                <Segmented
                  size="small"
                  value={viewMode}
                  onChange={changeViewMode}
                  options={[
                    { value: 'card', icon: <UnorderedListOutlined />, label: '卡片' },
                    { value: 'compact', icon: <BarsOutlined />, label: '紧凑' },
                  ]}
                />
              )}
            </Space>}
          </>
        )}
      />

      {managingRepos && (
        <MyReposPanel
          onAuth={() => setAuthOpen(true)}
          authRevision={authRevision}
          initialRepo={initialRepo}
          initialRepoSection={initialRepoSection}
          go={go}
        />
      )}

      {/* 热门社区榜单（HN / Show HN / Hugging Face Papers & Spaces） */}
      {mainTab === '__community__' && (
        <CommunityBoardsPanel
          onOpenRepoDetail={(repo) => openRepoDetail(repo)}
          onNotify={(type, text) => {
            if (message[type]) message[type](text);
            else message.info(text);
          }}
        />
      )}

      {/* AI 定时寻宝雷达 */}
      {mainTab === '__radar__' && (
        <div className="trend-body switch-enter" ref={bodyRef}>
          <RadarPanel
            favs={favs}
            onToggleFav={toggleFav}
            onOpenDetail={openRepoDetail}
            onCreateTodo={sendToTodo}
            onEval={openEvalModal}
            onRefreshFavs={loadFavs}
          />
        </div>
      )}

      {/* 榜单独立筛选条（告别拥挤折行） */}
      {mainTab === 'board' && (
        <div className={`trend-toolbar card${(isBoardLoading || busy) ? ' is-loading' : ''}`}>
          <div className="trend-toolbar-row">
            {meta ? (
              <SegTabs
                items={meta.scopes || []}
                value={scope}
                onChange={setScope}
                ariaLabel="榜单口径"
              />
            ) : (
              <div className="trend-tabs-skel" aria-hidden="true"><i /><i /><i /></div>
            )}
            {(isBoardLoading || busy) && (
              <span className="trend-loading-pill" role="status" aria-live="polite">
                <LoadingOutlined />
                <span>{busy ? '正在刷新榜单…' : `正在加载${scopeMeta?.label || '榜单'}…`}</span>
              </span>
            )}
            {/* 今天的新榜还在后台抓：先把上一期摆出来看，标一句免得当成今天的数据 */}
            {!isBoardLoading && !busy && data?.stale && (
              <span className="trend-loading-pill is-stale" role="status" aria-live="polite">
                {data.refreshing && <SyncOutlined spin />}
                <span>{data.refreshing ? '正在更新，先看' : '未获取新榜，当前显示'} {(data.stale_date || '').slice(5)} 的榜</span>
              </span>
            )}
            <Space size={8} wrap style={{ marginLeft: 'auto' }}>
              <Select
                size="small"
                className="trend-lang-select"
                value={lang}
                onChange={setLang}
                options={(meta?.langs || []).map((l) => ({
                  value: l.value,
                  label: l.value ? (
                    <span className="trend-lang-dot-wrap">
                      <i className="trend-lang-dot" style={{ background: langColor(l.value) }} />
                      <span>{l.label}</span>
                    </span>
                  ) : l.label,
                }))}
              />
              <DatePicker
                size="small"
                className="trend-date"
                value={dayjs(date)}
                allowClear={false}
                format="YYYY-MM-DD"
                disabledDate={(d) => !!(d && d.isAfter(dayjs(), 'day'))}
                onChange={(v) => { if (v) setDate(v.format('YYYY-MM-DD')); }}
              />
              {!isToday && (
                <Button size="small" onClick={() => setDate(today)}>回到今天</Button>
              )}
            </Space>
          </div>
          <div className="trend-toolbar-row sub">
            <Input
              size="small"
              allowClear
              prefix={<SearchOutlined style={{ color: 'var(--text3)' }} />}
              placeholder="筛仓库名 / 简介 / 主题…"
              value={filterText}
              onChange={(e) => setFilterText(e.target.value)}
              style={{ width: 220 }}
            />
            <Select
              size="small"
              value={sortBy}
              onChange={setSortBy}
              style={{ width: 122 }}
              options={[
                { value: 'default', label: '默认排名' },
                { value: 'gained', label: '新增星标 ↓' },
                { value: 'stars', label: '总星标 ↓' },
                { value: 'pushed', label: '最近活跃 ↓' },
                { value: 'created', label: '最新创建' },
              ]}
            />
            <div className="trend-filter-chips">
              <button type="button" className={`trend-fchip${onlyNew ? ' active' : ''}`} onClick={() => setOnlyNew((v) => !v)}>仅新进榜</button>
              <button type="button" className={`trend-fchip${onlyUnread ? ' active' : ''}`} onClick={() => setOnlyUnread((v) => !v)}>仅未读</button>
              <button type="button" className={`trend-fchip${hideSuspect ? ' active' : ''}`} onClick={() => setHideSuspect((v) => !v)}>隐藏存疑</button>
              <button type="button" className={`trend-fchip${hideFav ? ' active' : ''}`} onClick={() => setHideFav((v) => !v)}>隐藏已收藏</button>
            </div>
            {staleBoardCount > 0 && (
              <button type="button" className="trend-blocked-toggle" onClick={() => setShowStaleBoard((v) => !v)}>
                <EyeInvisibleOutlined />
                <span>{showStaleBoard ? `折叠过时 (${staleBoardCount})` : `已折叠超 ${staleMonths} 月未更 ${staleBoardCount} 条`}</span>
              </button>
            )}
            {blockedCount > 0 && (
              <button type="button" className="trend-blocked-toggle" onClick={() => setShowBlocked((v) => !v)}>
                <EyeInvisibleOutlined />
                <span>{showBlocked ? `隐藏已屏蔽 (${blockedCount})` : `已屏蔽折叠 ${blockedCount} 条`}</span>
              </button>
            )}
          </div>
        </div>
      )}

      {/* AI 找项目 */}
      {mainTab === '__ai__' && (
        <AiSearchPanel
          query={aiQuery}
          onQueryChange={setAiQuery}
          mode={aiMode}
          onModeChange={(nextMode) => {
            setAiMode(nextMode);
            if (aiQuery.trim() && aiRes) runAiSearch(aiQuery, { mode: nextMode });
          }}
          rerank={aiRerank}
          onToggleRerank={() => {
            const next = !aiRerank;
            setAiRerank(next);
            if (aiQuery.trim() && aiRes) runAiSearch(aiQuery, { rerank: next });
          }}
          excludeArchived={aiExclArchived}
          onToggleArchived={() => {
            const next = !aiExclArchived;
            setAiExclArchived(next);
            if (aiQuery.trim() && aiRes) runAiSearch(aiQuery, { excludeArchived: next });
          }}
          excludeAwesome={aiExclAwesome}
          onToggleAwesome={() => {
            const next = !aiExclAwesome;
            setAiExclAwesome(next);
            if (aiQuery.trim() && aiRes) runAiSearch(aiQuery, { excludeAwesome: next });
          }}
          excludeStarred={aiExclStarred}
          onToggleStarred={() => {
            const next = !aiExclStarred;
            setAiExclStarred(next);
            if (aiQuery.trim() && aiRes) runAiSearch(aiQuery, { excludeStarred: next });
          }}
          excludeStale={aiExclStale}
          onToggleStale={() => {
            const next = !aiExclStale;
            setAiExclStale(next);
            if (aiQuery.trim() && aiRes) runAiSearch(aiQuery, { excludeStale: next });
          }}
          staleMonths={staleMonths}
          starredCount={starredSet.size}
          limit={aiLimit}
          onLimitChange={(nextLim) => {
            setAiLimit(nextLim);
            if (aiQuery.trim() && aiRes) runAiSearch(aiQuery, { limit: nextLim });
          }}
          hasToken={Boolean(prefs?.has_token)}
          searching={aiSearching}
          res={aiRes}
          recent={recent}
          onClearRecent={() => {
            setRecent([]);
            try { localStorage.removeItem(AI_RECENT_KEY); } catch { /* ignore */ }
          }}
          onSearch={runAiSearch}
          onApplyOverrides={(overrides) => runAiSearch(aiQuery, { overrides })}
          bodyRef={bodyRef}
          viewMode={viewMode}
          skeleton={<TrendSkeleton compact={viewMode === 'compact'} />}
          renderCard={renderCard}
        />
      )}

      {/* 进阶收藏夹 */}
      {mainTab === '__favs__' && (
        <>
          <div className="trend-toolbar card">
            <div className="trend-toolbar-row">
              <Segmented
                size="small"
                value={favStatusFilter}
                onChange={setFavStatusFilter}
                options={[
                  { value: 'all', label: '全部状态' },
                  ...FAV_STATUS_OPTIONS.filter((x) => x.value).map((x) => ({ value: x.value, label: x.label })),
                ]}
              />
              <Input
                size="small"
                allowClear
                prefix={<SearchOutlined style={{ color: 'var(--text3)' }} />}
                placeholder="搜收藏仓库 / 备注 / 标签"
                value={favSearch}
                onChange={(e) => setFavSearch(e.target.value)}
                style={{ width: 210 }}
              />
              <Select
                size="small"
                value={favSortBy}
                onChange={setFavSortBy}
                style={{ width: 118 }}
                options={[
                  { value: 'created', label: '最近收藏' },
                  { value: 'pushed', label: '最近活跃 ↓' },
                  { value: 'stars', label: '总星标 ↓' },
                  { value: 'name', label: '名称 A-Z' },
                ]}
              />
              {allFavLangs.length > 0 && (
                <Select
                  size="small"
                  allowClear
                  placeholder="全部语言"
                  value={favLangFilter || undefined}
                  onChange={(v) => setFavLangFilter(v || '')}
                  style={{ width: 112 }}
                  options={allFavLangs.map((l) => ({ value: l, label: l }))}
                />
              )}
              <Space size={8} style={{ marginLeft: 'auto' }}>
                <Button size="small" icon={<TagOutlined />} loading={checkingReleases} onClick={checkReleases}>
                  检测 Release 更新
                </Button>
                <Button size="small" icon={<SyncOutlined />} loading={syncingStars} onClick={() => syncStars(true)}>
                  导入 GitHub Star
                </Button>
              </Space>
            </div>
            {(allFavTags.length > 0 || staleMonths > 0) && (
              <div className="trend-toolbar-row sub">
                {allFavTags.length > 0 && (
                  <div className="trend-filter-chips">
                    <button type="button" className={`trend-fchip${!favTagFilter ? ' active' : ''}`} onClick={() => setFavTagFilter('')}>全部标签</button>
                    {allFavTags.map((t) => (
                      <button key={t} type="button" className={`trend-fchip${favTagFilter === t ? ' active' : ''}`}
                        onClick={() => setFavTagFilter(favTagFilter === t ? '' : t)}>{t}</button>
                    ))}
                  </div>
                )}
                {staleMonths > 0 && (
                  <button
                    type="button"
                    className="trend-blocked-toggle"
                    style={{ marginLeft: 'auto' }}
                    onClick={() => setHideStaleFavs((v) => !v)}
                  >
                    <EyeInvisibleOutlined />
                    <span>
                      {hideStaleFavs
                        ? (staleFavCount > 0 ? `已隐藏超 ${staleMonths} 月未更 ${staleFavCount} 条（点击展开）` : `自动隐藏超 ${staleMonths} 月未更`)
                        : `已展开全部过时项目 (${staleFavCount})`}
                    </span>
                  </button>
                )}
              </div>
            )}
          </div>
          <div className="trend-body switch-enter" ref={bodyRef}>
            <section className="trend-list">
              {visibleFavs.map((it) => renderCard({ ...it, full_name: it.repo }, { isFavView: true }))}
              {!visibleFavs.length && (
                <div className="trend-empty-wrap">
                  <PageEmpty description={favItems.length ? '当前筛选下无收藏项目' : '还没有收藏。榜单或 AI 搜索结果里点星标收藏，这里随时回看与管理'} minHeight={64} />
                </div>
              )}
            </section>
          </div>
        </>
      )}

      {/* 热门榜单 */}
      {mainTab === 'board' && (
        isBoardLoading ? (
          <TrendSkeleton compact={viewMode === 'compact'} />
        ) : (
          <div
            key={boardKey}
            className={`trend-body switch-enter${busy ? ' is-refreshing' : ''}`}
            ref={bodyRef}
          >
            {!!rawBoardItems.length && data?.note && (
              <div className="trend-note">{data.note}</div>
            )}
            <section className={`trend-list${viewMode === 'compact' ? ' is-compact card' : ''}`}>
              {visibleItems.map((it) => renderCard(it, { showRank: true }))}
              {!visibleItems.length && (
                <div className="trend-empty-wrap">
                  <PageEmpty
                    description={rawBoardItems.length ? '当前筛选条件下没有匹配项目' : (data?.error || '榜单还没有数据')}
                    minHeight={64}
                  />
                  {rawBoardItems.length ? (
                    <div className="trend-empty-actions">
                      <Button onClick={() => {
                        setFilterText('');
                        setOnlyNew(false);
                        setOnlyUnread(false);
                        setHideSuspect(false);
                        setHideFav(false);
                        setShowBlocked(true);
                      }}>重置筛选条件</Button>
                    </div>
                  ) : (isToday && data?.error && (
                    <div className="trend-empty-actions">
                      <Button onClick={() => loadBoard({ refresh: true })} loading={busy}>重试</Button>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>
        )
      )}

      <BackToTop containerRef={bodyRef} threshold={160} />

      {/* 右侧详情预览抽屉（README + 流式 AI 解读与追问 + 星标曲线） */}
      <RepoDetailDrawer
        open={Boolean(drawerRepo)}
        repo={drawerRepo}
        initialItem={drawerInitialItem}
        scope={scope}
        lang={lang}
        date={date}
        isFav={favs.has(drawerRepo)}
        isStarred={starredSet.has(drawerRepo)}
        inCompare={compareRepos.includes(drawerRepo)}
        onClose={() => { setDrawerRepo(''); setDrawerExtraItem(null); }}
        hasPrev={drawerIdx > 0}
        hasNext={drawerIdx >= 0 && drawerIdx < activeNavList.length - 1}
        onPrev={() => { if (drawerIdx > 0) setDrawerRepo(activeNavList[drawerIdx - 1]); }}
        onNext={() => { if (drawerIdx >= 0 && drawerIdx < activeNavList.length - 1) setDrawerRepo(activeNavList[drawerIdx + 1]); }}
        onToggleFav={toggleFav}
        onStarSynced={(list) => { if (Array.isArray(list)) setStarredSet(new Set(list)); }}
        onToggleCompare={toggleCompare}
        onBlockRepo={(r) => { blockRepo(r); setDrawerRepo(''); }}
        onMarkedRead={handleMarkedRead}
        onAiSaved={handleAiSaved}
        onToNote={sendToNote}
        onToTodo={sendToTodo}
        onEval={openEvalModal}
      />

      {/* Agent 自动化项目评测与沙盒试用 */}
      <RepoEvalModal
        open={Boolean(evalTarget?.repo)}
        repo={evalTarget?.repo || ''}
        repoMeta={evalTarget?.meta || null}
        onClose={() => setEvalTarget(null)}
        onSavedNote={(uid) => {
          if (uid && go) {
            message.info({
              content: (
                <span>
                  评测报告已保存，
                  <button
                    type="button"
                    style={{
                      border: 0, background: 'none', padding: 0,
                      color: 'var(--primary)', cursor: 'pointer', textDecoration: 'underline',
                    }}
                    onClick={() => go(`#/notes/${uid}`)}
                  >
                    点击查看笔记
                  </button>
                </span>
              ),
              duration: 5,
            });
          }
        }}
      />

      {/* 多项目星标趋势对比 */}
      <CompareModal
        open={compareOpen}
        repos={compareRepos}
        onClose={() => setCompareOpen(false)}
        onRemove={(r) => setCompareRepos((prev) => prev.filter((x) => x !== r))}
      />

      {/* 订阅提醒与屏蔽规则 */}
      <PrefsModal
        open={prefsOpen}
        prefs={prefs}
        onClose={() => setPrefsOpen(false)}
        onSaved={(p) => setPrefs(p)}
      />

      {/* GitHub 授权与每日快照（复用设置面板） */}
      <GithubAuthDrawer
        open={authOpen}
        onClose={() => setAuthOpen(false)}
        onChanged={(patch) => {
          setPrefs((prev) => ({ ...(prev || {}), ...patch }));
          setAuthRevision((n) => n + 1);
        }}
      />

      {/* 简报导出与存笔记 */}
      <DigestModal
        open={digestOpen}
        boardItems={digestBoardItems}
        favItems={digestFavItems}
        scopeLabel={scopeMeta?.label}
        date={date}
        onClose={() => setDigestOpen(false)}
      />

      {/* 收藏备注与标签编辑弹窗 */}
      <Modal
        open={Boolean(editingFav)}
        onCancel={() => setEditingFav(null)}
        onOk={saveFavMeta}
        title={editingFav ? `管理收藏 · ${editingFav.repo}` : ''}
        okText="保存"
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div>
            <div style={{ fontSize: 12, color: 'var(--text3)', marginBottom: 4 }}>试用状态</div>
            <Segmented
              value={favStatusDraft}
              onChange={setFavStatusDraft}
              options={FAV_STATUS_OPTIONS.map((x) => ({ value: x.value, label: x.label }))}
            />
          </div>
          <div>
            <div style={{ fontSize: 12, color: 'var(--text3)', marginBottom: 4 }}>自定义标签（逗号或空格分隔）</div>
            <Input
              value={favTagsDraft}
              onChange={(e) => setFavTagsDraft(e.target.value)}
              placeholder="如：自托管, AI, 待试用"
            />
          </div>
          <div>
            <div style={{ fontSize: 12, color: 'var(--text3)', marginBottom: 4 }}>个人备注</div>
            <Input.TextArea
              rows={4}
              value={favNoteDraft}
              onChange={(e) => setFavNoteDraft(e.target.value)}
              placeholder="记录你的试用感受、部署地址或替代方案…"
            />
          </div>
        </div>
      </Modal>
    </div>
  );
}
