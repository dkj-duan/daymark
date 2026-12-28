import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Button, Checkbox, Drawer, Dropdown, Empty, Input,
  Segmented, Select, Tooltip,
} from 'antd';
import {
  CalendarOutlined, CheckOutlined, CheckSquareOutlined, ClearOutlined,
  CloseOutlined, DeleteOutlined, DownOutlined, FlagOutlined, FolderOutlined,
  PlusOutlined, ReloadOutlined, SortAscendingOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../lib/api.js';
import { emitDomainChange, onDomainChange } from '../lib/bus.js';
import { PageError, FreshAt, BackToTop } from '../lib/ui.jsx';
import SegTabs from '../components/SegTabs.jsx';
import SearchInput from '../components/SearchInput.jsx';
import PageHead from '../components/PageHead.jsx';
import { useInfiniteScroll, debounce } from '../hooks/index.js';
import {
  PAGE_SIZE, PRIORITY, SORT_OPTIONS, VIEW_KEYS,
  buildNoteMarkdownFromTodo, defaultDue, duePresets,
  parseQuickTodo, parseSubtasks, tomorrowDueFor,
} from '../features/todo/todoHelpers.js';
import TodoRow from '../features/todo/TodoRow.jsx';
import TodoModal from '../features/todo/TodoModal.jsx';
import TodoSidePanel from '../features/todo/TodoSidePanel.jsx';
import { saveEntityProjects } from '../components/ProjectTagPicker.jsx';

function useIsWide(query = '(min-width: 1080px)') {
  const [matches, setMatches] = useState(() => (
    typeof window !== 'undefined' && window.matchMedia
      ? window.matchMedia(query).matches : true));
  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return undefined;
    const m = window.matchMedia(query);
    const onChange = () => setMatches(m.matches);
    onChange();
    m.addEventListener?.('change', onChange);
    return () => m.removeEventListener?.('change', onChange);
  }, [query]);
  return matches;
}

function TodoListSkeleton() {
  return (
    <div className="td-skel-list" aria-label="正在加载待办列表">
      <div className="td-skel-head">
        <span className="td-skel-bar w-20" />
        <span className="td-skel-pill" />
      </div>
      {[0, 1, 2, 3, 4].map((i) => (
        <div key={i} className="td-skel-row">
          <span className="td-skel-check" />
          <div className="td-skel-body">
            <span className={`td-skel-bar ${i % 2 === 0 ? 'w-64' : 'w-48'}`} />
            <div className="td-skel-meta">
              <span className="td-skel-bar thin w-24" />
              <span className="td-skel-bar thin w-16" />
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

export default function TodoPage({ initialQ = '', openNew = false, focusId = '', go }) {
  const { message, modal } = AntApp.useApp();
  const isWide = useIsWide('(min-width: 1080px)');
  const [items, setItems] = useState(null);
  const [total, setTotal] = useState(0);
  const [counts, setCounts] = useState({ today: 0, overdue: 0, upcoming: 0, done: 0 });
  const [serverTags, setServerTags] = useState([]);
  const [freshAt, setFreshAt] = useState(null);
  const [loadError, setLoadError] = useState(false);

  const [qInput, setQInput] = useState(initialQ);
  const [q, setQ] = useState(initialQ);
  const [view, setView] = useState('all');
  const [priority, setPriority] = useState('');
  const [tag, setTag] = useState('');
  const [projectFilter, setProjectFilter] = useState('');
  const [projectMeta, setProjectMeta] = useState({ projects: [], map: {} });
  const [projectLinksRev, setProjectLinksRev] = useState(0);
  const [sort, setSort] = useState('smart');

  // 快速添加条状态：支持内联切换截止预设与优先级
  const [qaInput, setQaInput] = useState('');
  const [qaDueKey, setQaDueKey] = useState('default'); // 'default' | '1h' | 'today18' | 'tom9' | 'tom18' | 'mon9' | 'none'
  const [qaPriority, setQaPriority] = useState(1);

  const [busy, setBusy] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [activeKey, setActiveKey] = useState('');
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [detailId, setDetailId] = useState(null);
  const [linkedTodo, setLinkedTodo] = useState(null);
  const [expanded, setExpanded] = useState(() => new Set());
  const [removing, setRemoving] = useState(() => new Set());
  const [batchMode, setBatchMode] = useState(false);
  const [batchIds, setBatchIds] = useState(() => new Set());
  const [batchBusy, setBatchBusy] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const [recentDone, setRecentDone] = useState([]);
  const [week, setWeek] = useState(null);

  const pageRef = useRef(1);
  const reqRef = useRef(0);
  const listRef = useRef(null);

  const queryKey = `${view}|${q}|${priority}|${tag}|${sort}`;

  const debouncedQ = useRef(debounce((v) => setQ(v), 280)).current;
  useEffect(() => () => debouncedQ.cancel(), [debouncedQ]);
  useEffect(() => { debouncedQ(qInput.trim()); }, [qInput, debouncedQ]);
  useEffect(() => {
    if (initialQ) { setQInput(initialQ); setQ(initialQ); }
  }, [initialQ]);
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 60000);
    return () => clearInterval(t);
  }, []);

  const fetchPage = useCallback(async (page, { reset = false } = {}) => {
    const rid = ++reqRef.current;
    const reqKey = `${view}|${q}|${priority}|${tag}|${sort}`;
    const params = new URLSearchParams();
    params.set('page', String(page));
    params.set('page_size', String(PAGE_SIZE));
    params.set('view', view);
    if (q) params.set('q', q);
    if (priority !== '') params.set('priority', priority);
    if (tag) params.set('tag', tag);
    if (sort && sort !== 'smart') params.set('sort', sort);
    try {
      const d = await api('GET', `/api/todos?${params.toString()}`);
      if (rid !== reqRef.current) return;
      const list = d.items || [];
      setTotal(d.total || 0);
      setCounts(d.counts || { today: 0, overdue: 0, upcoming: 0, done: 0 });
      if (Array.isArray(d.tags)) setServerTags(d.tags);
      setItems((prev) => (reset || page === 1 ? list : [...(prev || []), ...list]));
      pageRef.current = page;
      setActiveKey(reqKey);
      setFreshAt(Date.now());
      setLoadError(false);
    } catch (e) {
      if (rid !== reqRef.current) return;
      if (page === 1) {
        setLoadError(true);
        message.error(e.message);
      }
    }
  }, [view, q, priority, tag, sort, message]);

  const load = useCallback(async () => {
    setBusy(true);
    await fetchPage(1, { reset: true });
    setBusy(false);
  }, [fetchPage]);

  const loadProjectLinks = useCallback(() => {
    api('GET', '/api/projects/links-map?kind=todo')
      .then((d) => setProjectMeta({ projects: d.projects || [], map: d.map || {} }))
      .catch(() => {});
  }, []);

  const unlinkTodoProject = useCallback(async (todoId, projectId) => {
    const key = String(todoId);
    const cur = projectMeta.map[key] || [];
    const next = cur.filter((pid) => Number(pid) !== Number(projectId));
    setProjectMeta((old) => ({
      ...old,
      map: { ...old.map, [key]: next },
    }));
    try {
      await saveEntityProjects('todo', todoId, next);
      setProjectLinksRev((n) => n + 1);
      message.success('已取消项目关联');
    } catch (e) {
      loadProjectLinks();
      message.error(e.message || '取消关联失败');
    }
  }, [projectMeta.map, loadProjectLinks, message]);

  useEffect(() => { load(); loadProjectLinks(); }, [load, loadProjectLinks]);
  useEffect(() => {
    // 切换视图时退出批量多选避免误操作跨视图条目
    setBatchIds(new Set());
  }, [view]);

  useEffect(() => {
    if (openNew) { setEditing(null); setModalOpen(true); }
  }, [openNew]);

  useEffect(() => {
    if (!focusId) return undefined;
    const controller = new AbortController();
    api('GET', `/api/todos/${focusId}`, undefined, { signal: controller.signal }).then(({ item }) => {
      if (controller.signal.aborted) return;
      setLinkedTodo(item);
      setDetailId(item.id);
    }).catch((error) => {
      if (!controller.signal.aborted) message.error(error.message);
    });
    return () => controller.abort();
  }, [focusId, message]);

  const loadMore = useCallback(async () => {
    if (loadingMore || pageRef.current * PAGE_SIZE >= total) return;
    setLoadingMore(true);
    await fetchPage(pageRef.current + 1);
    setLoadingMore(false);
  }, [fetchPage, loadingMore, total]);

  const loadRecentDone = useCallback(async () => {
    try {
      const d = await api('GET', '/api/todos?page=1&page_size=6&view=done');
      setRecentDone(d.items || []);
    } catch { /* 非关键 */ }
  }, []);

  const loadWeek = useCallback(async () => {
    try {
      const d = await api('GET', '/api/stats?range=week');
      setWeek({ series: d.series || [], summary: d.summary || {}, start: d.start_day, end: d.end_day });
    } catch { /* 非关键 */ }
  }, []);

  useEffect(() => { loadRecentDone(); loadWeek(); }, [loadRecentDone, loadWeek]);

  // 跨窗口同步（待办小窗 / 速记小窗 / 云同步完成时自动静默刷新主窗待办）
  useEffect(() => {
    const syncRefresh = () => {
      load();
      loadRecentDone();
      loadWeek();
    };
    const offBus = onDomainChange('todo', syncRefresh);
    window.addEventListener('vigil-sync-done', syncRefresh);
    return () => {
      offBus();
      window.removeEventListener('vigil-sync-done', syncRefresh);
    };
  }, [load, loadRecentDone, loadWeek]);

  const hasMore = useMemo(() => (items?.length || 0) < total, [items, total]);
  useInfiniteScroll(listRef, { onLoadMore: loadMore, hasMore, loading: loadingMore });

  const detail = useMemo(
    () => (detailId == null ? null
      : (items || []).find((x) => x.id === detailId)
        || (recentDone || []).find((x) => x.id === detailId)
        || (linkedTodo?.id === detailId ? linkedTodo : null)),
    [detailId, items, recentDone, linkedTodo],
  );
  useEffect(() => {
    if (detailId != null && !detail) setDetailId(null);
  }, [detailId, detail]);

  const allTagNames = useMemo(() => {
    const set = new Set(serverTags.map((t) => t.tag));
    (items || []).forEach((it) => String(it.tags || '').split(',')
      .forEach((t) => { if (t.trim()) set.add(t.trim()); }));
    return [...set];
  }, [serverTags, items]);

  const patchItem = useCallback((it, fields) => {
    setItems((prev) => (prev || []).map((x) => (x.id === it.id ? { ...x, ...fields } : x)));
    setRecentDone((prev) => (prev || []).map((x) => (x.id === it.id ? { ...x, ...fields } : x)));
    setLinkedTodo((current) => (current?.id === it.id ? { ...current, ...fields } : current));
  }, []);

  const refreshCounts = useCallback(async () => {
    try {
      const d = await api('GET', '/api/todos?page=1&page_size=1&view=all');
      if (d.counts) setCounts(d.counts);
      if (Array.isArray(d.tags)) setServerTags(d.tags);
    } catch { /* 非关键 */ }
  }, []);

  const toggleItem = useCallback(async (it, { silentUndo = false } = {}) => {
    const prevDone = Boolean(it.done);
    const optimisticDone = !prevDone;
    const showsDone = view === 'done';
    const optimisticLeave = optimisticDone !== showsDone && !it.repeat;

    // 0ms 即时乐观反馈（失败自动回滚）
    patchItem(it, { done: optimisticDone });
    if (optimisticLeave) {
      setRemoving((prev) => new Set(prev).add(it.id));
    }
    try {
      const d = await api('POST', `/api/todos/${it.id}/toggle`, {});
      const next = d.item;
      if (!next) return;
      const leave = next.done !== showsDone;
      window.dispatchEvent(new Event('vigil-badges-refresh'));
      emitDomainChange('todo', { id: it.id, action: 'toggle' });
      setTimeout(() => {
        setRemoving((prev) => {
          const n = new Set(prev);
          n.delete(it.id);
          return n;
        });
        if (leave) {
          setItems((prev) => (prev || []).filter((x) => x.id !== it.id));
          setTotal((t) => Math.max(0, t - 1));
          setLinkedTodo((current) => (current?.id === it.id ? next : current));
          if (detailId === it.id && next.done) setLinkedTodo(next);
        } else {
          patchItem(it, next);
        }
        refreshCounts();
        loadRecentDone();
        loadWeek();
      }, leave ? 220 : 0);

      if (!it.done && it.repeat) {
        message.success('已完成，该条已滚动到下一次');
      } else if (!it.done && next.done && !silentUndo) {
        const key = `todo-undo-${it.id}-${Date.now()}`;
        message.open({
          key,
          type: 'success',
          duration: 4.5,
          content: (
            <span className="td-undo-toast">
              已完成「{it.title.slice(0, 18)}{it.title.length > 18 ? '…' : ''}」
              <button
                type="button"
                className="td-undo-btn"
                onClick={async () => {
                  message.destroy(key);
                  try {
                    await api('POST', `/api/todos/${it.id}/toggle`, {});
                    window.dispatchEvent(new Event('vigil-badges-refresh'));
                    emitDomainChange('todo', { id: it.id, action: 'undo' });
                    load();
                    loadRecentDone();
                    loadWeek();
                    message.info('已撤销完成');
                  } catch (err) {
                    message.error(err.message || '撤销失败');
                  }
                }}
              >
                撤销
              </button>
            </span>
          ),
        });
      }
    } catch (e) {
      // 失败回滚乐观状态
      patchItem(it, { done: prevDone });
      setRemoving((prev) => {
        const n = new Set(prev);
        n.delete(it.id);
        return n;
      });
      message.error(e.message || '操作失败');
    }
  }, [view, detailId, patchItem, refreshCounts, loadRecentDone, loadWeek, load, message]);

  const quickUpdateItem = useCallback(async (it, fields) => {
    try {
      const d = await api('PUT', `/api/todos/${it.id}`, fields);
      patchItem(it, d.item || fields);
      if ('due_at' in fields || 'tags' in fields || 'priority' in fields) {
        refreshCounts();
      }
    } catch (e) {
      message.error(e.message || '保存失败');
    }
  }, [patchItem, refreshCounts, message]);

  const snoozeTomorrow = useCallback(async (it) => {
    const nextDue = tomorrowDueFor(it);
    const nextRemind = Math.max(Date.now(), nextDue.subtract(2, 'hour').valueOf());
    try {
      const d = await api('PUT', `/api/todos/${it.id}`, {
        due_at: nextDue.valueOf(),
        remind_at: nextRemind,
      });
      patchItem(it, d.item || { due_at: nextDue.valueOf(), remind_at: nextRemind });
      message.success(`已顺延至 ${nextDue.format('M月D日 HH:mm')}`);
      load();
    } catch (e) {
      message.error(e.message || '顺延失败');
    }
  }, [patchItem, load, message]);

  const pinItem = useCallback(async (it) => {
    try {
      await api('POST', `/api/todos/${it.id}/pin`, { pinned: !it.pinned });
      patchItem(it, { pinned: !it.pinned });
      load();
    } catch (e) {
      message.error(e.message || '操作失败');
    }
  }, [patchItem, load, message]);

  const deleteItem = useCallback(async (it) => {
    try {
      await api('DELETE', `/api/todos/${it.id}`);
      setItems((prev) => (prev || []).filter((x) => x.id !== it.id));
      setRecentDone((prev) => (prev || []).filter((x) => x.id !== it.id));
      setTotal((t) => Math.max(0, t - 1));
      setLinkedTodo((current) => (current?.id === it.id ? null : current));
      if (detailId === it.id) setDetailId(null);
      refreshCounts();
      loadRecentDone();
      loadWeek();
      message.success('已删除');
    } catch (e) {
      message.error(e.message || '删除失败');
    }
  }, [detailId, refreshCounts, loadRecentDone, loadWeek, message]);

  const endRepeatItem = useCallback(async (it) => {
    try {
      const d = await api('POST', `/api/todos/${it.id}/end-repeat`, {});
      if (d.item) {
        patchItem(it, d.item);
        message.success('已结束重复，该条标记为完成');
      }
      refreshCounts();
      loadRecentDone();
      load();
      if (detailId === it.id) setDetailId(null);
    } catch (e) {
      message.error(e.message || '操作失败');
    }
  }, [patchItem, refreshCounts, loadRecentDone, load, detailId, message]);

  const saveSubs = useCallback(async (it, subs) => {
    try {
      const d = await api('PUT', `/api/todos/${it.id}`, { subtasks: subs });
      patchItem(it, d.item || { subtasks: JSON.stringify(subs) });
    } catch (e) {
      message.error(e.message || '子任务保存失败');
    }
  }, [patchItem, message]);

  const onSubToggle = useCallback((it, sid) => {
    const subs = parseSubtasks(it).map((s) => (s.id === sid ? { ...s, done: !s.done } : s));
    saveSubs(it, subs);
  }, [saveSubs]);
  const onSubDelete = useCallback((it, sid) => {
    saveSubs(it, parseSubtasks(it).filter((s) => s.id !== sid));
  }, [saveSubs]);
  const onSubAdd = useCallback((it, title) => {
    saveSubs(it, [...parseSubtasks(it), { id: Date.now() + Math.random(), title, done: false }]);
  }, [saveSubs]);

  const submitModal = async (rawFields) => {
    const { project_ids: projIds, ...fields } = rawFields || {};
    try {
      let savedId = editing?.id;
      if (editing) {
        const d = await api('PUT', `/api/todos/${editing.id}`, fields);
        patchItem(editing, d.item || fields);
        message.success('已保存');
      } else {
        const d = await api('POST', '/api/todos', fields);
        savedId = d.item?.id;
        if (savedId && isWide) setDetailId(savedId);
        message.success('已创建');
      }
      if (savedId && Array.isArray(projIds)) {
        await saveEntityProjects('todo', savedId, projIds).catch(() => {});
        loadProjectLinks();
      }
      setModalOpen(false);
      setEditing(null);
      load();
    } catch (e) {
      message.error(e.message || '保存失败');
    }
  };

  /* ---------- 跨模块联动：待办 → 笔记 / 今日日报 ---------- */

  const todoToNote = useCallback(async (it) => {
    try {
      const res = await api('POST', '/api/notes', {
        title: it.title,
        body: buildNoteMarkdownFromTodo(it),
        tags: it.tags || '',
      });
      const uid = res?.note?.uid;
      if (uid) {
        message.open({
          type: 'success',
          duration: 4,
          content: (
            <span className="td-undo-toast">
              已转为笔记
              <button
                type="button"
                className="td-undo-btn"
                onClick={() => go?.(`#/notes/${uid}`)}
              >
                打开查看
              </button>
            </span>
          ),
        });
      }
    } catch (e) {
      message.error(`转笔记失败：${e.message}`);
    }
  }, [go, message]);

  const todoToDaily = useCallback(async (it) => {
    try {
      const tagArr = (it.tags || '').split(',').map((s) => s.trim()).filter(Boolean);
      await api('POST', '/api/report/entries', {
        day: dayjs().format('YYYY-MM-DD'),
        title: it.title,
        content: (it.notes || '').trim() || it.title,
        tags: tagArr,
      });
      message.success('已记入今日日报');
    } catch (e) {
      message.error(`写入日报失败：${e.message}`);
    }
  }, [message]);

  /* ---------- 批量整理操作 ---------- */

  const toggleBatchId = useCallback((id) => {
    setBatchIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
  }, []);

  const allVisibleIds = useMemo(() => (items || []).map((x) => x.id), [items]);
  const allSelected = allVisibleIds.length > 0 && allVisibleIds.every((id) => batchIds.has(id));

  const runBatch = async (label, fn) => {
    const ids = [...batchIds];
    if (!ids.length || batchBusy) return;
    setBatchBusy(true);
    try {
      await Promise.all(ids.map((id) => fn(id)));
      setBatchIds(new Set());
      setBatchMode(false);
      await load();
      loadRecentDone();
      loadWeek();
      message.success(`已${label} ${ids.length} 条待办`);
    } catch (e) {
      message.error(e.message || '批量操作失败');
    } finally {
      setBatchBusy(false);
    }
  };

  /* ---------- 快速添加（含内联截止预设 + 优先级 + #标签 / !高 语法） ---------- */

  const resolveQaDue = useCallback(() => {
    if (qaDueKey === 'none') return null;
    if (qaDueKey === 'default') return defaultDue();
    const hit = duePresets().find((p) => p.key === qaDueKey);
    return hit ? hit.v : defaultDue();
  }, [qaDueKey]);

  const qaDueLabel = useMemo(() => {
    if (qaDueKey === 'none') return '无日期';
    if (qaDueKey === 'default') return `截止 ${defaultDue().format('M/D HH:mm')}`;
    const hit = duePresets().find((p) => p.key === qaDueKey);
    return hit ? hit.label : `截止 ${defaultDue().format('M/D HH:mm')}`;
  }, [qaDueKey, now]);

  const quickAdd = async () => {
    const raw = qaInput.trim();
    if (!raw) return;
    const baseTags = tag ? [tag] : [];
    const parsed = parseQuickTodo(raw, qaPriority, baseTags);
    const due = resolveQaDue();
    try {
      await api('POST', '/api/todos', {
        title: parsed.title,
        priority: parsed.priority,
        tags: parsed.tags.join(','),
        due_at: due ? due.valueOf() : null,
        remind_at: due ? Math.max(Date.now(), due.subtract(2, 'hour').valueOf()) : null,
      });
      setQaInput('');
      message.success(due ? `已添加 · 截止 ${due.format('M月D日 HH:mm')}` : '已添加（无日期）');
      load();
      refreshCounts();
    } catch (e) {
      message.error(e.message || '添加失败');
    }
  };

  /* ---------- 视图与统计派生 ---------- */

  const viewItems = useMemo(() => VIEW_KEYS.map((v) => ({
    ...v,
    n: v.value === 'all' ? counts.today + counts.upcoming : counts[v.value] ?? 0,
    warn: v.value === 'today' && counts.overdue > 0,
  })), [counts]);

  const visibleItems = useMemo(() => {
    if (!items) return null;
    if (!projectFilter) return items;
    const pid = Number(projectFilter);
    return items.filter((t) => (projectMeta.map[String(t.id)] || []).includes(pid));
  }, [items, projectFilter, projectMeta.map]);

  const groups = useMemo(() => {
    if (!visibleItems) return [];
    if (view === 'done') return visibleItems.length ? [{ key: 'done', label: '已完成', items: visibleItems }] : [];
    if (sort === 'priority') {
      const out = [];
      for (const p of [2, 1, 0]) {
        const list = visibleItems.filter((t) => (t.priority ?? 1) === p);
        if (list.length) out.push({ key: `pri-${p}`, label: `${PRIORITY[p].label}优先级`, cls: p === 2 ? 'overdue' : '', items: list });
      }
      return out;
    }
    if (sort === 'created') {
      return visibleItems.length ? [{ key: 'created', label: '按创建时间', items: visibleItems }] : [];
    }
    const dayStart = dayjs().startOf('day').valueOf();
    const dayEnd = dayjs().add(1, 'day').startOf('day').valueOf();
    const out = [];
    const push = (key, label, cls, items2) => {
      if (items2.length) out.push({ key, label, cls, items: items2 });
    };
    if (view === 'upcoming') {
      push('upcoming', '即将到来 / 无日期', '', visibleItems);
      return out;
    }
    push('overdue', '已逾期', 'overdue', visibleItems.filter((t) => t.due_at && t.due_at < dayStart));
    push('today', '今天', 'today', visibleItems.filter(
      (t) => t.due_at && t.due_at >= dayStart && t.due_at < dayEnd));
    push('upcoming', '稍后 / 无日期', '', visibleItems.filter((t) => !t.due_at || t.due_at >= dayEnd));
    return out;
  }, [visibleItems, view, sort]);

  const todayKey = dayjs().format('YYYY-MM-DD');
  const todayDone = week?.series?.find((s) => s.day === todayKey)?.todos_done ?? 0;
  const weekMax = useMemo(
    () => Math.max(1, ...(week?.series || []).map((s) => s.todos_done)),
    [week],
  );
  const weekDone = week?.summary?.todos_done ?? 0;
  const overdueNow = week?.summary?.todos_overdue ?? counts.overdue;

  const clearDone = () => {
    modal.confirm({
      title: '清除全部已完成待办？',
      width: 440,
      content: `将删除 ${counts.done} 条已完成的待办，未完成的不受影响。`,
      okText: '清除',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: async () => {
        try {
          const d = await api('POST', '/api/todos/clear-done', {});
          message.success(`已清除 ${d.removed || 0} 条`);
          load();
          loadRecentDone();
          loadWeek();
        } catch (e) {
          message.error(e.message || '清除失败');
        }
      },
    });
  };

  const qaDueMenu = useMemo(() => ({
    selectedKeys: [qaDueKey],
    items: [
      { key: 'default', label: `默认（${defaultDue().format('M月D日 HH:mm')}）` },
      ...duePresets().map((p) => ({ key: p.key, label: p.label })),
      { type: 'divider' },
      { key: 'none', label: '无截止时间' },
    ],
    onClick: ({ key }) => setQaDueKey(key),
  }), [qaDueKey, now]);

  const cycleQaPriority = () => {
    setQaPriority((p) => (p === 1 ? 2 : p === 2 ? 0 : 1));
  };

  const showSkeleton = items === null || (busy && activeKey !== queryKey);
  const hasFilters = !!(q || priority !== '' || tag || projectFilter);

  if (items === null && loadError) return <PageError onRetry={load} />;

  const sidePanelProps = {
    item: detail,
    allTags: allTagNames,
    busy,
    counts,
    overdueNow,
    week,
    weekDone,
    weekMax,
    todayKey,
    tagStats: serverTags,
    activeTag: tag,
    recentDone,
    onClose: () => { setDetailId(null); setLinkedTodo(null); },
    onQuickUpdate: quickUpdateItem,
    onToggle: toggleItem,
    onEdit: (t) => { setEditing(t); setModalOpen(true); },
    onDelete: deleteItem,
    onPin: pinItem,
    onEndRepeat: endRepeatItem,
    onSubToggle,
    onSubAdd,
    onSubDelete,
    onOpenSource: async (uid) => {
      try { await api('GET', `/api/notes/${uid}`); go?.(`#/notes/${uid}`); }
      catch (e) { message.error(`无法打开来源笔记：${e.message}`); }
    },
    onToNote: todoToNote,
    onToDaily: todoToDaily,
    onOpenProject: (hash) => go?.(hash),
    onProjectsChanged: () => loadProjectLinks(),
    projectLinksRev,
    onSelectView: (v) => setView(v),
    onSelectTag: (t) => setTag(t),
    onSelectItem: (t) => { setLinkedTodo(t); setDetailId(t.id); },
    onRestoreDone: (t) => toggleItem(t, { silentUndo: true }),
  };

  return (
    <div className="page-screen todo-screen">
      <PageHead
        icon={<CheckSquareOutlined />}
        title="待办"
        sub="快速捕捉 · 到点提醒 · 专注每一天"
        stats={(
          <>
            <b>{counts.today + counts.upcoming}</b> 未完成
            {' · '}
            <b className={overdueNow ? 'hot' : ''}>{overdueNow}</b> 逾期
            {' · '}
            <b>{counts.done}</b> 累计完成
          </>
        )}
        acts={(
          <>
            <FreshAt time={freshAt} />
            <Button icon={<ReloadOutlined spin={busy} />} onClick={load} disabled={busy}>
              刷新
            </Button>
            <Button
              danger
              icon={<ClearOutlined />}
              disabled={!counts.done}
              onClick={clearDone}
            >
              清已完成
            </Button>
            <Button
              type="primary"
              icon={<PlusOutlined />}
              onClick={() => { setEditing(null); setModalOpen(true); }}
            >
              新建待办
            </Button>
          </>
        )}
      />

      <div className="td-workbench">
        <div className={`td-panel td-main-col${busy && activeKey === queryKey ? ' is-refreshing' : ''}`}>
          {/* 智能快速捕捉条：支持 #标签 / !高 / 内联时间预设与优先级 */}
          <div className="td-capture">
            <Input
              allowClear
              prefix={<PlusOutlined style={{ color: 'var(--primary)' }} />}
              placeholder="快速添加待办，支持 #标签 和 !高/!低，回车创建…"
              value={qaInput}
              maxLength={200}
              onChange={(e) => setQaInput(e.target.value)}
              onPressEnter={quickAdd}
            />
            <div className="td-capture-opts">
              <Dropdown trigger={['click']} menu={qaDueMenu}>
                <Tooltip title="选择快速添加的截止时间">
                  <button type="button" className={`td-cap-pill${qaDueKey === 'none' ? ' is-muted' : ''}`}>
                    <CalendarOutlined />
                    <span>{qaDueLabel}</span>
                    <DownOutlined className="td-cap-caret" />
                  </button>
                </Tooltip>
              </Dropdown>
              <Tooltip title="点击切换快速添加优先级（中 → 高 → 低）">
                <button
                  type="button"
                  className={`td-cap-pill pri-${PRIORITY[qaPriority].cls}`}
                  onClick={cycleQaPriority}
                >
                  <FlagOutlined />
                  <span>{PRIORITY[qaPriority].label}</span>
                </button>
              </Tooltip>
              <Button
                type="primary"
                size="small"
                className="td-cap-submit"
                disabled={!qaInput.trim()}
                onClick={quickAdd}
              >
                添加
              </Button>
            </div>
          </div>

          {/* 一级导航栏：干净下划线页签 + 搜索 + 批量（单行对齐不折行） */}
          <div className="td-nav-bar">
            <div className="td-view-tabs" role="tablist" aria-label="待办视图">
              {viewItems.map((v) => {
                const active = view === v.value;
                return (
                  <button
                    key={v.value}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    className={`td-vtab${active ? ' on' : ''}${v.warn ? ' warn' : ''}`}
                    onClick={() => setView(v.value)}
                  >
                    <span>{v.label}</span>
                    {v.n > 0 && <em>{v.n}</em>}
                  </button>
                );
              })}
            </div>
            <div className="td-nav-right">
              <SearchInput
                placeholder="搜索标题或备注…"
                value={qInput}
                onChange={(e) => setQInput(e.target.value)}
                style={{ width: 176, maxWidth: '100%' }}
              />
              <Tooltip title={batchMode ? '退出批量整理' : '批量整理待办'}>
                <Button
                  size="small"
                  type={batchMode ? 'primary' : 'default'}
                  ghost={batchMode}
                  icon={<CheckSquareOutlined />}
                  disabled={!items?.length && !batchMode}
                  onClick={() => {
                    setBatchMode((v) => !v);
                    setBatchIds(new Set());
                  }}
                >
                  批量
                </Button>
              </Tooltip>
            </div>
          </div>

          {/* 二级筛选条：左对齐语义筛选（优先级圆点 + 项目 + 标签）+ 右侧排序 */}
          <div className="td-filter-bar">
            <div className="td-pri-pills" role="group" aria-label="优先级筛选">
              {[
                { value: '', label: '全部优先级' },
                { value: '2', label: '高', dot: 'high' },
                { value: '1', label: '中', dot: 'mid' },
                { value: '0', label: '低', dot: 'low' },
              ].map((opt) => (
                <button
                  key={opt.value || 'all'}
                  type="button"
                  aria-pressed={String(priority) === opt.value}
                  className={`td-pri-pill${String(priority) === opt.value ? ' on' : ''}`}
                  onClick={() => setPriority(opt.value)}
                >
                  {opt.dot && <i className={`dot ${opt.dot}`} />}
                  <span>{opt.label}</span>
                </button>
              ))}
            </div>
            <span className="td-filter-sep" aria-hidden="true" />
            {projectMeta.projects.length > 0 && (
              <Select
                size="small"
                allowClear
                showSearch
                optionFilterProp="label"
                value={projectFilter || undefined}
                onChange={(v) => setProjectFilter(v || '')}
                placeholder="所属项目"
                style={{ width: 122 }}
                popupMatchSelectWidth={false}
                suffixIcon={<FolderOutlined style={{ fontSize: 11 }} />}
                options={projectMeta.projects.map((p) => ({ value: String(p.id), label: p.name }))}
              />
            )}
            <Select
              size="small"
              allowClear
              showSearch
              optionFilterProp="label"
              value={tag || undefined}
              onChange={(v) => setTag(v || '')}
              placeholder="标签"
              style={{ width: 112 }}
              popupMatchSelectWidth={false}
              options={allTagNames.map((t) => ({ value: t, label: `#${t}` }))}
            />
            {hasFilters && (
              <button
                type="button"
                className="td-filter-clear"
                onClick={() => { setQInput(''); setQ(''); setPriority(''); setTag(''); setProjectFilter(''); }}
              >
                <CloseOutlined /> 重置
              </button>
            )}
            {view !== 'done' && (
              <div className="td-filter-sort">
                <Select
                  size="small"
                  value={sort}
                  onChange={setSort}
                  style={{ width: 114 }}
                  popupMatchSelectWidth={false}
                  suffixIcon={<SortAscendingOutlined />}
                  options={SORT_OPTIONS}
                  aria-label="排序方式"
                />
              </div>
            )}
          </div>

          {batchMode && (
            <div className="td-batch-bar">
              <Checkbox
                checked={allSelected}
                indeterminate={batchIds.size > 0 && !allSelected}
                onChange={(e) => setBatchIds(e.target.checked ? new Set(allVisibleIds) : new Set())}
              >
                全选（已选 <b>{batchIds.size}</b> 项）
              </Checkbox>
              <div className="td-batch-acts">
                <Button
                  size="small"
                  type="primary"
                  icon={<CheckOutlined />}
                  disabled={!batchIds.size || batchBusy}
                  loading={batchBusy}
                  onClick={() => runBatch(view === 'done' ? '恢复' : '完成', (id) => api('POST', `/api/todos/${id}/toggle`, {}))}
                >
                  {view === 'done' ? '批量恢复' : '批量完成'}
                </Button>
                {view !== 'done' && (
                  <>
                    <Button
                      size="small"
                      icon={<CalendarOutlined />}
                      disabled={!batchIds.size || batchBusy}
                      onClick={() => {
                        const target = tomorrowDueFor(null);
                        const rem = Math.max(Date.now(), target.subtract(2, 'hour').valueOf());
                        runBatch('顺延到明天', (id) => api('PUT', `/api/todos/${id}`, {
                          due_at: target.valueOf(), remind_at: rem,
                        }));
                      }}
                    >
                      顺延明天
                    </Button>
                    <Dropdown
                      trigger={['click']}
                      disabled={!batchIds.size || batchBusy}
                      menu={{
                        items: [
                          { key: '2', label: '设为高优先级' },
                          { key: '1', label: '设为中优先级' },
                          { key: '0', label: '设为低优先级' },
                        ],
                        onClick: ({ key }) => runBatch('修改优先级', (id) => api('PUT', `/api/todos/${id}`, { priority: Number(key) })),
                      }}
                    >
                      <Button size="small" icon={<FlagOutlined />}>
                        改优先级 <DownOutlined />
                      </Button>
                    </Dropdown>
                  </>
                )}
                <Button
                  size="small"
                  danger
                  icon={<DeleteOutlined />}
                  disabled={!batchIds.size || batchBusy}
                  onClick={() => {
                    modal.confirm({
                      title: `删除选中的 ${batchIds.size} 条待办？`,
                      okText: '删除',
                      okButtonProps: { danger: true },
                      cancelText: '取消',
                      onOk: () => runBatch('删除', (id) => api('DELETE', `/api/todos/${id}`)),
                    });
                  }}
                >
                  删除
                </Button>
                <Button size="small" type="text" onClick={() => { setBatchMode(false); setBatchIds(new Set()); }}>
                  取消
                </Button>
              </div>
            </div>
          )}

          <div className="todo-list" ref={listRef}>
            {showSkeleton ? (
              <TodoListSkeleton />
            ) : groups.length === 0 ? (
              <div className="td-empty-wrap">
                <Empty
                  image={Empty.PRESENTED_IMAGE_SIMPLE}
                  description={hasFilters
                    ? '没有匹配的待办'
                    : view === 'done'
                      ? '还没有已完成的待办'
                      : '今天很清爽！在上方输入回车即可创建待办'}
                />
                {hasFilters && (
                  <Button size="small" onClick={() => { setQInput(''); setQ(''); setPriority(''); setTag(''); setProjectFilter(''); }}>
                    清除筛选条件
                  </Button>
                )}
              </div>
            ) : groups.map((g) => (
              <div key={g.key} className="todo-group">
                <div className={`todo-group-head${g.cls ? ` is-${g.cls}` : ''}`}>
                  <span>
                    {g.key === 'today' && <CalendarOutlined className="tg-ico" />}
                    {g.label}
                    {g.key === 'today' && <i className="tg-day">{dayjs().format('M月D日')}</i>}
                  </span>
                  <b>{g.items.length}</b>
                  {g.key === 'today' && todayDone > 0 && (
                    <i className="tg-today-n">今日已完成 {todayDone}</i>
                  )}
                </div>
                {g.items.map((it) => {
                  const todoProjects = (projectMeta.map[String(it.id)] || [])
                    .map((pid) => projectMeta.projects.find((p) => p.id === pid))
                    .filter(Boolean);
                  return (
                  <TodoRow
                    key={it.id}
                    it={it}
                    now={now}
                    busy={busy}
                    projects={todoProjects}
                    selected={detail?.id === it.id}
                    batchMode={batchMode}
                    batchChecked={batchIds.has(it.id)}
                    out={removing.has(it.id)}
                    expanded={expanded}
                    onSelect={(t) => setDetailId(t.id)}
                    onBatchToggle={toggleBatchId}
                    onToggleExpand={(id) => setExpanded((prev) => {
                      const next = new Set(prev);
                      if (next.has(id)) next.delete(id);
                      else next.add(id);
                      return next;
                    })}
                    onToggle={toggleItem}
                    onPin={pinItem}
                    onDelete={deleteItem}
                    onEdit={(t) => { setEditing(t); setModalOpen(true); }}
                    onSnoozeTomorrow={snoozeTomorrow}
                    onTagClick={(t) => setTag((old) => (old === t ? '' : t))}
                    onProjectClick={(pid) => go?.(`#/git?view=project&project_id=${pid}`)}
                    onProjectUnlink={(pid) => unlinkTodoProject(it.id, pid)}
                    onSubToggle={onSubToggle}
                    onSubAdd={onSubAdd}
                    onSubDelete={onSubDelete}
                    onEndRepeat={endRepeatItem}
                  />
                  );
                })}
              </div>
            ))}
            {!showSkeleton && hasMore && !loadingMore && (
              <div className="scroll-load-end"><span className="scroll-load-text">下拉加载更多…</span></div>
            )}
            {!showSkeleton && loadingMore && (
              <div className="scroll-load-end"><span className="scroll-load-text">加载中…</span></div>
            )}
            {!showSkeleton && !hasMore && (items?.length || 0) > 0 && (
              <div className="scroll-load-end"><span className="scroll-load-text">共 {items.length} / {total} 条</span></div>
            )}
          </div>
          <BackToTop containerRef={listRef} />
        </div>

        {/* 宽屏右侧常驻工作台：选中即原位编辑，未选中显示今日专注概览 */}
        {isWide && (
          <aside className="td-panel td-side-col" aria-label="待办详情与今日概览">
            <TodoSidePanel {...sidePanelProps} />
          </aside>
        )}
      </div>

      <TodoModal
        open={modalOpen}
        editing={editing}
        tags={allTagNames}
        onOk={submitModal}
        onCancel={() => { setModalOpen(false); setEditing(null); }}
      />

      {/* 窄屏回退为右侧抽屉 */}
      {!isWide && (
        <Drawer
          open={!!detail}
          onClose={() => { setDetailId(null); setLinkedTodo(null); }}
          width={440}
          styles={{
            header: { display: 'none' },
            body: { padding: 0, display: 'flex', flexDirection: 'column', height: '100%' },
          }}
          destroyOnClose
        >
          {detail && <TodoSidePanel {...sidePanelProps} />}
        </Drawer>
      )}
    </div>
  );
}
