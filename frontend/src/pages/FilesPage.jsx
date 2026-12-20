/* 文件管理（工具箱工具页）：左侧常用位置 / 中间列表 / 右侧预览的三栏工作台。

   交互对齐资源管理器：单击选中（Ctrl 多选 / Shift 连选）、双击进入或打开、
   ↑↓ 移动、空格浮层预览（←→ 切换）、选中后再单击名称进改名（资源管理器同款
   慢二次单击，F2 同效）；操作按钮常驻工具栏不藏 hover。
   删除走回收站（后端保证）；「发去工具」把选中文件交棒给图片处理 / 二维码 /
   内容对比（先登记单文件白名单再带 ?in= 跳转）。 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { App as AntApp, Button, Dropdown, Input, InputNumber, Modal, Switch, Tooltip } from 'antd';
import {
  ArrowUpOutlined, CloseOutlined, DatabaseOutlined, DeleteOutlined, DiffOutlined,
  DownOutlined, FolderAddOutlined,
  FolderOpenOutlined, FolderOutlined, MoreOutlined, PieChartOutlined, ReloadOutlined,
  SearchOutlined, SortAscendingOutlined,
  StarFilled, StarOutlined, EditOutlined,
  HddOutlined, DesktopOutlined, FileOutlined, FilePdfOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { allowUserPath } from '../lib/util.js';
import PageHead from '../components/PageHead.jsx';
import { useSkeleton, BackToTop } from '../lib/ui.jsx';
import PreviewFrame from '../features/files/PreviewFrame.jsx';
import FmRenameModal from '../features/files/FmRenameModal.jsx';
import FmAnalysisModal from '../features/files/FmAnalysisModal.jsx';
import {
  baseName, cmpSlotEmpty, fmIcon, fmKindLabel, fmtStamp, joinPath, loadCmpSlots, loadMarks,
  nameTokensOf, placeCmpSlots, saveCmpSlots, saveMarks, segmentsOf, tailPath,
  addPdfInbox, pdfInboxCounts,
} from '../features/files/fmShared.jsx';
import { Hi } from '../lib/search.jsx';
import { fmtBytes } from './upload/constants.jsx';
import '../styles/files.css';

const samePath = (a, b) => String(a || '').toLowerCase().replace(/[\\/]+$/, '')
  === String(b || '').toLowerCase().replace(/[\\/]+$/, '');

const SORT_LABELS = { name: '名称', size: '大小', mtime: '修改时间' };
const sortArrow = (dir) => (dir > 0 ? '↑' : '↓');

export default function FilesPage({ go }) {
  const { message, modal } = AntApp.useApp();

  const [loc, setLoc] = useState(null);            // {path, parent, entries, truncated} | null（=起始页）
  const [home, setHome] = useState({ drives: [], quick: [] });
  const [loading, setLoading] = useState(true);
  const [sel, setSel] = useState(() => new Set()); // 选中的 entry name
  const [activeName, setActiveName] = useState(null);
  const [q, setQ] = useState('');
  const [showHidden, setShowHidden] = useState(false);
  const [sortKey, setSortKey] = useState('name');  // name | size | mtime
  const [sortDir, setSortDir] = useState(1);
  const [marks, setMarks] = useState(loadMarks);
  const [viewer, setViewer] = useState(null);
  const [viewerList, setViewerList] = useState([]);
  const [previewExpanded, setPreviewExpanded] = useState(false);
  const [mkdirOpen, setMkdirOpen] = useState(false);
  const [mkdirName, setMkdirName] = useState('新建文件夹');
  const [renaming, setRenaming] = useState(null);   // 行内改名 {key, value}
  const renameGuard = useRef(false);
  const [destOp, setDestOp] = useState(null);      // {op: 'copy'|'move', entries: []}
  const [destDir, setDestDir] = useState('');
  const [busy, setBusy] = useState(false);

  /* 索引搜索（Phase 2）：searchRes 非空 = 结果视图；null = 浏览视图 */
  const [searchQ, setSearchQ] = useState('');
  const [searchRes, setSearchRes] = useState(null);
  const [searching, setSearching] = useState(false);
  const [sActive, setSActive] = useState(-1);
  const [sSel, setSSel] = useState(() => new Set()); // 搜索结果选中（path 为键，跨目录重名不冲突）
  const [clip, setClip] = useState(null);          // 文件剪贴板 {op:'copy'|'cut', items:[{path,name,is_dir}]}
  const [idx, setIdx] = useState(null);            // /api/files/index/status 快照
  const [stopping, setStopping] = useState(false); // 停止请求已发出、线程还没退
  const stopNoticeRef = useRef(false);
  const [rootsOpen, setRootsOpen] = useState(false);
  const [rootDraft, setRootDraft] = useState([]);
  const [rootInput, setRootInput] = useState('');
  const [intervalMin, setIntervalMin] = useState(60);
  const [excludesText, setExcludesText] = useState('');
  const [contentRoots, setContentRoots] = useState([]);  // 开启正文索引的根（按根开关）
  const [budgetMb, setBudgetMb] = useState(1024);        // 正文索引预算（MB，0=不限）
  const [batchOpen, setBatchOpen] = useState(false);
  const [analysisOpen, setAnalysisOpen] = useState(false);
  const [slotTick, setSlotTick] = useState(0);      // 对比槽位变更信号（常驻通知卡跟着刷新）
  const [slotDismissed, setSlotDismissed] = useState('');   // 已收起的状态指纹（槽位再变会重新出现）
  const [pdfTick, setPdfTick] = useState(0);        // PDF 收集篮变更信号
  const [pdfDismissed, setPdfDismissed] = useState('');
  const searchTimer = useRef(null);
  const searchSeq = useRef(0);             // 搜索请求序号：退出搜索/换词后丢弃迟到的旧结果
  const pendingFocusRef = useRef(null);
  const pendingRenameRef = useRef(null);   // 「搜索结果里改名」：跳到所在目录后再触发行内改名

  const listRef = useRef(null);
  const anchorRef = useRef(null);
  const sAnchorRef = useRef(null);         // 搜索结果 Shift 连选的锚点（path）
  const SLOW_CLICK_MS = 500;               // 「选中后再单击改名」的判据：约等于系统双击间隔
  const renameTimerRef = useRef(null);     // 慢二次单击的改名定时器（到期才进改名，双击交给 dblclick）
  const lastClickRef = useRef(null);       // 上一次行内单击 {name, at}——区分双击前奏与慢二次单击
  const selRef = useRef(sel);              // 定时器回调要看「此刻」是不是仍是这行的单选
  useEffect(() => { selRef.current = sel; }, [sel]);
  useEffect(() => () => clearTimeout(renameTimerRef.current), []);   // 卸载清理

  /* ---------- 数据加载 ---------- */

  const load = useCallback(async (path) => {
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
        setViewer(null);
        anchorRef.current = null;
      }
    } catch (e) {
      message.error(e.message || '读取失败');
    } finally {
      setLoading(false);
    }
  }, [message]);

  useEffect(() => { load(''); }, [load]);

  /* ---------- 索引：状态轮询 + 搜索 ---------- */

  const refreshIndex = useCallback(async () => {
    try {
      const d = await api('GET', '/api/files/index/status');
      setIdx(d);
      return d;
    } catch {
      return null;   // 拿不到状态不挡页面；搜索区会给出「未建立」提示
    }
  }, []);

  useEffect(() => { refreshIndex(); }, [refreshIndex]);

  /* 索引运行中每秒半拍刷新进度；连续 3 次失败收尾（别让界面永远转圈） */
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
          setIdx((cur) => ({ ...(cur || {}), running: false, phase: 'error',
                             error: '状态查询失败（后端可能重启过）' }));
        }
      }
    }, 1200);
    return () => clearInterval(t);
  }, [idx?.running]);

  /* 停止请求发出后等轮询确认收尾：线程真正退出（phase=stopped）才给回执 */
  useEffect(() => {
    if (idx?.running) return;
    if (stopping) setStopping(false);
    if (stopNoticeRef.current) {
      stopNoticeRef.current = false;
      if (idx?.phase === 'stopped') message.success('索引已停止，已扫描的部分会保留');
    }
  }, [idx?.running, idx?.phase, stopping, message]);

  const runSearch = useCallback(async (text) => {
    const q = String(text || '').trim();
    // 每次进入搜索先领号：请求回来时若号已过期（用户已清空/换词/点了侧栏跳目录），
    // 直接丢弃——否则迟到的响应会把刚跳进去的目录视图又顶回结果列表
    const seq = (searchSeq.current += 1);
    if (!q) {
      setSearchRes(null);
      setSearching(false);
      setSActive(-1);
      setSSel(new Set());
      setViewer(null);
      return;
    }
    setSearching(true);
    try {
      const d = await api('GET', `/api/files/search?q=${encodeURIComponent(q)}`);
      if (seq !== searchSeq.current) return;
      setSearchRes({ results: d.results || [], parsed: d.parsed, total: d.total || 0 });
      setSActive(-1);
      setSSel(new Set());          // 新一批结果：旧的 path 选中不再对应任何行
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

  /* 从搜索结果「定位 / 改名」跳回目录后，把光标落到目标文件上（改名再加一步行内编辑） */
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

  /* 搜索结果视图优先级最高（searchRes 非空就显示结果）：进目录 / 定位必须先
     清搜索退出结果视图，否则 load() 了但界面纹丝不动——「双击没反应」的真因 */
  const leaveSearch = useCallback(() => {
    searchSeq.current += 1;      // 在途搜索的响应立刻作废（否则迟到结果把目录视图顶回结果列表）
    setSearchQ('');
    setSearchRes(null);
    setSearching(false);
  }, []);

  /* 左栏（位置 / 驱动器 / 书签）跳转统一走这里：点侧栏 = 明确「要去那个目录」，
     所以先退出搜索再加载。只 load() 不清搜索的话，结果视图优先级更高会把目录盖住
     ——用户看到的就是「点了没反应」（2026-10 反馈） */
  const browseTo = useCallback((path) => {
    leaveSearch();
    load(path);
  }, [leaveSearch, load]);

  const openSearchHit = useCallback((hit) => {
    if (hit.is_dir) {
      browseTo(hit.path);
      return;
    }
    api('POST', '/api/files/open', { path: hit.path })
      .catch((e) => message.error(e.message || '打开失败'));
  }, [browseTo, message]);

  const revealSearchHit = useCallback((hit) => {
    if (!hit.dir) {
      message.info('该位置没有上一级目录');
      return;
    }
    pendingFocusRef.current = hit.name;
    browseTo(hit.dir);
  }, [browseTo, message]);

  /* 搜索结果里改名没有行可编——跳到所在目录，落位后由既有的行内改名接管 */
  const renameFromSearch = useCallback((hit) => {
    if (!hit.dir) {
      message.info('该位置没有上一级目录，无法定位改名');
      return;
    }
    pendingFocusRef.current = hit.name;
    pendingRenameRef.current = hit.name;
    browseTo(hit.dir);
  }, [browseTo, message]);

  const stopIndex = useCallback(() => {
    if (stopping) return;
    setStopping(true);
    stopNoticeRef.current = true;
    api('POST', '/api/files/index/stop', {})
      .then(() => message.info('正在停止：当前目录收尾后退出，已扫描的部分会保留'))
      .catch(() => {
        setStopping(false);
        stopNoticeRef.current = false;
        message.warning('停止请求失败，可稍后重试');
      });
  }, [message, stopping]);

  /* 删除整个索引（后台 job：清行 + 压缩索引库释放磁盘；进度走 status 轮询） */
  const clearIndex = useCallback(() => {
    modal.confirm({
      title: '删除整个搜索索引？',
      content: (
        <div className="fm-confirm">
          <div className="fm-confirm-row">
            将清空已收录的 {Number(idx?.count || 0).toLocaleString()} 项索引数据，
            并压缩索引数据库、立即释放磁盘空间。
          </div>
          <div className="fm-confirm-note">
            删除后名称 / 拼音 / 「内容:」检索在重新建立索引前不可用，可随时重建。
          </div>
        </div>
      ),
      okText: '删除索引',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api('POST', '/api/files/index/clear', {});
          message.success('已开始删除索引');
        } catch (e) {
          message.error(e.message || '删除失败');
        }
        await refreshIndex();
      },
    });
  }, [idx, refreshIndex, message, modal]);

  const rebuildIndex = useCallback(() => {
    // schema 升级后旧索引已被清空：横幅上的一键重建（后端 rebuild=true 先清再全量）
    modal.confirm({
      title: '重建本地搜索索引',
      content: (
        <div className="fm-confirm">
          <div className="fm-confirm-row">
            索引结构已升级，需要按当前目录设置全量重建（期间搜索暂不可用，
            重建耗时按索引规模约数十秒到几分钟）。
          </div>
        </div>
      ),
      okText: '开始重建',
      onOk: async () => {
        try {
          await api('POST', '/api/files/index/start', { rebuild: true });
          message.success('重建已开始');
        } catch (e) {
          message.error(e.message || '重建失败');
        }
        await refreshIndex();
      },
    });
  }, [refreshIndex, message, modal]);

  /* 起始页也要有「位置」：进过目录后回不去的场景不存在（左栏常驻），不设额外返回 */

  /* ---------- 派生：过滤 + 排序 ---------- */

  const visible = useMemo(() => {
    const key = String(q || '').trim().toLowerCase();
    const base = (loc?.entries || []).filter((e) => (showHidden || !e.hidden)
      && (!key || e.name.toLowerCase().includes(key)));
    const out = [...base];
    out.sort((a, b) => {
      if (a.is_dir !== b.is_dir) return a.is_dir ? -1 : 1;   // 目录恒在前
      let r = 0;
      if (sortKey === 'size') r = (a.size || 0) - (b.size || 0);
      else if (sortKey === 'mtime') r = (a.mtime || 0) - (b.mtime || 0);
      else r = a.name.localeCompare(b.name, 'zh-Hans-CN', { numeric: true, sensitivity: 'base' });
      return sortDir * r;
    });
    return out;
  }, [loc, q, showHidden, sortKey, sortDir]);

  const visibleFiles = useMemo(() => visible.filter((e) => !e.is_dir), [visible]);
  /* 过滤词 / 隐藏项一变，部分选中行就看不见了；留着「隐藏的选中项」会让工具栏
     仍然可点、状态条还报「已选 N 项」——直接清掉，和切目录的口径一致 */
  useEffect(() => { setSel(new Set()); setActiveName(null); }, [q, showHidden]);

  const selectedEntries = useMemo(() => visible.filter((e) => sel.has(e.name)), [visible, sel]);
  const selectedSearch = useMemo(
    () => (searchRes?.results || []).filter((h) => sSel.has(h.path)), [searchRes, sSel]);
  const activeEntry = useMemo(
    () => visible.find((e) => e.name === activeName) || null, [visible, activeName]);
  /* 剪切态在列表里灰显（Explorer 同款）——让「剪了还没粘」看得见 */
  const cutPaths = useMemo(
    () => (clip?.op === 'cut'
      ? new Set(clip.items.map((i) => String(i.path).toLowerCase()))
      : null),
    [clip]);
  const listSkel = useSkeleton(loading && !!loc, { delay: 200, minShow: 260 });

  /* 进入目录后把键盘焦点交给列表（资源管理器同款）：进来就能直接 ↑↓ / 空格 / Ctrl+A / Ctrl+V，
     不然双击导航后焦点落在 body 上，所有快捷键全哑（2026-10 实测）。行内改名激活时不抢焦点 */
  useEffect(() => {
    if (loc && !listSkel && !renaming) listRef.current?.focus({ preventScroll: true });
  }, [loc, listSkel, renaming]);

  /* ---------- 内容对比收集通知（常驻小卡：1/2 提醒、2/2 出「去对比」） ---------- */

  /* 槽位在对比页也可能被改（清空/交换），回到本页时靠挂载重读；本页内发送后 slotTick 自增刷新 */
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

  /* 挂载后重读一次槽位/收集篮：从对比页返回时，那边的「退出即清空」发生在本次提交的清理阶段，
     晚于本页首帧渲染（memo 会读到清空前的旧值）——tick 自增触发重推导，卡片不会闪旧状态 */
  useEffect(() => { setSlotTick((x) => x + 1); setPdfTick((x) => x + 1); }, []);

  /* PDF 工具收集篮（发去 PDF 工具跨目录累积）：有内容就挂常驻卡，点「去处理」去 PDF 工具页消费 */
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const pdfNotice = useMemo(() => {
    const c = pdfInboxCounts();
    return c.total ? c : null;
  }, [pdfTick]);

  /* ---------- 基础动作 ---------- */

  const reload = useCallback(() => load(loc?.path || ''), [load, loc]);

  const enterOrOpen = useCallback((entry) => {
    if (entry.is_dir) {
      load(entry.path);
      return;
    }
    api('POST', '/api/files/open', { path: entry.path })
      .catch((e) => message.error(e.message || '打开失败'));
  }, [load, message]);

  const doOpen = enterOrOpen;

  const doReveal = useCallback((entry) => {
    api('POST', '/api/files/reveal', { path: entry.path })
      .catch((e) => message.error(e.message || '定位失败'));
  }, [message]);

  const doCopyPath = useCallback(async (entry) => {
    try {
      await navigator.clipboard.writeText(entry.path);
      message.success('已复制路径');
    } catch {
      message.warning('复制失败，请手动复制');
    }
  }, [message]);

  /* ---------- 发去工具（多选按目标语义分发） ---------- */

  const sendToRows = useCallback(async (target, items, note) => {
    const list = (items || []).filter(Boolean);
    if (!list.length) return undefined;
    await Promise.all(list.map((e) => allowUserPath(e.path)));   // 目标页媒体流按路径回显，先登记白名单
    if (note) message.info(note);
    const qs = list.map((e) => `in=${encodeURIComponent(e.path)}`).join('&');
    go(`${target}?${qs}`);
    return undefined;
  }, [go, message]);

  /* 目标页的语义不同：图片/音频/视频只收对应类型（混选时过滤并告知）、二维码一次一张、
     对比 1-2 个（填 A/B 槽，多于两个直接拦下——静默吞掉选择更糟） */
  const sendByKind = useCallback(async (key, rows) => {
    const files = (rows || []).filter((e) => e && !e.is_dir);
    if (!files.length) return undefined;
    if (key === 'to-compare') {
      if (files.length > 2) {
        message.warning(`内容对比一次对比两个文件——当前选中 ${files.length} 个`);
        return undefined;
      }
      await Promise.all(files.map((e) => allowUserPath(e.path)));   // 对比页按路径回显，先登记白名单
      // 槽位直接写 localStorage：单个发送不跳转，对比页不会挂载，落位只能在这边做
      const plan = placeCmpSlots(loadCmpSlots(), files.map((e) => e.path));
      if (plan.placed) {
        saveCmpSlots(plan.next);
        setSlotTick((x) => x + 1);   // 常驻通知卡刷新（1/2 → 2/2）
      }
      // 反馈走页面里的常驻小卡（1/2 提醒 → 2/2 出「去对比」）；这里只报「没放进去」的异常。
      // 一次勾选两个才自动跳转——单个发送留在文件页慢慢收集（用户点名口径）
      if (plan.leftover > 0) {
        message.info(plan.placed
          ? `已填入 ${plan.placed} 个；对比页两格已满，其余 ${plan.leftover} 个未覆盖`
          : '对比页 A / B 已就位——本次发送未覆盖已选好的文件');
      } else if (files.length === 2) {
        message.success('A / B 已就位，可以开始对比');
      }
      if (files.length === 2) go('#/compare');
      return undefined;
    }
    if (key === 'to-json') {
      const hit = files.filter((e) => /\.(json|jsonl|ndjson|jsonc)$/i.test(e.name || e.path || ''));
      if (!hit.length) {
        message.warning('选中的文件里没有 JSON / JSONL / JSONC');
        return undefined;
      }
      await sendToRows('#/json', hit,
        hit.length > 1 ? `已发送 ${hit.length} 个文件到 JSON 处理` : undefined);
      return undefined;
    }
    if (key === 'to-pdf') {
      const hit = files.filter((e) => e.kind === 'pdf' || e.kind === 'image');
      if (!hit.length) {
        message.warning('选中的文件里没有 PDF / 图片');
        return undefined;
      }
      await Promise.all(hit.map((e) => allowUserPath(e.path)));   // PDF 工具页按路径回显，先登记白名单
      addPdfInbox(hit.map((e) => e.path));
      setPdfTick((x) => x + 1);   // 常驻卡刷新（跨目录可继续收集）
      const skipped = files.length - hit.length;
      if (skipped > 0) message.info(`已加入 PDF 工具（跳过 ${skipped} 个非 PDF/图片文件）`);
      return undefined;   // 不跳转（用户口径）：收完后点常驻卡的「去处理」自己过去
    }
    const spec = {
      'to-images': { kind: 'image', target: '#/images', noun: '图片' },
      'to-qr': { kind: 'image', target: '#/qr', noun: '图片' },
      'to-audio': { kind: 'audio', target: '#/audio', noun: '音频' },
      'to-video': { kind: 'video', target: '#/videos', noun: '视频' },
    }[key];
    if (!spec) return undefined;
    const hit = files.filter((e) => e.kind === spec.kind);
    if (!hit.length) {
      message.warning(`选中的文件里没有${spec.noun}`);
      return undefined;
    }
    if (key === 'to-qr') {
      const note = hit.length > 1 ? '二维码识别一次一张，已发去第一张' : '';
      return sendToRows(spec.target, hit.slice(0, 1), note);
    }
    const skipped = files.length - hit.length;
    const note = skipped > 0
      ? `已发去 ${hit.length} 个${spec.noun}（跳过 ${skipped} 个非${spec.noun}文件）`
      : '';
    return sendToRows(spec.target, hit, note);
  }, [sendToRows, message, go]);

  /* 写操作后的刷新：搜索结果视图重跑当前搜索（结果里删掉的项自然消失），浏览视图重载目录 */
  const refreshAfterWrite = useCallback(async () => {
    if (searchRes) await runSearch(searchQ);
    else await reload();
  }, [searchRes, searchQ, runSearch, reload]);

  /* 删除在 onSearchKey / 右键菜单里都要用，声明必须早于它们（check-jsx 的 TDZ 门禁） */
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
        } catch (e) {
          message.error(e.message || '删除失败');
          return;
        }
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
              } catch (e) {
                message.error(e.message || '删除失败');
              }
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

  /* 复制 / 移动的公共执行段（destOp 弹窗与剪贴板粘贴共用同一份结果处理） */
  const runTransfer = useCallback(async (op, items, dst) => {
    setBusy(true);
    try {
      const d = await api('POST', `/api/files/${op}`, {
        paths: items.map((e) => e.path),
        dst,
      });
      const ok = (d.results || []).filter((r) => r.ok);
      const bad = (d.results || []).filter((r) => !r.ok);
      if (ok.length) message.success(`${op === 'copy' ? '已复制' : '已移动'} ${ok.length} 项`);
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
    } finally {
      setBusy(false);
    }
  }, [message, modal, refreshAfterWrite]);

  /* ---------- 文件剪贴板（Ctrl+C / Ctrl+X / Ctrl+V，与系统剪贴板互通） ---------- */

  const copySelection = useCallback(async (op) => {
    const items = searchRes ? selectedSearch : selectedEntries;
    if (!items.length) return;
    setClip({
      op,
      items: items.map(({ path, name, is_dir }) => ({ path, name, is_dir })),
    });
    message.success(`${op === 'copy' ? '已复制' : '已剪切'} ${items.length} 项`
      + '——到目标目录按 Ctrl+V 粘贴');
    // 同步写系统剪贴板（CF_HDROP）：写进后资源管理器里也能直接粘贴；失败只降级不挡流程
    try {
      await api('POST', '/api/files/clipboard', {
        paths: items.map((i) => i.path), op,
      });
    } catch (e) {
      message.warning(`应用内已${op === 'copy' ? '复制' : '剪切'}，`
        + `但系统剪贴板写入失败（${e.message || '未知错误'}），仅限日迹内粘贴`);
    }
  }, [searchRes, selectedSearch, selectedEntries, message]);

  const pasteClip = useCallback(async () => {
    if (!loc?.path || busy) return;   // busy：防 Ctrl+V 连按把同一批粘出「 (2)」双份
    let files = [];
    let effect = 'copy';
    try {
      const d = await api('GET', '/api/files/clipboard');   // 系统剪贴板是唯一真源
      files = (d.files || []).filter((p) => String(p || '').trim());
      effect = d.effect === 'move' ? 'move' : 'copy';
    } catch { /* 剪贴板被占用 / 非 Windows → 退回应用内剪贴板 */ }
    if (!files.length && clip) {
      files = clip.items.map((i) => i.path);
      effect = clip.op === 'cut' ? 'move' : 'copy';
    }
    if (!files.length) {
      message.info('剪贴板里没有文件——先在列表里 Ctrl+C，或在资源管理器复制后再来粘贴');
      return;
    }
    if (effect === 'move') {
      // 剪切到原目录：后端会当重名改成「 (2)」，这不是用户要的（Explorer 也是禁用态）
      const dirs = new Set(files.map(
        (p) => String(p).replace(/[\\/][^\\/]*$/, '').toLowerCase()));
      if (dirs.size === 1 && dirs.has(String(loc.path).toLowerCase())) {
        message.info('剪切的内容已在当前目录');
        return;
      }
    }
    const items = files.map((p) => ({ path: p, name: baseName(p) }));
    const allOk = await runTransfer(effect === 'move' ? 'move' : 'copy', items, loc.path);
    if (allOk && effect === 'move') {
      setClip(null);   // 剪切粘完即清；复制留着可再粘（Explorer 同款）
      api('POST', '/api/files/clipboard', { op: 'clear' }).catch(() => {});
    }
    return undefined;
  }, [clip, loc, busy, runTransfer, message]);

  /* ---------- 选择 ---------- */

  /* 行内改名（选中后再单击 / F2 / 重命名按钮 / 右键菜单）：列表行直接变输入框——
     比弹窗少一层跳转，也省掉一个 Modal。Enter / 失焦提交，Esc 取消。
     声明必须在 handleRowClick 之前（它的 deps 数组渲染期就求值 startRename）。 */
  const startRename = useCallback((entry) => {
    clearTimeout(renameTimerRef.current);   // 手动触发时撤掉挂着的慢二次单击定时
    setRenaming({ key: entry.name, value: entry.name });
  }, []);

  const handleRowClick = useCallback((ev, entry) => {
    const now = Date.now();
    const last = lastClickRef.current;
    // 双击前奏（500ms 内同一行的第二击）交给 onDoubleClick 打开，不许改名
    const rapid = !!last && last.name === entry.name && now - last.at < SLOW_CLICK_MS;
    const cur = selRef.current;
    // 资源管理器口径：「无修饰键、这行本来就是唯一选中」的慢二次单击才触发改名。
    // 整行可触发、不限名称区域——短文件名右侧的空白点不到 .fm-name 就会没反应
    // （2026-10 用户反馈）。首次单击只负责选中，多选里的点击先收成单行（下次再改名）。
    const wasSole = cur.size === 1 && cur.has(entry.name)
      && !ev.shiftKey && !ev.ctrlKey && !ev.metaKey;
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
    // 「单击之后没有操作」才进改名：到期再确认仍是这行的单选（中途任何
    // 其它点击/按键都已 clearTimeout 取消）
    if (wasSole && !rapid && !renaming && viewer == null) {
      renameTimerRef.current = setTimeout(() => {
        renameTimerRef.current = null;
        const s = selRef.current;
        if (s.size === 1 && s.has(entry.name)) startRename(entry);
      }, SLOW_CLICK_MS);
    }
  }, [visible, renaming, viewer, startRename]);

  const handleSearchRowClick = useCallback((ev, hit, index) => {
    listRef.current?.focus({ preventScroll: true });
    setSActive(index);
    setSSel((prev) => {
      const next = new Set(prev);
      if (ev.shiftKey && sAnchorRef.current) {
        const paths = (searchRes?.results || []).map((h) => h.path);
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
    listRef.current?.querySelector(`[data-name="${CSS.escape(next.name)}"]`)
      ?.scrollIntoView({ block: 'nearest' });
  }, [visible, activeName]);

  const openViewer = useCallback((entry, list = visibleFiles) => {
    if (!entry || entry.is_dir) return false;
    const selected = (searchRes ? selectedSearch : selectedEntries).filter(item => !item.is_dir);
    const files = selected.length > 1 && selected.some(item => item.path === entry.path)
      ? selected : list.filter(item => !item.is_dir);
    const index = files.findIndex(item => item.path === entry.path);
    if (index < 0) return false;
    setViewerList(files);
    setViewer(index);
    return true;
  }, [visibleFiles, searchRes, selectedSearch, selectedEntries]);

  const previewSearchHit = useCallback((hits, index) => openViewer((hits || [])[index], hits), [openViewer]);

  const refreshPreview = async () => {
    const file = viewerList[viewer];
    try {
      const info = await api('GET', '/api/files/info?path=' + encodeURIComponent(file.path));
      setViewerList(list => list === viewerList
        ? list.map(item => item === file ? { ...item, ...info } : item) : list);
    } catch (error) {
      message.error(error.message || '无法刷新文件信息');
    }
  };

  const onSearchKey = useCallback((ev) => {
    if (viewer != null) return;
    const hits = searchRes?.results || [];
    if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
      ev.preventDefault();
      const step = ev.key === 'ArrowDown' ? 1 : -1;
      const next = Math.max(-1, Math.min(hits.length - 1, sActive + step));
      setSActive(next);
      if (next >= 0 && hits[next]) {
        setSSel(new Set([hits[next].path]));   // 列表里的光标即选中（Explorer 语义）
        sAnchorRef.current = hits[next].path;
      }
    } else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'a') {
      ev.preventDefault();                     // 全选（与浏览列表同手势）
      setSSel(new Set(hits.map((h) => h.path)));
    } else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'c' && sSel.size) {
      ev.preventDefault();                     // 复制选中的文件本身（可回浏览页 Ctrl+V 粘贴）
      copySelection('copy');
    } else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'x' && sSel.size) {
      ev.preventDefault();
      copySelection('cut');
    } else if (ev.key === 'Enter' && sActive >= 0 && hits[sActive]) {
      ev.preventDefault();
      openSearchHit(hits[sActive]);
    } else if (ev.key === ' ' && sActive >= 0) {
      ev.preventDefault();                 // 列表焦点下空格不滚动、不冒泡
      previewSearchHit(hits, sActive);     // 目录会静默返回 false——同样吃掉空格
    } else if (ev.key === 'Delete' && sSel.size) {
      ev.preventDefault();
      doDelete(selectedSearch);
    }
  }, [viewer, searchRes, sActive, sSel, selectedSearch, openSearchHit, previewSearchHit,
      doDelete, copySelection]);

  /* 焦点还在顶部搜索框时也要能用键盘选结果（没人会先点一下列表再用键盘）。
     未选中时空格仍是打字；选中后空格=预览（浮层开着时再按=关闭）。 */
  const onSearchHeadKey = useCallback((ev) => {
    const hits = searchRes?.results || [];
    if (!hits.length) {
      if (ev.key === 'Escape' && searchQ) {
        ev.preventDefault();
        leaveSearch();
      }
      return;
    }
    if (ev.key === 'ArrowDown') {
      ev.preventDefault();
      setSActive((i) => Math.min(hits.length - 1, i + 1));
    } else if (ev.key === 'ArrowUp' && sActive >= 0) {
      ev.preventDefault();
      setSActive((i) => Math.max(-1, i - 1));
    } else if (ev.key === 'Enter' && sActive >= 0) {
      ev.preventDefault();
      if (ev.ctrlKey) revealSearchHit(hits[sActive]);
      else openSearchHit(hits[sActive]);
    } else if (ev.key === ' ' && viewer != null) {
      // 浮层开着而焦点仍在输入框：空格不关（用户口径：只 Esc 关）——也不让它打进搜索词
      ev.preventDefault();
    } else if (ev.key === ' ' && sActive >= 0 && previewSearchHit(hits, sActive)) {
      ev.preventDefault();   // 真的弹出预览才吃掉空格；未选中/目录时继续打字
    } else if (ev.key === 'Escape' && searchQ) {
      // 两段式：先清空搜索回到浏览，再按才轮到「Esc 返回工具箱」
      ev.preventDefault();
      leaveSearch();
    }
  }, [searchRes, sActive, searchQ, viewer, leaveSearch, openSearchHit, revealSearchHit,
      previewSearchHit]);

  /* 空格预览的兜底入口：焦点既不在输入框也不在结果列表时（body / 按钮上）也算数——
     只认「搜索中 + 有选中项 + 目标非输入元素」；列表/输入框已处理过的（defaultPrevented）跳过 */
  useEffect(() => {
    if (!searchRes || viewer != null) return undefined;
    const onKey = (e) => {
      if (e.key !== ' ' || e.defaultPrevented) return;
      const tag = String((e.target && e.target.tagName) || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea'
          || (e.target && e.target.isContentEditable)) return;
      if (previewSearchHit(searchRes.results || [], sActive)) e.preventDefault();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [searchRes, sActive, viewer, previewSearchHit]);

  /* 搜索结果选中行跟随滚动（从搜索框直接 ↑↓ 选时，目标行常在可视区外） */
  useEffect(() => {
    if (sActive < 0) return;
    listRef.current?.querySelector('.fm-srow.act')?.scrollIntoView({ block: 'nearest' });
  }, [sActive]);

  const onListKey = useCallback((ev) => {
    clearTimeout(renameTimerRef.current);   // 键盘动作 = 有操作了，撤销待触发的改名
    if (viewer != null || renaming) return;   // 浮层 / 行内改名期间键盘归它们
    if (ev.key === 'ArrowDown') { ev.preventDefault(); moveActive(1); }
    else if (ev.key === 'ArrowUp') { ev.preventDefault(); moveActive(-1); }
    else if (ev.key === 'Enter' && activeEntry) { ev.preventDefault(); enterOrOpen(activeEntry); }
    else if (ev.key === ' ' && activeEntry && !activeEntry.is_dir) {
      ev.preventDefault();
      openViewer(activeEntry);
    } else if (ev.key === 'F2' && activeEntry) {
      ev.preventDefault();
      startRename(activeEntry);
    } else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'a') {
      ev.preventDefault();   // Ctrl+A 全选（与资源管理器同手势）
      setSel(new Set(visible.map((e) => e.name)));
    } else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'c' && sel.size) {
      ev.preventDefault();   // Ctrl+C 复制文件（不是复制路径——那是右键菜单里的另一项）
      copySelection('copy');
    } else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'x' && sel.size) {
      ev.preventDefault();
      copySelection('cut');
    } else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'v') {
      ev.preventDefault();   // 有没有文件由粘贴自己判（系统剪贴板里可能是别的程序复制的）
      pasteClip();
    } else if (ev.key === 'Delete' && sel.size) {
      ev.preventDefault();
      doDelete(selectedEntries);
    }
  }, [viewer, renaming, activeEntry, moveActive, enterOrOpen, openViewer, startRename,
      visible, sel, selectedEntries, doDelete, copySelection, pasteClip]);

  /* 浮层键盘：←→ 切换、Esc 关闭（2026-10 用户口径：空格只负责开，不负责关）。
     `defaultPrevented` 守卫仍保留作防御：打开那次按键已被列表/输入框处理器消费过 */
  useEffect(() => {
    if (viewer == null) return undefined;
    const onKey = (e) => {
      if (e.defaultPrevented) return;
      if (e.key === 'Escape') {
        e.preventDefault();
        setViewer(null);
      } else if (e.key === ' ') {
        /* 空格不关浮层（用户口径：只 Esc 关）。音视频的播放/暂停由 FmPreview
           在捕获阶段接住（先 preventDefault，这里会被上面的守卫跳过）；
           这里只负责挡掉背后的滚动，焦点在按钮/输入框上时放行——空格应激活控件。 */
        const tag = String((e.target && e.target.tagName) || '').toLowerCase();
        const interactive = tag === 'button' || tag === 'a' || tag === 'input'
          || tag === 'textarea' || tag === 'select'
          || (e.target && e.target.isContentEditable);
        if (!interactive) e.preventDefault();
      } else if (!e.altKey && e.target.closest?.('input, textarea, select, video, audio, [contenteditable=true], .cm-content')) {
        return;
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault();
        setViewer((v) => Math.max(0, (v ?? 0) - 1));
      } else if (e.key === 'ArrowRight') {
        e.preventDefault();
        setViewer((v) => Math.min(viewerList.length - 1, (v ?? 0) + 1));
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [viewer, viewerList.length]);

  /* ---------- 书签 ---------- */

  /* 收藏 = 只加不删（2026-10 用户口径：星标既是「收藏」就该只做收藏——
     原来已收藏时再点会静默反向移除，太容易误删；移除统一走列表项右侧的 🗑 或
     目录右键菜单的「取消收藏」——那两处都是显式动作），且必须有回执 */
  const addMarkAt = useCallback((path) => {
    if (!path) return;
    const name = baseName(path) || path;
    if (marks.some((m) => samePath(m.path, path))) {
      message.info(`「${name}」已在书签里`);
      return;
    }
    const next = [...marks, { name, path }];
    setMarks(next);
    saveMarks(next);
    message.success(`已收藏「${name}」`);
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

  /* 目录右键菜单的「收藏此目录 / 取消收藏」用（菜单里是显式切换，不算误删） */
  const toggleMarkAt = useCallback((path) => {
    if (!path) return;
    if (marks.some((m) => samePath(m.path, path))) removeMarkAt(path);
    else addMarkAt(path);
  }, [marks, addMarkAt, removeMarkAt]);

  const isMarkedPath = useCallback(
    (path) => !!path && marks.some((m) => samePath(m.path, path)), [marks]);

  const marked = !!loc?.path && marks.some((m) => samePath(m.path, loc.path));

  /* ---------- 写操作 ---------- */

  const doMkdir = async () => {
    setBusy(true);
    try {
      const d = await api('POST', '/api/files/mkdir', { dir: loc.path, name: mkdirName });
      message.success(`已创建「${d.name}」`);
      setMkdirOpen(false);
      setMkdirName('新建文件夹');
      await reload();
    } catch (e) {
      message.error(e.message || '创建失败');
    } finally {
      setBusy(false);
    }
  };

  const commitRename = async (entry, value) => {
    if (renameGuard.current) return;   // Enter 后紧跟的 blur 不再提交一次
    renameGuard.current = true;
    try {
      setRenaming(null);
      const name = String(value || '').trim();
      if (!name || name === entry.name) return;
      const d = await api('POST', '/api/files/rename', { path: entry.path, name });
      message.success(d.renamed ? `已重命名为「${d.name}」` : '名称未变化');
      await reload();
    } catch (e) {
      message.error(e.message || '重命名失败');
    } finally {
      renameGuard.current = false;
    }
  };

  const doDestOp = async () => {
    const op = destOp?.op;
    if (!op || !String(destDir || '').trim()) return;
    await runTransfer(op, destOp.entries || [], String(destDir).trim());
    setDestOp(null);
    setDestDir('');
  };

  /* ---------- 工具（复制 / 移动目标选择） ---------- */

  const pickDestDir = async () => {
    const apiObj = window.pywebview?.api;
    if (apiObj?.pick_folder) {
      const dir = await apiObj.pick_folder(destDir || loc?.path || '');
      if (dir) setDestDir(dir);
      return;
    }
    message.info('浏览器模式请粘贴目标文件夹绝对路径');
  };

  /* ---------- 索引配置弹窗 ---------- */

  /* 「全盘」= 所有本地磁盘的盘符根（U 盘 / 网络位置手动加，它们随时会不在） */
  const fixedDrives = useMemo(
    () => (home.drives || []).filter((d) => d.type === '本地磁盘').map((d) => d.path),
    [home.drives]);

  const openRoots = useCallback((prefillWhole) => {
    setRootDraft(() => {
      if (prefillWhole === true) {
        return fixedDrives.slice();   // 「全盘建立」是明确意图：直接铺满，旧条目不再掺和
      }
      return (idx?.roots || []).slice();
    });
    setIntervalMin(idx?.auto_interval_min ?? 60);
    setExcludesText((idx?.custom_excludes || []).join(', '));
    setContentRoots((idx?.content_roots || []).slice());
    setBudgetMb(idx?.content_budget_mb ?? 1024);
    setRootInput('');
    setRootsOpen(true);
  }, [idx, fixedDrives]);

  const addWholeDisks = () => {
    if (!fixedDrives.length) {
      message.warning('没有检测到本地磁盘（驱动器列表可能还没加载，重开页面试试）');
      return;
    }
    setRootDraft((prev) => {
      const seen = new Set(prev.map((r) => r.toLowerCase()));
      const next = [...prev];
      for (const d of fixedDrives) {
        if (!seen.has(d.toLowerCase())) {
          seen.add(d.toLowerCase());
          next.push(d);
        }
      }
      return next;
    });
  };

  const addRootViaPicker = async () => {
    const apiObj = window.pywebview?.api;
    if (apiObj?.pick_folder) {
      // 从已有根起步，避免对话框默认落在上次会话的怪目录（曾出现直接选到空目录）
      const dir = await apiObj.pick_folder((idx?.roots || [])[0] || '');
      if (dir) {
        setRootDraft((prev) => (prev.some((r) => r.toLowerCase() === dir.toLowerCase())
          ? prev : [...prev, dir]));
      }
      return;
    }
    message.info('浏览器模式请粘贴文件夹绝对路径后点「添加」');
  };

  const addRootManual = () => {
    const value = rootInput.trim();
    if (!value) return;
    setRootDraft((prev) => (prev.some((r) => r.toLowerCase() === value.toLowerCase())
      ? prev : [...prev, value]));
    setRootInput('');
  };

  const saveIndexCfg = async (start) => {
    if (start && !rootDraft.length) {
      message.warning('请先添加要索引的目录');
      return;
    }
    setBusy(true);
    try {
      await api('POST', '/api/files/index/cfg', {
        roots: rootDraft,
        auto_interval_min: intervalMin,
        custom_excludes: excludesText.split(/[,，]/).map((x) => x.trim()).filter(Boolean),
        // 正文开关挂在根上：删掉的根顺手从 content_roots 里摘掉，别留孤儿
        content_roots: contentRoots.filter((c) =>
          rootDraft.some((r) => r.toLowerCase() === c.toLowerCase())),
        content_budget_mb: budgetMb,
      });
      if (start) {
        await api('POST', '/api/files/index/start', { roots: rootDraft });
        // 小目录可能在这两次请求之间就扫完了：按已出的结果给回执，别只说「已开始」
        const d = await refreshIndex();
        if (d?.running) message.success('索引已开始：可以先浏览其它目录，建完自动生效');
        else if (d?.count) message.success(`索引已就绪，共 ${d.count} 项，搜索框可以直接用`);
        else message.warning('索引完成但没扫到文件——检查所选目录是否为空');
      } else {
        message.success('索引设置已保存');
        await refreshIndex();
      }
      setRootsOpen(false);
    } catch (e) {
      message.error(e.message || '保存失败');
    } finally {
      setBusy(false);
    }
  };

  /* ---------- 行操作菜单（工具栏「更多」与右键菜单同一份定义） ---------- */

  const one = selectedEntries.length === 1 ? selectedEntries[0] : null;

  /* 「发去工具」的可用形态按选中集推导——菜单在多选时显示件数，未选中行的右键会先选成它自己 */
  const countBy = useCallback((list) => {
    const files = list.filter((e) => !e.is_dir);
    const pdf = files.filter((e) => e.kind === 'pdf').length;
    const img = files.filter((e) => e.kind === 'image').length;
    return {
      files: files.length,
      img,
      pdf,
      pdfAll: pdf + img,   // 发去 PDF 工具：PDF 与图片都收（图片走「图片转PDF」）
      audio: files.filter((e) => e.kind === 'audio').length,
      video: files.filter((e) => e.kind === 'video').length,
      json: files.filter((e) => /\.(json|jsonl|ndjson|jsonc)$/i.test(e.name || e.path || '')).length,
    };
  }, []);
  const sendSel = useMemo(() => countBy(selectedEntries), [countBy, selectedEntries]);
  const searchSendSel = useMemo(() => countBy(selectedSearch), [countBy, selectedSearch]);
  const withCount = useCallback((label, n, unit) => (n > 1 ? `${label}（${n} ${unit}）` : label), []);

  /* 右键行若在选中集合里 → 操作作用于整个选择（Explorer 语义；未选中行会先被选成单行） */
  const handleRowMenu = useCallback((key, entry) => {
    if (key === 'preview') return openViewer(entry, visible);
    if (key === 'open') return doOpen(entry);
    if (key === 'rename') return startRename(entry);
    if (key === 'reveal') return doReveal(entry);
    if (key === 'copy-path') return doCopyPath(entry);
    if (key === 'mark-dir') return toggleMarkAt(entry?.path);
    if (key === 'clip-copy') return copySelection('copy');
    if (key === 'clip-cut') return copySelection('cut');
    if (key === 'paste') return pasteClip();
    const multi = sel.has(entry.name) && selectedEntries.length ? selectedEntries : [entry];
    if (key === 'copy' || key === 'move') {
      setDestOp({ op: key, entries: multi });
      setDestDir('');
      return undefined;
    }
    if (key === 'delete') return doDelete(multi);
    if (key.startsWith('to-')) return sendByKind(key, multi);
    return undefined;
  }, [openViewer, visible, doOpen, startRename, doReveal, doCopyPath, doDelete, sendByKind,
      sel, selectedEntries, copySelection, pasteClip, toggleMarkAt]);

  /* 「发去」区按选中文件类型动态生成：类型对不上就不显示（不是灰着占位）——
     菜单短了，也不会有永远点不了的死条目（2026-10 用户口径） */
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
    if (s.files) out.push({ key: 'to-compare', label: withCount('发去内容对比', s.files, '个') });
    return out;
  }, [withCount]);

  const menuFor = useCallback((entry) => {
    const sendItems = sendMenuItems(sendSel);
    return {
      items: [
        { key: 'preview', label: '预览', disabled: !entry || !!entry.is_dir },
        { key: 'open', label: '打开' },
        { key: 'rename', label: '重命名', disabled: !entry },
        // 目录才有「收藏」——收藏的对象是目录；文件不显示这项（2026-10 用户口径）
        ...(entry?.is_dir
          ? [{ key: 'mark-dir', label: isMarkedPath(entry.path) ? '取消收藏' : '收藏此目录' }]
          : []),
        { type: 'divider' },
        { key: 'clip-cut', label: '剪切', extra: 'Ctrl+X', disabled: !selectedEntries.length },
        { key: 'clip-copy', label: '复制', extra: 'Ctrl+C', disabled: !selectedEntries.length },
        { key: 'paste', label: '粘贴', extra: 'Ctrl+V' },   // 系统剪贴板里有什么由粘贴时再判
        { type: 'divider' },
        { key: 'reveal', label: '在资源管理器中显示' },
        { key: 'copy-path', label: '复制路径' },
        { key: 'copy', label: '复制到…' },
        { key: 'move', label: '移动到…' },
        { key: 'delete', label: '删除', danger: true },
        ...(sendItems.length ? [{ type: 'divider' }, ...sendItems] : []),
      ],
      onClick: ({ key }) => handleRowMenu(key, entry),
      /* 万一混选出很长一串，限高加滚动，别顶出屏幕底被裁掉 */
      style: { maxHeight: 'min(72vh, 560px)', overflowY: 'auto' },
    };
  }, [handleRowMenu, selectedEntries, sendSel, sendMenuItems, isMarkedPath]);

  /* 搜索结果行的右键菜单：比浏览行多「打开所在目录」，「重命名」跳回目录再编辑 */
  const handleSearchMenu = useCallback((key, hit, index) => {
    const hits = searchRes?.results || [];
    if (key === 'preview') return previewSearchHit(hits, index);
    if (key === 'open') return openSearchHit(hit);
    if (key === 'gotodir') return revealSearchHit(hit);
    if (key === 'reveal') return doReveal(hit);
    if (key === 'rename') return renameFromSearch(hit);
    if (key === 'copy-path') return doCopyPath(hit);
    if (key === 'mark-dir') return toggleMarkAt(hit.path);
    if (key === 'clip-copy') return copySelection('copy');
    if (key === 'clip-cut') return copySelection('cut');
    const multi = sSel.has(hit.path) && selectedSearch.length ? selectedSearch : [hit];
    if (key === 'copy' || key === 'move') {
      setDestOp({ op: key, entries: multi });
      setDestDir('');
      return undefined;
    }
    if (key === 'delete') return doDelete(multi);
    if (key.startsWith('to-')) return sendByKind(key, multi);
    return undefined;
  }, [searchRes, sSel, selectedSearch, previewSearchHit, openSearchHit, revealSearchHit,
      doReveal, renameFromSearch, doCopyPath, doDelete, sendByKind, copySelection,
      toggleMarkAt]);

  const searchMenuFor = useCallback((hit, index) => {
    const sendItems = sendMenuItems(searchSendSel);
    return {
      items: [
        { key: 'preview', label: '预览', disabled: !!hit.is_dir },
        { key: 'open', label: '打开' },
        { key: 'gotodir', label: '打开所在目录', disabled: !hit.dir },
        { key: 'rename', label: '重命名' },
        ...(hit.is_dir
          ? [{ key: 'mark-dir', label: isMarkedPath(hit.path) ? '取消收藏' : '收藏此目录' }]
          : []),
        { type: 'divider' },
        { key: 'clip-cut', label: '剪切', extra: 'Ctrl+X', disabled: !selectedSearch.length },
        { key: 'clip-copy', label: '复制', extra: 'Ctrl+C', disabled: !selectedSearch.length },
        { type: 'divider' },
        { key: 'reveal', label: '在资源管理器中显示' },
        { key: 'copy-path', label: '复制路径' },
        { key: 'copy', label: '复制到…' },
        { key: 'move', label: '移动到…' },
        { key: 'delete', label: '删除', danger: true },
        ...(sendItems.length ? [{ type: 'divider' }, ...sendItems] : []),
      ],
      onClick: ({ key }) => handleSearchMenu(key, hit, index),
      style: { maxHeight: 'min(72vh, 560px)', overflowY: 'auto' },   // 兜底：矮窗口可滚
    };
  }, [handleSearchMenu, selectedSearch, searchSendSel, sendMenuItems, isMarkedPath]);

  /* ---------- 渲染 ---------- */

  const crumbs = useMemo(() => segmentsOf(loc?.path || ''), [loc]);
  const hlTokens = useMemo(() => nameTokensOf(searchQ), [searchQ]);

  return (
    <div className="page files-screen">
      <PageHead
        icon={<FolderOutlined />}
        title="文件管理"
        sub="浏览、预览与整理本地文件 · 删除进回收站可还原 · 空格快速预览"
        acts={(
          <Button icon={<ReloadOutlined />} onClick={reload} loading={loading && !!loc}>
            刷新
          </Button>
        )}
        tools={(
          <div className="fm-tools">
            <Input allowClear prefix={<SearchOutlined />} className="fm-search"
              placeholder="全盘搜索：名称 / 拼音 / ext:pdf size:>10M path:下载"
              value={searchQ} onChange={(e) => setSearchQ(e.target.value)}
              onKeyDown={onSearchHeadKey} />
            <button type="button"
              className={`fm-idx-chip${idx?.running ? ' running' : ''}${idx?.count ? '' : ' empty'}`}
              onClick={() => openRoots(false)}
              title={idx?.count
                ? `索引共 ${idx.count} 项 · 建立于 ${fmtStamp(idx.last_at)}`
                  + (idx.last_error_count
                    ? ` · 上次扫描跳过 ${idx.last_error_count} 个无法读取的目录（无权限 / 被占用，属正常）`
                    : '')
                : (idx?.last_at
                  ? `上次索引（${fmtStamp(idx.last_at)}）没有扫到文件——点开检查目录设置`
                  : '一键全盘或自选目录建立本地索引，完成即可全盘秒搜（Ctrl+Alt+F）')}>
              <DatabaseOutlined />
              <span>
                {idx?.running ? (idx.phase === 'clearing'
                  ? '删除索引中…'
                  : `索引中 ${Number(idx.scanned || 0).toLocaleString()}`)
                  : (idx?.count ? `索引 ${Number(idx.count).toLocaleString()}`
                    : (idx?.last_at ? '索引为空' : '建立索引'))}
              </span>
            </button>
          </div>
        )}
      />

      {idx?.running ? (
        <div className="fm-index-bar">
          {idx.phase === 'clearing' ? (
            <span>正在删除索引并压缩数据库（大索引约需数分钟，期间搜索暂不可用）…</span>
          ) : (stopping || idx.stopping) ? (
            <span>正在停止索引：当前目录收尾后退出（已扫描的部分会保留）…</span>
          ) : (
            <span>
              正在建立索引：已扫描 {idx.scanned} 项
              {idx.current ? `（${idx.current}）` : ''}
            </span>
          )}
          {idx.phase !== 'clearing' && (
            <Button size="small" onClick={stopIndex}
              loading={stopping || idx.stopping}
              disabled={stopping || idx.stopping}>
              {stopping || idx.stopping ? '停止中' : '停止'}
            </Button>
          )}
        </div>
      ) : (idx && idx.error && !searchRes) ? (
        <div className="fm-index-bar fm-index-warn">
          <span>索引任务出错：{idx.error}</span>
          <Button size="small" onClick={() => openRoots(false)}>调整目录并重试</Button>
        </div>
      ) : (!searchRes && idx?.needs_rebuild && !idx?.running
        && (idx?.roots || []).length) ? (
        <div className="fm-index-bar fm-index-warn">
          <span>
            索引结构已升级，需要重建后才能搜索（旧索引已清空；
            60 分钟定时增量也会自动重建，点右侧不用等）。
          </span>
          <Button size="small" type="primary" onClick={rebuildIndex}>一键重建</Button>
        </div>
      ) : (!searchRes && idx && !idx.count && idx.last_at > 0) ? (
        <div className="fm-index-bar fm-index-warn">
          <span>
            索引已建立但没扫到任何文件（{fmtStamp(idx.last_at)}）——检查所选目录是否为空、
            或被排除规则跳过：{(idx.roots || []).join('、') || '（未设置目录）'}
          </span>
          <Button size="small" onClick={() => openRoots(false)}>调整目录并重建</Button>
        </div>
      ) : (!searchRes && idx && !idx.count) ? (
        <div className="fm-index-bar">
          <span>
            本地搜索还没建立索引：可一键为整台电脑建立（所有本地磁盘，
            默认跳过 Windows / AppData 等系统与缓存目录），或自选常用目录。
          </span>
          <span className="fm-bar-acts">
            <Button size="small" onClick={() => openRoots(false)}>自定义目录</Button>
            <Button size="small" type="primary" ghost
              onClick={() => openRoots(true)}>全盘建立索引</Button>
          </span>
        </div>
      ) : null}

      <div className="fmx">
        {/* 左：常用位置 / 驱动器 / 书签 */}
        <aside className="fm-rail fm-scroll">
          <div className="fm-rail-group">
            <div className="fm-rail-head">位置</div>
            {home.quick.map((r) => (
              <button type="button" key={r.path}
                className={`fm-rail-item${samePath(loc?.path, r.path) ? ' on' : ''}`}
                onClick={() => browseTo(r.path)} title={r.path}>
                <DesktopOutlined />
                <span className="fm-rail-name">{r.name}</span>
              </button>
            ))}
          </div>
          <div className="fm-rail-group">
            <div className="fm-rail-head">驱动器</div>
            {home.drives.map((d) => (
              <button type="button" key={d.path}
                className={`fm-rail-item${samePath(loc?.path, d.path) ? ' on' : ''}`}
                onClick={() => browseTo(d.path)}
                title={`${d.path} ${d.type}${d.total ? ` · 剩余 ${fmtBytes(d.free)} / ${fmtBytes(d.total)}` : ''}`}>
                <HddOutlined />
                <span className="fm-rail-name">
                  {d.label || d.type} ({d.path.slice(0, 2)})
                </span>
              </button>
            ))}
          </div>
          <div className="fm-rail-group">
            <div className="fm-rail-head">
              书签
              <Tooltip title={marked ? '此目录已在书签里（右侧列表可移除）' : '收藏当前目录'}>
                <Button size="small" type="text"
                  icon={marked ? <StarFilled className="fm-mark-on" /> : <StarOutlined />}
                  disabled={!loc}
                  onClick={() => addMarkAt(loc?.path)} />
              </Tooltip>
            </div>
            {marks.map((m) => (
              <div key={m.path} className={`fm-rail-item fm-mark${samePath(loc?.path, m.path) ? ' on' : ''}`}>
                <button type="button" className="fm-rail-open" onClick={() => browseTo(m.path)} title={m.path}>
                  <StarOutlined />
                  <span className="fm-rail-name">{m.name}</span>
                </button>
                <Button size="small" type="text" danger icon={<DeleteOutlined />}
                  className="fm-mark-del"
                  title="移除书签" onClick={() => removeMarkAt(m.path)} />
              </div>
            ))}
            {!marks.length ? <div className="fm-rail-hint">点右上星标收藏常用目录</div> : null}
          </div>
        </aside>

        {/* 中：搜索结果 / 列表 / 起始页 */}
        <section className="fm-main">
          {searchRes ? (
            <div className="fm-searchres">
              {searchRes.error ? (
                <div className="fm-search-err">{searchRes.error}</div>
              ) : null}
              {(searchRes.parsed?.errors || []).length ? (
                <div className="fm-search-err">
                  {searchRes.parsed.errors.map((er) => <div key={er}>{er}</div>)}
                </div>
              ) : null}
              <div className="fm-status">
                <span>
                  {searching ? '搜索中…'
                    : (searchRes.total > searchRes.results.length
                      ? `共 ${searchRes.total} 项（显示前 ${searchRes.results.length}）`
                      : `找到 ${searchRes.results.length} 项`)}
                </span>
                {sSel.size ? <span> · 已选 {sSel.size} 项</span> : null}
                <span className="fm-spacer" />
                {sSel.size ? (
                  <span className="fm-selacts">
                    <Button size="small"
                      onClick={() => { setDestOp({ op: 'copy', entries: selectedSearch }); setDestDir(''); }}>
                      复制到…
                    </Button>
                    <Button size="small"
                      onClick={() => { setDestOp({ op: 'move', entries: selectedSearch }); setDestDir(''); }}>
                      移动到…
                    </Button>
                    <Button size="small" danger onClick={() => doDelete(selectedSearch)}>删除</Button>
                    <Button size="small" type="text" onClick={() => setSSel(new Set())}>取消选择</Button>
                  </span>
                ) : (
                  <span className="fm-status-tip">
                    双击打开 / 进入 · 空格预览 · Ctrl / Shift 多选 · 右键更多操作
                  </span>
                )}
              </div>
              <div className="fm-list fm-scroll" ref={listRef} tabIndex={0}
                onKeyDown={onSearchKey}
                onClick={(e) => {
                  if (e.target === e.currentTarget) { setSActive(-1); setSSel(new Set()); }
                }}>
                {searching ? (
                  <div className="fm-empty">搜索中…</div>
                ) : (!searchRes.error && searchRes.results.length === 0) ? (
                  <div className="fm-empty">
                    {idx && !idx.count
                      ? (idx.last_at
                        ? '索引里还没有文件——点右上角检查索引目录'
                        : '索引还没有建立——点右上「建立索引」可一键全盘')
                      : '没有匹配结果，试试更短的关键词或换语法'}
                  </div>
                ) : searchRes.results.map((hit, i) => {
                  const [icon, tone] = fmIcon(hit.kind, hit.ext || '');
                  return (
                    <Dropdown key={hit.path} trigger={['contextMenu']}
                      overlayClassName="fm-menu"
                      menu={searchMenuFor(hit, i)}>
                      <div data-name={hit.name}
                        className={`fm-row fm-srow${i === sActive ? ' act' : ''}${sSel.has(hit.path) ? ' on' : ''}${cutPaths?.has(String(hit.path).toLowerCase()) ? ' fm-cut' : ''}`}
                        onClick={(ev) => handleSearchRowClick(ev, hit, i)}
                        onContextMenu={() => {
                          // 右键未选中的行先把它选成单行——菜单里「作用于多选」的判定才不会错位
                          if (!sSel.has(hit.path)) {
                            setSActive(i);
                            setSSel(new Set([hit.path]));
                            sAnchorRef.current = hit.path;
                          }
                        }}
                        onDoubleClick={() => openSearchHit(hit)}>
                        <span className={`fm-ico fm-t-${tone}`}>{icon}</span>
                        <span className="fm-name" title={hit.path}>
                          <span className="fm-sname">
                            <Hi text={hit.name} q={hlTokens} />
                            {hit.match === 'pinyin' ? (
                              <span className="fm-badge" title="拼音命中">拼</span>
                            ) : null}
                            {hit.match === 'content' ? (
                              <span className="fm-badge" title="正文命中">文</span>
                            ) : null}
                          </span>
                          <span className="fm-spath">{tailPath(hit.dir || '')}</span>
                        </span>
                        <span className="fm-size">{hit.is_dir ? '' : fmtBytes(hit.size)}</span>
                        <button type="button" className="fm-locate"
                          onClick={(ev) => { ev.stopPropagation(); revealSearchHit(hit); }}>
                          定位
                        </button>
                      </div>
                    </Dropdown>
                  );
                })}
              </div>
            </div>
          ) : loc ? (
            <>
              <div className="fm-crumbs">
                <Button size="small" type="text" icon={<ArrowUpOutlined />}
                  disabled={!loc.parent} title="上一级"
                  onClick={() => loc.parent && load(loc.parent)} />
                <div className="fm-crumb-track fm-scroll-x">
                  {crumbs.map((seg, i) => (
                    <React.Fragment key={seg.path}>
                      {i > 0 ? <span className="fm-crumb-sep">›</span> : null}
                      <button type="button" className="fm-crumb" onClick={() => load(seg.path)}
                        title={seg.path}>{seg.label}</button>
                    </React.Fragment>
                  ))}
                </div>
              </div>

              <div className="fm-bar">
                <Button type="primary" icon={<FolderAddOutlined />}
                  onClick={() => setMkdirOpen(true)}>新建</Button>
                <span className="fm-spacer" />
                {/* 操作按钮统一靠右；「预览 / 复制到… / 移动到…」不再单独占位——
                    空格、Ctrl+C/V、右键菜单都有，按钮纯冗余（2026-10 用户口径：保证一行放得下） */}
                <Button icon={<EditOutlined />} disabled={!sel.size}
                  onClick={() => {
                    if (sel.size === 1 && one) startRename(one);
                    else setBatchOpen(true);
                  }}>重命名</Button>
                <Button danger icon={<DeleteOutlined />} disabled={!sel.size}
                  onClick={() => doDelete(selectedEntries)}>删除</Button>
                <Dropdown menu={menuFor(one)} trigger={['click']} overlayClassName="fm-menu">
                  <Button icon={<MoreOutlined />} disabled={!one}>
                    更多 <DownOutlined />
                  </Button>
                </Dropdown>
                <Button icon={<PieChartOutlined />} disabled={!loc}
                  onClick={() => setAnalysisOpen(true)}>分析</Button>
                {/* 过滤 + 隐藏项作为一个组换行：窄窗第二行是这两项，别让开关单独掉下去 */}
                <span className="fm-bar-end">
                  <Input size="small" allowClear className="fm-filter"
                    prefix={<SearchOutlined />}
                    placeholder="过滤当前目录"
                    value={q} onChange={(e) => setQ(e.target.value)} />
                  <Tooltip title="显示隐藏 / 系统文件">
                    <span className="fm-hidden-toggle">
                      <Switch size="small" checked={showHidden}
                        onChange={setShowHidden} />
                      <span className="fm-hidden-label">隐藏项</span>
                    </span>
                  </Tooltip>
                </span>
              </div>

              <div className="fm-listwrap">
                {listSkel ? (
                  <div className="fm-skel" aria-label="加载中">
                    {[0, 1, 2, 3, 4, 5].map((i) => <div className="fm-skel-row" key={i} />)}
                  </div>
                ) : (
                  <div className="fm-list fm-scroll switch-enter" ref={listRef} tabIndex={0}
                    key={loc.path} onKeyDown={onListKey}
                    onClick={(e) => {
                      // 只有点空白处才撤销改名定时——点行的点击会冒泡到这里，
                      // 不加 if 会把行内刚挂上的改名定时器当场杀掉（2026-10 实测复现）
                      if (e.target === e.currentTarget) {
                        clearTimeout(renameTimerRef.current);
                        setSel(new Set()); setActiveName(null);
                      }
                    }}>
                    {visible.length === 0 ? (
                      <div className="fm-empty">
                        <span className="fm-empty-ico">
                          {q ? <SearchOutlined /> : <FolderOpenOutlined />}
                        </span>
                        <span className="fm-empty-title">
                          {q ? '没有匹配的文件' : '这个目录是空的'}
                        </span>
                        <span className="fm-empty-sub">
                          {q ? '换个关键词，或清空过滤条件'
                            : '把文件拖进来，或点「新建」创建文件夹'}
                        </span>
                      </div>
                    ) : visible.map((entry) => {
                      const [icon, tone] = fmIcon(entry.kind, entry.ext);
                      const meta = entry.is_dir
                        ? `文件夹 · ${fmtStamp(entry.mtime)}`
                        : `${fmKindLabel(entry.kind, entry.ext)} · ${fmtBytes(entry.size)} · ${fmtStamp(entry.mtime)}`;
                      return (
                        <Dropdown key={entry.name} trigger={['contextMenu']}
                          overlayClassName="fm-menu"
                          menu={menuFor(entry)}>
                          <div data-name={entry.name}
                            className={`fm-row${sel.has(entry.name) ? ' on' : ''}${activeName === entry.name ? ' act' : ''}${cutPaths?.has(String(entry.path).toLowerCase()) ? ' fm-cut' : ''}`}
                            onClick={(ev) => handleRowClick(ev, entry)}
                            onContextMenu={() => {
                              // 右键未选中的行先把它选成单行——菜单里「作用于多选」的判定才不会错位
                              if (!sel.has(entry.name)) {
                                setActiveName(entry.name);
                                setSel(new Set([entry.name]));
                                anchorRef.current = entry.name;
                              }
                            }}
                            onDoubleClick={() => { clearTimeout(renameTimerRef.current); enterOrOpen(entry); }}>
                            <span className={`fm-ico fm-t-${tone}`}>{icon}</span>
                            <span className="fm-name"
                              title={renaming?.key === entry.name ? undefined : entry.name}>
                              <span className="fm-nm">
                                {renaming?.key === entry.name ? (
                                  <Input
                                    size="small"
                                    className="fm-rename-input"
                                    autoFocus
                                    value={renaming.value}
                                    onClick={(e) => e.stopPropagation()}
                                    onDoubleClick={(e) => e.stopPropagation()}
                                    onChange={(e) => setRenaming({ key: entry.name, value: e.target.value })}
                                    onPressEnter={() => commitRename(entry, renaming.value)}
                                    onKeyDown={(e) => {
                                      if (e.key === 'Escape') {
                                        e.preventDefault();
                                        e.stopPropagation();
                                        setRenaming(null);
                                        listRef.current?.focus({ preventScroll: true });
                                      }
                                    }}
                                    onBlur={() => commitRename(entry, renaming.value)}
                                  />
                                ) : (
                                  <>{entry.name}{entry.is_link ? ' ↗' : ''}</>
                                )}
                              </span>
                              <span className="fm-sub">{meta}</span>
                            </span>
                          </div>
                        </Dropdown>
                      );
                    })}
                  </div>
                )}
              </div>

              <div className="fm-status">
                <span>共 {visible.length} 项</span>
                {sel.size ? <span> · 已选 {sel.size} 项</span> : null}
                <Dropdown trigger={['click']} overlayClassName="fm-menu"
                  menu={{
                    selectable: true,
                    selectedKeys: [sortKey],
                    items: Object.keys(SORT_LABELS).map((k) => ({
                      key: k,
                      label: `${SORT_LABELS[k]}${sortKey === k ? ` ${sortArrow(sortDir)}` : ''}`,
                    })),
                    onClick: ({ key }) => {
                      if (sortKey === key) setSortDir(-sortDir);
                      else { setSortKey(key); setSortDir(key === 'name' ? 1 : -1); }
                    },
                  }}>
                  <button type="button" className="fm-sort-btn" title="排序当前目录">
                    <SortAscendingOutlined /> {SORT_LABELS[sortKey]} {sortArrow(sortDir)}
                  </button>
                </Dropdown>
                {loc.truncated ? (
                  <span className="fm-warn"> · 单目录最多显示前 5000 项，还有 {loc.truncated} 项未列出（用过滤缩小范围）</span>
                ) : null}
                <span className="fm-spacer" />
                <span className="fm-status-tip fm-keys">
                  <span><kbd>双击</kbd>打开</span>
                  <span><kbd>空格</kbd>预览</span>
                  <span><kbd>Ctrl</kbd>/<kbd>Shift</kbd>多选</span>
                  <span><kbd>F2</kbd>改名</span>
                  <span><kbd>右键</kbd>更多</span>
                </span>
              </div>
            </>
          ) : (
            <div className="fm-home fm-scroll">
              {loading ? (
                <div className="fm-skel" aria-label="加载中">
                  {[0, 1, 2, 3].map((i) => <div className="fm-skel-row" key={i} />)}
                </div>
              ) : (
                <>
                  <div className="fm-home-title">驱动器</div>
                  <div className="fm-home-grid">
                    {home.drives.map((d) => (
                      <button type="button" className="fm-home-card" key={d.path} onClick={() => load(d.path)}>
                        <HddOutlined className="fm-home-ico" />
                        <span className="fm-home-name">{d.label || d.type} ({d.path.slice(0, 2)})</span>
                        <span className="fm-home-sub">
                          {d.total ? `剩余 ${fmtBytes(d.free)} / ${fmtBytes(d.total)}` : d.type}
                        </span>
                      </button>
                    ))}
                  </div>
                  <div className="fm-home-title">常用位置</div>
                  <div className="fm-home-grid">
                    {[...home.quick, ...marks].map((r) => (
                      <button type="button" className="fm-home-card" key={r.path} onClick={() => load(r.path)}>
                        <FileOutlined className="fm-home-ico" />
                        <span className="fm-home-name">{r.name}</span>
                        <span className="fm-home-sub" title={r.path}>{r.path}</span>
                      </button>
                    ))}
                  </div>
                </>
              )}
            </div>
          )}

          {/* 列表滚动后浮现的「返回顶部」（实现见 ui.jsx）；换目录/换视图时重挂一次，
              否则新列表已在顶上、按钮还挂着上一个目录的可见态 */}
          <BackToTop key={searchRes ? 'sr' : (loc?.path || 'home')}
            containerRef={listRef} threshold={240} />
        </section>
      </div>

      {/* 空格浮层预览 */}
      {viewer != null && viewerList[viewer] ? createPortal(
        <div className="fm-viewer"
          onMouseDown={(e) => { if (e.target === e.currentTarget) setViewer(null); }}>
          <div className={'fm-viewer-card' + (previewExpanded ? ' pv-wide' : '')}>
            <PreviewFrame file={viewerList[viewer]} position={viewer + 1} total={viewerList.length}
              onRefresh={refreshPreview}
              onStep={delta => setViewer(v => Math.max(0, Math.min(viewerList.length - 1, v + delta)))}
              onOpen={doOpen} onReveal={doReveal} onCopyPath={doCopyPath}
              expanded={previewExpanded} onExpand={() => setPreviewExpanded(v => !v)}
              onClose={() => setViewer(null)} />
          </div>
        </div>, document.body
      ) : null}

      {/* 新建文件夹 */}
      <Modal title="新建文件夹" open={mkdirOpen} onOk={doMkdir} confirmLoading={busy}
        okText="创建" cancelText="取消" onCancel={() => setMkdirOpen(false)}>
        <Input value={mkdirName} onChange={(e) => setMkdirName(e.target.value)}
          placeholder="文件夹名称" maxLength={200}
          onPressEnter={doMkdir} autoFocus />
      </Modal>

      {/* 复制 / 移动目标 */}
      <Modal title={destOp?.op === 'move' ? '移动到…' : '复制到…'} open={!!destOp}
        onOk={doDestOp} confirmLoading={busy} okText={destOp?.op === 'move' ? '移动' : '复制'}
        cancelText="取消" onCancel={() => { setDestOp(null); setDestDir(''); }}>
        <div className="fm-confirm">
          <div className="fm-confirm-row">
            已选 {destOp?.entries?.length || 0} 项
            {(destOp?.entries || []).slice(0, 5).map((e) => e.name).join('、')}
            {(destOp?.entries?.length || 0) > 5 ? '…' : ''}
          </div>
          <div className="fm-dest-row">
            <Input value={destDir} onChange={(e) => setDestDir(e.target.value)}
              placeholder="目标文件夹绝对路径（如 D:\下载）" />
            <Button icon={<FolderOpenOutlined />} onClick={pickDestDir} title="选择文件夹">选择</Button>
          </div>
          <div className="fm-confirm-note">重名时自动加「 (2)」后缀，不会覆盖现有文件</div>
        </div>
      </Modal>

      {/* 本地搜索索引 */}
      <Modal title="本地搜索索引" open={rootsOpen} width={560}
        onCancel={() => setRootsOpen(false)}
        footer={[
          <Button key="cancel" onClick={() => setRootsOpen(false)}>取消</Button>,
          <Button key="clear" danger type="text" onClick={clearIndex}
            title="清空全部索引数据并压缩索引库（可随时重建）"
            disabled={idx?.running || (!idx?.count && !idx?.last_at)}>
            删除索引
          </Button>,
          <Button key="save" onClick={() => saveIndexCfg(false)} loading={busy}
            title="只保存设置，不立即扫描；下一轮增量扫描生效">
            保存
          </Button>,
          <Button key="start" type="primary" onClick={() => saveIndexCfg(true)} loading={busy}
            title={idx?.count
              ? '保存设置并立即增量扫描（不清空已有索引）'
              : '保存设置并开始建立索引'}
            disabled={idx?.running}>
            {idx?.count ? '保存并扫描' : '建立索引'}
          </Button>,
        ]}>
        <div className="fm-idx-modal">
          <div className="fm-idx-sec">
            索引目录
            <span className="fm-muted" style={{ fontWeight: 400 }}>
              （右侧开关 = 该目录建正文索引，供「内容:词」检索）
            </span>
          </div>
          {rootDraft.length ? (
            <div className="fm-idx-roots">
              {rootDraft.map((r) => (
                <div className="fm-idx-root" key={r}>
                  <FolderOutlined className="fm-idx-root-ico" />
                  <span className="fm-idx-path" title={r}>{r}</span>
                  <Tooltip title="开：索引该目录下文本文件的正文（占空间，供「内容:」检索）；关：只索引名称 / 路径 / 大小 / 时间">
                    <Switch
                      checked={contentRoots.some(
                        (c) => c.toLowerCase() === r.toLowerCase())}
                      onChange={(on) => setContentRoots((p) => {
                        const k = r.toLowerCase();
                        const has = p.some((x) => x.toLowerCase() === k);
                        if (on && !has) return [...p, r];
                        if (!on && has) return p.filter((x) => x.toLowerCase() !== k);
                        return p;
                      })} />
                  </Tooltip>
                  <Button size="small" type="text" danger icon={<DeleteOutlined />}
                    title="从索引目录移除（点保存后生效）"
                    onClick={() => setRootDraft((p) => p.filter((x) => x !== r))} />
                </div>
              ))}
            </div>
          ) : (
            <div className="fm-idx-empty">
              还没选择目录——「全盘」一键扫描所有本地磁盘，
              或挑选常用文件夹（U 盘 / 移动硬盘请手动添加）
            </div>
          )}
          <div className="fm-idx-addbar">
            <Button icon={<HddOutlined />} onClick={addWholeDisks}>
              全盘（本地磁盘）
            </Button>
            <Button icon={<FolderOpenOutlined />} onClick={addRootViaPicker}>
              选择文件夹
            </Button>
          </div>
          <div className="fm-idx-pathrow">
            <Input value={rootInput} placeholder={'或粘贴绝对路径，例如 D:\\资料'}
              onChange={(e) => setRootInput(e.target.value)} onPressEnter={addRootManual} />
            <Button onClick={addRootManual} disabled={!rootInput.trim()}>添加</Button>
          </div>

          <div className="fm-idx-sec">扫描参数</div>
          <div className="fm-idx-line">
            <span className="fm-idx-label">自动增量</span>
            <InputNumber min={0} max={1440} value={intervalMin}
              onChange={(v) => setIntervalMin(v ?? 60)} addonAfter="分钟" />
            <span className="fm-muted">0 = 只手动刷新</span>
          </div>
          <div className="fm-idx-line">
            <span className="fm-idx-label">额外排除</span>
            <Input value={excludesText}
              placeholder="目录名，逗号分隔（默认已排除 node_modules / .git 等）"
              onChange={(e) => setExcludesText(e.target.value)} />
          </div>
          <div className="fm-idx-line">
            <span className="fm-idx-label">正文预算</span>
            <InputNumber min={0} max={65536} value={budgetMb}
              onChange={(v) => setBudgetMb(v ?? 1024)} addonAfter="MB" />
            <span className="fm-muted">
              0 = 不限
              {idx?.content_used_bytes
                ? ` · 已用 ${(idx.content_used_bytes / 1048576).toFixed(1)}MB`
                : ''}
              {idx?.content_capped ? ' · 已到上限（超出部分只索引名称）' : ''}
            </span>
          </div>

          {idx?.last_at ? (
            <div className="fm-confirm-note">
              上次扫描：{fmtStamp(idx.last_at)} · 收录 {idx.count} 项
              {idx?.db_size
                ? ` · 索引库 ${fmtBytes(idx.db_size)}`
                : ''}
              {idx?.last_scan_aborted ? (
                <span title="停止时只保留已扫到的结果，未遍历的陈旧记录留给下一轮完整扫描清理">
                  {' '}· 上次为中途停止（陈旧记录未清理）
                </span>
              ) : null}
              {idx.last_error_count ? (
                <span title={idx.last_error}>
                  {' '}· 跳过 {idx.last_error_count} 个无法读取的目录
                  （无权限 / 被占用，整盘扫描的常态，不影响结果）
                </span>
              ) : null}
            </div>
          ) : null}
          <div className="fm-confirm-note">
            右侧开关只决定「哪些目录建正文」；「保存」下一轮扫描生效，
            「保存并扫描」立即开始增量扫描（不清空已有索引；要彻底重建先「删除索引」）。
          </div>
          <div className="fm-confirm-note">
            索引只把文件名 / 路径 / 大小 / 时间存进本地数据库
            （正文仅对开启的根、按预算摄取）；建立期间可以正常浏览其它目录。
          </div>
        </div>
      </Modal>

      {/* 批量重命名 / 空间分析 */}
      <FmRenameModal open={batchOpen} entries={selectedEntries}
        onClose={() => setBatchOpen(false)} onDone={reload} />
      <FmAnalysisModal open={analysisOpen} initialDir={loc?.path || ''}
        onClose={() => setAnalysisOpen(false)} onNavigate={(p) => load(p)} />

      {/* 收集类通知（常驻小卡，右下角叠放）：对比槽位 1/2→2/2；PDF 工具收集篮 */}
      {(slotNotice || pdfNotice) ? (
        <div className="fm-notices">
          {slotNotice && slotDismissed !== slotNotice.fp ? (
            <div className="fm-cmp-notice">
              <DiffOutlined className="fm-cmp-notice-ico" />
              <span>
                内容对比 {slotNotice.n}/2 · {slotNotice.label}
                {slotNotice.ready ? ' · A / B 已就位' : ' · 从任意目录再发一个凑齐'}
              </span>
              {slotNotice.ready ? (
                <Button size="small" type="primary" onClick={() => go('#/compare')}>去对比</Button>
              ) : null}
              <Button size="small" type="text" icon={<CloseOutlined />} title="先收起"
                onClick={() => setSlotDismissed(slotNotice.fp)} />
            </div>
          ) : null}
          {pdfNotice && pdfDismissed !== `pdf-${pdfNotice.total}` ? (
            <div className="fm-cmp-notice">
              <FilePdfOutlined className="fm-cmp-notice-ico" />
              <span>
                PDF 工具：
                {pdfNotice.pdf ? `${pdfNotice.pdf} 个 PDF` : ''}
                {pdfNotice.pdf && pdfNotice.img ? ' · ' : ''}
                {pdfNotice.img ? `${pdfNotice.img} 张图片` : ''}
              </span>
              <Button size="small" type="primary" onClick={() => go('#/pdftools')}>去处理</Button>
              <Button size="small" type="text" icon={<CloseOutlined />} title="先收起"
                onClick={() => setPdfDismissed(`pdf-${pdfNotice.total}`)} />
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
