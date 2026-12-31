/* 笔记左栏：双视图（笔记列表 / 分组目录）+ 智能折叠持久化 + 分组直达新建 + 快捷整理。
   打开/保存/分组增删改等状态仍由 NotesTab 统一管理。 */
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Button, Dropdown, Empty, Select, Tooltip } from 'antd';
import {
  ArrowLeftOutlined, CheckOutlined, DeleteOutlined, DownOutlined, EditOutlined,
  ExpandAltOutlined, FileTextOutlined, FilterOutlined, FolderAddOutlined,
  FolderOpenOutlined, FolderOutlined, InboxOutlined, MoreOutlined,
  PlusOutlined, PushpinOutlined, RightOutlined, ShrinkOutlined, SwapOutlined,
} from '@ant-design/icons';
import { fmtTime } from '../../lib/util.js';
import { Hi } from '../../lib/search.jsx';
import SearchInput from '../../components/SearchInput.jsx';

const COLLAPSED_KEY = 'daymark_notes_collapsed_v1';

function loadSavedCollapsed() {
  try {
    const raw = localStorage.getItem(COLLAPSED_KEY);
    if (raw == null) return { saved: false, set: new Set() };
    const arr = JSON.parse(raw);
    if (Array.isArray(arr)) return { saved: true, set: new Set(arr.map(String)) };
  } catch { /* ignore */ }
  return { saved: false, set: new Set() };
}

function saveCollapsed(set) {
  try {
    localStorage.setItem(COLLAPSED_KEY, JSON.stringify([...set]));
  } catch { /* ignore */ }
}

/* 去掉摘要里扎眼的 Markdown 围栏/标题符号，让预览像成品阅读器一样干净 */
function cleanExcerpt(raw) {
  return String(raw || '')
    .replace(/```[a-zA-Z0-9_-]*/g, ' ')
    .replace(/^[\s>#*\-•]+/, '')
    .replace(/\s+/g, ' ')
    .trim();
}

function shortTime(ts) {
  const full = fmtTime(ts);
  return full ? full.replace(/:\d{2}$/, '') : '';
}

function NotesRailSkeleton() {
  return (
    <div className="notes-rail-skel" aria-label="正在加载笔记列表">
      {[0, 1].map((g) => (
        <div key={g} className="notes-skel-group">
          <div className="notes-skel-head">
            <span className="notes-skel-bar w-28" />
            <span className="notes-skel-pill" />
          </div>
          {[0, 1, 2].map((i) => (
            <div key={i} className="notes-skel-row">
              <div className="notes-skel-line">
                <span className={`notes-skel-bar ${i === 1 ? 'w-55' : 'w-72'}`} />
                <span className="notes-skel-bar w-16" />
              </div>
              <span className={`notes-skel-bar thin ${i === 2 ? 'w-48' : 'w-84'}`} />
            </div>
          ))}
        </div>
      ))}
    </div>
  );
}

const NoteRow = React.memo(function NoteRow({
  n, hit, hl, selected, groups, onOpen, onHover, onLeave,
  onTogglePin, onMoveNote, onMoveToNewGroup, onDeleteNote,
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  const excerpt = useMemo(() => cleanExcerpt(n.excerpt), [n.excerpt]);
  const curFolder = n.folder || '';

  const menuItems = useMemo(() => {
    const moveChildren = [
      {
        key: 'move:__ungrouped__',
        label: '未分组',
        icon: curFolder === '' ? <CheckOutlined /> : <InboxOutlined />,
        disabled: curFolder === '',
      },
      ...(groups || []).map((g) => ({
        key: `move:${g.name}`,
        label: g.name,
        icon: curFolder === g.name ? <CheckOutlined /> : <FolderOutlined />,
        disabled: curFolder === g.name,
      })),
      { type: 'divider' },
      {
        key: 'move_new',
        label: '新建分组并移入…',
        icon: <FolderAddOutlined />,
      },
    ];
    return [
      {
        key: 'pin',
        label: n.pinned ? '取消置顶' : '置顶笔记',
        icon: <PushpinOutlined />,
      },
      {
        key: 'move',
        label: '移动到分组',
        icon: <SwapOutlined />,
        children: moveChildren,
      },
      { type: 'divider' },
      {
        key: 'delete',
        label: '删除笔记',
        icon: <DeleteOutlined />,
        danger: true,
      },
    ];
  }, [n.pinned, curFolder, groups]);

  const onMenuClick = ({ key, domEvent }) => {
    domEvent?.stopPropagation?.();
    setMenuOpen(false);
    if (key === 'pin') {
      onTogglePin?.(n);
    } else if (key === 'delete') {
      onDeleteNote?.(n);
    } else if (key === 'move_new') {
      onMoveToNewGroup?.(n.uid);
    } else if (key.startsWith('move:')) {
      const target = key === 'move:__ungrouped__' ? '' : key.slice(5);
      onMoveNote?.(n, target);
    }
  };

  return (
    <article
      id={`focus-note-${n.uid}`}
      className={`note-row${selected ? ' active' : ''}${hit ? ' focus-hit' : ''}${menuOpen ? ' menu-open' : ''}`}
      role="button"
      tabIndex={0}
      onClick={(e) => {
        const sel = typeof window !== 'undefined' && window.getSelection
          ? String(window.getSelection()) : '';
        if (sel.trim()) return;
        if (e.detail > 1 && sel) return;
        onOpen(n.uid);
      }}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          onOpen(n.uid);
        }
      }}
      onMouseEnter={() => onHover(n.uid)}
      onMouseLeave={() => onLeave(n.uid)}
    >
      <div className="note-row-main">
        <div className="note-row-title">
          {n.pinned && <span className="note-row-pin" title="已置顶"><PushpinOutlined /></span>}
          <span className="note-row-title-text"><Hi text={n.title || '（无标题）'} q={hl} /></span>
          <span className="note-row-trail">
            <span className="note-row-time">{shortTime(n.updated_at)}</span>
            <span className="note-row-acts" onClick={(e) => e.stopPropagation()}>
              <Dropdown
                trigger={['click']}
                open={menuOpen}
                onOpenChange={setMenuOpen}
                menu={{ items: menuItems, onClick: onMenuClick }}
                placement="bottomRight"
              >
                <Button
                  type="text"
                  size="small"
                  className="note-row-act-btn"
                  icon={<MoreOutlined />}
                  aria-label="笔记快捷操作"
                  title="置顶、移动分组或删除"
                />
              </Dropdown>
            </span>
          </span>
        </div>
        <div className="note-row-sub">
          <span className="note-row-excerpt">
            {excerpt ? <Hi text={excerpt} q={hl} /> : '（空白笔记）'}
          </span>
          {(n.word_count > 0 || n.file_count > 0) && (
            <span className="note-row-meta">
              {!!n.word_count && `${n.word_count} 字`}
              {n.word_count > 0 && n.file_count > 0 ? ' · ' : ''}
              {!!n.file_count && `${n.file_count} 附件`}
            </span>
          )}
        </div>
      </div>
    </article>
  );
});

export default function NotesRail({
  items, groups, folderFilter, ungrouped, onFolderFilter, q, tag, tags, hl, selectedUid, selectedFolder, focusNow,
  loading, moreLoading, hasMore, total, error, bodyRef, onSearch, onTag, onOpen, onHover, onLeave,
  onLoadMore, onRetry,
  onCreateInGroup, onCreateGroup, onQuickCreateGroup, onRenameGroup, onDeleteGroup,
  onTogglePin, onMoveNote, onMoveToNewGroup, onDeleteNote,
}) {
  const initialCollapse = useMemo(() => loadSavedCollapsed(), []);
  const [collapsed, setCollapsed] = useState(initialCollapse.set);
  const hasSavedCollapseRef = useRef(initialCollapse.saved);
  const smartInitDoneRef = useRef(initialCollapse.saved);
  const [railMode, setRailMode] = useState('list'); // 'list' | 'folders'
  const [dirFilter, setDirFilter] = useState('');
  const [cameFromDir, setCameFromDir] = useState(false);

  const filtering = !!q.trim() || !!tag;
  const activeNote = (items || []).find((n) => n.uid === selectedUid);
  const activeFolder = selectedFolder !== undefined ? selectedFolder : (activeNote?.folder || '');
  const autoExpandedRef = useRef('');
  const lastScrolledKeyRef = useRef('');
  const pendingExpandRef = useRef(null);
  const sectionRefs = useRef(new Map());

  // 全库真实总数（不因筛选某个分组而变成该分组数量）
  const realTotal = useMemo(() => {
    const gSum = (groups || []).reduce((acc, g) => acc + Number(g.count || 0), 0);
    return Number(ungrouped || 0) + gSum;
  }, [groups, ungrouped]);

  const groupCountMap = useMemo(() => {
    const m = new Map([['', Number(ungrouped || 0)]]);
    for (const g of groups || []) m.set(g.name, Number(g.count || 0));
    return m;
  }, [groups, ungrouped]);

  // 首次访问（无本地折叠记忆）且分组数 >= 3 时，默认只展开当前活动分组或首个有笔记的分组，避免满屏手风琴
  useEffect(() => {
    if (smartInitDoneRef.current || hasSavedCollapseRef.current) return;
    if (!items || !(groups || []).length) return;
    if ((groups || []).length < 3) {
      smartInitDoneRef.current = true;
      return;
    }
    smartInitDoneRef.current = true;
    const allNames = ['', ...(groups || []).map((g) => g.name)];
    const keepOpen = selectedUid && activeNote
      ? activeFolder
      : ((items[0]?.folder ?? groups[0]?.name) || '');
    const next = new Set(allNames.filter((n) => n !== keepOpen));
    setCollapsed(next);
  }, [items, groups, selectedUid, activeNote, activeFolder]);

  // 打开某篇笔记时，自动展开其所在分组（仅触发一次，不阻挠用户后续手动收起）
  useEffect(() => {
    if (!selectedUid) {
      autoExpandedRef.current = '';
      return;
    }
    if ((!activeNote && selectedFolder === undefined) || autoExpandedRef.current === selectedUid) return;
    autoExpandedRef.current = selectedUid;
    setCollapsed((old) => {
      if (!old.has(activeFolder)) return old;
      const next = new Set(old);
      next.delete(activeFolder);
      if (hasSavedCollapseRef.current) saveCollapsed(next);
      return next;
    });
  }, [selectedUid, activeFolder, activeNote, selectedFolder]);

  // 仅在切换选中笔记或切回列表视图时定位当前笔记，避免手动展开其他分组时把滚动条拉回旧笔记
  useEffect(() => {
    if (!selectedUid || !activeNote || railMode !== 'list') return undefined;
    const scrollKey = `${selectedUid}|${railMode}`;
    if (lastScrolledKeyRef.current === scrollKey) return undefined;
    lastScrolledKeyRef.current = scrollKey;
    const t = setTimeout(() => {
      document.getElementById(`focus-note-${selectedUid}`)
        ?.scrollIntoView({ block: 'nearest' });
    }, 80);
    return () => clearTimeout(t);
  }, [selectedUid, railMode, activeNote]);

  // 手动展开分组后，平滑滚动视口并将焦点移到新展开的分组内容
  useEffect(() => {
    const targetName = pendingExpandRef.current;
    if (targetName === null) return undefined;
    pendingExpandRef.current = null;
    if (railMode !== 'list') return undefined;
    let raf2 = 0;
    const raf1 = requestAnimationFrame(() => {
      raf2 = requestAnimationFrame(() => {
        const container = bodyRef?.current;
        const secEl = sectionRefs.current.get(targetName);
        if (!container || !secEl) return;
        const cRect = container.getBoundingClientRect();
        const sRect = secEl.getBoundingClientRect();
        const secTopInScroll = container.scrollTop + (sRect.top - cRect.top);
        const viewH = container.clientHeight;
        let nextTop = null;
        if (sRect.height >= viewH - 8) {
          nextTop = Math.max(0, secTopInScroll);
        } else if (sRect.bottom > cRect.bottom - 8) {
          const want = container.scrollTop + (sRect.bottom - cRect.bottom) + 12;
          nextTop = Math.max(0, Math.min(secTopInScroll, want));
        } else if (sRect.top < cRect.top) {
          nextTop = Math.max(0, secTopInScroll);
        }
        if (nextTop !== null && Math.abs(nextTop - container.scrollTop) > 2) {
          container.scrollTo({ top: nextTop, behavior: 'smooth' });
        }
        const focusTarget = secEl.querySelector('.note-row, .note-folder-empty-btn')
          || secEl.querySelector('.note-folder-head');
        focusTarget?.focus?.({ preventScroll: true });
      });
    });
    return () => {
      cancelAnimationFrame(raf1);
      if (raf2) cancelAnimationFrame(raf2);
    };
  }, [collapsed, railMode, bodyRef]);

  const sections = useMemo(() => {
    const byFolder = new Map();
    for (const n of items || []) {
      const key = n.folder || '';
      if (!byFolder.has(key)) byFolder.set(key, []);
      byFolder.get(key).push(n);
    }
    const known = (groups || []).map((g) => g.name).filter(Boolean);
    const list = [{ name: '', label: '未分组', deletable: false }];
    for (const name of known) list.push({ name, label: name, deletable: true });
    for (const key of byFolder.keys()) {
      if (key && !known.includes(key)) list.push({ name: key, label: key, deletable: true });
    }
    return list
      .map((s) => {
        const secItems = byFolder.get(s.name) || [];
        const serverCount = groupCountMap.has(s.name) ? groupCountMap.get(s.name) : secItems.length;
        return {
          ...s,
          items: secItems,
          totalCount: filtering ? secItems.length : Math.max(serverCount, secItems.length),
        };
      })
      .filter((s) => {
        if (q.trim()) return s.items.length > 0;
        if (folderFilter !== null) return s.name === folderFilter;
        if (filtering) return s.items.length > 0;
        if (s.name === '') return s.items.length > 0 || s.totalCount > 0 || known.length === 0;
        return true;
      });
  }, [items, groups, filtering, folderFilter, q, groupCountMap]);

  // 列表搜索模式下，同步匹配分组名称（空分组也能被搜到并直接新建）
  const matchedGroups = useMemo(() => {
    const kw = q.trim().toLowerCase();
    if (!kw || railMode !== 'list') return [];
    const out = [];
    if ('未分组'.includes(kw)) {
      out.push({ name: '', label: '未分组', count: Number(ungrouped || 0), deletable: false });
    }
    for (const g of groups || []) {
      if (g.name.toLowerCase().includes(kw)) {
        out.push({ name: g.name, label: g.name, count: Number(g.count || 0), deletable: true });
      }
    }
    return out;
  }, [q, railMode, groups, ungrouped]);

  // 分组目录视图下的筛选列表
  const dirGroups = useMemo(() => {
    const kw = dirFilter.trim().toLowerCase();
    const list = (groups || []).map((g) => ({
      name: g.name,
      label: g.name,
      count: Number(g.count || 0),
    }));
    if (!kw) return list;
    return list.filter((g) => g.name.toLowerCase().includes(kw));
  }, [groups, dirFilter]);

  const canQuickCreateFromDir = useMemo(() => {
    const kw = dirFilter.trim();
    if (!kw || kw === '未分组' || kw.length > 60) return false;
    return !(groups || []).some((g) => g.name.toLowerCase() === kw.toLowerCase());
  }, [dirFilter, groups]);

  const toggle = (name) => {
    hasSavedCollapseRef.current = true;
    setCollapsed((old) => {
      const next = new Set(old);
      if (next.has(name)) {
        next.delete(name);
        pendingExpandRef.current = name;
      } else {
        next.add(name);
        pendingExpandRef.current = null;
      }
      saveCollapsed(next);
      return next;
    });
  };

  const canBulkToggle = railMode === 'list' && folderFilter === null && !q.trim() && sections.length > 1;
  const allCollapsed = canBulkToggle && sections.every((s) => collapsed.has(s.name));

  const toggleAllCollapsed = () => {
    hasSavedCollapseRef.current = true;
    setCollapsed(() => {
      const next = allCollapsed ? new Set() : new Set(sections.map((s) => s.name));
      saveCollapsed(next);
      return next;
    });
  };

  const enterFolder = (folderName, fromDir = false) => {
    setCameFromDir(fromDir);
    setDirFilter('');
    setRailMode('list');
    setCollapsed((old) => {
      if (!old.has(folderName)) return old;
      const next = new Set(old);
      next.delete(folderName);
      if (hasSavedCollapseRef.current) saveCollapsed(next);
      return next;
    });
    onFolderFilter(folderName);
  };

  const exitFolder = () => {
    onFolderFilter(null);
    if (cameFromDir) {
      setRailMode('folders');
      setCameFromDir(false);
    }
  };

  const switchMode = (mode) => {
    if (mode === railMode) return;
    setRailMode(mode);
    if (mode === 'folders') {
      setDirFilter('');
    } else {
      setDirFilter('');
      setCameFromDir(false);
    }
  };

  const focusedLabel = folderFilter === '' ? '未分组' : (folderFilter || '');
  const focusedCount = folderFilter !== null
    ? (filtering ? (items || []).length : (groupCountMap.get(folderFilter) ?? (items || []).length))
    : 0;
  const empty = (items || []).length === 0;
  const showFocusedBanner = railMode === 'list' && folderFilter !== null && !q.trim();

  const buildFolderMenu = (name, isCustom, inFocused = false) => {
    const m = [];
    if (!inFocused) {
      m.push({ key: 'focus', label: '仅查看此分组', icon: <FilterOutlined /> });
    }
    m.push({ key: 'create', label: '在此分组新建笔记', icon: <PlusOutlined /> });
    if (isCustom) {
      m.push({ type: 'divider' });
      m.push({ key: 'rename', label: '重命名分组', icon: <EditOutlined /> });
      m.push({ key: 'delete', danger: true, label: '删除分组', icon: <DeleteOutlined /> });
    }
    return {
      items: m,
      onClick: ({ key, domEvent }) => {
        domEvent?.stopPropagation?.();
        if (key === 'focus') enterFolder(name, railMode === 'folders');
        else if (key === 'create') onCreateInGroup(name);
        else if (key === 'rename') onRenameGroup?.(name);
        else if (key === 'delete') onDeleteGroup?.(name);
      },
    };
  };

  return (
    <div className="notes-rail-layout">
      <aside className="notes-rail">
        <div className="notes-rail-tools">
          <div className="notes-rail-search-row">
            {railMode === 'folders' ? (
              <SearchInput
                className="notes-rail-search"
                value={dirFilter}
                onChange={(v) => setDirFilter(typeof v === 'string' ? v : v.target.value)}
                placeholder="筛选分组名称…"
                aria-label="筛选分组名称"
              />
            ) : (
              <SearchInput
                className="notes-rail-search"
                value={q}
                onChange={onSearch}
                placeholder="搜索笔记或分组…"
                aria-label="搜索笔记或分组"
              />
            )}
            <div className="notes-rail-icon-acts">
              <Tooltip title="新建分组">
                <Button
                  size="small"
                  type="text"
                  className="notes-rail-icon-btn"
                  icon={<FolderAddOutlined />}
                  onClick={() => onCreateGroup?.()}
                  aria-label="新建分组"
                />
              </Tooltip>
              {canBulkToggle && (
                <Tooltip title={allCollapsed ? '全部展开分组' : '全部收起分组'}>
                  <Button
                    size="small"
                    type="text"
                    className="notes-rail-icon-btn"
                    icon={allCollapsed ? <ExpandAltOutlined /> : <ShrinkOutlined />}
                    onClick={toggleAllCollapsed}
                    aria-label={allCollapsed ? '全部展开分组' : '全部收起分组'}
                  />
                </Tooltip>
              )}
            </div>
          </div>

          <div className="notes-rail-filters">
            <div className="notes-rail-tabs" role="tablist" aria-label="列表视图切换">
              <button
                type="button"
                role="tab"
                aria-selected={railMode === 'list'}
                className={`notes-rail-tab${railMode === 'list' ? ' active' : ''}`}
                onClick={() => switchMode('list')}
              >
                笔记
                <span className="notes-rail-tab-num">{realTotal || total || 0}</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={railMode === 'folders'}
                className={`notes-rail-tab${railMode === 'folders' ? ' active' : ''}`}
                onClick={() => switchMode('folders')}
              >
                分组
                <span className="notes-rail-tab-num">{(groups || []).length}</span>
              </button>
            </div>

            {railMode === 'list' && (tags || []).length > 0 ? (
              <Select
                size="small"
                className="notes-rail-tag"
                allowClear
                showSearch
                optionFilterProp="label"
                placeholder="标签"
                value={tag || undefined}
                onChange={(value) => onTag(value || null)}
                options={(tags || []).map((t) => ({ value: t.tag, label: `${t.tag} (${t.count})` }))}
                aria-label="筛选笔记标签"
                popupMatchSelectWidth={false}
                virtual={false}
              />
            ) : (
              <span className="notes-rail-summary">
                共 {realTotal || total || 0} 篇
              </span>
            )}
          </div>
        </div>

        {showFocusedBanner && (
          <div className="notes-active-folder">
            <Tooltip title={cameFromDir ? '返回分组目录' : '返回全部笔记'}>
              <Button
                type="text"
                size="small"
                className="notes-af-back"
                icon={<ArrowLeftOutlined />}
                onClick={exitFolder}
                aria-label={cameFromDir ? '返回分组目录' : '返回全部笔记'}
              />
            </Tooltip>
            <FolderOpenOutlined className="notes-af-ico" />
            <span className="notes-af-name" title={focusedLabel}>{focusedLabel}</span>
            <span className="notes-af-count">{focusedCount}</span>
            <span className="notes-af-ops">
              <Tooltip title={`在「${focusedLabel}」新建笔记`}>
                <Button
                  size="small"
                  type="primary"
                  ghost
                  className="notes-af-add"
                  icon={<PlusOutlined />}
                  onClick={() => onCreateInGroup(folderFilter)}
                >
                  新建
                </Button>
              </Tooltip>
              {folderFilter !== '' && (
                <Dropdown trigger={['click']} menu={buildFolderMenu(folderFilter, true, true)}>
                  <Button
                    type="text"
                    size="small"
                    className="note-folder-act"
                    icon={<MoreOutlined />}
                    aria-label={`${focusedLabel} 分组操作`}
                  />
                </Dropdown>
              )}
            </span>
          </div>
        )}

        {railMode === 'folders' ? (
          <div className="notes-rail-body notes-dir-body">
            {!dirFilter.trim() && (
              <div className="notes-dir-section">
                <div
                  className={`note-dir-row${folderFilter === null ? ' active' : ''}`}
                  role="button"
                  tabIndex={0}
                  onClick={() => { setCameFromDir(false); setRailMode('list'); onFolderFilter(null); }}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      setCameFromDir(false); setRailMode('list'); onFolderFilter(null);
                    }
                  }}
                >
                  <FileTextOutlined className="note-dir-ico" />
                  <span className="note-dir-name">全部笔记</span>
                  <span className="note-folder-count">{realTotal || total || 0}</span>
                </div>
                <div
                  className={`note-dir-row${folderFilter === '' ? ' active' : ''}${selectedUid && activeFolder === '' ? ' has-cur' : ''}`}
                  role="button"
                  tabIndex={0}
                  onClick={() => enterFolder('', true)}
                  onKeyDown={(e) => {
                    if (e.target !== e.currentTarget) return;
                    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); enterFolder('', true); }
                  }}
                >
                  <InboxOutlined className="note-dir-ico" />
                  <span className="note-dir-name">未分组</span>
                  <span className="note-folder-count">{ungrouped || 0}</span>
                  <span className="note-dir-acts" onClick={(e) => e.stopPropagation()}>
                    <Tooltip title="在「未分组」新建笔记">
                      <Button
                        type="text" size="small" className="note-folder-act is-add"
                        icon={<PlusOutlined />}
                        onClick={() => onCreateInGroup('')}
                        aria-label="在未分组新建笔记"
                      />
                    </Tooltip>
                  </span>
                </div>
              </div>
            )}

            <div className="notes-dir-heading">
              <span>自定义分组 ({dirGroups.length})</span>
              <button
                type="button"
                className="notes-dir-new-link"
                onClick={() => onCreateGroup?.()}
              >
                <PlusOutlined /> 新建
              </button>
            </div>

            {dirGroups.length === 0 ? (
              <div className="notes-dir-empty">
                <p>{dirFilter.trim() ? `没有匹配「${dirFilter.trim()}」的分组` : '还没有自定义分组'}</p>
                {canQuickCreateFromDir ? (
                  <Button
                    size="small"
                    type="primary"
                    icon={<FolderAddOutlined />}
                    onClick={async () => {
                      const name = dirFilter.trim();
                      const ok = await onQuickCreateGroup?.(name);
                      if (ok) setDirFilter('');
                    }}
                  >
                    新建分组「{dirFilter.trim()}」
                  </Button>
                ) : !dirFilter.trim() && (
                  <Button size="small" icon={<FolderAddOutlined />} onClick={() => onCreateGroup?.()}>
                    新建分组
                  </Button>
                )}
              </div>
            ) : (
              <div className="notes-dir-section">
                {dirGroups.map((g) => {
                  const isCurrent = selectedUid && activeFolder === g.name;
                  const isFocused = folderFilter === g.name;
                  return (
                    <div
                      key={g.name}
                      className={`note-dir-row${isFocused ? ' active' : ''}${isCurrent ? ' has-cur' : ''}`}
                      role="button"
                      tabIndex={0}
                      onClick={() => enterFolder(g.name, true)}
                      onKeyDown={(e) => {
                        if (e.target !== e.currentTarget) return;
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault();
                          enterFolder(g.name, true);
                        }
                      }}
                    >
                      {isCurrent || isFocused
                        ? <FolderOpenOutlined className="note-dir-ico is-accent" />
                        : <FolderOutlined className="note-dir-ico" />}
                      <span className="note-dir-name" title={g.name}>
                        <Hi text={g.name} q={dirFilter.trim()} />
                      </span>
                      {isCurrent && <span className="note-dir-dot" title="当前正在编辑此分组中的笔记" />}
                      <span className="note-folder-count">{g.count}</span>
                      <span className="note-dir-acts" onClick={(e) => e.stopPropagation()}>
                        <Tooltip title={`在「${g.name}」新建笔记`}>
                          <Button
                            type="text" size="small" className="note-folder-act is-add"
                            icon={<PlusOutlined />}
                            onClick={() => onCreateInGroup(g.name)}
                            aria-label={`在 ${g.name} 新建笔记`}
                          />
                        </Tooltip>
                        <Dropdown trigger={['click']} menu={buildFolderMenu(g.name, true)}>
                          <Button
                            type="text" size="small" className="note-folder-act"
                            icon={<MoreOutlined />}
                            aria-label={`${g.name} 分组操作`}
                          />
                        </Dropdown>
                      </span>
                    </div>
                  );
                })}
                {canQuickCreateFromDir && (
                  <button
                    type="button"
                    className="note-dir-quick-create"
                    onClick={async () => {
                      const name = dirFilter.trim();
                      const ok = await onQuickCreateGroup?.(name);
                      if (ok) setDirFilter('');
                    }}
                  >
                    <FolderAddOutlined /> 新建分组「{dirFilter.trim()}」
                  </button>
                )}
              </div>
            )}
          </div>
        ) : (
          <div className="notes-rail-body" ref={bodyRef}>
            {matchedGroups.length > 0 && (
              <div className="notes-match-groups">
                <div className="notes-match-head">匹配分组 ({matchedGroups.length})</div>
                {matchedGroups.map((g) => (
                  <div
                    key={g.name || '__ungrouped__'}
                    className="notes-match-row"
                    role="button"
                    tabIndex={0}
                    onClick={() => enterFolder(g.name, false)}
                    onKeyDown={(e) => {
                      if (e.target !== e.currentTarget) return;
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        enterFolder(g.name, false);
                      }
                    }}
                  >
                    <FolderOpenOutlined className="note-dir-ico is-accent" />
                    <span className="note-dir-name"><Hi text={g.label} q={q.trim()} /></span>
                    <span className="note-folder-count">{g.count}</span>
                    <Tooltip title={`在「${g.label}」新建笔记`}>
                      <Button
                        type="text"
                        size="small"
                        className="note-folder-act is-add"
                        icon={<PlusOutlined />}
                        onClick={(e) => { e.stopPropagation(); onCreateInGroup(g.name); }}
                        aria-label={`在 ${g.label} 新建笔记`}
                      />
                    </Tooltip>
                  </div>
                ))}
              </div>
            )}

            {loading && <NotesRailSkeleton />}

            {!loading && error && (
              <div className="notes-empty" role="alert">
                <p>加载笔记失败：{error}</p>
                <Button size="small" onClick={onRetry}>重试</Button>
              </div>
            )}

            {!loading && !error && empty && (
              <div className="notes-empty">
                <Empty
                  image={Empty.PRESENTED_IMAGE_SIMPLE}
                  description={
                    filtering
                      ? (matchedGroups.length ? '无正文匹配的笔记，可点上方分组进入' : '没有匹配的笔记')
                      : folderFilter !== null
                        ? `「${focusedLabel}」暂无笔记`
                        : '还没有笔记'
                  }
                />
                <div className="notes-empty-acts">
                  {filtering && (
                    <Button size="small" onClick={() => { onSearch(''); onTag(null); }}>
                      清除筛选
                    </Button>
                  )}
                  {!filtering && folderFilter !== null && (
                    <>
                      <Button
                        size="small"
                        type="primary"
                        icon={<PlusOutlined />}
                        onClick={() => onCreateInGroup(folderFilter)}
                      >
                        在此分组新建
                      </Button>
                      <Button size="small" onClick={exitFolder}>
                        查看全部
                      </Button>
                    </>
                  )}
                  {!filtering && folderFilter === null && (
                    <Button
                      size="small"
                      type="primary"
                      icon={<PlusOutlined />}
                      onClick={() => onCreateInGroup('')}
                    >
                      新建笔记
                    </Button>
                  )}
                </div>
              </div>
            )}

            {!loading && !empty && showFocusedBanner && (
              <div className="note-folder-items is-focused">
                {(items || []).map((n) => (
                  <NoteRow
                    key={n.uid}
                    n={n}
                    hit={focusNow === `note-${n.uid}`}
                    selected={selectedUid === n.uid}
                    hl={hl}
                    groups={groups}
                    onOpen={onOpen}
                    onHover={onHover}
                    onLeave={onLeave}
                    onTogglePin={onTogglePin}
                    onMoveNote={onMoveNote}
                    onMoveToNewGroup={onMoveToNewGroup}
                    onDeleteNote={onDeleteNote}
                  />
                ))}
              </div>
            )}

            {!loading && !empty && !showFocusedBanner && sections.map((sec) => {
              const isCollapsed = !q.trim() && collapsed.has(sec.name);
              const isActiveGroup = selectedUid && sec.name === activeFolder;
              const countTitle = !filtering && sec.items.length < sec.totalCount
                ? `共 ${sec.totalCount} 篇（已加载 ${sec.items.length} 篇）`
                : `${sec.totalCount} 篇笔记`;
              return (
                <section
                  className="note-folder"
                  key={sec.name || 'ungrouped'}
                  ref={(el) => {
                    if (el) sectionRefs.current.set(sec.name, el);
                    else sectionRefs.current.delete(sec.name);
                  }}
                >
                  <div
                    className={`note-folder-head${isActiveGroup ? ' active' : ''}`}
                    role="button"
                    tabIndex={0}
                    onClick={() => toggle(sec.name)}
                    onKeyDown={(e) => {
                      if (e.target !== e.currentTarget) return;
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        toggle(sec.name);
                      }
                    }}
                  >
                    <span className="note-folder-toggle">
                      {isCollapsed ? <RightOutlined /> : <DownOutlined />}
                    </span>
                    {isCollapsed
                      ? <FolderOutlined className="note-folder-ico" />
                      : <FolderOpenOutlined className="note-folder-ico" />}
                    <span className="note-folder-name" title={sec.label}>{sec.label}</span>
                    <span className="note-folder-count" title={countTitle}>{sec.totalCount}</span>
                    <span className="note-folder-acts" onClick={(e) => e.stopPropagation()}>
                      <Dropdown
                        trigger={['click']}
                        menu={buildFolderMenu(sec.name, sec.deletable)}
                      >
                        <Button
                          type="text" size="small" className="note-folder-act is-more"
                          icon={<MoreOutlined />}
                          aria-label={`${sec.label} 分组操作`}
                        />
                      </Dropdown>
                      <Tooltip title={`在「${sec.label}」新建笔记`}>
                        <Button
                          type="text" size="small" className="note-folder-act is-add"
                          icon={<PlusOutlined />}
                          onClick={() => onCreateInGroup(sec.name)}
                          aria-label={`在 ${sec.label} 新建笔记`}
                        />
                      </Tooltip>
                    </span>
                  </div>
                  {!isCollapsed && (
                    <div className="note-folder-items">
                      {sec.items.map((n) => (
                        <NoteRow
                          key={n.uid}
                          n={n}
                          hit={focusNow === `note-${n.uid}`}
                          selected={selectedUid === n.uid}
                          hl={hl}
                          groups={groups}
                          onOpen={onOpen}
                          onHover={onHover}
                          onLeave={onLeave}
                          onTogglePin={onTogglePin}
                          onMoveNote={onMoveNote}
                          onMoveToNewGroup={onMoveToNewGroup}
                          onDeleteNote={onDeleteNote}
                        />
                      ))}
                      {!sec.items.length && (
                        <button
                          type="button"
                          className="note-folder-empty-btn"
                          onClick={() => onCreateInGroup(sec.name)}
                        >
                          <PlusOutlined /> 在「{sec.label}」新建第一篇笔记
                        </button>
                      )}
                    </div>
                  )}
                </section>
              );
            })}

            {!loading && !empty && (hasMore || items.length < total) && (
              <div className="notes-list-more">
                <span>已显示 {items.length} / {total} 篇</span>
                {hasMore && <Button size="small" loading={moreLoading} onClick={onLoadMore}>加载更多</Button>}
              </div>
            )}
          </div>
        )}
      </aside>
    </div>
  );
}
