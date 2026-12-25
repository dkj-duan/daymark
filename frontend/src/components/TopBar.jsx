import React, { Suspense, useEffect, useState, useCallback, useMemo } from 'react';
import { App as AntApp, Badge, Dropdown, Spin, Tooltip } from 'antd';
import {
  BellOutlined, BulbFilled, BulbOutlined, CalendarOutlined, CheckOutlined,
  CloudDownloadOutlined, HistoryOutlined, KeyOutlined, LoadingOutlined,
  RocketOutlined, SearchOutlined, SettingOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { fmtTime } from '../lib/util.js';
import { kindLabel } from '../lib/reportPeriod.js';
import { openUpdateModal, useUpdater } from '../lib/updaterStore.js';
import GlobalSync from './GlobalSync.jsx';

/* 日历弹层按需加载：只有点顶栏日期时才拉，不拖慢首屏 */
const CalendarPanel = React.lazy(() => import('./CalendarPanel.jsx'));

/* 更新日志已读标记：当前版本没看过就在右上角亮红点，进过页面即置为已读 */
const CHANGELOG_SEEN_KEY = 'vigil_changelog_seen';
const NOTICES_READ_KEY = 'vigil_notices_read_at';

const NOTICE_FILTERS = [
  { key: 'all', label: '全部' },
  { key: 'monitor', label: '监控' },
  { key: 'todo', label: '待办' },
  { key: 'report', label: '报告' },
  { key: 'other', label: '动态' },
];

const DND_OPTIONS = [
  { mins: 0, label: '关闭' },
  { mins: 30, label: '30分' },
  { mins: 60, label: '1小时' },
  { mins: 120, label: '2小时' },
];

function noticeCategory(item) {
  const id = String(item?.id || '');
  const title = String(item?.title || '');
  if (id.startsWith('inc-') || title.includes('监控') || title.includes('站点') || title.includes('证书')) return 'monitor';
  if (id.startsWith('todo-') || title.includes('待办')) return 'todo';
  if (id.startsWith('rep-') || title.includes('报告') || title.includes('周报') || title.includes('月报')) return 'report';
  return 'other';
}

function readNoticesWatermark() {
  try { return Number(localStorage.getItem(NOTICES_READ_KEY) || 0) || 0; } catch { return 0; }
}

export default function TopBar({
  go, appVersion = '', badges = {}, themeMode, onToggleTheme,
  onOpenPalette, onOpenShortcuts, onSetDnd, paletteHint = '',
}) {
  const { message } = AntApp.useApp();
  const [notices, setNotices] = useState(null);
  const [noticeFilter, setNoticeFilter] = useState('all');
  const [readAt, setReadAt] = useState(readNoticesWatermark);
  const [open, setOpen] = useState(false);
  const [calOpen, setCalOpen] = useState(false);
  const [calSeen, setCalSeen] = useState(false);   // 首次打开后保持挂载，关闭动画才在
  const [hasNewRelease, setHasNewRelease] = useState(false);
  const updater = useUpdater();
  const updDl = updater.download || {};
  const updInfo = updater.last_check || null;
  const updDownloading = updDl.status === 'downloading';
  const updReady = updDl.status === 'done' && !!updDl.path;
  const updAvailable = !!updInfo?.has_update && !updInfo?.skipped;
  const showUpdatePill = updDownloading || updReady || updAvailable;

  const now = new Date();
  const week = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'][now.getDay()];
  const dateText = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')} ${week}`;

  const incidentCount = badges.incidents || 0;
  const mediaActive = badges.media_active || 0;
  const mediaPercent = badges.media_percent || 0;
  const dnd = badges.dnd || {};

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

  const loadNotices = useCallback(async () => {
    try {
      const d = await api('GET', '/api/notices/timeline?limit=40');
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
          body: i.message || '', time: i.start_time, href: `#/m/${i.monitor_id}`,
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

  const filteredNotices = useMemo(() => {
    const list = notices?.items || [];
    if (noticeFilter === 'all') return list;
    return list.filter((it) => noticeCategory(it) === noticeFilter);
  }, [notices, noticeFilter]);

  const unreadCount = useMemo(() => {
    const list = notices?.items || [];
    return list.filter((it) => (Number(it.time) || 0) > readAt).length;
  }, [notices, readAt]);

  const markAllRead = () => {
    const ts = Date.now();
    setReadAt(ts);
    try { localStorage.setItem(NOTICES_READ_KEY, String(ts)); } catch { /* ignore */ }
    message.success('已全部标为已读');
  };

  const dndMinsLeft = dnd.remaining_sec ? Math.max(1, Math.ceil(dnd.remaining_sec / 60)) : 0;
  const activeDndMins = !dnd.active ? 0 : (dndMinsLeft <= 30 ? 30 : dndMinsLeft <= 60 ? 60 : 120);

  return (
    <div className="topbar">
      <button
        type="button"
        className="top-search-trigger"
        onClick={onOpenPalette}
        aria-label="全局搜索与命令面板"
      >
        <SearchOutlined className="search-ico" />
        <span className="top-search-placeholder">
          全站搜索、跳转页面或输入「&gt; 速记」…
        </span>
        {paletteHint && <kbd className="top-search-kbd">{paletteHint}</kbd>}
      </button>

      {mediaActive > 0 && (
        <Tooltip title={`后台任务运行中（${mediaActive} 项），点击查看进度`}>
          <button
            type="button"
            className="top-media-pill"
            onClick={() => go('#/media-tasks')}
          >
            <LoadingOutlined spin />
            <span>{mediaActive} 个任务</span>
            {mediaPercent > 0 && <em>{mediaPercent}%</em>}
          </button>
        </Tooltip>
      )}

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
            <div className="card notice-panel notice-timeline-panel is-enhanced">
              <div className="notice-sticky-top">
                <div className="notice-head-bar">
                  <span className="notice-title">通知中心</span>
                  <button type="button" className="notice-read-btn" onClick={markAllRead}>
                    <CheckOutlined /> 全部已读
                  </button>
                </div>
                <div className="notice-dnd-bar">
                  <span className="notice-dnd-lbl">
                    {dnd.recording_silent
                      ? '录屏中自动静默'
                      : dnd.active
                        ? `免打扰（剩 ${dndMinsLeft} 分）`
                        : '专注免打扰'}
                  </span>
                  <div className="notice-dnd-btns">
                    {DND_OPTIONS.map((opt) => (
                      <button
                        type="button"
                        key={opt.mins}
                        className={`notice-dnd-btn${opt.mins === activeDndMins ? ' on' : ''}`}
                        onClick={() => onSetDnd?.(opt.mins)}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="notice-filter-row" role="tablist" aria-label="通知来源筛选">
                  {NOTICE_FILTERS.map((f) => (
                    <button
                      type="button"
                      key={f.key}
                      role="tab"
                      aria-selected={noticeFilter === f.key}
                      className={`notice-filter-pill${noticeFilter === f.key ? ' on' : ''}`}
                      onClick={() => setNoticeFilter(f.key)}
                    >
                      {f.label}
                    </button>
                  ))}
                </div>
              </div>
              {!notices ? <Spin style={{ display: 'block', margin: '18px auto' }} size="small" /> : (
                <div className="notice-scroll">
                  {filteredNotices.slice(0, 20).map((n) => {
                    const unread = (Number(n.time) || 0) > readAt;
                    return (
                      <div
                        key={n.id}
                        className={`notice-timeline-item${unread ? ' is-unread' : ''}`}
                        onClick={() => { setOpen(false); go(n.href || '#/'); }}
                        role="button"
                        tabIndex={0}
                        onKeyDown={(e) => { if (e.key === 'Enter') { setOpen(false); go(n.href || '#/'); } }}
                      >
                        <Badge status={n.status || 'processing'} />
                        <div className="nt-body">
                          <div className="notice-item-title">{n.title}</div>
                          {n.body ? <div className="notice-item-sub">{String(n.body).slice(0, 48)}</div> : null}
                          <div className="nt-time">{fmtTime(n.time)}</div>
                        </div>
                      </div>
                    );
                  })}
                  {filteredNotices.length === 0 && (
                    <div className="notice-empty">此分类暂无通知</div>
                  )}
                </div>
              )}
            </div>
          )}
        >
          <Tooltip title={dnd.silenced
            ? (dnd.recording_silent ? '录屏中自动静默桌面提醒' : `免打扰开启中（剩 ${dndMinsLeft} 分钟）`)
            : '通知中心'}>
            <button type="button" className={`top-ico${dnd.silenced ? ' is-muted' : ''}`} aria-label="通知中心">
              <Badge dot={!dnd.silenced && (incidentCount > 0 || unreadCount > 0)} size="small" offset={[2, 4]}>
                <BellOutlined style={{ fontSize: 16 }} />
              </Badge>
            </button>
          </Tooltip>
        </Dropdown>
        <Tooltip title="快捷键速查 (Shift + ?)">
          <button type="button" className="top-ico" onClick={onOpenShortcuts} aria-label="快捷键速查">
            <KeyOutlined style={{ fontSize: 15 }} />
          </button>
        </Tooltip>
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
        {showUpdatePill ? (
          <Tooltip
            title={updReady
              ? `新版本 v${updDl.version || updInfo?.latest} 已就绪，点击重启并更新`
              : updDownloading
                ? `正在后台下载更新（${updDl.percent || 0}%），点击查看进度`
                : `发现新版本 v${updInfo?.latest}，点击查看更新内容`}
          >
            <button
              type="button"
              className={`top-update-pill${updReady ? ' is-ready' : updDownloading ? ' is-downloading' : ''}`}
              onClick={() => openUpdateModal({ check: false })}
              aria-label="应用更新"
            >
              {updDownloading ? (
                <>
                  <LoadingOutlined spin style={{ fontSize: 12 }} />
                  <span>更新 {updDl.percent || 0}%</span>
                </>
              ) : updReady ? (
                <>
                  <RocketOutlined style={{ fontSize: 12 }} />
                  <span>重启以更新</span>
                </>
              ) : (
                <>
                  <CloudDownloadOutlined style={{ fontSize: 12 }} />
                  <span>新版本 v{updInfo?.latest}</span>
                </>
              )}
            </button>
          </Tooltip>
        ) : null}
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
