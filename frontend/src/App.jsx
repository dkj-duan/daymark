import React, { useEffect, useState, useCallback, useRef } from 'react';
import { App as AntApp, Badge, Dropdown, Empty, Spin, Tooltip } from 'antd';
import {
  BellOutlined, CalendarOutlined, FileTextOutlined, FundProjectionScreenOutlined,
  GlobalOutlined, HomeOutlined, LeftOutlined, RightOutlined, SettingOutlined, SettingTwoTone,
  InfoCircleOutlined, EditOutlined, GithubOutlined,
} from '@ant-design/icons';
import { api, setUnauthorizedHandler } from './api.js';
import { fmtTime } from './util.js';
import HomePage from './pages/HomePage.jsx';
import DailyPage from './pages/DailyPage.jsx';
import GeneratePage from './pages/GeneratePage.jsx';
import GitPage from './pages/GitPage.jsx';
import SitesPage from './pages/SitesPage.jsx';
import SettingsPage from './pages/SettingsPage.jsx';
import AboutPage from './pages/AboutPage.jsx';
import Login from './Login.jsx';

const PAGES = {
  home: { hash: '#/', label: '首页', icon: <HomeOutlined /> },
  daily: { hash: '#/daily', label: '日报', icon: <EditOutlined /> },
  generate: { hash: '#/generate', label: '周报', icon: <FundProjectionScreenOutlined /> },
  git: { hash: '#/git', label: 'Git 记录', icon: <GithubOutlined /> },
  sites: { hash: '#/sites', label: '网站监听', icon: <GlobalOutlined /> },
};

function BrandMark({ size = 40 }) {
  return (
    <span className="brand-mark" style={{ width: size, height: size }}>
      <svg viewBox="0 0 24 24">
        <path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z" />
      </svg>
    </span>
  );
}

function parseHash() {
  const h = location.hash;
  const dm = h.match(/^#\/daily\?day=(\d{4}-\d{2}-\d{2})/);
  if (h.startsWith('#/daily') || dm) return { page: 'daily', day: dm ? dm[1] : null };
  const gm = h.match(/^#\/git\?q=([^&]+)/);
  if (h.startsWith('#/git') || gm) return { page: 'git', q: gm ? decodeURIComponent(gm[1]) : null };
  if (h.startsWith('#/generate') || h.startsWith('#/reports')) return { page: 'generate' };
  const mm = h.match(/^#\/m\/(\d+)/);
  if (mm) return { page: 'sites', monitorId: Number(mm[1]) };
  if (h.startsWith('#/sites')) return { page: 'sites' };
  if (h.startsWith('#/settings')) return { page: 'settings' };
  if (h.startsWith('#/about')) return { page: 'about' };
  return { page: 'home' };
}

/* ---------- 侧边栏 ---------- */

function SideNav({ route, profile, go, collapsed, onToggle }) {
  const name = profile?.name || '本地用户';
  const navItems = [
    ...Object.entries(PAGES).map(([key, p]) => ({ key, ...p })),
    { key: 'settings', hash: '#/settings', label: '设置', icon: <SettingOutlined /> },
    { key: 'about', hash: '#/about', label: '关于', icon: <InfoCircleOutlined /> },
  ];
  const item = (it) => {
    const btn = (
      <div
        key={it.key}
        className={`nav-item${route.page === it.key ? ' active' : ''}`}
        onClick={() => go(it.hash)}
      >
        {it.icon}<span className="nav-label">{it.label}</span>
      </div>
    );
    return collapsed
      ? <Tooltip key={it.key} title={it.label} placement="right">{btn}</Tooltip>
      : btn;
  };
  return (
    <aside className={`app-side${collapsed ? ' collapsed' : ''}`}>
      <div className="nav-brand" onClick={() => go('#/')}>
        <BrandMark />
        <div className="brand-text">
          <div className="brand-name">日报助手</div>
          <div className="brand-sub">记录每一天的成长</div>
        </div>
      </div>

      <div className="nav-group">
        {navItems.slice(0, 5).map(item)}
      </div>

      <div className="nav-side-bottom">
        <div className="nav-group">{navItems.slice(5).map(item)}</div>
        <div className="side-user" onClick={() => go('#/settings')}>
          <span className="avatar">{(name[0] || '本').toUpperCase()}</span>
          <div className="u-info">
            <div className="u-name">{name}</div>
            <div className="u-sub">本地存储 · 数据保存在本机</div>
          </div>
          <RightOutlined className="chev" style={{ fontSize: 11 }} />
        </div>
      </div>

      <span className="side-toggle" onClick={onToggle} title={collapsed ? '展开侧边栏' : '收起侧边栏'}>
        {collapsed ? <RightOutlined style={{ fontSize: 10 }} /> : <LeftOutlined style={{ fontSize: 10 }} />}
      </span>
    </aside>
  );
}

/* ---------- 顶栏：搜索 + 日期 + 通知 + 设置 ---------- */

/* 关键词高亮（大小写不敏感，支持多段命中） */
function Hi({ text, q }) {
  const s = String(text ?? '');
  if (!q) return <>{s}</>;
  const lower = s.toLowerCase(), ql = q.toLowerCase();
  const parts = [];
  let i = 0;
  while (true) {
    const idx = lower.indexOf(ql, i);
    if (idx < 0) { if (i < s.length) parts.push({ t: s.slice(i) }); break; }
    if (idx > i) parts.push({ t: s.slice(i, idx) });
    parts.push({ t: s.slice(idx, idx + q.length), mark: true });
    i = idx + q.length;
  }
  return <>{parts.map((p, k) => p.mark ? <mark key={k} className="hl">{p.t}</mark> : <span key={k}>{p.t}</span>)}</>;
}

function TopBar({ route, go, incidentCount }) {
  const { message } = AntApp.useApp();
  const [q, setQ] = useState('');
  const [panel, setPanel] = useState(null); // {entries, projects, monitors}
  const [notices, setNotices] = useState(null);
  const [open, setOpen] = useState(false);
  const boxRef = useRef(null);
  const now = new Date();
  const week = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'][now.getDay()];
  const dateText = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')} ${week}`;

  const doSearch = useCallback(async (v) => {
    setQ(v);
    if (!v.trim()) { setPanel(null); return; }
    try {
      const d = await api('GET', `/api/search?q=${encodeURIComponent(v.trim())}`);
      setPanel(d);
    } catch { /* ignore */ }
  }, []);

  useEffect(() => {
    const close = (e) => {
      if (boxRef.current && !boxRef.current.contains(e.target)) { setPanel(null); setQ(''); }
    };
    document.addEventListener('mousedown', close);
    return () => document.removeEventListener('mousedown', close);
  }, []);

  const loadNotices = useCallback(async () => {
    try {
      const [inc, reps] = await Promise.all([
        api('GET', '/api/incidents?limit=5'),
        api('GET', '/api/report/list?limit=3'),
      ]);
      setNotices({ incidents: inc.incidents, reports: reps.reports });
    } catch { /* ignore */ }
  }, []);

  useEffect(() => { if (open) loadNotices(); }, [open, loadNotices]);

  const gotoItem = (kind, item) => {
    setPanel(null);
    const query = q.trim();
    setQ('');
    if (kind === 'entry') go(`#/daily?day=${item.day}`);
    else if (kind === 'project') go(query ? `#/git?q=${encodeURIComponent(query)}` : '#/git');
    else if (kind === 'monitor') go('#/sites');
  };

  return (
    <div className="topbar">
      <div className="top-search" ref={boxRef}>
        <input
          value={q}
          onChange={(e) => doSearch(e.target.value)}
          placeholder="搜索日志、项目、网站..."
        />
        {panel && (
          <div className="search-panel">
            {panel.entries.length === 0 && panel.projects.length === 0 && panel.monitors.length === 0 && (
              <div className="search-empty">没有找到「{q}」相关内容</div>
            )}
            {panel.entries.length > 0 && <div className="search-sec">日报记录</div>}
            {panel.entries.map((e) => (
              <div key={`e${e.id}`} className="search-item" onClick={() => gotoItem('entry', e)}>
                <FileTextOutlined style={{ color: 'var(--green)' }} />
                <span><Hi text={e.title || e.content} q={q} /></span>
                <span className="s-sub">{e.day}</span>
              </div>
            ))}
            {panel.projects.length > 0 && <div className="search-sec">Git 项目</div>}
            {panel.projects.map((p) => (
              <div key={`p${p.id}`} className="search-item" onClick={() => gotoItem('project', p)}>
                <GithubOutlined style={{ color: '#24292f' }} />
                <span><Hi text={p.name} q={q} /></span>
                <span className="s-sub"><Hi text={p.path} q={q} /></span>
              </div>
            ))}
            {panel.monitors.length > 0 && <div className="search-sec">网站监听</div>}
            {panel.monitors.map((m) => (
              <div key={`m${m.id}`} className="search-item" onClick={() => gotoItem('monitor', m)}>
                <GlobalOutlined style={{ color: 'var(--primary)' }} />
                <span><Hi text={m.name} q={q} /></span>
                <span className="s-sub"><Hi text={m.target} q={q} /></span>
              </div>
            ))}
          </div>
        )}
      </div>

      <span className="top-date"><CalendarOutlined /> {dateText}</span>

      <div className="top-actions">
        <Dropdown
          trigger={['click']}
          open={open}
          onOpenChange={setOpen}
          dropdownRender={() => (
            <div className="card" style={{ width: 320, padding: '6px 8px', boxShadow: '0 12px 40px rgba(16,24,40,.14)' }}>
              <div style={{ padding: '8px 12px 4px', fontWeight: 700, fontSize: 13 }}>系统通知</div>
              {!notices ? <Spin style={{ display: 'block', margin: '18px auto' }} size="small" /> : (
                <>
                  {(notices.incidents || []).slice(0, 4).map((i) => (
                    <div key={`i${i.id}`} className="search-item" onClick={() => { setOpen(false); go('#/sites'); }}>
                      <Badge status={i.end_time ? 'success' : 'error'} />
                      <div>
                        <div style={{ fontSize: 12.5, fontWeight: 600 }}>网站监听{i.end_time ? '恢复' : '异常'} - {i.monitor_name || `#${i.monitor_id}`}</div>
                        <div style={{ fontSize: 11, color: 'var(--text3)' }}>{fmtTime(i.start_time)} · {(i.message || '').slice(0, 26)}</div>
                      </div>
                    </div>
                  ))}
                  {(notices.reports || []).slice(0, 2).map((r) => (
                    <div key={`r${r.kind}${r.period}`} className="search-item" onClick={() => { setOpen(false); go('#/generate'); }}>
                      <Badge status="processing" />
                      <div>
                        <div style={{ fontSize: 12.5, fontWeight: 600 }}>{r.kind === 'daily' ? '日报' : '周报'}已生成 · {r.period}</div>
                        <div style={{ fontSize: 11, color: 'var(--text3)' }}>{fmtTime(r.created_at)}</div>
                      </div>
                    </div>
                  ))}
                  {(notices.incidents || []).length === 0 && (notices.reports || []).length === 0 && (
                    <div className="search-empty">暂无通知</div>
                  )}
                </>
              )}
            </div>
          )}
        >
          <span className="top-ico">
            <Badge dot={incidentCount > 0} size="small" offset={[2, 4]}>
              <BellOutlined style={{ fontSize: 16 }} />
            </Badge>
          </span>
        </Dropdown>
        <span className="top-ico" onClick={() => go('#/settings')}><SettingTwoTone twoToneColor="#4e5969" style={{ fontSize: 16 }} /></span>
      </div>
    </div>
  );
}

export default function App() {
  const { message } = AntApp.useApp();
  const [authed, setAuthed] = useState(false);
  const [needLogin, setNeedLogin] = useState(false);
  const [route, setRoute] = useState(parseHash());
  const [profile, setProfile] = useState(null);
  const [incidentCount, setIncidentCount] = useState(0);
  const [appVersion, setAppVersion] = useState('');
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem('vigil_side_collapsed') === '1');
  const toggleSide = useCallback(() => {
    setCollapsed((v) => {
      localStorage.setItem('vigil_side_collapsed', v ? '0' : '1');
      return !v;
    });
  }, []);

  setUnauthorizedHandler(() => setNeedLogin(true));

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
    } catch { /* ignore */ }
  }, []);

  useEffect(() => { if (authed) refreshProfile(); }, [authed, refreshProfile]);

  /* 轮询：故障数（铃铛红点） */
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

  const go = useCallback((hash) => { location.hash = hash; }, []);

  if (needLogin) {
    return <Login onOk={() => { setNeedLogin(false); setAuthed(true); }} />;
  }

  const page = route.page;

  return (
    <div className="app-shell">
      <SideNav route={route} profile={profile} go={go} collapsed={collapsed} onToggle={toggleSide} />
      <div className="app-main">
        <TopBar route={route} go={go} incidentCount={incidentCount} />
        <div className="app-content">
          <div className={`page${page === 'home' || page === 'git' || page === 'generate' || page === 'daily' || page === 'sites' ? ' page-fit' : ''}`}>
            {page === 'home' && <HomePage profile={profile} go={go} onEditProfile={refreshProfile} />}
            {page === 'daily' && <DailyPage initialDay={route.day} />}
            {page === 'generate' && <GeneratePage />}
            {page === 'git' && <GitPage initialQ={route.q} />}
            {page === 'sites' && <SitesPage monitorId={route.monitorId} go={go} />}
            {page === 'settings' && <SettingsPage profile={profile} onSaved={refreshProfile} />}
            {page === 'about' && <AboutPage version={appVersion} />}
          </div>
        </div>
        <footer className="app-footer">
          <span className="slogan">坚持记录，未来的你会感谢现在的自己 <b>✦</b></span>
          <span>本地存储 <span style={{ margin: '0 8px', opacity: .4 }}>|</span> v{appVersion || '1.0.0'}</span>
        </footer>
      </div>
    </div>
  );
}
