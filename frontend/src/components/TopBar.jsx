import React, { Suspense, useEffect, useState, useCallback, useRef } from 'react';
import { Badge, Dropdown, Spin } from 'antd';
import {
  ApiOutlined, BellOutlined, BookOutlined, BulbFilled, BulbOutlined,
  CalendarOutlined, CameraOutlined, CheckSquareOutlined, CodeOutlined, EditOutlined, GlobalOutlined,
  GithubOutlined, HistoryOutlined, ProfileOutlined,
  SearchOutlined, SettingOutlined, SnippetsOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { fmtTime } from '../lib/util.js';
import { kindLabel } from '../lib/reportPeriod.js';
import { debounce } from '../hooks/index.js';
import GlobalSync from './GlobalSync.jsx';
import { fmtBytes, rowType, TYPE_GLYPH } from '../pages/upload/constants.jsx';
import { Hi, searchSnippet, dueShort } from '../lib/search.jsx';

/* 日历弹层按需加载：只有点顶栏日期时才拉，不拖慢首屏 */
const CalendarPanel = React.lazy(() => import('./CalendarPanel.jsx'));

/* 更新日志已读标记：当前版本没看过就在右上角亮红点，进过页面即置为已读 */
const CHANGELOG_SEEN_KEY = 'vigil_changelog_seen';

/* 搜索结果里文件条目的图标配色，与文件库磁贴的类型色一致 */
const FILE_TYPE_COLOR = {
  doc: 'var(--primary)', img: 'var(--green)', video: 'var(--purple)',
  zip: 'var(--orange)', other: 'var(--text3)',
};

export default function TopBar({ go, appVersion = '', incidentCount, themeMode, onToggleTheme, onOpenPalette, paletteHint = '' }) {
  const [q, setQ] = useState('');
  const [panel, setPanel] = useState(null);
  const [notices, setNotices] = useState(null);
  const [open, setOpen] = useState(false);
  const [calOpen, setCalOpen] = useState(false);
  const [calSeen, setCalSeen] = useState(false);   // 首次打开后保持挂载，关闭动画才在
  const [hasNewRelease, setHasNewRelease] = useState(false);
  const boxRef = useRef(null);
  const now = new Date();
  const week = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'][now.getDay()];
  const dateText = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')} ${week}`;

  const runSearch = useCallback(async (v) => {
    if (!v.trim()) { setPanel(null); return; }
    try {
      const d = await api('GET', `/api/search?q=${encodeURIComponent(v.trim())}`);
      // 后端少回任何一组都不该让面板渲染时 .length 崩掉，这里统一补齐
      const panel = { entries: [], projects: [], monitors: [], ports: [], todos: [],
                 clips: [], devlogs: [], notes: [], reports: [], files: [],
                 frames: [], trending: [], ...d };
      // 查询涉及 ssh/终端/remote 时置顶「打开 SSH 终端」功能入口
      panel.sshEntry = /ssh|终端|remote/i.test(v.trim());
      setPanel(panel);
    } catch { /* ignore */ }
  }, []);

  const debouncedSearch = useRef(debounce((v) => runSearch(v), 280)).current;
  useEffect(() => () => debouncedSearch.cancel(), [debouncedSearch]);

  /* 红点跟着 hash 与版本号走：从启动器 / 命令面板进来也算已读，不只顶栏按钮那一条路 */
  useEffect(() => {
    const sync = () => {
      const onChangelog = location.hash.startsWith('#/changelog');
      if (onChangelog && appVersion) {
        try { localStorage.setItem(CHANGELOG_SEEN_KEY, appVersion); } catch { /* ignore */ }
      }
      let seen = '';
      try { seen = localStorage.getItem(CHANGELOG_SEEN_KEY) || ''; } catch { /* ignore */ }
      setHasNewRelease(!!appVersion && !onChangelog && seen !== appVersion);
    };
    sync();
    window.addEventListener('hashchange', sync);
    return () => window.removeEventListener('hashchange', sync);
  }, [appVersion]);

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
          title: `站点监控${i.end_time ? '恢复' : '异常'} - ${i.monitor_name || i.monitor_id}`,
          body: i.message || '', time: i.start_time, href: '#/sites',
          status: i.end_time ? 'success' : 'error',
        }));
        (d.reports || []).forEach((r) => items.push({
          id: `rep-${r.kind}-${r.period}`,
          kind: r.kind, period: r.period,
          title: `${kindLabel(r.kind)}已生成 · ${r.period}`,
          body: '', time: r.created_at,
          href: `#/reports?kind=${r.kind}&period=${encodeURIComponent(r.period)}`,
          status: 'processing',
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
    else if (kind === 'report') go(`#/reports?kind=${item.kind}&period=${encodeURIComponent(item.period)}`);
    else if (kind === 'todo') go(query ? `#/todo?q=${encodeURIComponent(query)}` : '#/todo');
    else if (kind === 'clip') go(query ? `#/clipboard?q=${encodeURIComponent(query)}` : '#/clipboard');
    else if (kind === 'project') go(query ? `#/git?q=${encodeURIComponent(query)}` : '#/git');
    else if (kind === 'monitor') go('#/sites');
    else if (kind === 'page-ssh') go('#/ssh');
    else if (kind === 'frame') go('#/memory');
    else if (kind === 'file') go(`#/upload?focus=${encodeURIComponent(item.id)}`);
    else if (kind === 'trending') {
      const sp = new URLSearchParams();
      if (item.date) sp.set('date', item.date);
      if (item.lang) sp.set('lang', item.lang);
      const qs = sp.toString();
      go(qs ? `#/trending?${qs}` : '#/trending');
    }
    else if (kind === 'port') {
      const sp = new URLSearchParams();
      if (item.port != null) sp.set('q', [item.proto, item.port].filter(Boolean).join(' '));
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
          placeholder="搜索笔记、日报、待办、文件、剪贴板、截图、画面、Git 项目、热榜、网站、端口..."
          aria-label="全局搜索"
        />
        {panel && (
          <div className="search-panel">
            {(panel.entries.length === 0 && panel.projects.length === 0
              && panel.monitors.length === 0 && (panel.ports || []).length === 0
              && (panel.todos || []).length === 0 && (panel.clips || []).length === 0
              && (panel.devlogs || []).length === 0 && (panel.reports || []).length === 0
              && (panel.notes || []).length === 0 && (panel.files || []).length === 0
              && (panel.frames || []).length === 0
              && (panel.trending || []).length === 0) && (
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
            {panel.sshEntry && (
              <>
                <div className="search-sec">功能入口</div>
                <div className="search-item" onClick={() => gotoItem('page-ssh', {})}>
                  <CodeOutlined style={{ color: 'var(--primary)', marginTop: 3 }} />
                  <div className="search-item-body">
                    <div className="search-item-title">
                      <span className="si-title">打开 SSH 终端</span>
                    </div>
                    <div className="search-item-content">多标签远程终端 · SFTP · 端口转发</div>
                  </div>
                </div>
              </>
            )}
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
                    <span className="si-title">{kindLabel(r.kind)} · {r.period}</span>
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
            {panel.monitors.length > 0 && <div className="search-sec">站点监控</div>}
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
            {(panel.frames || []).length > 0 && <div className="search-sec">屏幕记忆</div>}
            {(panel.frames || []).map((fr) => (
              <div
                key={`fr${fr.id}`}
                className="search-item"
                onClick={() => gotoItem('frame', fr)}
                title="打开屏幕记忆"
              >
                <HistoryOutlined style={{ color: 'var(--cyan)', marginTop: 3 }} />
                <div className="search-item-body">
                  <div className="search-item-title">
                    <span className="si-title"><Hi text={fr.title || fr.app || ''} q={q} /></span>
                    <span className="s-sub">{fr.app} · {fmtTime(fr.ts)}</span>
                  </div>
                  {fr.snippet && (
                    <div className="search-item-content"><Hi text={fr.snippet} q={q} /></div>
                  )}
                </div>
              </div>
            ))}
            {(panel.trending || []).length > 0 && <div className="search-sec">GitHub 热榜</div>}
            {(panel.trending || []).map((t) => (
              <div
                key={`gh-${t.date}-${t.full_name}`}
                className="search-item"
                onClick={() => gotoItem('trending', t)}
                title="打开热榜中该项目所在的日期"
              >
                <GithubOutlined style={{ color: 'var(--text2)', marginTop: 3 }} />
                <div className="search-item-body">
                  <div className="search-item-title">
                    <span className="si-title"><Hi text={t.full_name} q={q} /></span>
                    <span className="s-sub">★ {t.stars} · {t.date}</span>
                  </div>
                  {t.desc && (
                    <div className="search-item-content"><Hi text={t.desc} q={q} /></div>
                  )}
                </div>
              </div>
            ))}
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
                    <span className="si-title">{p.proto?.toUpperCase()} :{p.port} <Hi text={p.process || p.name || ''} q={q} /></span>
                    <span className="s-sub">PID {p.pid}</span>
                  </div>
                  <div className="search-item-content">{p.addr} · LISTEN</div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <button
        type="button"
        className="top-date"
        title="打开日历"
        aria-label="打开日历"
        onClick={() => { setCalSeen(true); setCalOpen(true); }}
      >
        <CalendarOutlined /> {dateText}
      </button>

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
        <button
          type="button"
          className="top-ico"
          onClick={() => go('#/changelog')}
          aria-label="更新日志"
          title={hasNewRelease ? `更新日志 · 新版本 v${appVersion}` : '更新日志'}
        >
          <Badge dot={hasNewRelease} size="small" offset={[2, 4]}>
            <HistoryOutlined style={{ fontSize: 16 }} />
          </Badge>
        </button>
        <GlobalSync go={go} />
        <button type="button" className="top-ico" onClick={() => go('#/settings')} aria-label="设置">
          <SettingOutlined style={{ fontSize: 16, color: 'var(--text2)' }} />
        </button>
      </div>

      {calSeen && (
        <Suspense fallback={null}>
          <CalendarPanel open={calOpen} onClose={() => setCalOpen(false)} />
        </Suspense>
      )}
    </div>
  );
}
