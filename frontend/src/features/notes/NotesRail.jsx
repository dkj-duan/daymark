/* 笔记左栏：分组分区 + 紧凑笔记行。列表只负责显示与回调，
   打开/保存/分组等状态仍由 NotesTab 统一管理。 */
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Button, Dropdown, Empty, Tooltip } from 'antd';
import {
  AppstoreOutlined, DownOutlined, FileTextOutlined, FolderOpenOutlined, MoreOutlined,
  PlusOutlined, PushpinOutlined, RightOutlined,
} from '@ant-design/icons';
import { fmtTime } from '../../lib/util.js';
import { Hi } from '../../lib/search.jsx';

const NoteRow = React.memo(function NoteRow({
  n, hit, hl, selected, onOpen, onHover, onLeave,
}) {
  return (
    <article
      id={`focus-note-${n.uid}`}
      className={`note-row${selected ? ' active' : ''}${hit ? ' focus-hit' : ''}`}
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
      <span className="note-row-ico"><FileTextOutlined /></span>
      <div className="note-row-main">
        <div className="note-row-title">
          {n.pinned && <span className="note-row-pin"><PushpinOutlined /></span>}
          <span className="note-row-title-text"><Hi text={n.title || '（无标题）'} q={hl} /></span>
        </div>
        {n.excerpt ? (
          <div className="note-row-excerpt"><Hi text={n.excerpt} q={hl} /></div>
        ) : null}
        <div className="note-row-meta">
          <span>{fmtTime(n.updated_at)}</span>
          {!!n.word_count && <span>{n.word_count} 字</span>}
          {!!n.file_count && <span>{n.file_count} 附件</span>}
        </div>
      </div>
    </article>
  );
});

export default function NotesRail({
  items, groups, folderFilter, ungrouped, onFolderFilter, q, tag, hl, selectedUid, focusNow,
  loading, moreLoading, hasMore, total, error, bodyRef, onSearch, onTag, onOpen, onHover, onLeave,
  onLoadMore, onRetry,
  onCreateInGroup, onDeleteGroup,
}) {
  const [collapsed, setCollapsed] = useState(() => new Set());
  const filtering = !!q.trim() || !!tag;
  const activeNote = (items || []).find((n) => n.uid === selectedUid);
  const activeFolder = activeNote?.folder || '';
  const autoExpandedRef = useRef('');

  /* 每次切到新笔记时只自动展开一次它所在分组，之后用户可以手动折叠；
     不能把 collapsed 放进依赖，否则用户一收就被立刻弹开。 */
  useEffect(() => {
    if (!selectedUid) {
      autoExpandedRef.current = '';
      return;
    }
    if (!activeNote || autoExpandedRef.current === selectedUid) return;
    autoExpandedRef.current = selectedUid;
    setCollapsed((old) => {
      if (!old.has(activeFolder)) return old;
      const next = new Set(old);
      next.delete(activeFolder);
      return next;
    });
  }, [selectedUid, activeFolder, items]);

  useEffect(() => {
    if (!selectedUid || !activeNote) return undefined;
    const t = setTimeout(() => {
      document.getElementById(`focus-note-${selectedUid}`)
        ?.scrollIntoView({ block: 'nearest' });
    }, 80);
    return () => clearTimeout(t);
  }, [selectedUid, collapsed, items]);

  const sections = useMemo(() => {
    const byFolder = new Map();
    for (const n of items || []) {
      const key = n.folder || '';
      if (!byFolder.has(key)) byFolder.set(key, []);
      byFolder.get(key).push(n);
    }
    const known = (groups || []).map((g) => g.name).filter(Boolean);
    const sections = [{ name: '', label: '未分组', deletable: false }];
    for (const name of known) sections.push({ name, label: name, deletable: true });
    for (const key of byFolder.keys()) {
      if (key && !known.includes(key)) sections.push({ name: key, label: key, deletable: true });
    }
    return sections
      .map((s) => ({ ...s, items: byFolder.get(s.name) || [] }))
      .filter((s) => {
        if (q.trim()) return s.items.length > 0;
        if (folderFilter !== null) return s.name === folderFilter;
        if (filtering) return s.items.length > 0;
        if (s.name === '') return s.items.length > 0 || known.length === 0;
        return true;
      });
  }, [items, groups, filtering, folderFilter, q]);

  const toggle = (name) => {
    setCollapsed((old) => {
      const next = new Set(old);
      if (next.has(name)) next.delete(name); else next.add(name);
      return next;
    });
  };

  const goToFolder = (name) => {
    setCollapsed((old) => {
      const next = new Set(old);
      next.delete(name);
      return next;
    });
    onFolderFilter(name);
  };

  const empty = (items || []).length === 0;

  return (
    <div className="notes-rail-layout">
      <nav className="notes-folders-nav" aria-label="笔记分组导航">
        <div className="notes-folders-heading">笔记空间</div>
        <button className={`notes-folders-link${folderFilter === null && !q.trim() ? ' active' : ''}`}
          onClick={() => onFolderFilter(null)}>
          <AppstoreOutlined /><span>全部笔记</span>
        </button>
        <div className="notes-folders-label">分组</div>
        <div className="notes-folders-list">
          {[{ name: '', label: '未分组', count: ungrouped }, ...(groups || []).map((g) => ({ ...g, label: g.name }))].map((sec) => <div className="notes-folders-entry" key={sec.name || 'ungrouped'}>
            <button className={`notes-folders-link${folderFilter === sec.name && !q.trim() ? ' active' : ''}`}
              onClick={() => goToFolder(sec.name)} title={sec.label}>
              <FolderOpenOutlined /><span>{sec.label}</span><small>{sec.count}</small>
            </button>
            {sec.name && <Dropdown trigger={['click']} menu={{
              items: [{ key: 'delete', danger: true, label: '删除分组' }],
              onClick: () => onDeleteGroup(sec.name),
            }}>
              <Button className="notes-folders-menu" type="text" size="small"
                icon={<MoreOutlined />} aria-label={`${sec.label} 分组操作`} />
            </Dropdown>}
          </div>)}
        </div>
      </nav>
      <aside className="notes-rail">
      <div className="notes-rail-tools">
        <div className="notes-rail-heading">
          <span>{q.trim() ? '搜索全部笔记' : folderFilter === null ? '全部笔记' : (folderFilter || '未分组')}</span><span className="notes-rail-total">{total || 0} 篇</span>
        </div>
      </div>
      <div className="notes-rail-body" ref={bodyRef}>
        {loading && <div className="notes-loading">加载中…</div>}
        {!loading && error && <div className="notes-empty" role="alert">
          <p>加载笔记失败：{error}</p><Button size="small" onClick={onRetry}>重试</Button>
        </div>}
        {!loading && !error && empty && (
          <div className="notes-empty">
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
                   description={filtering ? '没有匹配的笔记' : folderFilter !== null ? '此分组暂无笔记' : '还没有笔记'} />
            {filtering && <Button size="small" onClick={() => { onSearch(''); onTag(null); }}>清除筛选</Button>}
          </div>
        )}
        {!loading && !empty && sections.map((sec) => {
          const isCollapsed = collapsed.has(sec.name);
          return (
            <section className="note-folder" key={sec.name || 'ungrouped'}>
              <div
                className={`note-folder-head${selectedUid && sec.name === activeFolder ? ' active' : ''}`}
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
                <FolderOpenOutlined className="note-folder-ico" />
                <span className="note-folder-name">{sec.label}</span>
                <span className="note-folder-count" title="当前已加载的笔记数">{sec.items.length}</span>
                <span className="note-folder-acts" onClick={(e) => e.stopPropagation()}>
                  <Tooltip title="在此分组新建笔记">
                    <Button
                      type="text" size="small" className="note-folder-act"
                      icon={<PlusOutlined />}
                      onClick={() => onCreateInGroup(sec.name)}
                      aria-label={`在 ${sec.label} 新建笔记`}
                    />
                  </Tooltip>
                  {sec.deletable && (
                    <Dropdown
                      trigger={['click']}
                      menu={{
                        items: [{ key: 'delete', danger: true, label: '删除分组' }],
                        onClick: () => onDeleteGroup(sec.name),
                      }}
                    >
                      <Button type="text" size="small" className="note-folder-act"
                              icon={<MoreOutlined />} aria-label={`${sec.label} 分组操作`} />
                    </Dropdown>
                  )}
                </span>
              </div>
              {!isCollapsed && (
                <div className="note-folder-items">
                  {sec.items.map((n) => (
                    <NoteRow key={n.uid} n={n}
                      hit={focusNow === `note-${n.uid}`}
                      selected={selectedUid === n.uid}
                      hl={hl}
                      onOpen={onOpen}
                      onHover={onHover}
                      onLeave={onLeave}
                    />
                  ))}
                  {!sec.items.length && (
                    <div className="note-folder-empty">空分组 · 点 + 新建一篇</div>
                  )}
                </div>
              )}
            </section>
          );
        })}
        {!loading && !empty && <div className="notes-list-more">
          <span>已显示 {items.length} / {total} 篇</span>
          {hasMore && <Button size="small" loading={moreLoading} onClick={onLoadMore}>加载更多</Button>}
        </div>}
      </div>
      </aside>
    </div>
  );
}
