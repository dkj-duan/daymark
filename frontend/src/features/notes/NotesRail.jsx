/* 笔记左栏：紧凑搜索 + 分组/标签双筛选 + 2 行清爽笔记清单。
   打开/保存/分组等状态仍由 NotesTab 统一管理。 */
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Button, Dropdown, Empty, Select, Tooltip } from 'antd';
import {
  DownOutlined, FolderOpenOutlined, MoreOutlined,
  PlusOutlined, PushpinOutlined, RightOutlined,
} from '@ant-design/icons';
import { fmtTime } from '../../lib/util.js';
import { Hi } from '../../lib/search.jsx';
import SearchInput from '../../components/SearchInput.jsx';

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
  // 去掉秒数，给标题留足宽度
  return full ? full.replace(/:\d{2}$/, '') : '';
}

const NoteRow = React.memo(function NoteRow({
  n, hit, hl, selected, onOpen, onHover, onLeave,
}) {
  const excerpt = useMemo(() => cleanExcerpt(n.excerpt), [n.excerpt]);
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
      <div className="note-row-main">
        <div className="note-row-title">
          {n.pinned && <span className="note-row-pin" title="已置顶"><PushpinOutlined /></span>}
          <span className="note-row-title-text"><Hi text={n.title || '（无标题）'} q={hl} /></span>
          <span className="note-row-time">{shortTime(n.updated_at)}</span>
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
  items, groups, folderFilter, ungrouped, onFolderFilter, q, tag, tags, hl, selectedUid, focusNow,
  loading, moreLoading, hasMore, total, error, bodyRef, onSearch, onTag, onOpen, onHover, onLeave,
  onLoadMore, onRetry,
  onCreateInGroup, onDeleteGroup,
}) {
  const [collapsed, setCollapsed] = useState(() => new Set());
  const filtering = !!q.trim() || !!tag;
  const activeNote = (items || []).find((n) => n.uid === selectedUid);
  const activeFolder = activeNote?.folder || '';
  const autoExpandedRef = useRef('');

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
    const list = [{ name: '', label: '未分组', deletable: false }];
    for (const name of known) list.push({ name, label: name, deletable: true });
    for (const key of byFolder.keys()) {
      if (key && !known.includes(key)) list.push({ name: key, label: key, deletable: true });
    }
    return list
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

  // 全库真实总数（不因筛选某个分组而变成该分组数量）
  const realTotal = useMemo(() => {
    const gSum = (groups || []).reduce((acc, g) => acc + Number(g.count || 0), 0);
    return Number(ungrouped || 0) + gSum;
  }, [groups, ungrouped]);

  const folderOptions = useMemo(() => {
    const opts = [{ value: '__all__', label: `全部笔记 (${realTotal || total || 0})` }];
    if (ungrouped > 0) opts.push({ value: '__ungrouped__', label: `未分组 (${ungrouped})` });
    for (const g of groups || []) {
      opts.push({ value: g.name, label: `${g.name} (${g.count || 0})` });
    }
    return opts;
  }, [groups, ungrouped, realTotal, total]);

  const folderSelectVal = folderFilter === null
    ? '__all__'
    : (folderFilter === '' ? '__ungrouped__' : folderFilter);

  const onSelectFolder = (val) => {
    if (val === '__all__') {
      onFolderFilter(null);
      return;
    }
    const target = val === '__ungrouped__' ? '' : val;
    setCollapsed((old) => {
      const next = new Set(old);
      next.delete(target);
      return next;
    });
    onFolderFilter(target);
  };

  const empty = (items || []).length === 0;

  return (
    <div className="notes-rail-layout">
      <aside className="notes-rail">
        <div className="notes-rail-tools">
          <SearchInput
            className="notes-rail-search"
            value={q}
            onChange={onSearch}
            placeholder="搜索全部笔记…"
            aria-label="搜索全部笔记"
          />
          <div className="notes-rail-filters">
            <Select
              size="small"
              className="notes-rail-folder-sel"
              value={folderSelectVal}
              onChange={onSelectFolder}
              options={folderOptions}
              popupMatchSelectWidth={false}
              aria-label="筛选笔记分组"
              virtual={false}
            />
            {(tags || []).length > 0 && (
              <Select
                size="small"
                className="notes-rail-tag"
                allowClear
                placeholder="标签"
                value={tag || undefined}
                onChange={(value) => onTag(value || null)}
                options={(tags || []).map((t) => ({ value: t.tag, label: `${t.tag} (${t.count})` }))}
                aria-label="筛选笔记标签"
                popupMatchSelectWidth={false}
                virtual={false}
              />
            )}
          </div>
        </div>

        <div className="notes-rail-body" ref={bodyRef}>
          {loading && <div className="notes-loading">加载中…</div>}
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
                description={filtering ? '没有匹配的笔记' : folderFilter !== null ? '此分组暂无笔记' : '还没有笔记'}
              />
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
                        <Button
                          type="text" size="small" className="note-folder-act"
                          icon={<MoreOutlined />} aria-label={`${sec.label} 分组操作`}
                        />
                      </Dropdown>
                    )}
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
          {!loading && !empty && (
            <div className="notes-list-more">
              <span>已显示 {items.length} / {total} 篇</span>
              {hasMore && <Button size="small" loading={moreLoading} onClick={onLoadMore}>加载更多</Button>}
            </div>
          )}
        </div>
      </aside>
    </div>
  );
}
