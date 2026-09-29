import React, { useEffect, useState, useCallback, useRef, Suspense, lazy } from 'react';
import { App as AntApp, Badge, Button, Dropdown, Spin, Tooltip } from 'antd';
import {
  BellOutlined, BookOutlined, BulbFilled, BulbOutlined, CalendarOutlined, CheckSquareOutlined,
  FileTextOutlined, GlobalOutlined, HomeOutlined, LeftOutlined, PictureOutlined, ProfileOutlined,
  RightOutlined, SettingOutlined, InfoCircleOutlined, EditOutlined, GithubOutlined,
  SearchOutlined, ApiOutlined, SnippetsOutlined, ThunderboltOutlined, VideoCameraOutlined,
  DiffOutlined, ToolOutlined, ArrowLeftOutlined, CloudUploadOutlined,
} from '@ant-design/icons';
import { api, setUnauthorizedHandler } from './api.js';
import { fmtTime } from './util.js';
import { debounce } from './hooks.js';
import BrandMark from './BrandMark.jsx';
import CommandPalette from './CommandPalette.jsx';
import UploadProgressOverlay from './pages/upload/UploadProgressOverlay.jsx';
import SyncPill from './SyncPill.jsx';
import { fmtBytes, rowType, TYPE_GLYPH } from './pages/upload/constants.jsx';
import Login from './Login.jsx';
import ErrorBoundary from './ErrorBoundary.jsx';
import { PageLoading } from './ui.jsx';
import { Hi, searchSnippet, dueShort } from './search.jsx';

/* ---------- 路由页面按需加载 ----------
   每个页面单独一个 chunk，切到才拉；主包只留壳 + 常驻组件
   （搜索面板 / 上传浮层 / 登录 / 命令面板）。chunk 加载失败由
   ErrorBoundary 兜底。 */
const HomePage = lazy(() => import('./pages/HomePage.jsx'));
const RecordsPage = lazy(() => import('./pages/RecordsPage.jsx'));
const NotesPage = lazy(() => import('./pages/NotesPage.jsx'));
const TodoPage = lazy(() => import('./pages/TodoPage.jsx'));
const GitPage = lazy(() => import('./pages/GitPage.jsx'));
const SitesPage = lazy(() => import('./pages/SitesPage.jsx'));
const PortsPage = lazy(() => import('./pages/PortsPage.jsx'));
const ClipboardPage = lazy(() => import('./pages/ClipboardPage.jsx'));
const ImagesPage = lazy(() => import('./pages/ImagesPage.jsx'));
const VideosPage = lazy(() => import('./pages/VideosPage.jsx'));
const MonitorDetailPage = lazy(() => import('./pages/MonitorDetailPage.jsx'));
const SettingsPage = lazy(() => import('./pages/SettingsPage.jsx'));
const AboutPage = lazy(() => import('./pages/AboutPage.jsx'));
const ComparePage = lazy(() => import('./pages/ComparePage.jsx'));
const ToolboxPage = lazy(() => import('./pages/ToolboxPage.jsx'));
const UploadPage = lazy(() => import('./pages/UploadPage.jsx'));

const PAGES = {
  home: { hash: '#/', label: '首页', icon: <HomeOutlined /> },
  records: { hash: '#/records', label: '记录', icon: <FileTextOutlined /> },
  notes: { hash: '#/notes', label: '笔记', icon: <EditOutlined /> },
  todo: { hash: '#/todo', label: '待办', icon: <CheckSquareOutlined /> },
  clipboard: { hash: '#/clipboard', label: '剪贴板', icon: <SnippetsOutlined /> },
  images: { hash: '#/images', label: '图片处理', icon: <PictureOutlined /> },
  videos: { hash: '#/videos', label: '视频处理', icon: <VideoCameraOutlined /> },
  compare: { hash: '#/compare', label: '内容对比', icon: <DiffOutlined /> },
  toolbox: { hash: '#/toolbox', label: '工具箱', icon: <ToolOutlined /> },
  git: { hash: '#/git', label: 'Git 项目', icon: <GithubOutlined /> },
  sites: { hash: '#/sites', label: '网站监听', icon: <GlobalOutlined /> },
  ports: { hash: '#/ports', label: '端口监听', icon: <ApiOutlined /> },
  upload: { hash: '#/upload', label: '文件上传', icon: <CloudUploadOutlined /> },
};

/* 主导航：日报 / 开发日志 / 周报 合并为「记录」页，笔记独立成页；
   低频工具收进「工具箱」独立页，控制菜单长度 */
const MAIN_NAV_KEYS = ['home', 'records', 'todo', 'notes', 'clipboard', 'toolbox', 'git', 'sites'];
/* 底部组：设置 + 关于 */
const BOTTOM_NAV_EXTRA = [
  { key: 'settings', hash: '#/settings', label: '设置', icon: <SettingOutlined /> },
  { key: 'about', hash: '#/about', label: '关于', icon: <InfoCircleOutlined /> },
];

function parseHash() {
  const base = parseHashRoute();
  // 从工具箱进入的工具页带 ?from=toolbox：工具页顶部显示返回按钮
  const from = /[?&]from=toolbox/.test(location.hash) ? 'toolbox' : null;
  return from ? { ...base, from } : base;
}

function parseHashRoute() {
  const h = location.hash;
  const rm = h.match(/^#\/records(?:\?(.*))?$/);
  if (rm) {
    const sp = new URLSearchParams(rm[1] || '');
    /* 旧链接兼容：笔记曾是记录页的一个标签，重定向到独立笔记页 */
    if (sp.get('tab') === 'notes') {
      const fm = (sp.get('focus') || '').match(/^note-([\w\-]{8,64})$/);
      return { page: 'notes', uid: fm ? fm[1] : null, focus: sp.get('focus') || null, hl: sp.get('hl') || null };
    }
    return { page: 'records', tab: sp.get('tab') || null, day: sp.get('day') || null,
             q: sp.get('q') || null, focus: sp.get('focus') || null, hl: sp.get('hl') || null };
  }
  /* 笔记（独立菜单页）：#/notes 列表页 · #/notes/<uid> 全屏编辑页 */
  const nm = h.match(/^#\/notes\/([\w\-]{8,64})(?:\?(.*))?$/);
  if (nm) {
    const sp = new URLSearchParams(nm[2] || '');
    return { page: 'notes', uid: nm[1], focus: sp.get('focus') || null, hl: sp.get('hl') || null };
  }
  const nl = h.match(/^#\/notes(?:\?(.*))?$/);
  if (nl) {
    const sp = new URLSearchParams(nl[1] || '');
    /* 旧深链 focus=note-<uid>：直接进编辑页 */
    const fm = (sp.get('focus') || '').match(/^note-([\w\-]{8,64})$/);
    return { page: 'notes', uid: fm ? fm[1] : null, focus: sp.get('focus') || null, hl: sp.get('hl') || null };
  }
  /* 旧入口（首页卡片 / 命令面板 / 通知时间线）映射到记录页对应标签 */
  const dm = h.match(/^#\/daily(?:\?(.*))?$/);
  if (dm) {
    const sp = new URLSearchParams(dm[1] || '');
    return { page: 'records', tab: 'daily', day: sp.get('day'), q: sp.get('q'),
             focus: sp.get('focus'), hl: sp.get('hl') };
  }
  const lm = h.match(/^#\/devlog(?:\?(.*))?$/);
  if (lm) {
    const sp = new URLSearchParams(lm[1] || '');
    return { page: 'records', tab: 'devlog', day: sp.get('day'), q: sp.get('q'),
             focus: sp.get('focus'), hl: sp.get('hl') };
  }
  if (h.startsWith('#/todo')) {
    const qi = h.indexOf('?');
    const sp = new URLSearchParams(qi >= 0 ? h.slice(qi + 1) : '');
    return { page: 'todo', q: sp.get('q') || '', openNew: sp.get('new') === '1' };
  }
  const cm2 = h.match(/^#\/clipboard\?q=([^&]+)/);
  if (h.startsWith('#/clipboard')) {
    return { page: 'clipboard', q: cm2 ? decodeURIComponent(cm2[1]) : '' };
  }
  if (h.startsWith('#/compare')) return { page: 'compare' };
  if (h.startsWith('#/toolbox')) return { page: 'toolbox' };
  if (h.startsWith('#/upload')) {
    const qi = h.indexOf('?');
    const sp = new URLSearchParams(qi >= 0 ? h.slice(qi + 1) : '');
    return { page: 'upload', focus: sp.get('focus') };
  }
  if (h.startsWith('#/images')) return { page: 'images' };
  if (h.startsWith('#/videos')) return { page: 'videos' };
  const gm = h.match(/^#\/git\?q=([^&]+)/);
  if (h.startsWith('#/git') || gm) return { page: 'git', q: gm ? decodeURIComponent(gm[1]) : null };
  if (h.startsWith('#/generate') || h.startsWith('#/reports')) {
    const qi = h.indexOf('?');
    const sp = new URLSearchParams(qi >= 0 ? h.slice(qi + 1) : '');
    return { page: 'records', tab: 'weekly', refine: sp.get('refine') === '1',
             q: sp.get('q'), focus: sp.get('focus') };
  }
  const mm = h.match(/^#\/m\/(\d+)/);
  if (mm) return { page: 'monitor', monitorId: Number(mm[1]) };
  if (h.startsWith('#/sites')) return { page: 'sites' };
  if (h.startsWith('#/ports')) {
    const qi = h.indexOf('?');
    const sp = new URLSearchParams(qi >= 0 ? h.slice(qi + 1) : '');
    return {
      page: 'ports',
      q: sp.get('q') || '',
      pid: sp.get('pid') ? Number(sp.get('pid')) : null,
    };
  }
  if (h.startsWith('#/settings')) {
    const qi = h.indexOf('?');
    const sp = new URLSearchParams(qi >= 0 ? h.slice(qi + 1) : '');
    return { page: 'settings', section: sp.get('section') || null };
  }
  if (h.startsWith('#/about')) return { page: 'about' };
  return { page: 'home' };
}

/* ---------- 侧边栏 ---------- */

function SideNav({ route, profile, go, collapsed, onToggle }) {
  const name = profile?.name || '本地用户';
  const mainNav = MAIN_NAV_KEYS.map((key) => ({ key, ...PAGES[key] }));
  const bottomNav = [...BOTTOM_NAV_EXTRA];
  const item = (it) => {
    const btn = (
      <button
        type="button"
        key={it.key}
        className={`nav-item${route.page === it.key ? ' active' : ''}`}
        onClick={() => go(it.hash)}
        aria-current={route.page === it.key ? 'page' : undefined}
      >
        {it.icon}<span className="nav-label">{it.label}</span>
      </button>
    );
    return collapsed
      ? <Tooltip key={it.key} title={it.label} placement="right">{btn}</Tooltip>
      : btn;
  };
  return (
    <aside className={`app-side${collapsed ? ' collapsed' : ''}`}>
      <button type="button" className="nav-brand" onClick={() => go('#/')}>
        <BrandMark />
        <div className="brand-text">
          <div className="brand-name">日迹</div>
          <div className="brand-sub">Daymark · 记录每一天</div>
        </div>
      </button>

      <div className="nav-group">
        {mainNav.map(item)}
      </div>

      <div className="nav-side-bottom">
        <div className="nav-group">{bottomNav.map(item)}</div>
        <button type="button" className="side-user" onClick={() => go('#/settings')}>
          <span className="avatar">
            {profile?.avatar_url ? (
              <img src={profile.avatar_url} alt="" />
            ) : (
              (name[0] || '本').toUpperCase()
            )}
          </span>
          <div className="u-info">
            <div className="u-name">{name}</div>
            <div className="u-sub">本地存储 · 数据保存在本机</div>
          </div>
          <RightOutlined className="chev" style={{ fontSize: 11 }} />
        </button>
      </div>

      <button
        type="button"
        className="side-toggle"
        onClick={onToggle}
        title={collapsed ? '展开侧边栏' : '收起侧边栏'}
        aria-label={collapsed ? '展开侧边栏' : '收起侧边栏'}
      >
        {collapsed ? <RightOutlined style={{ fontSize: 10 }} /> : <LeftOutlined style={{ fontSize: 10 }} />}
      </button>
    </aside>
  );
}

/* ---------- 顶栏：搜索 + 日期 + 通知 + 设置 ---------- */

/* 搜索结果里文件条目的图标配色，与文件库磁贴的类型色一致 */
const FILE_TYPE_COLOR = {
  doc: 'var(--primary)', img: 'var(--green)', video: 'var(--purple)',
  zip: 'var(--orange)', other: 'var(--text3)',
};

function TopBar({ go, incidentCount, themeMode, onToggleTheme, onOpenPalette, paletteHint = '' }) {
  const [q, setQ] = useState('');
  const [panel, setPanel] = useState(null);
  const [notices, setNotices] = useState(null);
  const [open, setOpen] = useState(false);
  const boxRef = useRef(null);
  const now = new Date();
  const week = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'][now.getDay()];
  const dateText = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')} ${week}`;

  const runSearch = useCallback(async (v) => {
    if (!v.trim()) { setPanel(null); return; }
    try {
      const d = await api('GET', `/api/search?q=${encodeURIComponent(v.trim())}`);
      // 后端少回任何一组都不该让面板渲染时 .length 崩掉，这里统一补齐
      setPanel({ entries: [], projects: [], monitors: [], ports: [], todos: [],
                 clips: [], devlogs: [], notes: [], reports: [], files: [], ...d });
    } catch { /* ignore */ }
  }, []);

  const debouncedSearch = useRef(debounce((v) => runSearch(v), 280)).current;
  useEffect(() => () => debouncedSearch.cancel(), [debouncedSearch]);

  const onQueryChange = (v) => {
    setQ(v);
    if (!v.trim()) { debouncedSearch.cancel(); setPanel(null); return; }
    debouncedSearch(v);
  };

  useEffect(() => {
    const close = (e) => {
      if (boxRef.current && !boxRef.current.contains(e.target)) { setPanel(null); setQ(''); }
    };
    document.addEventListener('mousedown', close);
    return () => document.removeEventListener('mousedown', close);
  }, []);

  const loadNotices = useCallback(async () => {
    try {
      const d = await api('GET', '/api/notices/timeline?limit=30');
      setNotices({ items: d.items || [] });
    } catch {
      try {
        const d = await api('GET', '/api/notices');
        const items = [];
        (d.todos || []).forEach((t) => items.push({
          id: `todo-${t.id}`, title: `待办 - ${t.title}`,
          body: t.notes || '', time: t.remind_at || t.due_at,
          href: '#/todo', status: 'warning',
        }));
        (d.incidents || []).forEach((i) => items.push({
          id: `inc-${i.id}`,
          title: `网站监听${i.end_time ? '恢复' : '异常'} - ${i.monitor_name || i.monitor_id}`,
          body: i.message || '', time: i.start_time, href: '#/sites',
          status: i.end_time ? 'success' : 'error',
        }));
        (d.reports || []).forEach((r) => items.push({
          id: `rep-${r.kind}-${r.period}`,
          title: `${r.kind === 'daily' ? '日报' : '周报'}已生成 · ${r.period}`,
          body: '', time: r.created_at, href: '#/generate', status: 'processing',
        }));
        items.sort((a, b) => (b.time || 0) - (a.time || 0));
        setNotices({ items });
      } catch { /* ignore */ }
    }
  }, []);

  useEffect(() => { if (open) loadNotices(); }, [open, loadNotices]);

  const gotoItem = (kind, item) => {
    setPanel(null);
    const query = q.trim();
    setQ('');
    /* 全局搜索点的是具体某条：落地页只展示那天那条 + 描出关键词，不回填搜索框 */
    const rec = (tab, extra) => {
      const sp = new URLSearchParams({ tab, ...(extra || {}) });
      if (query) sp.set('hl', query);
      return `#/records?${sp.toString()}`;
    };
    if (kind === 'entry') go(rec('daily', { day: item.day, focus: `entry-${item.id}` }));
    else if (kind === 'devlog') go(rec('devlog', { day: item.day, focus: `devlog-${item.id}` }));
    else if (kind === 'note') {
      const sp = new URLSearchParams({ focus: `note-${item.uid}` });
      if (query) sp.set('hl', query);
      go(`#/notes?${sp.toString()}`);
    }
    else if (kind === 'report') go(rec('weekly', { day: item.period }));
    else if (kind === 'todo') go(query ? `#/todo?q=${encodeURIComponent(query)}` : '#/todo');
    else if (kind === 'clip') go(query ? `#/clipboard?q=${encodeURIComponent(query)}` : '#/clipboard');
    else if (kind === 'project') go(query ? `#/git?q=${encodeURIComponent(query)}` : '#/git');
    else if (kind === 'monitor') go('#/sites');
    else if (kind === 'file') go(`#/upload?focus=${encodeURIComponent(item.id)}`);
    else if (kind === 'port') {
      const sp = new URLSearchParams();
      if (item.port != null) sp.set('q', String(item.port));
      if (item.pid != null) sp.set('pid', String(item.pid));
      const qs = sp.toString();
      go(qs ? `#/ports?${qs}` : '#/ports');
    }
  };

  return (
    <div className="topbar">
      <div className="top-search" ref={boxRef}>
        <SearchOutlined className="search-ico" />
        <input
          value={q}
          onChange={(e) => onQueryChange(e.target.value)}
          placeholder="搜索笔记、日报、待办、文件、剪贴板、Git 项目、网站、端口..."
          aria-label="全局搜索"
        />
        {panel && (
          <div className="search-panel">
            {(panel.entries.length === 0 && panel.projects.length === 0
              && panel.monitors.length === 0 && (panel.ports || []).length === 0
              && (panel.todos || []).length === 0 && (panel.clips || []).length === 0
              && (panel.devlogs || []).length === 0 && (panel.reports || []).length === 0
              && (panel.notes || []).length === 0 && (panel.files || []).length === 0) && (
              <div className="search-empty">没有找到「{q}」相关内容</div>
            )}
            {(panel.notes || []).length > 0 && <div className="search-sec">笔记</div>}
            {(panel.notes || []).map((n) => (
              <div
                key={`n${n.uid}`}
                className="search-item"
                onClick={() => gotoItem('note', n)}
                title="点击打开这篇笔记"
              >
                <EditOutlined style={{ color: 'var(--orange)', marginTop: 3 }} />
                <div className="search-item-body">
                  <div className="search-item-title">
                    <span className="si-title"><Hi text={n.title || '（无标题）'} q={q} /></span>
                    <span className="s-sub">{fmtTime(n.updated_at)} · {n.word_count} 字</span>
                  </div>
                  <div className="search-item-content">
                    <Hi text={searchSnippet(n.body, q)} q={q} />
                  </div>
                </div>
              </div>
            ))}
            {panel.entries.length > 0 && <div className="search-sec">日报记录</div>}
            {panel.entries.map((e) => {
              const title = e.title || '（无主题）';
              const body = searchSnippet(e.content, q);
              return (
                <div
                  key={`e${e.id}`}
                  className="search-item search-item-entry"
                  onClick={() => gotoItem('entry', e)}
                  title="点击打开当日日报"
                >
                  <EditOutlined style={{ color: 'var(--primary)', marginTop: 3 }} />
                  <div className="search-item-body">
                    <div className="search-item-title">
                      <span className="si-title"><Hi text={title} q={q} /></span>
                      <span className="s-sub">{e.day}</span>
                    </div>
                    {body && (
                      <div className="search-item-content">
                        <Hi text={body} q={q} />
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
            {(panel.devlogs || []).length > 0 && <div className="search-sec">开发日志</div>}
            {(panel.devlogs || []).map((v) => (
              <div
                key={`v${v.id}`}
                className="search-item"
                onClick={() => gotoItem('devlog', v)}
                title="点击打开那天的开发日志"
              >
                <BookOutlined style={{ color: 'var(--purple)', marginTop: 3 }} />
                <div className="search-item-body">
                  <div className="search-item-title">
                    <span className="si-title"><Hi text={v.title || '（无标题）'} q={q} /></span>
                    <span className="s-sub">{v.day} · {v.word_count} 字</span>
                  </div>
                  <div className="search-item-content">
                    <Hi text={searchSnippet(v.excerpt, q)} q={q} />
                  </div>
                </div>
              </div>
            ))}
            {(panel.reports || []).length > 0 && <div className="search-sec">报告归档</div>}
            {(panel.reports || []).map((r) => (
              <div
                key={`r${r.kind}-${r.period}`}
                className="search-item"
                onClick={() => gotoItem('report', r)}
                title="点击打开该周期报告"
              >
                <ProfileOutlined style={{ color: 'var(--cyan)', marginTop: 3 }} />
                <div className="search-item-body">
                  <div className="search-item-title">
                    <span className="si-title">{r.kind === 'weekly' ? '周报' : '日报'} · {r.period}</span>
                  </div>
                  <div className="search-item-content">
                    <Hi text={searchSnippet(r.excerpt, q)} q={q} />
                  </div>
                </div>
              </div>
            ))}
            {panel.projects.length > 0 && <div className="search-sec">Git 项目</div>}
            {panel.projects.map((p) => (
              <div key={`p${p.id}`} className="search-item" onClick={() => gotoItem('project', p)}>
                <GithubOutlined style={{ color: 'var(--text2)' }} />
                <div className="search-item-body">
                  <div className="search-item-title">
                    <span className="si-title"><Hi text={p.name} q={q} /></span>
                  </div>
                  <div className="search-item-content"><Hi text={p.path} q={q} /></div>
                </div>
              </div>
            ))}
            {panel.monitors.length > 0 && <div className="search-sec">网站监听</div>}
            {panel.monitors.map((m) => (
              <div key={`m${m.id}`} className="search-item" onClick={() => gotoItem('monitor', m)}>
                <GlobalOutlined style={{ color: 'var(--primary)' }} />
                <div className="search-item-body">
                  <div className="search-item-title">
                    <span className="si-title"><Hi text={m.name} q={q} /></span>
                  </div>
                  <div className="search-item-content"><Hi text={m.target} q={q} /></div>
                </div>
              </div>
            ))}
            {(panel.todos || []).length > 0 && <div className="search-sec">待办</div>}
            {(panel.todos || []).map((t) => (
              <div
                key={`t${t.id}`}
                className="search-item"
                onClick={() => gotoItem('todo', t)}
                title="打开待办页"
              >
                <CheckSquareOutlined style={{ color: 'var(--purple)', marginTop: 3 }} />
                <div className="search-item-body">
                  <div className="search-item-title">
                    <span className={`si-title${t.done ? ' si-done' : ''}`}><Hi text={t.title} q={q} /></span>
                    {t.due_at && <span className="s-sub">{dueShort(t.due_at, t.done)}</span>}
                  </div>
                  {t.notes && <div className="search-item-content"><Hi text={t.notes} q={q} /></div>}
                </div>
              </div>
            ))}
            {(panel.clips || []).length > 0 && <div className="search-sec">剪贴板</div>}
            {(panel.clips || []).map((c) => (
              <div
                key={`c${c.id}`}
                className="search-item"
                onClick={() => gotoItem('clip', c)}
                title="打开剪贴板页"
              >
                <SnippetsOutlined style={{ color: 'var(--cyan)', marginTop: 3 }} />
                <div className="search-item-body">
                  <div className="search-item-title">
                    <span className="si-title">
                      <Hi text={(c.kind === 'text' ? c.content : c.text_preview) || ''} q={q} />
                    </span>
                    <span className="s-sub">
                      {c.kind === 'image' ? '图片' : c.kind === 'video' ? '视频' : c.kind === 'files' ? '文件' : '文本'} · {fmtTime(c.created_at)}
                    </span>
                  </div>
                </div>
              </div>
            ))}
            {(panel.files || []).length > 0 && <div className="search-sec">文件库</div>}
            {(panel.files || []).map((f) => {
              const t = rowType(f);
              return (
                <div
                  key={`f${f.id}`}
                  className="search-item"
                  onClick={() => gotoItem('file', f)}
                  title="打开文件库中的这个文件"
                >
                  <span style={{ color: FILE_TYPE_COLOR[t] || 'var(--text3)', marginTop: 3, display: 'inline-flex' }}>
                    {TYPE_GLYPH[t] || TYPE_GLYPH.other}
                  </span>
                  <div className="search-item-body">
                    <div className="search-item-title">
                      <span className="si-title"><Hi text={f.name} q={q} /></span>
                      <span className="s-sub">
                        {f.state === 'done' ? `${fmtBytes(f.size)} · ${fmtTime(f.created_at)}` : '上传中'}
                      </span>
                    </div>
                    {f.desc && <div className="search-item-content"><Hi text={f.desc} q={q} /></div>}
                  </div>
                </div>
              );
            })}
            {(panel.ports || []).length > 0 && <div className="search-sec">本机端口</div>}
            {(panel.ports || []).map((p) => (
              <div
                key={`p${p.key || `${p.pid}-${p.port}`}`}
                className="search-item"
                onClick={() => gotoItem('port', p)}
                title="打开端口监听页"
              >
                <ApiOutlined style={{ color: 'var(--purple)' }} />
                <div className="search-item-body">
                  <div className="search-item-title">
                    <span className="si-title">:{p.port} <Hi text={p.process || p.name || ''} q={q} /></span>
                    <span className="s-sub">PID {p.pid}</span>
                  </div>
                  <div className="search-item-content">{p.addr} · LISTEN</div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <span className="top-date"><CalendarOutlined /> {dateText}</span>

      <SyncPill go={go} />

      <div className="top-actions">
        <Dropdown
          trigger={['click']}
          open={open}
          onOpenChange={setOpen}
          dropdownRender={() => (
            <div className="card notice-panel notice-timeline-panel">
              <div className="notice-title">通知中心</div>
              {!notices ? <Spin style={{ display: 'block', margin: '18px auto' }} size="small" /> : (
                <>
                  {(notices.items || []).slice(0, 12).map((n) => (
                    <div
                      key={n.id}
                      className="notice-timeline-item"
                      onClick={() => { setOpen(false); go(n.href || '#/'); }}
                      role="button"
                      tabIndex={0}
                      onKeyDown={(e) => { if (e.key === 'Enter') { setOpen(false); go(n.href || '#/'); } }}
                    >
                      <Badge status={n.status || 'processing'} />
                      <div className="nt-body">
                        <div className="notice-item-title">{n.title}</div>
                        {n.body ? <div className="notice-item-sub">{String(n.body).slice(0, 40)}</div> : null}
                        <div className="nt-time">{fmtTime(n.time)}</div>
                      </div>
                    </div>
                  ))}
                  {(notices.items || []).length === 0 && (
                    <div className="notice-empty">暂无通知</div>
                  )}
                </>
              )}
            </div>
          )}
        >
          <button type="button" className="top-ico" aria-label="通知中心">
            <Badge dot={incidentCount > 0} size="small" offset={[2, 4]}>
              <BellOutlined style={{ fontSize: 16 }} />
            </Badge>
          </button>
        </Dropdown>
        <button
          type="button"
          className="top-ico"
          onClick={onOpenPalette}
          aria-label="命令面板"
          title={`命令面板 ${paletteHint || ''}`}
        >
          <ThunderboltOutlined style={{ fontSize: 16 }} />
        </button>
        <button
          type="button"
          className="top-ico"
          onClick={onToggleTheme}
          aria-label={themeMode === 'dark' ? '切换到浅色模式' : '切换到黑夜模式'}
          title={themeMode === 'dark' ? '浅色模式' : '黑夜模式'}
        >
          {themeMode === 'dark'
            ? <BulbFilled style={{ fontSize: 16, color: 'var(--orange)' }} />
            : <BulbOutlined style={{ fontSize: 16 }} />}
        </button>
        <button type="button" className="top-ico" onClick={() => go('#/settings')} aria-label="设置">
          <SettingOutlined style={{ fontSize: 16, color: 'var(--text2)' }} />
        </button>
      </div>
    </div>
  );
}

const TOOLBOX_TOOLS = ['images', 'videos', 'compare', 'ports', 'upload'];

export default function App({ themeMode = 'light', onToggleTheme }) {
  const [authed, setAuthed] = useState(false);
  const [needLogin, setNeedLogin] = useState(false);
  const [route, setRoute] = useState(parseHash());
  const [profile, setProfile] = useState(null);
  const [incidentCount, setIncidentCount] = useState(0);
  const [appVersion, setAppVersion] = useState('');
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [paletteHotkey, setPaletteHotkey] = useState('ctrl+k');
  const [paletteHotkeyOn, setPaletteHotkeyOn] = useState(true);
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem('vigil_side_collapsed') === '1');
  const toggleSide = useCallback(() => {
    setCollapsed((v) => {
      localStorage.setItem('vigil_side_collapsed', v ? '0' : '1');
      return !v;
    });
  }, []);

  setUnauthorizedHandler(() => setNeedLogin(true));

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
      if (!paletteHotkeyOn) return;
      if (matchCombo(e, paletteHotkey)) {
        e.preventDefault();
        setPaletteOpen((v) => !v);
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
    const onHash = () => setRoute(parseHash());
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);

  const refreshProfile = useCallback(async () => {
    try {
      const d = await api('GET', '/api/settings');
      setProfile(d.profile || {});
      const app = d.app || {};
      setPaletteHotkey(app.palette_hotkey || 'ctrl+k');
      setPaletteHotkeyOn(app.palette_hotkey_enabled !== false);
    } catch { /* ignore */ }
  }, []);

  useEffect(() => { if (authed) refreshProfile(); }, [authed, refreshProfile]);

  useEffect(() => {
    if (!authed) return;
    const t = setInterval(async () => {
      if (document.hidden) return;
      try {
        const d = await api('GET', '/api/incidents?limit=20');
        setIncidentCount(d.incidents.filter((i) => !i.end_time).length);
      } catch { /* ignore */ }
    }, 8000);
    return () => clearInterval(t);
  }, [authed]);

  /* 页面级导航守卫：笔记等页面有未保存改动时，go() 先问页面再跳 */
  const navGuardRef = useRef(null);
  const setPageGuard = useCallback((fn) => { navGuardRef.current = fn; }, []);

  const go = useCallback((hash) => {
    const guard = navGuardRef.current;
    if (guard && guard(hash) === false) return;
    location.hash = hash;
  }, []);

  /* 从工具箱进入的工具页：Esc 返回工具箱。
     页面内部想先消费 Esc 的（如对比页返回输入态）调用 e.preventDefault()，
     这里只在未被消费时兜底。 */
  const escBack = route.from === 'toolbox' && TOOLBOX_TOOLS.includes(route.page);
  useEffect(() => {
    if (!escBack) return undefined;
    const onKey = (e) => {
      if (e.key !== 'Escape' || e.defaultPrevented) return;
      e.preventDefault();
      go('#/toolbox');
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [escBack, go]);

  if (needLogin) {
    return <Login onOk={() => { setNeedLogin(false); setAuthed(true); }} />;
  }

  const page = route.page;
  const fit = page === 'home' || page === 'git' || page === 'records'
    || page === 'notes'
    || page === 'sites' || page === 'monitor' || page === 'ports'
    || page === 'clipboard' || page === 'images' || page === 'videos' || page === 'todo' || page === 'settings'
    || page === 'compare' || page === 'toolbox' || page === 'upload';

  return (
    <div className="app-shell">
      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} go={go} />
      <SideNav route={route} profile={profile} go={go} collapsed={collapsed} onToggle={toggleSide} />
      <div className="app-main">
        <TopBar
          go={go}
          incidentCount={incidentCount}
          themeMode={themeMode}
          onToggleTheme={onToggleTheme}
          onOpenPalette={() => setPaletteOpen(true)}
          paletteHint={paletteHotkeyOn ? paletteHotkey.replace(/\+/g, ' + ').toUpperCase() : '（已关闭）'}
        />
        <div className="app-content">
          <div className={`page page-enter${fit ? ' page-fit' : ''}`} key={page}>
            <ErrorBoundary key={page}>
            {TOOLBOX_TOOLS.includes(page) && route.from === 'toolbox' && (
              <div className="tb-backbar">
                <Button size="small" icon={<ArrowLeftOutlined />}
                  onClick={() => go('#/toolbox')}>
                  返回工具箱
                </Button>
              </div>
            )}
            <Suspense fallback={<PageLoading minHeight={160} />}>
            {page === 'home' && <HomePage profile={profile} go={go} onEditProfile={refreshProfile} />}
            {page === 'records' && (
              <RecordsPage tab={route.tab} day={route.day}
                           focus={route.focus} hl={route.hl} openRefine={!!route.refine} />
            )}
            {page === 'notes' && (
              <NotesPage uid={route.uid} focus={route.focus} hl={route.hl} themeMode={themeMode}
                         setPageGuard={setPageGuard} go={go} />
            )}
            {page === 'todo' && <TodoPage initialQ={route.q} openNew={route.openNew} />}
            {page === 'git' && <GitPage initialQ={route.q} />}
            {page === 'sites' && <SitesPage go={go} />}
            {page === 'ports' && (
              <PortsPage initialQ={route.q || ''} selectedPid={route.pid ?? null} />
            )}
            {page === 'clipboard' && <ClipboardPage initialQ={route.q} />}
            {page === 'images' && <ImagesPage />}
            {page === 'videos' && <VideosPage />}
            {page === 'compare' && <ComparePage />}
            {page === 'toolbox' && <ToolboxPage go={go} />}
            {page === 'upload' && <UploadPage go={go} focus={route.focus} />}
            {page === 'monitor' && <MonitorDetailPage monitorId={route.monitorId} go={go} />}
            {page === 'settings' && (
              <SettingsPage
                profile={profile}
                onSaved={refreshProfile}
                themeMode={themeMode}
                initialSection={route.section}
                onToggleTheme={(want) => {
                  if (!onToggleTheme) return;
                  // want 可为 true/false 或 'dark'/'light'；不能用 !!want（'light' 也是真值）
                  const nextDark = want === true || want === 'dark';
                  if ((themeMode === 'dark') !== nextDark) onToggleTheme();
                }}
              />
            )}
            {page === 'about' && <AboutPage version={appVersion} />}
            </Suspense>
            </ErrorBoundary>
          </div>
        </div>
        <footer className="app-footer">
          <span className="slogan">坚持记录，未来的你会感谢现在的自己 <b>✦</b></span>
          <span>本地存储 <span className="footer-sep">|</span> v{appVersion || '…'}</span>
        </footer>
      </div>
      {/* 全局上传进度浮层：任意页面可见，切菜单进度不丢 */}
      <UploadProgressOverlay />
    </div>
  );
}
