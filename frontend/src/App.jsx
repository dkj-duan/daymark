import React, { useEffect, useLayoutEffect, useState, useCallback, useRef, Suspense, lazy } from 'react';
import { App as AntApp, Button, Modal, Tooltip } from 'antd';
import { ArrowLeftOutlined, CloseOutlined, StarFilled } from '@ant-design/icons';
import { api, setUnauthorizedHandler } from './lib/api.js';
import { onDomainChange } from './lib/bus.js';
import CommandPalette from './components/CommandPalette.jsx';
import ShortcutsModal from './components/ShortcutsModal.jsx';
import UpdateModal from './components/UpdateModal.jsx';
import GlobalDropOverlay from './components/GlobalDropOverlay.jsx';
import UploadProgressOverlay from './pages/upload/UploadProgressOverlay.jsx';
import { initUpdaterAutoCheck } from './lib/updaterStore.js';
import './styles/global-enhancements.css';
import Login from './components/Login.jsx';
import ErrorBoundary from './components/ErrorBoundary.jsx';
import { PageError } from './lib/ui.jsx';
import NotesSkeleton from './features/notes/NotesSkeleton.jsx';
import HomeSkeleton from './features/home/HomeSkeleton.jsx';
import PagePreparation from './components/PagePreparation.jsx';
import RoutePlaceholder from './components/RoutePlaceholder.jsx';
import usePageHandoff from './hooks/usePageHandoff.js';
import { parseHash, PAGES, TOOLBOX_TOOLS } from './lib/routes.js';
import SideNav from './components/SideNav.jsx';
import TopBar from './components/TopBar.jsx';

const OVERLAY_PAGES = new Set(['settings', 'about']);

function pageKey(route) {
  if (route.page === 'git' && route.projectView) return `git-project-${route.projectId}`;
  if (route.page === 'monitor') return `monitor-${route.monitorId}`;
  return route.page;
}

/* ---------- 路由页面按需加载 ----------
   每个页面单独一个 chunk，切到才拉；主包只留壳 + 常驻组件
   （搜索面板 / 上传浮层 / 登录 / 命令面板）。chunk 加载失败由
   ErrorBoundary 兜底。新增页面见 routes.js 顶部步骤。 */
const HomePage = lazy(() => import('./pages/HomePage.jsx'));
const RecordsPage = lazy(() => import('./pages/RecordsPage.jsx'));
const ReportsPage = lazy(() => import('./pages/ReportsPage.jsx'));
const NotesPage = lazy(() => import('./pages/NotesPage.jsx'));
const InboxPage = lazy(() => import('./pages/InboxPage.jsx'));
const MediaTasksPage = lazy(() => import('./pages/MediaTasksPage.jsx'));
const TodoPage = lazy(() => import('./pages/TodoPage.jsx'));
const GitPage = lazy(() => import('./pages/GitPage.jsx'));
const ProjectWorkspacePage = lazy(() => import('./pages/ProjectWorkspacePage.jsx'));
const SitesPage = lazy(() => import('./pages/SitesPage.jsx'));
const PortsPage = lazy(() => import('./pages/PortsPage.jsx'));
const ProxyPage = lazy(() => import('./pages/ProxyPage.jsx'));
const ClipboardPage = lazy(() => import('./pages/ClipboardPage.jsx'));
const ImagesPage = lazy(() => import('./pages/ImagesPage.jsx'));
const VideosPage = lazy(() => import('./pages/VideosPage.jsx'));
const MonitorDetailPage = lazy(() => import('./pages/MonitorDetailPage.jsx'));
const SettingsPage = lazy(() => import('./pages/SettingsPage.jsx'));
const AutoPage = lazy(() => import('./pages/AutoPage.jsx'));
const AboutPage = lazy(() => import('./pages/AboutPage.jsx'));
const ComparePage = lazy(() => import('./pages/ComparePage.jsx'));
const ToolboxPage = lazy(() => import('./pages/ToolboxPage.jsx'));
const UploadPage = lazy(() => import('./pages/UploadPage.jsx'));
const ScreenshotPage = lazy(() => import('./pages/ScreenshotPage.jsx'));
const RecordPage = lazy(() => import('./pages/RecordPage.jsx'));
const MemoryPage = lazy(() => import('./pages/MemoryPage.jsx'));
const Pdf2CadPage = lazy(() => import('./pages/Pdf2CadPage.jsx'));
const PdfToolsPage = lazy(() => import('./pages/PdfToolsPage.jsx'));
const QrPage = lazy(() => import('./pages/QrPage.jsx'));
const DecisionPage = lazy(() => import('./pages/DecisionPage.jsx'));
const CountdownPage = lazy(() => import('./pages/CountdownPage.jsx'));
const LifePage = lazy(() => import('./pages/LifePage.jsx'));
const JsonPage = lazy(() => import('./pages/JsonPage.jsx'));
const PasswordsPage = lazy(() => import('./pages/PasswordsPage.jsx'));
const FilesPage = lazy(() => import('./pages/FilesPage.jsx'));
const MSharePage = lazy(() => import('./pages/MSharePage.jsx'));
const LanPage = lazy(() => import('./pages/LanPage.jsx'));
const IpPage = lazy(() => import('./pages/IpPage.jsx'));
const SshPage = lazy(() => import('./pages/SshPage.jsx'));
const TrendingPage = lazy(() => import('./pages/TrendingPage.jsx'));
import {
  hydrateGlobalChatFromDb, openGlobalChat, toggleGlobalChat, useGlobalChat,
} from './lib/globalChatStore.js';
import BrandMark from './components/BrandMark.jsx';
const AudioPage = lazy(() => import('./pages/AudioPage.jsx'));
const ChangelogPage = lazy(() => import('./pages/ChangelogPage.jsx'));
const DevToolsPage = lazy(() => import('./pages/DevToolsPage.jsx'));
const GlobalAiChat = lazy(() => import('./components/GlobalAiChat.jsx'));

export default function App({
  themeMode = 'light', onToggleTheme,
  lightPalette = 'pure', onChangePalette,
  darkPalette = 'charcoal', onChangeDarkPalette,
}) {
  const { message } = AntApp.useApp();
  const initialRouteRef = useRef(null);
  if (!initialRouteRef.current) initialRouteRef.current = parseHash();
  const initialRoute = initialRouteRef.current;
  const [authed, setAuthed] = useState(false);
  const [needLogin, setNeedLogin] = useState(false);
  const [route, setRoute] = useState(() => OVERLAY_PAGES.has(initialRoute.page)
    ? { page: 'home' } : initialRoute);
  const routeRef = useRef(route);
  const appContent = useRef(null);
  const activePageKey = pageKey(route);
  const pendingPageRoot = useRef(null);
  const pendingDialogRoot = useRef(null);
  const { entry: pageEntry, start: startPage, ready: showPage } = usePageHandoff(true);
  const seenPagesRef = useRef(new Set());
  useEffect(() => {
    if (!pageEntry) seenPagesRef.current.add(pageKey(route));
  }, [pageEntry, route]);
  const {
    entry: dialogEntry, start: startDialog, ready: showDialog, cancel: cancelDialog,
  } = usePageHandoff(OVERLAY_PAGES.has(initialRoute.page));

  useLayoutEffect(() => {
    if (appContent.current) appContent.current.scrollTop = 0;
  }, [activePageKey]);
  const [dialogRoute, setDialogRoute] = useState(() =>
    OVERLAY_PAGES.has(initialRoute.page) ? initialRoute : null);
  const dialogRouteRef = useRef(dialogRoute);
  const dialogReturnHash = useRef(null);
  if (dialogReturnHash.current === null) {
    dialogReturnHash.current = OVERLAY_PAGES.has(initialRoute.page)
      ? '#/' : (location.hash || '#/');
  }
  const [profile, setProfile] = useState(null);
  const [badges, setBadges] = useState({});
  const [appVersion, setAppVersion] = useState('');
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const [qaSeen, setQaSeen] = useState(false);
  const globalChat = useGlobalChat();
  const openHistoryQa = useCallback((arg = '') => {
    setQaSeen(true);
    if (arg && typeof arg === 'object') {
      openGlobalChat({
        question: String(arg.question || ''),
        sessionId: String(arg.sessionId || ''),
        attachment: arg.attachment || null,
        prompt: String(arg.prompt || ''),
      });
      return;
    }
    openGlobalChat({ question: String(arg || '') });
  }, []);
  const onToggleGlobalChat = useCallback(() => {
    setQaSeen(true);
    toggleGlobalChat();
  }, []);
  useEffect(() => {
    const seenImgIds = new Set();
    const onOpenQa = (ev) => openHistoryQa(ev?.detail || '');
    const onAskImage = (ev) => {
      const detail = ev?.detail || {};
      if (!detail.attachment) return;
      if (detail.id) {
        if (seenImgIds.has(detail.id)) return;
        seenImgIds.add(detail.id);
        if (seenImgIds.size > 30) seenImgIds.clear();
      }
      // 如果当前就在 SSH 页且已打开 SSH AI，交给 SSH AI 处理；否则直接拉起全局 AI
      const sshOpen = location.hash.startsWith('#/ssh') && document.querySelector('.ssh-ai-panel.open');
      if (sshOpen) {
        window.dispatchEvent(new CustomEvent('vigil-ssh-ai-attach', { detail }));
        return;
      }
      openHistoryQa({ attachment: detail.attachment, prompt: detail.prompt || '' });
    };
    const onKeyQa = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && String(e.key || '').toLowerCase() === 'l') {
        e.preventDefault();
        onToggleGlobalChat();
      }
    };
    const checkPendingImage = async () => {
      try {
        const res = await api('GET', '/api/ai/pending-image');
        if (res?.item?.attachment) {
          onAskImage({ detail: res.item });
        }
      } catch { /* ignore */ }
    };
    const onWinFocus = () => { checkPendingImage(); };
    window.addEventListener('vigil-open-history-qa', onOpenQa);
    window.addEventListener('vigil-ai-ask-image', onAskImage);
    window.addEventListener('keydown', onKeyQa);
    window.addEventListener('focus', onWinFocus);
    const checkHashAsk = () => {
      if (location.hash.includes('ask=1')) {
        openHistoryQa('');
        try { history.replaceState(null, '', '#/'); } catch { /* ignore */ }
      }
    };
    checkHashAsk();
    window.addEventListener('hashchange', checkHashAsk);
    return () => {
      window.removeEventListener('vigil-open-history-qa', onOpenQa);
      window.removeEventListener('vigil-ai-ask-image', onAskImage);
      window.removeEventListener('keydown', onKeyQa);
      window.removeEventListener('focus', onWinFocus);
      window.removeEventListener('hashchange', checkHashAsk);
    };
  }, [openHistoryQa, onToggleGlobalChat]);
  const [paletteHotkey, setPaletteHotkey] = useState('ctrl+k');
  const [paletteHotkeyOn, setPaletteHotkeyOn] = useState(true);
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem('vigil_side_collapsed') === '1');
  const [backendUpdated, setBackendUpdated] = useState(false);
  const bootRef = useRef(null);
  useEffect(() => {
    const checkRuntime = async () => {
      try {
        const rt = await api('GET', '/api/app/runtime');
        const sig = `${rt?.version || ''}:${rt?.boot_time || 0}`;
        if (!bootRef.current) bootRef.current = sig;
        else if (sig !== bootRef.current) setBackendUpdated(true);
      } catch {
        // 后端短暂重启中忽略
      }
    };
    checkRuntime();
    const onVis = () => { if (document.visibilityState === 'visible') checkRuntime(); };
    document.addEventListener('visibilitychange', onVis);
    return () => document.removeEventListener('visibilitychange', onVis);
  }, []);
  const toggleSide = useCallback(() => {
    setCollapsed((v) => {
      localStorage.setItem('vigil_side_collapsed', v ? '0' : '1');
      return !v;
    });
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => setNeedLogin(true));
  }, []);

  const matchCombo = useCallback((e, combo) => {
    const raw = String(combo || 'ctrl+k').trim().toLowerCase();
    const parts = raw.split('+').map((x) => x.trim()).filter(Boolean);
    const mods = new Set(parts.filter((p) => ['ctrl', 'alt', 'shift', 'win', 'meta'].includes(p)));
    const keys = parts.filter((p) => !['ctrl', 'alt', 'shift', 'win', 'meta'].includes(p));
    if (!keys.length) return false;
    const wantCtrl = mods.has('ctrl');
    const wantAlt = mods.has('alt');
    const wantShift = mods.has('shift');
    const wantWin = mods.has('win') || mods.has('meta');
    if (!!e.ctrlKey !== wantCtrl) return false;
    if (!!e.altKey !== wantAlt) return false;
    if (!!e.shiftKey !== wantShift) return false;
    if (!!e.metaKey !== wantWin) return false;
    const k = String(e.key || '').toLowerCase();
    return keys.includes(k);
  }, []);

  useEffect(() => {
    const onKey = (e) => {
      if (paletteHotkeyOn && matchCombo(e, paletteHotkey)) {
        e.preventDefault();
        setPaletteOpen((v) => !v);
        return;
      }
      if (e.key === '/' && (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey) {
        e.preventDefault();
        setShortcutsOpen((v) => !v);
        return;
      }
      const tag = (e.target && e.target.tagName) || '';
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || e.target?.isContentEditable) return;
      if (e.key === '?' && e.shiftKey && !e.ctrlKey && !e.altKey && !e.metaKey) {
        e.preventDefault();
        setShortcutsOpen((v) => !v);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [paletteHotkeyOn, paletteHotkey, matchCombo]);

  useEffect(() => {
    const onOpen = () => setPaletteOpen(true);
    window.addEventListener('vigil-open-palette', onOpen);
    return () => window.removeEventListener('vigil-open-palette', onOpen);
  }, []);

  useEffect(() => {
    (async () => {
      try {
        const s = await api('GET', '/api/session');
        if (s.version) setAppVersion(s.version);
        if (s.auth_required && !s.authed) setNeedLogin(true);
        else setAuthed(true);
      } catch { /* 服务器未就绪 */ }
    })();
  }, []);

  useEffect(() => {
    const onHash = () => {
      const next = parseHash();
      if (OVERLAY_PAGES.has(next.page)) {
        if (dialogRouteRef.current?.page !== next.page) startDialog();
        dialogRouteRef.current = next;
        setDialogRoute(next);
        return;
      }
      dialogReturnHash.current = location.hash || '#/';
      const previous = routeRef.current;
      if (pageKey(next) !== pageKey(previous) && !seenPagesRef.current.has(pageKey(next))) startPage();
      routeRef.current = next;
      setRoute(next);
      dialogRouteRef.current = null;
      setDialogRoute(null);
      cancelDialog();
    };
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, [startPage, startDialog, cancelDialog]);

  const closeSettingsAbout = useCallback(() => {
    const returnHash = dialogReturnHash.current || '#/';
    dialogRouteRef.current = null;
    setDialogRoute(null);
    cancelDialog();
    if (location.hash !== returnHash) location.hash = returnHash;
  }, [cancelDialog]);

  const refreshProfile = useCallback(async () => {
    try {
      const d = await api('GET', '/api/settings');
      setProfile(d.profile || {});
      const app = d.app || {};
      setPaletteHotkey(app.palette_hotkey || 'ctrl+k');
      setPaletteHotkeyOn(app.palette_hotkey_enabled !== false);
    } catch { /* ignore */ }
  }, []);

  useEffect(() => { if (authed) { refreshProfile(); hydrateGlobalChatFromDb(); } }, [authed, refreshProfile]);
  useEffect(() => { if (authed) initUpdaterAutoCheck(); }, [authed]);

  const badgesJsonRef = useRef('');
  const loadBadges = useCallback(async () => {
    try {
      const d = await api('GET', '/api/nav-badges');
      if (d && typeof d === 'object') {
        const sig = JSON.stringify(d);
        if (sig !== badgesJsonRef.current) {
          badgesJsonRef.current = sig;
          setBadges(d);
        }
      }
    } catch { /* ignore */ }
  }, []);

  const setDnd = useCallback(async (minutes) => {
    try {
      const dnd = await api('POST', '/api/notices/dnd', { minutes });
      setBadges((prev) => ({ ...prev, dnd }));
      message.success(minutes > 0 ? `已开启专注免打扰 ${minutes} 分钟` : '已关闭专注免打扰');
    } catch (e) {
      message.error(e.message || '切换免打扰失败');
    }
  }, [message]);

  useEffect(() => {
    if (!authed) return undefined;
    let lastAt = 0;
    const trigger = (force = false) => {
      if (document.hidden) return;
      const nowMs = Date.now();
      if (!force && nowMs - lastAt < 1500) return;
      lastAt = nowMs;
      loadBadges();
    };
    trigger(true);
    const t = setInterval(() => trigger(true), 10000);
    const onRefresh = () => trigger(true);
    const onFocus = () => trigger(false);
    const onVis = () => { if (document.visibilityState === 'visible') trigger(false); };
    const offBus = onDomainChange('*', () => trigger(true));
    window.addEventListener('vigil-badges-refresh', onRefresh);
    window.addEventListener('vigil-sync-done', onRefresh);
    window.addEventListener('focus', onFocus);
    document.addEventListener('visibilitychange', onVis);
    return () => {
      clearInterval(t);
      offBus();
      window.removeEventListener('vigil-badges-refresh', onRefresh);
      window.removeEventListener('vigil-sync-done', onRefresh);
      window.removeEventListener('focus', onFocus);
      document.removeEventListener('visibilitychange', onVis);
    };
  }, [authed, loadBadges]);

  /* 页面级导航守卫：笔记等页面有未保存改动时，go() 先问页面再跳 */
  const navGuardRef = useRef(null);
  const setPageGuard = useCallback((fn) => { navGuardRef.current = fn; }, []);

  const go = useCallback((hash) => {
    const guard = navGuardRef.current;
    if (guard && guard(hash) === false) return;
    location.hash = hash;
  }, []);

  /* 工具页（TOOLBOX_TOOLS 成员）恒可 Esc 返回工具箱——不依赖入口来源：
     从工具箱、启动器、命令面板、直达链接进来都该有出口（2026-10 反馈：
     启动器进入后返回条与 Esc 双双失效，因为 from=toolbox 只有工具箱页会带）。
     页面内部想先消费 Esc 的（如对比页返回输入态）调用 e.preventDefault()，
     这里只在未被消费时兜底。 */
  const escBack = TOOLBOX_TOOLS.includes(route.page);
  useEffect(() => {
    if (!escBack) return undefined;
    const onKey = (e) => {
      if (e.key !== 'Escape' || e.defaultPrevented || e.isComposing || e.keyCode === 229) return;
      // 存在全局弹层（命令面板/快捷键/设置弹窗）时不拦截 Esc 返回工具箱
      if (paletteOpen || shortcutsOpen || !!dialogRoute) return;
      // 焦点位于可编辑输入控件内时，Esc 应交还输入框/编辑器，防中文输入法误退出丢数据
      const target = e.target;
      const tag = (target && target.tagName) || '';
      if (
        tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT'
        || target?.isContentEditable
        || target?.closest?.('.cm-editor, .ProseMirror, .xterm')
      ) {
        return;
      }
      // 工具页内打开了任意 Modal / Drawer / 下拉浮层时，Esc 应先关闭浮层
      const hasOpenOverlay = document.querySelector(
        '.ant-modal-wrap:not([style*="display: none"]), .ant-drawer-open, '
        + '.ant-select-dropdown:not(.ant-select-dropdown-hidden), '
        + '.ant-dropdown:not(.ant-dropdown-hidden), '
        + '.ant-popover:not(.ant-popover-hidden)',
      );
      if (hasOpenOverlay) return;
      e.preventDefault();
      go('#/toolbox');
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [escBack, go, paletteOpen, shortcutsOpen, dialogRoute]);

  if (needLogin) {
    return <Login onOk={() => {
      startPage();
      if (dialogRoute) startDialog();
      setNeedLogin(false);
      setAuthed(true);
    }} />;
  }

  const page = route.page;
  const pageTitle = PAGES[page]?.tip || PAGES[page]?.label || '站点详情';
  const fitsContent = (page) => page === 'home' || page === 'git' || page === 'records' || page === 'reports'
    || page === 'notes' || page === 'mediaTasks' || page === 'inbox'
    || page === 'sites' || page === 'monitor' || page === 'ports' || page === 'proxy'
    || page === 'clipboard' || page === 'images' || page === 'videos' || page === 'todo'
    || page === 'compare' || page === 'toolbox' || page === 'upload' || page === 'screenshot'
    || page === 'record' || page === 'memory' || page === 'pdf2cad'
    || page === 'pdftools' || page === 'qr' || page === 'audio' || page === 'files'
    || page === 'decision' || page === 'countdown' || page === 'life' || page === 'json'
    || page === 'devtools' || page === 'passwords'
    || page === 'mshare' || page === 'ssh' || page === 'trending' || page === 'ip'
    || page === 'lan'
    || page === 'auto';

  const pending = !!pageEntry;

  return (
    <div className="app-shell">
      <div className="app-body">
        <CommandPalette
          open={paletteOpen}
          onClose={() => setPaletteOpen(false)}
          go={go}
          themeMode={themeMode}
          onToggleTheme={onToggleTheme}
          dnd={badges.dnd}
          onSetDnd={setDnd}
          onOpenShortcuts={() => setShortcutsOpen(true)}
          onOpenHistoryQa={openHistoryQa}
        />
        <ShortcutsModal open={shortcutsOpen} onClose={() => setShortcutsOpen(false)} go={go} />
        <UpdateModal go={go} />
        <GlobalDropOverlay page={route.page} go={go} />
        <SideNav route={route} profile={profile} badges={badges} go={go} collapsed={collapsed} onToggleSide={toggleSide} />
        <div className="app-main">
          <TopBar
            go={go}
            appVersion={appVersion}
            badges={badges}
            themeMode={themeMode}
            onToggleTheme={onToggleTheme}
            onOpenPalette={() => setPaletteOpen(true)}
            onOpenShortcuts={() => setShortcutsOpen(true)}
            onSetDnd={setDnd}
            paletteHint={paletteHotkeyOn ? paletteHotkey.replace(/\+/g, ' + ').toUpperCase() : ''}
          />
          <div className={`app-content${pageEntry ? ' staging-page' : ''}`} ref={appContent}>
            {backendUpdated && (
              <div className="runtime-banner" role="status">
                <span>后端服务已重启或更新，建议刷新页面以保持一致</span>
                <div>
                  <Button size="small" type="primary" onClick={() => location.reload()}>刷新页面</Button>
                  <Button size="small" type="text" onClick={() => setBackendUpdated(false)}>忽略</Button>
                </div>
              </div>
            )}
            {pageEntry?.timedOut ? (
              <PageError description="首屏加载超时，请重试" onRetry={() => startPage()} />
            ) : pending && (
              <div className={`page route-loading${fitsContent(page) ? ' page-fit' : ''}${TOOLBOX_TOOLS.includes(page) ? ' page-tool' : ''}`}
                key="page-loading" data-loading-page={page}>
                {TOOLBOX_TOOLS.includes(page) && (
                  <div className="tb-backbar">
                    <Button size="small" icon={<ArrowLeftOutlined />} onClick={() => go('#/toolbox')}>返回工具箱</Button>
                  </div>
                )}
                {page === 'notes' ? <NotesSkeleton /> : page === 'home' ? (
                  <div role="status" aria-label="正在加载首页" className="route-home-placeholder"><HomeSkeleton /></div>
                ) : (
                  <RoutePlaceholder page={page} route={route} title={pageTitle} icon={PAGES[page]?.icon} />
                )}
              </div>
            )}
            {!pageEntry?.timedOut && (
            <div
              className={`page${page === 'notes' ? ' page-notes' : ''}${fitsContent(page) ? ' page-fit' : ''}${TOOLBOX_TOOLS.includes(page) ? ' page-tool' : ''}${pending ? ' page-pending' : ' page-tb-reveal'}`}
              inert={pending ? '' : undefined}
              ref={pending ? pendingPageRoot : undefined}
              data-page={page}
              key={activePageKey}
            >
              <ErrorBoundary onError={pending ? showPage : undefined}>
              {TOOLBOX_TOOLS.includes(page) && (
                <div className="tb-backbar">
                  <Button size="small" icon={<ArrowLeftOutlined />}
                    onClick={() => go('#/toolbox')}>
                    返回工具箱
                  </Button>
                </div>
              )}
              <Suspense fallback={null}>
              <PagePreparation rootRef={pendingPageRoot} onReady={pending ? showPage : undefined}>
{page === 'home' && <HomePage profile={profile} go={go} closeout={route.closeout} onEditProfile={refreshProfile} />}
              {page === 'records' && (
                <RecordsPage tab={route.tab} day={route.day}
                             focus={route.focus} hl={route.hl} go={go} />
              )}
              {page === 'reports' && (
                <ReportsPage kind={route.kind} period={route.period}
                             current={!!route.current} refine={!!route.refine}
                             q={route.q} hl={route.hl} />
              )}
              {page === 'notes' && (
                <NotesPage uid={route.uid} focus={route.focus} hl={route.hl} isNew={route.isNew}
                           themeMode={themeMode} setPageGuard={setPageGuard} go={go} />
              )}
              {page === 'todo' && <TodoPage initialQ={route.q} openNew={route.openNew} focusId={route.focus} go={go} />}
              {page === 'inbox' && <InboxPage itemId={route.id} go={go} />}
              {page === 'mediaTasks' && <MediaTasksPage taskId={route.id} go={go} />}
              {page === 'git' && (route.projectView
                ? <ProjectWorkspacePage projectId={route.projectId} section={route.projectSection} go={go} />
                : <GitPage initialQ={route.q} initialProjectId={route.projectId} go={go} />)}
            {page === 'sites' && <SitesPage go={go} />}
            {page === 'ports' && (
              <PortsPage initialQ={route.q || ''} selectedPid={route.pid ?? null} />
            )}
            {page === 'proxy' && <ProxyPage go={go} />}
            {page === 'clipboard' && <ClipboardPage initialQ={route.q} />}
            {page === 'images' && <ImagesPage initialIn={route.in} initialIns={route.ins} />}
            {page === 'videos' && <VideosPage initialTool={route.tool} initialIns={route.ins} />}
            {page === 'compare' && (
              <ComparePage initialIn={route.in} initialIns={route.ins}
                clipA={route.clipA} clipB={route.clipB} />
            )}
            {page === 'toolbox' && <ToolboxPage go={go} />}
            {page === 'upload' && <UploadPage go={go} focus={route.focus} />}
            {page === 'screenshot' && <ScreenshotPage go={go} />}
            {page === 'record' && <RecordPage go={go} />}
            {page === 'memory' && <MemoryPage />}
            {page === 'pdf2cad' && <Pdf2CadPage />}
            {page === 'pdftools' && <PdfToolsPage initialIn={route.in} initialIns={route.ins} />}
            {page === 'qr' && <QrPage initialIn={route.in} initialText={route.text} />}
            {page === 'decision' && <DecisionPage initialTool={route.tool} />}
            {page === 'countdown' && <CountdownPage />}
            {page === 'life' && <LifePage profile={profile} onProfileSaved={refreshProfile} go={go} />}
            {page === 'json' && <JsonPage initialIn={route.in} initialIns={route.ins} />}
            {page === 'devtools' && <DevToolsPage initialTool={route.tool} go={go} />}
            {page === 'passwords' && <PasswordsPage />}
            {page === 'files' && <FilesPage go={go} />}
            {page === 'audio' && <AudioPage initialIns={route.ins} />}
            {page === 'mshare' && <MSharePage />}
            {page === 'lan' && <LanPage />}
            {page === 'ip' && <IpPage />}
            {page === 'ssh' && <SshPage />}
            {page === 'trending' && (
              <TrendingPage
                initialDate={route.date}
                initialLang={route.lang}
                initialTab={route.tab}
                initialRepo={route.repo}
                initialRepoSection={route.repoSection}
                go={go}
              />
            )}
            {page === 'auto' && <AutoPage route={route} />}
            {page === 'monitor' && <MonitorDetailPage monitorId={route.monitorId} go={go} />}
            {page === 'changelog' && <ChangelogPage version={appVersion} />}
              </PagePreparation>
              </Suspense>
            </ErrorBoundary>
          </div>
            )}
        </div>
        <footer className="app-footer">
          <span className="slogan">坚持记录，未来的你会感谢现在的自己 <b><StarFilled /></b></span>
          <span>本地存储 <span className="footer-sep">|</span> v{appVersion || '…'}</span>
        </footer>
        </div>
        {qaSeen && (
          <Suspense fallback={null}>
            <GlobalAiChat route={route} currentPage={page} go={go} />
          </Suspense>
        )}
      </div>
      <Modal
        className="settings-about-modal"
        wrapClassName="settings-about-modal-wrap"
        open={!!dialogRoute}
        forceRender
        width={1080}
        centered
        title={null}
        footer={null}
        closable={false}
        keyboard
        maskClosable
        destroyOnClose={false}
        onCancel={closeSettingsAbout}
      >
        {dialogRoute && (
          <div className={`settings-about-dialog settings-about-dialog-${dialogRoute.page}`}>
            <button type="button" className="settings-about-close"
              onClick={closeSettingsAbout} aria-label="关闭">
              <CloseOutlined />
            </button>
            {dialogEntry?.timedOut ? (
              <PageError description="首屏加载超时，请重试" onRetry={() => startDialog()} />
            ) : dialogEntry && (
              <RoutePlaceholder page={dialogRoute.page} route={dialogRoute} title={dialogRoute.page === 'settings' ? '设置' : '关于'} />
            )}
            {!dialogEntry?.timedOut && (
              <div className={dialogEntry ? 'dialog-pending' : 'dialog-presented'} ref={pendingDialogRoot}
                inert={dialogEntry ? '' : undefined}>
              <ErrorBoundary key={dialogRoute.page} onError={dialogEntry ? showDialog : undefined}>
              <Suspense fallback={null}>
                <PagePreparation rootRef={pendingDialogRoot} onReady={dialogEntry ? showDialog : undefined}>
                {dialogRoute.page === 'settings' && (
                  <SettingsPage
                    profile={profile}
                    onSaved={refreshProfile}
                    themeMode={themeMode}
                    lightPalette={lightPalette}
                    onChangePalette={onChangePalette}
                    darkPalette={darkPalette}
                    onChangeDarkPalette={onChangeDarkPalette}
                    initialSection={dialogRoute.section}
                    onToggleTheme={(want, event) => {
                      if (!onToggleTheme) return;
                      // want 可为 true/false 或 'dark'/'light'；不能用 !!want（'light' 也是真值）
                      const nextDark = want === true || want === 'dark';
                      if ((themeMode === 'dark') !== nextDark) onToggleTheme(event);
                    }}
                  />
                )}
                {dialogRoute.page === 'about' && <AboutPage version={appVersion} />}
                </PagePreparation>
              </Suspense>
            </ErrorBoundary>
              </div>
            )}
          </div>
        )}
      </Modal>
      {/* 右下角产品 Logo 全局 AI 对话悬浮入口（SSH 页自带专属 AI 运维助手，隐藏全局浮标避免混淆与遮挡） */}
      {page !== 'ssh' && (
        <Tooltip
          placement="left"
          title={globalChat.busyJobId
            ? 'AI 正在后台生成回复，点击展开查看 (Ctrl+Shift+L)'
            : '日迹 AI 对话 (Ctrl+Shift+L)'}
        >
          <button
            type="button"
            className={`gchat-fab${globalChat.busyJobId ? ' is-busy' : ''}${globalChat.open ? ' is-hidden' : ''}`}
            onClick={onToggleGlobalChat}
            aria-label="打开日迹 AI 对话"
            tabIndex={globalChat.open ? -1 : 0}
          >
            <BrandMark size={42} />
            {globalChat.busyJobId && <span className="gchat-fab-dot" aria-hidden="true" />}
          </button>
        </Tooltip>
      )}
      {/* 全局上传进度浮层：任意页面可见，切菜单进度不丢 */}
      <UploadProgressOverlay />
    </div>
  );
}
