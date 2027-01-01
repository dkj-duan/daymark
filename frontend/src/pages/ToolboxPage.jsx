import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { usePageInitialLoads } from '../components/PagePreparation.jsx';
import { Tooltip } from 'antd';
import {
  AppstoreOutlined, ArrowRightOutlined, BarsOutlined, ClockCircleOutlined,
  CompassOutlined, FileTextOutlined, GlobalOutlined, KeyOutlined,
  PictureOutlined, PushpinFilled, PushpinOutlined, SmileOutlined,
  StarFilled, StarOutlined, ThunderboltOutlined, ToolOutlined,
} from '@ant-design/icons';
import PageHead from '../components/PageHead.jsx';
import SearchInput from '../components/SearchInput.jsx';
import { prettyHotkey } from '../components/HotkeyInput.jsx';
import { api } from '../lib/api.js';
import { PAGES, TOOLBOX_GROUPS } from '../lib/routes.js';
import '../styles/toolbox.css';

const PINS_KEY = 'daymark_tb_pins_v1';
const RECENT_KEY = 'daymark_tb_recent_v1';
const VIEW_KEY = 'daymark_tb_view_v1';

const DEFAULT_FEATURED = ['images', 'videos', 'screenshot', 'files'];

/* 仅补充卡片能力标签与徽标；工具清单真源在 routes.js，热键真源来自 /api/settings */
const TOOL_META = {
  images: { badge: 'AI 增强', tags: ['去水印', '抠图', '修复'] },
  videos: { badge: 'FFmpeg', tags: ['压缩', '剪辑', '转码'] },
  audio: { badge: 'AI 分离', tags: ['降噪', '人声', '剪辑'] },
  screenshot: { badge: 'OCR', tags: ['识字', '钉图', '翻译'] },
  files: { badge: 'AI', tags: ['秒搜', '预览', '重命名'] },
  clipboard: { tags: ['图文', '置顶'] },
  record: { tags: ['录屏', '标注'] },
  ip: { tags: ['出口', '延迟'] },
  passwords: { badge: 'AES 加密', tags: ['本机', '密码库'] },
  pdftools: { badge: '纯本地', tags: ['合并', '拆分', '加密'] },
  pdf2cad: { badge: 'DXF', tags: ['矢量', '图纸'] },
  json: { badge: '多格式', tags: ['树视图', '转换'] },
  compare: { tags: ['文本', '文档', '目录'] },
  ports: { tags: ['TCP/UDP', '进程'] },
  mshare: { badge: '扫码传', tags: ['局域网'] },
  lan: { badge: '点对点', tags: ['配对码'] },
  upload: { badge: 'OSS', tags: ['分片上传'] },
  memory: { badge: '时光机', tags: ['截存', '追踪'] },
};

const GROUP_ICONS = {
  记录与捕捉: ThunderboltOutlined,
  媒体处理: PictureOutlined,
  文档与对比: FileTextOutlined,
  网络与传输: GlobalOutlined,
  趣味与决策: SmileOutlined,
};

function readStorageList(key) {
  try {
    const raw = JSON.parse(localStorage.getItem(key) || '[]');
    return Array.isArray(raw) ? raw.map(String) : [];
  } catch {
    return [];
  }
}

function writeStorageList(key, list) {
  try {
    localStorage.setItem(key, JSON.stringify(list));
  } catch { /* ignore */ }
}

function extractLiveHotkeys(settings) {
  if (!settings || typeof settings !== 'object') return {};
  const map = {};
  const pick = (key, enabled, combo) => {
    if (enabled && combo && String(combo).trim()) {
      map[key] = prettyHotkey(combo);
    }
  };
  pick('screenshot', settings.app?.snip_hotkey_enabled, settings.app?.snip_hotkey);
  pick('clipboard', settings.clipboard?.hotkey_enabled, settings.clipboard?.hotkey);
  pick('record', settings.record?.record_hotkey_enabled, settings.record?.record_hotkey);
  pick('files', settings.files?.hotkey_enabled, settings.files?.hotkey);
  pick('ip', settings.ip?.hotkey_enabled, settings.ip?.hotkey);
  return map;
}

export default function ToolboxPage({ go }) {
  const [activeNav, setActiveNav] = useState('all'); // all | pinned | recent | group:<title>
  const [query, setQuery] = useState('');
  const [viewMode, setViewMode] = useState(() => {
    try { return localStorage.getItem(VIEW_KEY) === 'compact' ? 'compact' : 'grid'; } catch { return 'grid'; }
  });
  const [pins, setPins] = useState(() => readStorageList(PINS_KEY));
  const [recent, setRecent] = useState(() => readStorageList(RECENT_KEY));
  const [hotkeys, setHotkeys] = useState({});
  const [toolDeps, setToolDeps] = useState({});
  const searchRef = useRef(null);

  const loadHotkeys = useCallback(async () => {
    try {
      const s = await api('GET', '/api/settings');
      setHotkeys(extractLiveHotkeys(s));
    } catch { /* ignore */ }
  }, []);

  const loadDeps = useCallback(async () => {
    try {
      const res = await api('GET', '/api/toolbox/deps');
      if (res?.tools) setToolDeps(res.tools);
    } catch { /* ignore */ }
  }, []);

  usePageInitialLoads(loadHotkeys, loadDeps);
  useEffect(() => {
    const onFocus = () => { loadHotkeys(); loadDeps(); };
    window.addEventListener('focus', onFocus);
    return () => window.removeEventListener('focus', onFocus);
  }, [loadHotkeys, loadDeps]);

  const allTools = useMemo(() => {
    const out = [];
    for (const grp of TOOLBOX_GROUPS) {
      for (const t of grp.tools) {
        if (!PAGES[t.key]) continue;
        out.push({
          ...t,
          group: grp.title,
          page: PAGES[t.key],
          meta: TOOL_META[t.key] || {},
          hotkey: hotkeys[t.key] || '',
        });
      }
    }
    return out;
  }, [hotkeys]);

  const toolByKey = useMemo(() => {
    const map = new Map();
    allTools.forEach((t) => map.set(t.key, t));
    return map;
  }, [allTools]);

  useEffect(() => {
    const onKey = (e) => {
      const tag = (e.target && e.target.tagName) || '';
      if (tag === 'INPUT' || tag === 'TEXTAREA' || e.target?.isContentEditable) return;
      if (e.key === '/') {
        e.preventDefault();
        searchRef.current?.focus();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const changeView = (mode) => {
    setViewMode(mode);
    try { localStorage.setItem(VIEW_KEY, mode); } catch { /* ignore */ }
  };

  const togglePin = (key, e) => {
    e.stopPropagation();
    setPins((prev) => {
      const next = prev.includes(key)
        ? prev.filter((k) => k !== key)
        : [key, ...prev].slice(0, 12);
      writeStorageList(PINS_KEY, next);
      return next;
    });
  };

  const openTool = (t) => {
    setRecent((prev) => {
      const next = [t.key, ...prev.filter((k) => k !== t.key)].slice(0, 8);
      writeStorageList(RECENT_KEY, next);
      return next;
    });
    const hash = t.page.hash;
    go(`${hash}${hash.includes('?') ? '&' : '?'}from=toolbox`);
  };

  const pinnedTools = useMemo(
    () => pins.map((k) => toolByKey.get(k)).filter(Boolean),
    [pins, toolByKey],
  );
  const recentTools = useMemo(
    () => recent.map((k) => toolByKey.get(k)).filter(Boolean),
    [recent, toolByKey],
  );
  const featuredTools = useMemo(() => {
    if (pinnedTools.length > 0) return pinnedTools.slice(0, 4);
    if (recentTools.length >= 2) {
      const base = [...recentTools];
      for (const k of DEFAULT_FEATURED) {
        if (base.length >= 4) break;
        const hit = toolByKey.get(k);
        if (hit && !base.some((x) => x.key === k)) base.push(hit);
      }
      return base.slice(0, 4);
    }
    return DEFAULT_FEATURED.map((k) => toolByKey.get(k)).filter(Boolean);
  }, [pinnedTools, recentTools, toolByKey]);

  const featuredTitle = pinnedTools.length > 0
    ? '我的置顶常用'
    : (recentTools.length >= 2 ? '最近使用 & 精选工作台' : '核心工作台精选');

  const q = query.trim().toLowerCase();
  const filteredTools = useMemo(() => {
    if (!q) return null;
    return allTools.filter((t) => (
      t.title.toLowerCase().includes(q)
      || t.desc.toLowerCase().includes(q)
      || t.group.toLowerCase().includes(q)
      || t.key.toLowerCase().includes(q)
      || (t.hotkey || '').toLowerCase().includes(q)
      || (t.meta.badge || '').toLowerCase().includes(q)
      || (t.meta.tags || []).some((tag) => tag.toLowerCase().includes(q))
    ));
  }, [allTools, q]);

  const renderCard = (t, { featured = false, idx = 0, showGroup = false } = {}) => {
    const isPinned = pins.includes(t.key);
    const isCompact = viewMode === 'compact' && !featured;

    // 顶部「核心工作台精选 / 我的置顶常用」改为轻巧单行速启条，避免与下方分组重复堆砌描述和标签
    if (featured) {
      return (
        <div
          key={`ft-${t.key}`}
          role="button"
          tabIndex={0}
          className={`tb-card tone-${t.tone} is-featured`}
          style={{ '--d': `${Math.min(idx, 10) * 18}ms` }}
          onClick={() => openTool(t)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') {
              e.preventDefault();
              openTool(t);
            }
          }}
        >
          <span className={`tb-icon tone-${t.tone}`}>{t.page.icon}</span>
          <div className="tb-head-main">
            <div className="tb-title-row">
              <span className="tb-title">{t.title}</span>
              {toolDeps[t.key] && (
                <Tooltip title={`${toolDeps[t.key].label} · ${toolDeps[t.key].detail}`}>
                  <span
                    className={`tb-dep-dot is-${toolDeps[t.key].level}`}
                    aria-label={toolDeps[t.key].label}
                    onClick={(e) => e.stopPropagation()}
                  />
                </Tooltip>
              )}
            </div>
            <div className="tb-feat-sub">
              {t.hotkey ? (
                <kbd className="tb-kbd is-mini">{t.hotkey}</kbd>
              ) : (
                <span>{t.meta.tags?.slice(0, 2).join(' · ') || t.group}</span>
              )}
            </div>
          </div>
          <ArrowRightOutlined className="tb-feat-arrow" />
        </div>
      );
    }

    const showFoot = !isCompact && (Boolean(t.hotkey) || (t.meta.tags?.length > 0) || showGroup);
    return (
      <div
        key={t.key}
        role="button"
        tabIndex={0}
        className={`tb-card tone-${t.tone}${isCompact ? ' is-compact' : ''}`}
        style={{ '--d': `${Math.min(idx, 10) * 18}ms` }}
        onClick={() => openTool(t)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            openTool(t);
          }
        }}
      >
        <div className="tb-card-top">
          <span className={`tb-icon tone-${t.tone}`}>{t.page.icon}</span>
          <div className="tb-head-main">
            <div className="tb-title-row">
              <span className="tb-title">{t.title}</span>
              {t.meta.badge && <span className="tb-badge">{t.meta.badge}</span>}
              {toolDeps[t.key] && (
                <Tooltip title={`${toolDeps[t.key].label} · ${toolDeps[t.key].detail}`}>
                  <span
                    className={`tb-dep-dot is-${toolDeps[t.key].level}`}
                    aria-label={toolDeps[t.key].label}
                    onClick={(e) => e.stopPropagation()}
                  />
                </Tooltip>
              )}
            </div>
            {!isCompact && (
              <div className="tb-desc" title={t.desc}>{t.desc}</div>
            )}
          </div>
          {isCompact && t.hotkey && (
            <Tooltip title={`全局快捷键：${t.hotkey}`}>
              <kbd className="tb-kbd">{t.hotkey}</kbd>
            </Tooltip>
          )}
          <Tooltip title={isPinned ? '取消置顶' : '置顶到常用'}>
            <button
              type="button"
              className={`tb-pin${isPinned ? ' on' : ''}`}
              onClick={(e) => togglePin(t.key, e)}
              aria-label={isPinned ? '取消置顶' : '置顶到常用'}
            >
              {isPinned ? <StarFilled /> : <StarOutlined />}
            </button>
          </Tooltip>
        </div>

        {showFoot && (
          <div className="tb-card-foot">
            <div className="tb-foot-l">
              {t.hotkey ? (
                <Tooltip title={`当前全局热键：${t.hotkey}（可在设置中修改）`}>
                  <span className="tb-hk-wrap">
                    <KeyOutlined />
                    <kbd className="tb-kbd">{t.hotkey}</kbd>
                  </span>
                </Tooltip>
              ) : t.meta.tags?.length > 0 ? (
                <div className="tb-tags">
                  {t.meta.tags.slice(0, 3).map((tag) => <span key={tag} className="tb-tag">{tag}</span>)}
                </div>
              ) : (
                <span className="tb-group-mini">{t.group}</span>
              )}
            </div>
            <div className="tb-foot-r">
              <span className="tb-go">
                打开 <ArrowRightOutlined />
              </span>
            </div>
          </div>
        )}
      </div>
    );
  };

  const activeGroupObj = activeNav.startsWith('group:')
    ? TOOLBOX_GROUPS.find((g) => g.title === activeNav.slice(6))
    : null;

  return (
    <div className="page-toolbox">
      <PageHead
        icon={<ToolOutlined />}
        title="工具箱"
        sub={`${allTools.length} 款本机离线工具 · 按 / 快速搜索`}
        acts={(
          <div className="tb-head-tools">
            <SearchInput
              ref={searchRef}
              style={{ width: 236 }}
              placeholder="搜索工具名、功能或热键…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            <div className="tb-view-seg" role="tablist" aria-label="视图密度">
              <button
                type="button"
                role="tab"
                aria-selected={viewMode === 'grid'}
                className={`tb-view-btn${viewMode === 'grid' ? ' on' : ''}`}
                onClick={() => changeView('grid')}
                title="标准卡片视图"
              >
                <AppstoreOutlined />
                <span>卡片</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={viewMode === 'compact'}
                className={`tb-view-btn${viewMode === 'compact' ? ' on' : ''}`}
                onClick={() => changeView('compact')}
                title="紧凑视图（一屏总览全部）"
              >
                <BarsOutlined />
                <span>紧凑</span>
              </button>
            </div>
          </div>
        )}
      />

      <div className="tb-body-wrap">
        <aside className="tb-rail" aria-label="工具分类导航">
          <div className="tb-rail-sec">
            <button
              type="button"
              className={`tb-nav${!q && activeNav === 'all' ? ' on' : ''}`}
              onClick={() => { setQuery(''); setActiveNav('all'); }}
            >
              <CompassOutlined className="ico" />
              <span className="lbl">全部工具</span>
              <span className="num">{allTools.length}</span>
            </button>
            <button
              type="button"
              className={`tb-nav${!q && activeNav === 'pinned' ? ' on' : ''}`}
              onClick={() => { setQuery(''); setActiveNav('pinned'); }}
            >
              <PushpinOutlined className="ico" />
              <span className="lbl">置顶收藏</span>
              <span className="num">{pinnedTools.length}</span>
            </button>
            <button
              type="button"
              className={`tb-nav${!q && activeNav === 'recent' ? ' on' : ''}`}
              onClick={() => { setQuery(''); setActiveNav('recent'); }}
            >
              <ClockCircleOutlined className="ico" />
              <span className="lbl">最近使用</span>
              <span className="num">{recentTools.length}</span>
            </button>
          </div>

          <div className="tb-rail-div" />

          <div className="tb-rail-sec">
            <div className="tb-rail-cap">功能分组</div>
            {TOOLBOX_GROUPS.map((g) => {
              const GIcon = GROUP_ICONS[g.title] || ToolOutlined;
              const key = `group:${g.title}`;
              return (
                <button
                  key={g.title}
                  type="button"
                  className={`tb-nav${!q && activeNav === key ? ' on' : ''}`}
                  onClick={() => { setQuery(''); setActiveNav(key); }}
                >
                  <GIcon className="ico" />
                  <span className="lbl">{g.title}</span>
                  <span className="num">{g.tools.length}</span>
                </button>
              );
            })}
          </div>

          <div className="tb-rail-foot">
            <PushpinFilled />
            <span>悬停卡片点星标可置顶常用</span>
          </div>
        </aside>

        <div className="tb-stage">
          <div className="tb-scroll">
            {filteredTools ? (
              <section className="tb-group">
                <div className="tb-group-head">
                  <span className="tb-group-title">搜索「{query.trim()}」</span>
                  <span className="tb-group-count">{filteredTools.length}</span>
                  <button type="button" className="tb-clear-btn" onClick={() => setQuery('')}>
                    清除搜索
                  </button>
                </div>
                {filteredTools.length === 0 ? (
                  <div className="tb-empty">
                    <span>没有找到匹配「{query.trim()}」的工具</span>
                    <button type="button" className="tb-clear-btn" onClick={() => setQuery('')}>
                      查看全部工具
                    </button>
                  </div>
                ) : (
                  <div className={`tb-grid${viewMode === 'compact' ? ' is-compact' : ''}`}>
                    {filteredTools.map((t, i) => renderCard(t, { idx: i, showGroup: true }))}
                  </div>
                )}
              </section>
            ) : activeNav === 'pinned' ? (
              <section className="tb-group">
                <div className="tb-group-head">
                  <span className="tb-group-title">置顶收藏</span>
                  <span className="tb-group-count">{pinnedTools.length}</span>
                </div>
                {pinnedTools.length === 0 ? (
                  <div className="tb-empty">
                    <span>还没有置顶工具，悬停任意工具卡片点击右上角星标即可收藏</span>
                    <button type="button" className="tb-clear-btn" onClick={() => setActiveNav('all')}>
                      浏览全部工具
                    </button>
                  </div>
                ) : (
                  <div className={`tb-grid${viewMode === 'compact' ? ' is-compact' : ''}`}>
                    {pinnedTools.map((t, i) => renderCard(t, { idx: i, showGroup: true }))}
                  </div>
                )}
              </section>
            ) : activeNav === 'recent' ? (
              <section className="tb-group">
                <div className="tb-group-head">
                  <span className="tb-group-title">最近使用</span>
                  <span className="tb-group-count">{recentTools.length}</span>
                </div>
                {recentTools.length === 0 ? (
                  <div className="tb-empty">
                    <span>最近还没有打开过工具，点击任意工具后会自动记录在这里</span>
                    <button type="button" className="tb-clear-btn" onClick={() => setActiveNav('all')}>
                      浏览全部工具
                    </button>
                  </div>
                ) : (
                  <div className={`tb-grid${viewMode === 'compact' ? ' is-compact' : ''}`}>
                    {recentTools.map((t, i) => renderCard(t, { idx: i, showGroup: true }))}
                  </div>
                )}
              </section>
            ) : activeGroupObj ? (
              <section className="tb-group">
                <div className="tb-group-head">
                  <span className="tb-group-title">{activeGroupObj.title}</span>
                  <span className="tb-group-count">{activeGroupObj.tools.length}</span>
                </div>
                <div className={`tb-grid${viewMode === 'compact' ? ' is-compact' : ''}`}>
                  {activeGroupObj.tools
                    .map((t) => toolByKey.get(t.key))
                    .filter(Boolean)
                    .map((t, i) => renderCard(t, { idx: i }))}
                </div>
              </section>
            ) : (
              <>
                {viewMode === 'grid' && featuredTools.length > 0 && (
                  <section className="tb-group tb-featured-sec">
                    <div className="tb-group-head">
                      <span className="tb-group-title">{featuredTitle}</span>
                      <span className="tb-group-count">{featuredTools.length}</span>
                    </div>
                    <div className="tb-featured-grid">
                      {featuredTools.map((t, i) => renderCard(t, { featured: true, idx: i }))}
                    </div>
                  </section>
                )}

                {TOOLBOX_GROUPS.map(({ title, tools }) => (
                  <section key={title} className="tb-group">
                    <div className="tb-group-head">
                      <span className="tb-group-title">{title}</span>
                      <span className="tb-group-count">{tools.length}</span>
                    </div>
                    <div className={`tb-grid${viewMode === 'compact' ? ' is-compact' : ''}`}>
                      {tools
                        .map((t) => toolByKey.get(t.key))
                        .filter(Boolean)
                        .map((t, i) => renderCard(t, { idx: i }))}
                    </div>
                  </section>
                ))}
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
