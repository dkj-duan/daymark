/* 文件管理工作台（多标签 / 前进后退 / 可编辑地址栏 / 三态视图 / 右侧检视栏 /
   拖拽投放 / 单一共享右键菜单 / 撤销重做 / 新建文件 / 压缩包解压 / 索引秒搜）。 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { App as AntApp, Button, Dropdown, Input, Modal, Segmented, Select, Tooltip } from 'antd';
import {
  AppstoreOutlined, CloseOutlined, DatabaseOutlined, DeleteOutlined,
  DiffOutlined, DownOutlined, EditOutlined, EyeInvisibleOutlined, EyeOutlined,
  FileAddOutlined, FilePdfOutlined, FilterOutlined, FolderAddOutlined,
  FolderOpenOutlined, FolderOutlined, InfoCircleOutlined, MoreOutlined,
  PieChartOutlined, ReloadOutlined, RobotOutlined, SearchOutlined, SortAscendingOutlined,
  TableOutlined, UndoOutlined, UnorderedListOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { allowUserPath } from '../lib/util.js';
import PageHead from '../components/PageHead.jsx';
import AiModelControl from '../components/AiModelControl.jsx';
import SearchInput from '../components/SearchInput.jsx';
import { useSkeleton, BackToTop } from '../lib/ui.jsx';
import PreviewFrame, { previewProfile } from '../features/files/PreviewFrame.jsx';
import FmRenameModal from '../features/files/FmRenameModal.jsx';
import FmAnalysisModal from '../features/files/FmAnalysisModal.jsx';
import {
  addPdfInbox, baseName, cmpSlotEmpty, loadCmpSlots, loadMarks, nameTokensOf,
  pdfInboxCounts, placeCmpSlots, saveCmpSlots, saveMarks, segmentsOf,
} from '../features/files/fmShared.jsx';
import {
  isExtractable, loadFmPrefs, matchesTypeFilter, samePath, saveFmPrefs,
  SORT_LABELS, sortArrow, TYPE_FILTERS,
} from './files/fmPrefs.js';
import FmContextMenu from './files/FmContextMenu.jsx';
import FmTabsBar from './files/FmTabsBar.jsx';
import FmAddressBar from './files/FmAddressBar.jsx';
import FmSidebar from './files/FmSidebar.jsx';
import FmHome from './files/FmHome.jsx';
import FmInspector from './files/FmInspector.jsx';
import FmFileView from './files/FmFileView.jsx';
import FmSearchView from './files/FmSearchView.jsx';
import FmIndexModal from './files/FmIndexModal.jsx';
import '../styles/files.css';

const makeTab = (path = '') => ({
  id: `tab-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
  path,
  history: [path],
  histIdx: 0,
});

const SLOW_CLICK_MS = 500;

export default function FilesPage({ go }) {
  const { message, modal } = AntApp.useApp();

  // 持久化偏好
  const initPrefs = useMemo(() => loadFmPrefs(), []);
  const [viewMode, setViewMode] = useState(initPrefs.viewMode);
  const [sortKey, setSortKey] = useState(initPrefs.sortKey);
  const [sortDir, setSortDir] = useState(initPrefs.sortDir);
  const [showHidden, setShowHidden] = useState(initPrefs.showHidden);
  const [inspectorOpen, setInspectorOpen] = useState(initPrefs.inspectorOpen);
  const [typeFilter, setTypeFilter] = useState('all');

  useEffect(() => {
    saveFmPrefs({ viewMode, sortKey, sortDir, showHidden, inspectorOpen });
  }, [viewMode, sortKey, sortDir, showHidden, inspectorOpen]);

  // 多标签页 + 每标签前进/后退历史
  const [tabs, setTabs] = useState(() => [makeTab('')]);
  const [activeTabId, setActiveTabId] = useState(() => '');
  const activeTab = useMemo(
    () => tabs.find((t) => t.id === activeTabId) || tabs[0],
    [tabs, activeTabId],
  );
  useEffect(() => {
    if (!activeTabId && tabs[0]) setActiveTabId(tabs[0].id);
  }, [activeTabId, tabs]);

  // 目录与首页数据
  const [loc, setLoc] = useState(null);
  const [home, setHome] = useState({ drives: [], quick: [] });
  const [loading, setLoading] = useState(true);
  const [sel, setSel] = useState(() => new Set());
  const [activeName, setActiveName] = useState(null);
  const [q, setQ] = useState('');
  const [marks, setMarks] = useState(loadMarks);
  const [viewer, setViewer] = useState(null);
  const [viewerList, setViewerList] = useState([]);
  const [previewExpanded, setPreviewExpanded] = useState(false);

  // 新建文件夹 / 新建文件 / 行内改名 / 复制移动弹窗
  const [createDlg, setCreateDlg] = useState(null); // { kind: 'dir'|'txt'|'md', name }
  const [renaming, setRenaming] = useState(null);
  const renameGuard = useRef(false);
  const [destOp, setDestOp] = useState(null);
  const [destDir, setDestDir] = useState('');
  const [busy, setBusy] = useState(false);
  const [undoStack, setUndoStack] = useState([]); // [{ label, run }]

  // 共享右键菜单
  const [ctxMenu, setCtxMenu] = useState(null);
  const closeCtx = useCallback(() => setCtxMenu(null), []);

  // 搜索与索引
  const [searchQ, setSearchQ] = useState('');
  const [searchRes, setSearchRes] = useState(null);
  const [searching, setSearching] = useState(false);
  const [sActive, setSActive] = useState(-1);
  const [sSel, setSSel] = useState(() => new Set());
  const [clip, setClip] = useState(null);
  const [idx, setIdx] = useState(null);
  const [stopping, setStopping] = useState(false);
  const stopNoticeRef = useRef(false);
  const [rootsOpen, setRootsOpen] = useState(false);
  const [rootDraft, setRootDraft] = useState([]);
  const [rootInput, setRootInput] = useState('');
  const [intervalMin, setIntervalMin] = useState(60);
  const [excludesText, setExcludesText] = useState('');
  const [contentRoots, setContentRoots] = useState([]);
  const [budgetMb, setBudgetMb] = useState(1024);
  const [batchOpen, setBatchOpen] = useState(false);
  const [batchMode, setBatchMode] = useState('template');
  const [batchItems, setBatchItems] = useState([]);
  const [analysisOpen, setAnalysisOpen] = useState(false);
  const [slotTick, setSlotTick] = useState(0);
  const [slotDismissed, setSlotDismissed] = useState('');
  const [pdfTick, setPdfTick] = useState(0);
  const [pdfDismissed, setPdfDismissed] = useState('');
  const [addrEditSig, setAddrEditSig] = useState(0);

  const listRef = useRef(null);
  const filterRef = useRef(null);
  const searchRef = useRef(null);
  const anchorRef = useRef(null);
  const sAnchorRef = useRef(null);
  const searchTimer = useRef(null);
  const searchSeq = useRef(0);
  const pendingFocusRef = useRef(null);
  const pendingRenameRef = useRef(null);
  const renameTimerRef = useRef(null);
  const lastClickRef = useRef(null);
  const selRef = useRef(sel);
  const typeAheadRef = useRef({ buf: '', at: 0 });
  useEffect(() => { selRef.current = sel; }, [sel]);
  useEffect(() => () => clearTimeout(renameTimerRef.current), []);

  /* ---------- 数据加载 & 多标签历史 ---------- */

  const fetchDir = useCallback(async (path) => {
    setLoading(true);
    try {
      const d = await api('GET', `/api/files/list?path=${encodeURIComponent(path || '')}`);
      if (!path) {
        setHome({ drives: d.drives || [], quick: d.quick || [] });
        setLoc(null);
      } else {
        setLoc(d);
        setSel(new Set());
        setActiveName(null);
        setQ('');
        setTypeFilter('all');
        setViewer(null);
        anchorRef.current = null;
      }
    } catch (e) {
      message.error(e.message || '读取失败');
    } finally {
      setLoading(false);
    }
  }, [message]);

  const navigate = useCallback((path, { push = true } = {}) => {
    const target = String(path || '');
    if (push && activeTab) {
      setTabs((prev) => prev.map((t) => {
        if (t.id !== activeTab.id) return t;
        const nextHist = t.history.slice(0, t.histIdx + 1);
        if (samePath(nextHist[nextHist.length - 1], target)) {
          return { ...t, path: target };
        }
        nextHist.push(target);
        return { ...t, path: target, history: nextHist, histIdx: nextHist.length - 1 };
      }));
    }
    fetchDir(target);
  }, [activeTab, fetchDir]);

  useEffect(() => { fetchDir(''); }, [fetchDir]);

  const goBack = useCallback(() => {
    if (!activeTab || activeTab.histIdx <= 0) return;
    const nextIdx = activeTab.histIdx - 1;
    const nextPath = activeTab.history[nextIdx];
    setTabs((prev) => prev.map((t) => (
      t.id === activeTab.id ? { ...t, histIdx: nextIdx, path: nextPath } : t
    )));
    fetchDir(nextPath);
  }, [activeTab, fetchDir]);

  const goForward = useCallback(() => {
    if (!activeTab || activeTab.histIdx >= activeTab.history.length - 1) return;
    const nextIdx = activeTab.histIdx + 1;
    const nextPath = activeTab.history[nextIdx];
    setTabs((prev) => prev.map((t) => (
      t.id === activeTab.id ? { ...t, histIdx: nextIdx, path: nextPath } : t
    )));
    fetchDir(nextPath);
  }, [activeTab, fetchDir]);

  const addTab = useCallback((initialPath = '') => {
    const tab = makeTab(initialPath);
    setTabs((prev) => [...prev, tab]);
    setActiveTabId(tab.id);
    setSearchQ('');
    setSearchRes(null);
    fetchDir(initialPath);
  }, [fetchDir]);

  const switchTab = useCallback((id) => {
    const tab = tabs.find((t) => t.id === id);
    if (!tab) return;
    setActiveTabId(id);
    setSearchQ('');
    setSearchRes(null);
    fetchDir(tab.path);
  }, [tabs, fetchDir]);

  const closeTab = useCallback((id) => {
    setTabs((prev) => {
      if (prev.length <= 1) return prev;
      const idxTab = prev.findIndex((t) => t.id === id);
      const next = prev.filter((t) => t.id !== id);
      if (id === activeTabId) {
        const fallback = next[Math.max(0, idxTab - 1)];
        setActiveTabId(fallback.id);
        fetchDir(fallback.path);
      }
      return next;
    });
  }, [activeTabId, fetchDir]);

  const reload = useCallback(() => fetchDir(loc?.path || ''), [fetchDir, loc]);

  /* ---------- 索引与搜索 ---------- */

  const refreshIndex = useCallback(async () => {
    try {
      const d = await api('GET', '/api/files/index/status');
      setIdx(d);
      return d;
    } catch { return null; }
  }, []);

  useEffect(() => { refreshIndex(); }, [refreshIndex]);

  useEffect(() => {
    if (!idx?.running) return undefined;
    let fails = 0;
    const t = setInterval(async () => {
      try {
        const d = await api('GET', '/api/files/index/status');
        fails = 0;
        setIdx(d);
        if (!d.running) clearInterval(t);
      } catch {
        fails += 1;
        if (fails >= 3) {
          clearInterval(t);
          setIdx((cur) => ({ ...(cur || {}), running: false, phase: 'error', error: '状态查询失败' }));
        }
      }
    }, 1200);
    return () => clearInterval(t);
  }, [idx?.running]);

  const optNoticeRef = useRef(false);

  useEffect(() => {
    if (idx?.running) return;
    if (stopping) setStopping(false);
    if (stopNoticeRef.current) {
      stopNoticeRef.current = false;
      if (idx?.phase === 'stopped') message.success('索引已停止，已扫描的部分会保留');
    }
    if (optNoticeRef.current) {
      optNoticeRef.current = false;
      if (idx?.error) {
        message.error(idx.error);
      } else if (idx?.last_optimize) {
        const opt = idx.last_optimize;
        const mb = (n) => `${((n || 0) / 1048576).toFixed(1)} MB`;
        message.success(`索引优化完成：${mb(opt.before)} → ${mb(opt.after)}（耗时 ${opt.elapsed_sec || 1}s）`);
      }
    }
  }, [idx?.running, idx?.phase, idx?.error, idx?.last_optimize, stopping, message]);

  const runSearch = useCallback(async (text) => {
    const qText = String(text || '').trim();
    const seq = (searchSeq.current += 1);
    if (!qText) {
      setSearchRes(null);
      setSearching(false);
      setSActive(-1);
      setSSel(new Set());
      setViewer(null);
      return;
    }
    setSearching(true);
    try {
      const d = await api('GET', `/api/files/search?q=${encodeURIComponent(qText)}`);
      if (seq !== searchSeq.current) return;
      setSearchRes({ results: d.results || [], parsed: d.parsed, total: d.total || 0 });
      setSActive(-1);
      setSSel(new Set());
      sAnchorRef.current = null;
      setViewer(null);
    } catch (e) {
      if (seq !== searchSeq.current) return;
      setSearchRes({ results: [], parsed: null, total: 0, error: e.message || '搜索失败' });
      message.error(e.message || '搜索失败');
    } finally {
      if (seq === searchSeq.current) setSearching(false);
    }
  }, [message]);

  useEffect(() => {
    if (searchTimer.current) clearTimeout(searchTimer.current);
    searchTimer.current = setTimeout(() => runSearch(searchQ), 250);
    return () => { if (searchTimer.current) clearTimeout(searchTimer.current); };
  }, [searchQ, runSearch]);

  const leaveSearch = useCallback(() => {
    searchSeq.current += 1;
    setSearchQ('');
    setSearchRes(null);
    setSearching(false);
  }, []);

  const browseTo = useCallback((path) => {
    leaveSearch();
    navigate(path);
  }, [leaveSearch, navigate]);

  useEffect(() => {
    const want = pendingFocusRef.current;
    if (!want || !loc) return;
    const hit = (loc.entries || []).find((e) => e.name === want);
    pendingFocusRef.current = null;
    if (!hit) return;
    setActiveName(hit.name);
    setSel(new Set([hit.name]));
    requestAnimationFrame(() => {
      listRef.current?.querySelector(`[data-name="${CSS.escape(hit.name)}"]`)
        ?.scrollIntoView({ block: 'center' });
    });
    if (pendingRenameRef.current === want) {
      pendingRenameRef.current = null;
      setRenaming({ key: hit.name, value: hit.name });
    }
  }, [loc]);

  /* ---------- 派生列表 ---------- */

  const visible = useMemo(() => {
    const key = String(q || '').trim().toLowerCase();
    const base = (loc?.entries || []).filter((e) => (
      (showHidden || !e.hidden)
      && matchesTypeFilter(e, typeFilter)
      && (!key || e.name.toLowerCase().includes(key))
    ));
    const out = [...base];
    out.sort((a, b) => {
      if (a.is_dir !== b.is_dir) return a.is_dir ? -1 : 1;
      let r = 0;
      if (sortKey === 'size') r = (a.size || 0) - (b.size || 0);
      else if (sortKey === 'mtime') r = (a.mtime || 0) - (b.mtime || 0);
      else if (sortKey === 'kind') r = String(a.ext || '').localeCompare(String(b.ext || ''));
      else r = a.name.localeCompare(b.name, 'zh-Hans-CN', { numeric: true, sensitivity: 'base' });
      return sortDir * r;
    });
    return out;
  }, [loc, q, showHidden, typeFilter, sortKey, sortDir]);

  const visibleFiles = useMemo(() => visible.filter((e) => !e.is_dir), [visible]);
  useEffect(() => { setSel(new Set()); setActiveName(null); }, [q, showHidden, typeFilter]);

  const selectedEntries = useMemo(() => visible.filter((e) => sel.has(e.name)), [visible, sel]);
  const selectedSearch = useMemo(
    () => (searchRes?.results || []).filter((h) => sSel.has(h.path)), [searchRes, sSel]);
  const activeEntry = useMemo(
    () => visible.find((e) => e.name === activeName) || null, [visible, activeName]);
  const cutPaths = useMemo(
    () => (clip?.op === 'cut' ? new Set(clip.items.map((i) => String(i.path).toLowerCase())) : null),
    [clip]);
  const listSkel = useSkeleton(loading && !!loc, { delay: 200, minShow: 240 });

  useEffect(() => {
    if (loc && !listSkel && !renaming) listRef.current?.focus({ preventScroll: true });
  }, [loc, listSkel, renaming]);

  useEffect(() => { setSlotTick((x) => x + 1); setPdfTick((x) => x + 1); }, []);

  // eslint-disable-next-line react-hooks/exhaustive-deps
  const slotNotice = useMemo(() => {
    const slots = loadCmpSlots();
    const filled = (m) => ['A', 'B'].filter((s) => !cmpSlotEmpty(slots[m][s])).length;
    const t = filled('text');
    const i = filled('image');
    const mode = t === 2 ? 'text' : (i === 2 ? 'image' : (t > 0 ? 'text' : (i > 0 ? 'image' : null)));
    if (!mode) return null;
    const n = mode === 'text' ? t : i;
    return { n, ready: n === 2, label: mode === 'image' ? '图片' : '文本', fp: `${mode}-${n}` };
  }, [slotTick]);

  // eslint-disable-next-line react-hooks/exhaustive-deps
  const pdfNotice = useMemo(() => {
    const c = pdfInboxCounts();
    return c.total ? c : null;
  }, [pdfTick]);

  /* ---------- 基础操作 + 撤销 ---------- */

  const pushUndo = useCallback((entry) => {
    setUndoStack((prev) => [...prev.slice(-19), entry]);
  }, []);

  const performUndo = useCallback(async () => {
    const last = undoStack[undoStack.length - 1];
    if (!last) { message.info('没有可撤销的操作'); return; }
    try {
      await last.run();
      setUndoStack((prev) => prev.slice(0, -1));
      message.success(`已撤销：${last.label}`);
      await reload();
    } catch (e) {
      message.error(`撤销失败：${e.message || '未知错误'}`);
    }
  }, [undoStack, message, reload]);

  const enterOrOpen = useCallback((entry) => {
    if (entry.is_dir) { navigate(entry.path); return; }
    api('POST', '/api/files/open', { path: entry.path })
      .catch((e) => message.error(e.message || '打开失败'));
  }, [navigate, message]);

  const doReveal = useCallback((entry) => {
    api('POST', '/api/files/reveal', { path: entry.path })
      .catch((e) => message.error(e.message || '定位失败'));
  }, [message]);

  const doCopyPath = useCallback(async (entry) => {
    try {
      await navigator.clipboard.writeText(entry.path);
      message.success('已复制路径');
    } catch { message.warning('复制失败，请手动复制'); }
  }, [message]);

  const openSearchHit = useCallback((hit) => {
    if (hit.is_dir) { browseTo(hit.path); return; }
    api('POST', '/api/files/open', { path: hit.path })
      .catch((e) => message.error(e.message || '打开失败'));
  }, [browseTo, message]);

  const revealSearchHit = useCallback((hit) => {
    if (!hit.dir) { message.info('该位置没有上一级目录'); return; }
    pendingFocusRef.current = hit.name;
    browseTo(hit.dir);
  }, [browseTo, message]);

  const renameFromSearch = useCallback((hit) => {
    if (!hit.dir) { message.info('该位置没有上一级目录'); return; }
    pendingFocusRef.current = hit.name;
    pendingRenameRef.current = hit.name;
    browseTo(hit.dir);
  }, [browseTo, message]);

  const refreshAfterWrite = useCallback(async () => {
    if (searchRes) await runSearch(searchQ);
    else await reload();
  }, [searchRes, searchQ, runSearch, reload]);

  const doDelete = useCallback((items) => {
    if (!items.length) return undefined;
    const names = items.map((e) => e.name);
    return modal.confirm({
      title: `删除 ${items.length} 项？`,
      content: (
        <div className="fm-confirm">
          {names.slice(0, 8).map((n) => <div className="fm-confirm-row" key={n}>{n}</div>)}
          {names.length > 8 ? <div className="fm-confirm-row">…等共 {names.length} 项</div> : null}
          <div className="fm-confirm-note">将移入回收站，之后可以从回收站还原</div>
        </div>
      ),
      okText: '移入回收站',
      okButtonProps: { danger: true },
      onOk: async () => {
        let d;
        try {
          d = await api('POST', '/api/files/delete', { paths: items.map((e) => e.path) });
        } catch (e) { message.error(e.message || '删除失败'); return; }
        if (d.blocked?.length) {
          modal.confirm({
            title: `有 ${d.blocked.length} 项无法移入回收站`,
            content: (
              <div className="fm-confirm">
                {d.blocked.slice(0, 8).map((b) => (
                  <div className="fm-confirm-row" key={b.path}>{baseName(b.path)}：{b.reason}</div>
                ))}
                <div className="fm-confirm-note danger">是否改为永久删除？此操作不可恢复</div>
              </div>
            ),
            okText: '永久删除',
            okButtonProps: { danger: true },
            onOk: async () => {
              try {
                const r = await api('POST', '/api/files/delete', {
                  paths: d.blocked.map((b) => b.path), permanent: true,
                });
                message.success(`已永久删除 ${r.deleted.length} 项`);
                await refreshAfterWrite();
              } catch (e) { message.error(e.message || '删除失败'); }
            },
          });
          return;
        }
        if (d.deleted?.length) message.success(`已移入回收站 ${d.deleted.length} 项`);
        if (d.failed?.length) {
          modal.warning({
            title: `有 ${d.failed.length} 项删除失败`,
            content: d.failed.slice(0, 8).map((f) => `${baseName(f.path)}：${f.error}`).join('；'),
          });
        }
        await refreshAfterWrite();
      },
    });
  }, [modal, message, refreshAfterWrite]);

  const runTransfer = useCallback(async (op, items, dst) => {
    setBusy(true);
    try {
      const d = await api('POST', `/api/files/${op}`, {
        paths: items.map((e) => e.path),
        dst,
      });
      const ok = (d.results || []).filter((r) => r.ok);
      const bad = (d.results || []).filter((r) => !r.ok);
      if (ok.length) {
        message.success(`${op === 'copy' ? '已复制' : '已移动'} ${ok.length} 项`);
        if (op === 'move') {
          const pairs = ok.map((r) => ({ src: r.src, dest: r.dest, srcDir: r.src.replace(/[\\/][^\\/]*$/, '') }));
          pushUndo({
            label: `移动 ${pairs.length} 项`,
            run: async () => {
              for (const p of pairs) {
                await api('POST', '/api/files/move', { paths: [p.dest], dst: p.srcDir });
              }
            },
          });
        }
      }
      if (bad.length) {
        modal.warning({
          title: `有 ${bad.length} 项未完成`,
          content: bad.slice(0, 8).map((r) => `${baseName(r.src)}：${r.error}`).join('；'),
        });
      }
      await refreshAfterWrite();
      return bad.length === 0;
    } catch (e) {
      message.error(e.message || '操作失败');
      return false;
    } finally { setBusy(false); }
  }, [message, modal, pushUndo, refreshAfterWrite]);

  const doExtract = useCallback(async (entry, mode) => {
    const hide = message.loading(`正在解压 ${entry.name}…`, 0);
    try {
      const d = await api('POST', '/api/files/extract', { path: entry.path, mode });
      hide();
      message.success(`已解压 ${d.count} 项 → ${baseName(d.dest)}`);
      await refreshAfterWrite();
    } catch (e) {
      hide();
      message.error(e.message || '解压失败');
    }
  }, [message, refreshAfterWrite]);

  const doCreate = async () => {
    if (!createDlg || !loc?.path) return;
    setBusy(true);
    try {
      if (createDlg.kind === 'dir') {
        const d = await api('POST', '/api/files/mkdir', { dir: loc.path, name: createDlg.name });
        message.success(`已创建文件夹「${d.name}」`);
      } else {
        const rawName = createDlg.name.trim();
        const ext = createDlg.kind === 'md' ? '.md' : '.txt';
        const name = rawName.includes('.') ? rawName : `${rawName}${ext}`;
        const d = await api('POST', '/api/files/touch', { dir: loc.path, name });
        message.success(`已创建文件「${d.name}」`);
      }
      setCreateDlg(null);
      await reload();
    } catch (e) {
      message.error(e.message || '创建失败');
    } finally { setBusy(false); }
  };

  const commitRename = async (entry, value) => {
    if (renameGuard.current) return;
    renameGuard.current = true;
    try {
      setRenaming(null);
      const name = String(value || '').trim();
      if (!name || name === entry.name) return;
      const d = await api('POST', '/api/files/rename', { path: entry.path, name });
      if (d.renamed) {
        message.success(`已重命名为「${d.name}」`);
        const newPath = d.path;
        const oldName = entry.name;
        pushUndo({
          label: `重命名 ${oldName}`,
          run: () => api('POST', '/api/files/rename', { path: newPath, name: oldName }),
        });
      }
      await reload();
    } catch (e) {
      message.error(e.message || '重命名失败');
    } finally { renameGuard.current = false; }
  };

  /* ---------- 剪贴板 / 工具交棒 ---------- */

  const copySelection = useCallback(async (op) => {
    const items = searchRes ? selectedSearch : selectedEntries;
    if (!items.length) return;
    setClip({ op, items: items.map(({ path, name, is_dir }) => ({ path, name, is_dir })) });
    message.success(`${op === 'copy' ? '已复制' : '已剪切'} ${items.length} 项`);
    try {
      await api('POST', '/api/files/clipboard', { paths: items.map((i) => i.path), op });
    } catch { /* ignore */ }
  }, [searchRes, selectedSearch, selectedEntries, message]);

  const pasteClip = useCallback(async () => {
    if (!loc?.path || busy) return;
    let files = [];
    let effect = 'copy';
    try {
      const d = await api('GET', '/api/files/clipboard');
      files = (d.files || []).filter((p) => String(p || '').trim());
      effect = d.effect === 'move' ? 'move' : 'copy';
    } catch {}
    if (!files.length && clip) {
      files = clip.items.map((i) => i.path);
      effect = clip.op === 'cut' ? 'move' : 'copy';
    }
    if (!files.length) { message.info('剪贴板里没有文件'); return; }
    if (effect === 'move') {
      const dirs = new Set(files.map((p) => String(p).replace(/[\\/][^\\/]*$/, '').toLowerCase()));
      if (dirs.size === 1 && dirs.has(String(loc.path).toLowerCase())) {
        message.info('剪切的内容已在当前目录');
        return;
      }
    }
    const items = files.map((p) => ({ path: p, name: baseName(p) }));
    const allOk = await runTransfer(effect === 'move' ? 'move' : 'copy', items, loc.path);
    if (allOk && effect === 'move') {
      setClip(null);
      api('POST', '/api/files/clipboard', { op: 'clear' }).catch(() => {});
    }
  }, [clip, loc, busy, runTransfer, message]);

  const sendToRows = useCallback(async (target, items, note) => {
    const list = (items || []).filter(Boolean);
    if (!list.length) return undefined;
    await Promise.all(list.map((e) => allowUserPath(e.path)));
    if (note) message.info(note);
    go(`${target}?${list.map((e) => `in=${encodeURIComponent(e.path)}`).join('&')}`);
    return undefined;
  }, [go, message]);

  const sendByKind = useCallback(async (key, rows) => {
    const files = (rows || []).filter((e) => e && !e.is_dir);
    if (!files.length) return undefined;
    if (key === 'to-compare') {
      if (files.length > 2) { message.warning(`内容对比一次对比两个文件——当前选中 ${files.length} 个`); return undefined; }
      await Promise.all(files.map((e) => allowUserPath(e.path)));
      const plan = placeCmpSlots(loadCmpSlots(), files.map((e) => e.path));
      if (plan.placed) { saveCmpSlots(plan.next); setSlotTick((x) => x + 1); }
      if (files.length === 2) { message.success('A / B 已就位，可以开始对比'); go('#/compare'); }
      return undefined;
    }
    if (key === 'to-json') {
      const hit = files.filter((e) => /\.(json|jsonl|ndjson|jsonc)$/i.test(e.name || e.path || ''));
      if (!hit.length) { message.warning('选中的文件里没有 JSON / JSONL / JSONC'); return undefined; }
      return sendToRows('#/json', hit);
    }
    if (key === 'to-pdf') {
      const hit = files.filter((e) => e.kind === 'pdf' || e.kind === 'image');
      if (!hit.length) { message.warning('选中的文件里没有 PDF / 图片'); return undefined; }
      await Promise.all(hit.map((e) => allowUserPath(e.path)));
      addPdfInbox(hit.map((e) => e.path));
      setPdfTick((x) => x + 1);
      return undefined;
    }
    if (key === 'to-lan') {
      go('#/lan');
      message.info('已前往局域网传输，请拖入已选文件发送');
      return undefined;
    }
    if (key === 'to-upload') {
      go('#/upload');
      message.info('已前往文件上传，请拖入已选文件直传 OSS');
      return undefined;
    }
    const spec = {
      'to-images': { kind: 'image', target: '#/images', noun: '图片' },
      'to-qr': { kind: 'image', target: '#/qr', noun: '图片' },
      'to-audio': { kind: 'audio', target: '#/audio', noun: '音频' },
      'to-video': { kind: 'video', target: '#/videos', noun: '视频' },
    }[key];
    if (!spec) return undefined;
    const hit = files.filter((e) => e.kind === spec.kind);
    if (!hit.length) { message.warning(`选中的文件里没有${spec.noun}`); return undefined; }
    return sendToRows(spec.target, key === 'to-qr' ? hit.slice(0, 1) : hit);
  }, [sendToRows, message, go]);

  /* ---------- 选择与键盘 ---------- */

  const startRename = useCallback((entry) => {
    clearTimeout(renameTimerRef.current);
    setRenaming({ key: entry.name, value: entry.name });
  }, []);

  const handleRowClick = useCallback((ev, entry) => {
    const now = Date.now();
    const last = lastClickRef.current;
    const rapid = !!last && last.name === entry.name && now - last.at < SLOW_CLICK_MS;
    const cur = selRef.current;
    const wasSole = cur.size === 1 && cur.has(entry.name) && !ev.shiftKey && !ev.ctrlKey && !ev.metaKey;
    lastClickRef.current = { name: entry.name, at: now };
    clearTimeout(renameTimerRef.current);
    listRef.current?.focus({ preventScroll: true });
    setActiveName(entry.name);
    setSel((prev) => {
      const next = new Set(prev);
      if (ev.shiftKey && anchorRef.current) {
        const names = visible.map((e) => e.name);
        const a = names.indexOf(anchorRef.current);
        const b = names.indexOf(entry.name);
        if (a >= 0 && b >= 0) {
          next.clear();
          names.slice(Math.min(a, b), Math.max(a, b) + 1).forEach((n) => next.add(n));
        }
      } else if (ev.ctrlKey || ev.metaKey) {
        if (next.has(entry.name)) next.delete(entry.name);
        else next.add(entry.name);
        anchorRef.current = entry.name;
      } else {
        next.clear();
        next.add(entry.name);
        anchorRef.current = entry.name;
      }
      return next;
    });
    if (wasSole && !rapid && !renaming && viewer == null) {
      renameTimerRef.current = setTimeout(() => {
        renameTimerRef.current = null;
        if (selRef.current.size === 1 && selRef.current.has(entry.name)) startRename(entry);
      }, SLOW_CLICK_MS);
    }
  }, [visible, renaming, viewer, startRename]);

  const handleSearchRowClick = useCallback((ev, hit, index, list) => {
    listRef.current?.focus({ preventScroll: true });
    setSActive(index);
    setSSel((prev) => {
      const next = new Set(prev);
      const src = list || searchRes?.results || [];
      if (ev.shiftKey && sAnchorRef.current) {
        const paths = src.map((h) => h.path);
        const a = paths.indexOf(sAnchorRef.current);
        const b = paths.indexOf(hit.path);
        if (a >= 0 && b >= 0) {
          next.clear();
          paths.slice(Math.min(a, b), Math.max(a, b) + 1).forEach((p) => next.add(p));
        }
      } else if (ev.ctrlKey || ev.metaKey) {
        if (next.has(hit.path)) next.delete(hit.path);
        else next.add(hit.path);
        sAnchorRef.current = hit.path;
      } else {
        next.clear();
        next.add(hit.path);
        sAnchorRef.current = hit.path;
      }
      return next;
    });
  }, [searchRes]);

  const moveActive = useCallback((delta) => {
    if (!visible.length) return;
    const i = visible.findIndex((e) => e.name === activeName);
    const next = visible[Math.min(visible.length - 1, Math.max(0, (i < 0 ? -1 : i) + delta))];
    if (!next) return;
    setActiveName(next.name);
    setSel(new Set([next.name]));
    anchorRef.current = next.name;
    listRef.current?.querySelector(`[data-name="${CSS.escape(next.name)}"]`)?.scrollIntoView({ block: 'nearest' });
  }, [visible, activeName]);

  const openViewer = useCallback((entry, list = visibleFiles) => {
    if (!entry || entry.is_dir) return false;
    const selected = (searchRes ? selectedSearch : selectedEntries).filter((it) => !it.is_dir);
    const files = selected.length > 1 && selected.some((it) => it.path === entry.path)
      ? selected : list.filter((it) => !it.is_dir);
    const index = files.findIndex((it) => it.path === entry.path);
    if (index < 0) return false;
    setViewerList(files);
    setViewer(index);
    return true;
  }, [visibleFiles, searchRes, selectedSearch, selectedEntries]);

  const refreshPreview = async () => {
    const file = viewerList[viewer];
    try {
      const info = await api('GET', `/api/files/info?path=${encodeURIComponent(file.path)}`);
      setViewerList((list) => (list === viewerList
        ? list.map((it) => (it === file ? { ...it, ...info } : it)) : list));
    } catch (e) { message.error(e.message || '无法刷新文件信息'); }
  };

  /* 全局快捷键（Alt+←/→/↑、Ctrl+L/F/K/T/W/Z、Alt+P） */
  useEffect(() => {
    const onGlobal = (e) => {
      const tag = String(e.target?.tagName || '').toLowerCase();
      const inInput = tag === 'input' || tag === 'textarea' || e.target?.isContentEditable;
      if (viewer != null) return;
      if (e.altKey && e.key === 'ArrowLeft') { e.preventDefault(); goBack(); }
      else if (e.altKey && e.key === 'ArrowRight') { e.preventDefault(); goForward(); }
      else if (e.altKey && e.key === 'ArrowUp' && loc?.parent) { e.preventDefault(); navigate(loc.parent); }
      else if (e.altKey && e.key.toLowerCase() === 'p') { e.preventDefault(); setInspectorOpen((v) => !v); }
      else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'l') { e.preventDefault(); setAddrEditSig((n) => n + 1); }
      else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); searchRef.current?.focus(); }
      else if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === 'f') { e.preventDefault(); searchRef.current?.focus(); }
      else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'f' && loc) { e.preventDefault(); filterRef.current?.focus(); }
      else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 't') { e.preventDefault(); addTab(loc?.path || ''); }
      else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'w' && tabs.length > 1) { e.preventDefault(); closeTab(activeTabId); }
      else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z' && !inInput && !renaming) {
        e.preventDefault();
        performUndo();
      }
    };
    window.addEventListener('keydown', onGlobal);
    return () => window.removeEventListener('keydown', onGlobal);
  }, [viewer, goBack, goForward, loc, navigate, addTab, closeTab, activeTabId, tabs.length, renaming, performUndo]);

  /* 列表键盘 + 首字母快速定位（Type-ahead） */
  const onListKey = useCallback((ev) => {
    clearTimeout(renameTimerRef.current);
    if (viewer != null || renaming) return;
    if (ev.key === 'ArrowDown') { ev.preventDefault(); moveActive(1); }
    else if (ev.key === 'ArrowUp') { ev.preventDefault(); moveActive(-1); }
    else if (ev.key === 'Backspace' && loc?.parent) { ev.preventDefault(); navigate(loc.parent); }
    else if (ev.key === 'Enter' && activeEntry) { ev.preventDefault(); enterOrOpen(activeEntry); }
    else if (ev.key === ' ' && activeEntry && !activeEntry.is_dir) { ev.preventDefault(); openViewer(activeEntry); }
    else if (ev.key === 'F2' && activeEntry) { ev.preventDefault(); startRename(activeEntry); }
    else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'a') {
      ev.preventDefault(); setSel(new Set(visible.map((e) => e.name)));
    } else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'c' && sel.size) {
      ev.preventDefault(); copySelection('copy');
    } else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'x' && sel.size) {
      ev.preventDefault(); copySelection('cut');
    } else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'v') {
      ev.preventDefault(); pasteClip();
    } else if (ev.key === 'Delete' && sel.size) {
      ev.preventDefault(); doDelete(selectedEntries);
    } else if (!ev.ctrlKey && !ev.metaKey && !ev.altKey && ev.key.length === 1 && /\S/.test(ev.key)) {
      const now = Date.now();
      const buf = (now - typeAheadRef.current.at > 800 ? '' : typeAheadRef.current.buf) + ev.key.toLowerCase();
      typeAheadRef.current = { buf, at: now };
      const hit = visible.find((e) => e.name.toLowerCase().startsWith(buf));
      if (hit) {
        setActiveName(hit.name);
        setSel(new Set([hit.name]));
        anchorRef.current = hit.name;
        listRef.current?.querySelector(`[data-name="${CSS.escape(hit.name)}"]`)?.scrollIntoView({ block: 'nearest' });
      }
    }
  }, [viewer, renaming, activeEntry, loc, navigate, moveActive, enterOrOpen, openViewer, startRename, visible, sel, selectedEntries, doDelete, copySelection, pasteClip]);

  const onSearchKey = useCallback((ev) => {
    if (viewer != null) return;
    const hits = searchRes?.results || [];
    if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
      ev.preventDefault();
      const next = Math.max(-1, Math.min(hits.length - 1, sActive + (ev.key === 'ArrowDown' ? 1 : -1)));
      setSActive(next);
      if (next >= 0 && hits[next]) { setSSel(new Set([hits[next].path])); sAnchorRef.current = hits[next].path; }
    } else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'a') {
      ev.preventDefault(); setSSel(new Set(hits.map((h) => h.path)));
    } else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'c' && sSel.size) {
      ev.preventDefault(); copySelection('copy');
    } else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'x' && sSel.size) {
      ev.preventDefault(); copySelection('cut');
    } else if (ev.key === 'Enter' && sActive >= 0 && hits[sActive]) {
      ev.preventDefault(); openSearchHit(hits[sActive]);
    } else if (ev.key === ' ' && sActive >= 0) {
      ev.preventDefault(); openViewer(hits[sActive], hits);
    } else if (ev.key === 'Delete' && sSel.size) {
      ev.preventDefault(); doDelete(selectedSearch);
    }
  }, [viewer, searchRes, sActive, sSel, selectedSearch, openSearchHit, openViewer, doDelete, copySelection]);

  useEffect(() => {
    if (viewer == null) return undefined;
    const onKey = (e) => {
      if (e.defaultPrevented) return;
      if (e.key === 'Escape') { e.preventDefault(); setViewer(null); }
      else if (e.key === 'ArrowLeft' && !e.target.closest?.('input, textarea, select, video, audio, .cm-content')) {
        e.preventDefault(); setViewer((v) => Math.max(0, (v ?? 0) - 1));
      } else if (e.key === 'ArrowRight' && !e.target.closest?.('input, textarea, select, video, audio, .cm-content')) {
        e.preventDefault(); setViewer((v) => Math.min(viewerList.length - 1, (v ?? 0) + 1));
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [viewer, viewerList.length]);

  /* ---------- 书签与菜单 ---------- */

  const addMarkAt = useCallback((path) => {
    if (!path) return;
    const name = baseName(path) || path;
    if (marks.some((m) => samePath(m.path, path))) { message.info(`「${name}」已在书签里`); return; }
    const next = [...marks, { name, path }];
    setMarks(next); saveMarks(next); message.success(`已收藏「${name}」`);
  }, [marks, message]);

  const removeMarkAt = useCallback((path) => {
    const name = baseName(path) || path;
    setMarks((prev) => {
      const next = prev.filter((m) => !samePath(m.path, path));
      saveMarks(next);
      return next;
    });
    message.success(`已取消收藏「${name}」`);
  }, [message]);

  const isMarkedPath = useCallback((path) => !!path && marks.some((m) => samePath(m.path, path)), [marks]);
  const marked = !!loc?.path && isMarkedPath(loc.path);

  const countBy = useCallback((list) => {
    const files = list.filter((e) => !e.is_dir);
    const pdf = files.filter((e) => e.kind === 'pdf').length;
    const img = files.filter((e) => e.kind === 'image').length;
    return {
      files: files.length,
      img,
      pdfAll: pdf + img,
      audio: files.filter((e) => e.kind === 'audio').length,
      video: files.filter((e) => e.kind === 'video').length,
      json: files.filter((e) => /\.(json|jsonl|ndjson|jsonc)$/i.test(e.name || e.path || '')).length,
    };
  }, []);

  const withCount = (label, n, unit) => (n > 1 ? `${label}（${n} ${unit}）` : label);
  const sendMenuItems = useCallback((s) => {
    const out = [];
    if (s.img) {
      out.push({ key: 'to-images', label: withCount('发去图片处理', s.img, '张') });
      out.push({ key: 'to-qr', label: '发去二维码识别' });
    }
    if (s.json) out.push({ key: 'to-json', label: withCount('发去 JSON 处理', s.json, '个') });
    if (s.pdfAll) out.push({ key: 'to-pdf', label: withCount('发去 PDF 工具', s.pdfAll, '个') });
    if (s.audio) out.push({ key: 'to-audio', label: withCount('发去音频处理', s.audio, '个') });
    if (s.video) out.push({ key: 'to-video', label: withCount('发去视频处理', s.video, '个') });
    if (s.files) {
      out.push({ key: 'to-compare', label: withCount('发去内容对比', s.files, '个') });
      out.push({ key: 'to-lan', label: '发去局域网传输' });
      out.push({ key: 'to-upload', label: '发去文件上传 (OSS)' });
    }
    return out;
  }, []);

  const buildRowMenu = useCallback((entry, multiList, isSearch = false, listForPreview = visibleFiles) => {
    const sendItems = sendMenuItems(countBy(multiList));
    const single = multiList.length === 1;
    const canExtract = single && !entry.is_dir && isExtractable(entry.name);
    return {
      items: [
        { key: 'preview', label: '预览', extra: '空格', disabled: !entry || !!entry.is_dir },
        { key: 'open', label: '打开', extra: 'Enter' },
        ...(isSearch ? [{ key: 'gotodir', label: '打开所在目录', disabled: !entry.dir }] : []),
        { key: 'rename', label: single ? '重命名' : `批量重命名（${multiList.length} 项）`, extra: 'F2' },
        { key: 'ai-rename', label: single ? 'AI 智能重命名' : `AI 批量重命名（${multiList.length} 项）` },
        ...(entry?.is_dir ? [{ key: 'mark-dir', label: isMarkedPath(entry.path) ? '取消收藏' : '收藏此目录' }] : []),
        ...(canExtract ? [
          { type: 'divider' },
          { key: 'extract-sub', label: '解压到同名文件夹' },
          { key: 'extract-here', label: '解压到当前目录' },
        ] : []),
        { type: 'divider' },
        { key: 'clip-cut', label: '剪切', extra: 'Ctrl+X' },
        { key: 'clip-copy', label: '复制', extra: 'Ctrl+C' },
        ...(!isSearch ? [{ key: 'paste', label: '粘贴', extra: 'Ctrl+V' }] : []),
        { type: 'divider' },
        { key: 'reveal', label: '在资源管理器中显示' },
        { key: 'copy-path', label: '复制路径' },
        { key: 'copy', label: '复制到…' },
        { key: 'move', label: '移动到…' },
        { key: 'delete', label: '删除', danger: true, extra: 'Del' },
        ...(sendItems.length ? [{ type: 'divider' }, ...sendItems] : []),
      ],
      onClick: ({ key }) => {
        if (key === 'preview') openViewer(entry, listForPreview);
        else if (key === 'open') (isSearch ? openSearchHit(entry) : enterOrOpen(entry));
        else if (key === 'gotodir') revealSearchHit(entry);
        else if (key === 'rename') {
          if (single) (isSearch ? renameFromSearch(entry) : startRename(entry));
          else { setBatchItems(multiList); setBatchMode('template'); setBatchOpen(true); }
        } else if (key === 'ai-rename') {
          setBatchItems(multiList);
          setBatchMode('ai');
          setBatchOpen(true);
        } else if (key === 'mark-dir') (isMarkedPath(entry.path) ? removeMarkAt(entry.path) : addMarkAt(entry.path));
        else if (key === 'extract-sub') doExtract(entry, 'subfolder');
        else if (key === 'extract-here') doExtract(entry, 'here');
        else if (key === 'clip-cut') copySelection('cut');
        else if (key === 'clip-copy') copySelection('copy');
        else if (key === 'paste') pasteClip();
        else if (key === 'reveal') doReveal(entry);
        else if (key === 'copy-path') doCopyPath(entry);
        else if (key === 'copy' || key === 'move') { setDestOp({ op: key, entries: multiList }); setDestDir(''); }
        else if (key === 'delete') doDelete(multiList);
        else if (key.startsWith('to-')) sendByKind(key, multiList);
      },
    };
  }, [sendMenuItems, countBy, isMarkedPath, openViewer, visibleFiles, openSearchHit, enterOrOpen, revealSearchHit, renameFromSearch, startRename, removeMarkAt, addMarkAt, doExtract, copySelection, pasteClip, doReveal, doCopyPath, doDelete, sendByKind]);

  const onRowContextMenu = useCallback((ev, entry) => {
    ev.preventDefault();
    ev.stopPropagation();
    let multi = sel.has(entry.name) && selectedEntries.length ? selectedEntries : [entry];
    if (!sel.has(entry.name)) {
      setActiveName(entry.name);
      setSel(new Set([entry.name]));
      anchorRef.current = entry.name;
      multi = [entry];
    }
    setCtxMenu({ x: ev.clientX, y: ev.clientY, menu: buildRowMenu(entry, multi, false, visibleFiles) });
  }, [sel, selectedEntries, buildRowMenu, visibleFiles]);

  const onSearchContextMenu = useCallback((ev, hit, index, list) => {
    ev.preventDefault();
    ev.stopPropagation();
    let multi = sSel.has(hit.path) && selectedSearch.length ? selectedSearch : [hit];
    if (!sSel.has(hit.path)) {
      setSActive(index);
      setSSel(new Set([hit.path]));
      sAnchorRef.current = hit.path;
      multi = [hit];
    }
    setCtxMenu({ x: ev.clientX, y: ev.clientY, menu: buildRowMenu(hit, multi, true, list) });
  }, [sSel, selectedSearch, buildRowMenu]);

  /* ---------- 索引配置弹窗操作 ---------- */

  const fixedDrives = useMemo(
    () => (home.drives || []).filter((d) => d.type === '本地磁盘').map((d) => d.path),
    [home.drives]);

  const openRoots = useCallback((prefillWhole) => {
    setRootDraft(prefillWhole === true ? fixedDrives.slice() : (idx?.roots || []).slice());
    setIntervalMin(idx?.auto_interval_min ?? 60);
    setExcludesText((idx?.custom_excludes || []).join(', '));
    setContentRoots((idx?.content_roots || []).slice());
    setBudgetMb(idx?.content_budget_mb ?? 1024);
    setRootInput('');
    setRootsOpen(true);
  }, [idx, fixedDrives]);

  const saveIndexCfg = async (start) => {
    if (start && !rootDraft.length) { message.warning('请先添加要索引的目录'); return; }
    setBusy(true);
    try {
      await api('POST', '/api/files/index/cfg', {
        roots: rootDraft,
        auto_interval_min: intervalMin,
        custom_excludes: excludesText.split(/[,，]/).map((x) => x.trim()).filter(Boolean),
        content_roots: contentRoots.filter((c) => rootDraft.some((r) => r.toLowerCase() === c.toLowerCase())),
        content_budget_mb: budgetMb,
      });
      if (start) {
        await api('POST', '/api/files/index/start', { roots: rootDraft });
        const d = await refreshIndex();
        if (d?.running) message.success('索引已开始，可继续浏览');
        else if (d?.count) message.success(`索引已就绪，共 ${d.count} 项`);
      } else {
        message.success('索引设置已保存');
        await refreshIndex();
      }
      setRootsOpen(false);
    } catch (e) { message.error(e.message || '保存失败'); }
    finally { setBusy(false); }
  };

  const stopIndex = () => {
    if (stopping) return;
    setStopping(true);
    stopNoticeRef.current = true;
    api('POST', '/api/files/index/stop', {}).catch(() => { setStopping(false); stopNoticeRef.current = false; });
  };

  const optimizeIndex = async () => {
    try {
      await api('POST', '/api/files/index/optimize', {});
      optNoticeRef.current = true;
      setIdx((cur) => ({
        ...(cur || {}),
        running: true,
        phase: 'optimizing',
        percent: 8,
        elapsed_sec: 0,
        current: '准备优化索引库…',
        error: '',
      }));
      message.info('已开始优化压缩，进度会在弹窗顶部实时显示');
      await refreshIndex();
    } catch (e) {
      optNoticeRef.current = false;
      message.error(e.message || '优化请求失败');
    }
  };

  const clearIndex = () => modal.confirm({
    title: '删除整个搜索索引？',
    content: `将清空 ${Number(idx?.count || 0).toLocaleString()} 项索引数据并压缩数据库。`,
    okText: '删除索引',
    okButtonProps: { danger: true },
    onOk: async () => {
      await api('POST', '/api/files/index/clear', {});
      message.success('已开始删除索引');
      await refreshIndex();
    },
  });

  const handleSort = (key) => {
    if (sortKey === key) setSortDir((d) => -d);
    else { setSortKey(key); setSortDir(key === 'name' || key === 'kind' ? 1 : -1); }
  };

  const crumbs = useMemo(() => segmentsOf(loc?.path || ''), [loc]);
  const hlTokens = useMemo(() => nameTokensOf(searchQ), [searchQ]);
  const one = selectedEntries.length === 1 ? selectedEntries[0] : null;
  const moreMenu = useMemo(
    () => (selectedEntries.length ? buildRowMenu(selectedEntries[0], selectedEntries, false, visibleFiles) : { items: [] }),
    [selectedEntries, buildRowMenu, visibleFiles],
  );

  const createMenu = {
    items: [
      { key: 'dir', label: '新建文件夹', icon: <FolderAddOutlined /> },
      { key: 'txt', label: '新建文本文档 (.txt)', icon: <FileAddOutlined /> },
      { key: 'md', label: '新建 Markdown (.md)', icon: <FileAddOutlined /> },
    ],
    onClick: ({ key }) => setCreateDlg({
      kind: key,
      name: key === 'dir' ? '新建文件夹' : (key === 'md' ? '未命名.md' : '新建文本文档.txt'),
    }),
  };

  return (
    <div className="page files-screen">
      <PageHead
        icon={<FolderOutlined />}
        title="文件管理"
        sub="多标签浏览、预览与整理 · 拖拽直移 · 回收站保护 · 全盘秒搜"
        acts={(
          <>
            {undoStack.length > 0 && (
              <Tooltip title={`撤销：${undoStack[undoStack.length - 1].label}（Ctrl+Z）`}>
                <Button icon={<UndoOutlined />} onClick={performUndo}>撤销</Button>
              </Tooltip>
            )}
            <AiModelControl scene="files" />
            <Tooltip title="右侧信息预览栏（Alt+P）">
              <Button
                icon={<InfoCircleOutlined />}
                type={inspectorOpen ? 'primary' : 'default'}
                ghost={inspectorOpen}
                onClick={() => setInspectorOpen((v) => !v)}
              />
            </Tooltip>
            <Button icon={<ReloadOutlined />} onClick={reload} loading={loading && !!loc}>刷新</Button>
          </>
        )}
        tools={(
          <div className="fm-tools">
            <SearchInput
              ref={searchRef}
              className="fm-search"
              placeholder="全盘搜索：名称 / 拼音 / ext:pdf size:>10M（Ctrl+K）"
              value={searchQ}
              onChange={(e) => setSearchQ(e.target.value)}
              onKeyDown={(ev) => {
                if (ev.key === 'Escape' && searchQ) { ev.preventDefault(); leaveSearch(); }
              }}
            />
            <button
              type="button"
              className={`fm-idx-chip${idx?.running ? ' running' : ''}${idx?.count ? '' : ' empty'}`}
              onClick={() => openRoots(false)}
            >
              <DatabaseOutlined />
              <span>
                {idx?.running
                  ? (idx.phase === 'clearing' ? '删除中…' : idx.phase === 'optimizing' ? '优化中…' : `索引中 ${Number(idx.scanned || 0).toLocaleString()}`)
                  : (idx?.count ? `索引 ${Number(idx.count).toLocaleString()}` : '建立索引')}
              </span>
            </button>
          </div>
        )}
      />

      {idx?.running ? (
        <div className="fm-index-bar">
          <span>
            {idx.phase === 'clearing' ? '正在删除索引…'
              : idx.phase === 'optimizing' ? '正在优化压缩索引库（FTS 段合并 + VACUUM）…'
                : `正在建立索引：已扫描 ${idx.scanned} 项`}
          </span>
          {idx.phase !== 'clearing' && idx.phase !== 'optimizing' && (
            <Button size="small" onClick={stopIndex} loading={stopping || idx.stopping}>停止</Button>
          )}
        </div>
      ) : (!searchRes && idx && !idx.count && !idx.last_at) ? (
        <div className="fm-index-bar">
          <span>本地搜索尚未建立索引，建立后即可全盘秒搜。</span>
          <span className="fm-bar-acts">
            <Button size="small" onClick={() => openRoots(false)}>自定义目录</Button>
            <Button size="small" type="primary" ghost onClick={() => openRoots(true)}>全盘建立索引</Button>
          </span>
        </div>
      ) : null}

      <div className={`fmx${inspectorOpen && loc && !searchRes ? ' has-ins' : ''}`}>
        <FmSidebar
          home={home}
          locPath={loc?.path || ''}
          marks={marks}
          marked={marked}
          onBrowse={browseTo}
          onAddMark={addMarkAt}
          onRemoveMark={removeMarkAt}
          onDropToDir={(items, dst, op) => runTransfer(op, items, dst)}
        />

        <section className="fm-main">
          {tabs.length > 1 && (
            <FmTabsBar
              tabs={tabs}
              activeId={activeTab?.id}
              onSwitch={switchTab}
              onAdd={() => addTab(loc?.path || '')}
              onClose={closeTab}
              onDropOnTab={(items, dst, op) => runTransfer(op, items, dst)}
            />
          )}

          {searchRes ? (
            <FmSearchView
              searchRes={searchRes}
              searching={searching}
              idx={idx}
              hlTokens={hlTokens}
              sActive={sActive}
              sSel={sSel}
              cutPaths={cutPaths}
              listRef={listRef}
              onKeyDown={onSearchKey}
              onClearSel={() => { setSActive(-1); setSSel(new Set()); }}
              onRowClick={handleSearchRowClick}
              onContextMenu={onSearchContextMenu}
              onOpenHit={openSearchHit}
              onRevealHit={revealSearchHit}
              onCopyMove={(op, list) => { setDestOp({ op, entries: list }); setDestDir(''); }}
              onDelete={doDelete}
              selectedSearch={selectedSearch}
            />
          ) : loc ? (
            <>
              <FmAddressBar
                path={loc.path}
                parent={loc.parent}
                crumbs={crumbs}
                canBack={!!activeTab && activeTab.histIdx > 0}
                canForward={!!activeTab && activeTab.histIdx < activeTab.history.length - 1}
                onBack={goBack}
                onForward={goForward}
                onHome={() => navigate('')}
                onNavigate={(p) => navigate(p)}
                editSignal={addrEditSig}
                filterValue={q}
                onFilterChange={setQ}
                filterRef={filterRef}
                showAddTab={tabs.length === 1}
                onAddTab={() => addTab(loc?.path || '')}
              />

              <div className="fm-bar">
                <Dropdown menu={createMenu} trigger={['click']}>
                  <Button type="primary" size="small" className="fm-btn-new" icon={<FolderAddOutlined />}>
                    新建 <DownOutlined />
                  </Button>
                </Dropdown>
                <span className="fm-bar-sep" />
                <div className="fm-bar-group">
                  <Button
                    type="text"
                    size="small"
                    icon={<RobotOutlined />}
                    disabled={!sel.size}
                    onClick={() => { setBatchItems(selectedEntries); setBatchMode('ai'); setBatchOpen(true); }}
                  >
                    AI 重命名
                  </Button>
                  <Button
                    type="text"
                    size="small"
                    icon={<EditOutlined />}
                    disabled={!sel.size}
                    onClick={() => {
                      if (sel.size === 1 && one) startRename(one);
                      else { setBatchItems(selectedEntries); setBatchMode('template'); setBatchOpen(true); }
                    }}
                  >
                    重命名
                  </Button>
                  <Button
                    type="text"
                    size="small"
                    danger
                    icon={<DeleteOutlined />}
                    disabled={!sel.size}
                    onClick={() => doDelete(selectedEntries)}
                  >
                    删除
                  </Button>
                  <Dropdown menu={moreMenu} trigger={['click']} disabled={!sel.size}>
                    <Button type="text" size="small" icon={<MoreOutlined />} disabled={!sel.size}>
                      更多{sel.size > 1 ? ` (${sel.size})` : ''} <DownOutlined />
                    </Button>
                  </Dropdown>
                </div>
                <span className="fm-bar-sep" />
                <Button type="text" size="small" icon={<PieChartOutlined />} onClick={() => setAnalysisOpen(true)}>
                  分析
                </Button>

                <span className="fm-spacer" />

                <div className="fm-bar-right">
                  <Select
                    size="small"
                    variant="filled"
                    className="fm-type-select"
                    value={typeFilter}
                    onChange={setTypeFilter}
                    suffixIcon={<FilterOutlined />}
                    options={TYPE_FILTERS.map((tf) => ({ value: tf.key, label: tf.label }))}
                  />
                  <Tooltip title={showHidden ? '当前显示隐藏项（点击隐藏）' : '显示隐藏 / 系统文件'}>
                    <Button
                      size="small"
                      type={showHidden ? 'primary' : 'text'}
                      ghost={showHidden}
                      icon={showHidden ? <EyeOutlined /> : <EyeInvisibleOutlined />}
                      onClick={() => setShowHidden((v) => !v)}
                    />
                  </Tooltip>
                  <Segmented
                    size="small"
                    value={viewMode}
                    onChange={setViewMode}
                    options={[
                      { value: 'list', icon: <UnorderedListOutlined />, title: '双行列表' },
                      { value: 'detail', icon: <TableOutlined />, title: '详情表格' },
                      { value: 'grid', icon: <AppstoreOutlined />, title: '缩略图网格' },
                    ]}
                  />
                </div>
              </div>

              <div className="fm-listwrap">
                {listSkel ? (
                  <div className="fm-skel" aria-label="加载中">
                    {[0, 1, 2, 3, 4, 5].map((i) => <div className="fm-skel-row" key={i} />)}
                  </div>
                ) : (
                  <FmFileView
                    locPath={loc.path}
                    visible={visible}
                    viewMode={viewMode}
                    sel={sel}
                    activeName={activeName}
                    cutPaths={cutPaths}
                    renaming={renaming}
                    setRenaming={setRenaming}
                    sortKey={sortKey}
                    sortDir={sortDir}
                    onSort={handleSort}
                    q={q || (typeFilter !== 'all' ? typeFilter : '')}
                    listRef={listRef}
                    onKeyDown={onListKey}
                    onRowClick={handleRowClick}
                    onDoubleClick={(entry) => { clearTimeout(renameTimerRef.current); enterOrOpen(entry); }}
                    onClearSel={() => { clearTimeout(renameTimerRef.current); setSel(new Set()); setActiveName(null); }}
                    onContextMenu={onRowContextMenu}
                    onCommitRename={commitRename}
                    onCancelRename={() => { setRenaming(null); listRef.current?.focus({ preventScroll: true }); }}
                    onDropToFolder={(items, dst, op) => runTransfer(op, items, dst)}
                    selectedEntries={selectedEntries}
                    onBoxSelect={(hits) => setSel(hits)}
                  />
                )}
              </div>

              <div className="fm-status">
                <span>共 {visible.length} 项</span>
                {sel.size ? <span> · 已选 {sel.size} 项</span> : null}
                <Dropdown
                  trigger={['click']}
                  menu={{
                    selectable: true,
                    selectedKeys: [sortKey],
                    items: Object.keys(SORT_LABELS).map((k) => ({
                      key: k,
                      label: `${SORT_LABELS[k]}${sortKey === k ? ` ${sortArrow(sortDir)}` : ''}`,
                    })),
                    onClick: ({ key }) => handleSort(key),
                  }}
                >
                  <button type="button" className="fm-sort-btn">
                    <SortAscendingOutlined /> {SORT_LABELS[sortKey]} {sortArrow(sortDir)}
                  </button>
                </Dropdown>
                {loc.truncated ? <span className="fm-warn"> · 已截断前 5000 项</span> : null}
                <span className="fm-spacer" />
                <span className="fm-status-tip fm-keys">
                  <span><kbd>拖拽</kbd>移动（Ctrl复制）</span>
                  <span><kbd>空格</kbd>预览</span>
                  <span><kbd>Alt+←/→</kbd>前进后退</span>
                  <span><kbd>Ctrl+L</kbd>地址栏</span>
                  <span><kbd>Alt+P</kbd>检视栏</span>
                </span>
              </div>
            </>
          ) : (
            <FmHome
              loading={loading}
              home={home}
              marks={marks}
              onOpenDir={(p) => navigate(p)}
              onOpenFile={(f) => api('POST', '/api/files/open', { path: f.path }).catch((e) => message.error(e.message))}
            />
          )}

          <BackToTop key={searchRes ? 'sr' : (loc?.path || 'home')} containerRef={listRef} threshold={240} />
        </section>

        {inspectorOpen && loc && !searchRes && (
          <FmInspector
            entry={activeEntry || one}
            selectedCount={sel.size}
            onClose={() => setInspectorOpen(false)}
            onPreview={(e) => openViewer(e)}
            onOpen={enterOrOpen}
            onReveal={doReveal}
            onCopyPath={doCopyPath}
          />
        )}
      </div>

      <FmContextMenu state={ctxMenu} onClose={closeCtx} />

      {viewer != null && viewerList[viewer] ? createPortal(
        <div className="fm-viewer" onMouseDown={(e) => { if (e.target === e.currentTarget) setViewer(null); }}>
          <div className={`fm-viewer-card${previewExpanded ? ' pv-wide' : ''}`}
            data-pv-kind={previewProfile(viewerList[viewer])}>
            <PreviewFrame
              file={viewerList[viewer]}
              position={viewer + 1}
              total={viewerList.length}
              onRefresh={refreshPreview}
              onStep={(delta) => setViewer((v) => Math.max(0, Math.min(viewerList.length - 1, v + delta)))}
              onOpen={enterOrOpen}
              onReveal={doReveal}
              onCopyPath={doCopyPath}
              expanded={previewExpanded}
              onExpand={() => setPreviewExpanded((v) => !v)}
              onClose={() => setViewer(null)}
            />
          </div>
        </div>,
        document.body,
      ) : null}

      <Modal
        title={createDlg?.kind === 'dir' ? '新建文件夹' : (createDlg?.kind === 'md' ? '新建 Markdown' : '新建文本文档')}
        open={!!createDlg}
        onOk={doCreate}
        confirmLoading={busy}
        okText="创建"
        cancelText="取消"
        onCancel={() => setCreateDlg(null)}
      >
        <Input
          value={createDlg?.name || ''}
          onChange={(e) => setCreateDlg((d) => ({ ...d, name: e.target.value }))}
          maxLength={200}
          onPressEnter={doCreate}
          autoFocus
        />
      </Modal>

      <Modal
        title={destOp?.op === 'move' ? '移动到…' : '复制到…'}
        open={!!destOp}
        onOk={async () => {
          if (!destOp || !String(destDir || '').trim()) return;
          await runTransfer(destOp.op, destOp.entries || [], String(destDir).trim());
          setDestOp(null); setDestDir('');
        }}
        confirmLoading={busy}
        okText={destOp?.op === 'move' ? '移动' : '复制'}
        cancelText="取消"
        onCancel={() => { setDestOp(null); setDestDir(''); }}
      >
        <div className="fm-confirm">
          <div className="fm-confirm-row">已选 {destOp?.entries?.length || 0} 项</div>
          <div className="fm-dest-row">
            <Input value={destDir} onChange={(e) => setDestDir(e.target.value)} placeholder="目标文件夹绝对路径" />
            <Button
              icon={<FolderOpenOutlined />}
              onClick={async () => {
                const dir = await window.pywebview?.api?.pick_folder?.(destDir || loc?.path || '');
                if (dir) setDestDir(dir);
              }}
            >
              选择
            </Button>
          </div>
          <div className="fm-confirm-note">重名时自动加「 (2)」后缀，不会覆盖现有文件</div>
        </div>
      </Modal>

      <FmIndexModal
        open={rootsOpen}
        onCancel={() => setRootsOpen(false)}
        idx={idx}
        busy={busy}
        rootDraft={rootDraft}
        setRootDraft={setRootDraft}
        rootInput={rootInput}
        setRootInput={setRootInput}
        intervalMin={intervalMin}
        setIntervalMin={setIntervalMin}
        excludesText={excludesText}
        setExcludesText={setExcludesText}
        contentRoots={contentRoots}
        setContentRoots={setContentRoots}
        budgetMb={budgetMb}
        setBudgetMb={setBudgetMb}
        onClear={clearIndex}
        onOptimize={optimizeIndex}
        onSave={saveIndexCfg}
        onAddWholeDisks={() => setRootDraft((prev) => Array.from(new Set([...prev, ...fixedDrives])))}
        onPickRoot={async () => {
          const dir = await window.pywebview?.api?.pick_folder?.((idx?.roots || [])[0] || '');
          if (dir) setRootDraft((prev) => (prev.some((r) => r.toLowerCase() === dir.toLowerCase()) ? prev : [...prev, dir]));
        }}
        onAddManual={() => {
          const v = rootInput.trim();
          if (v) {
            setRootDraft((prev) => (prev.some((r) => r.toLowerCase() === v.toLowerCase()) ? prev : [...prev, v]));
            setRootInput('');
          }
        }}
      />

      <FmRenameModal
        open={batchOpen}
        entries={batchItems.length ? batchItems : selectedEntries}
        initialMode={batchMode}
        onClose={() => setBatchOpen(false)}
        onDone={(undoPairs) => {
          if (Array.isArray(undoPairs) && undoPairs.length) {
            const runUndo = async () => {
              for (const p of undoPairs) {
                await api('POST', '/api/files/rename', { path: p.newPath, name: p.oldName });
              }
            };
            pushUndo({
              label: `批量重命名 ${undoPairs.length} 项`,
              run: runUndo,
            });
            const key = `fm-rename-undo-${Date.now()}`;
            message.success({
              key,
              duration: 7,
              content: (
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 10 }}>
                  <span>已重命名 {undoPairs.length} 项</span>
                  <button
                    type="button"
                    className="fm-toast-undo"
                    onClick={async () => {
                      message.destroy(key);
                      try {
                        await runUndo();
                        message.success(`已撤销 ${undoPairs.length} 项重命名`);
                        refreshAfterWrite();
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
          refreshAfterWrite();
        }}
      />
      <FmAnalysisModal open={analysisOpen} initialDir={loc?.path || ''} onClose={() => setAnalysisOpen(false)} onNavigate={(p) => navigate(p)} />

      {(slotNotice || pdfNotice) ? (
        <div className="fm-notices">
          {slotNotice && slotDismissed !== slotNotice.fp ? (
            <div className="fm-cmp-notice">
              <DiffOutlined className="fm-cmp-notice-ico" />
              <span>内容对比 {slotNotice.n}/2 · {slotNotice.label}{slotNotice.ready ? ' · 已就位' : ''}</span>
              {slotNotice.ready ? <Button size="small" type="primary" onClick={() => go('#/compare')}>去对比</Button> : null}
              <Button size="small" type="text" icon={<CloseOutlined />} onClick={() => setSlotDismissed(slotNotice.fp)} />
            </div>
          ) : null}
          {pdfNotice && pdfDismissed !== `pdf-${pdfNotice.total}` ? (
            <div className="fm-cmp-notice">
              <FilePdfOutlined className="fm-cmp-notice-ico" />
              <span>PDF 工具：{pdfNotice.pdf ? `${pdfNotice.pdf} 个 PDF` : ''}{pdfNotice.pdf && pdfNotice.img ? ' · ' : ''}{pdfNotice.img ? `${pdfNotice.img} 张图片` : ''}</span>
              <Button size="small" type="primary" onClick={() => go('#/pdftools')}>去处理</Button>
              <Button size="small" type="text" icon={<CloseOutlined />} onClick={() => setPdfDismissed(`pdf-${pdfNotice.total}`)} />
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
