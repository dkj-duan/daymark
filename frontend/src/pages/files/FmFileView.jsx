import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Input } from 'antd';
import { FolderOpenOutlined, InboxOutlined, SearchOutlined } from '@ant-design/icons';
import { fmIcon, fmKindLabel, fmtStamp } from '../../features/files/fmShared.jsx';
import { fmtBytes } from '../upload/constants.jsx';
import { samePath, sortArrow } from './fmPrefs.js';

const rawUrl = (p) => `/api/files/raw?path=${encodeURIComponent(p)}`;
const thumbUrl = (p, ext) => (String(ext || '').toLowerCase() === '.svg'
  ? rawUrl(p)
  : `/api/files/thumb?path=${encodeURIComponent(p)}&size=256`);
const pdfThumbUrl = (p) => `/api/files/pdf-page?path=${encodeURIComponent(p)}&page=1&zoom=0.55`;

const VIRT_THRESHOLD = 120;
const OVERSCAN_ROWS = 6;
const LIST_ROW_H = 48;
const DETAIL_ROW_H = 34;

/** 三态文件视图（list 双行 / detail 详情表格 / grid 缩略图网格）：
 *  - 大目录（>120 项）自动窗口化虚拟滚动，5000 项保持流畅帧率；
 *  - 网格图走磁盘缓存缩略图（/api/files/thumb），不解码原图；
 *  - 框选在按下时快照元素坐标 + rAF 节流，消除每像素全量回流；
 *  - 支持内部拖拽移动/复制以及从系统资源管理器外部拖入文件导入。 */
export default function FmFileView({
  locPath, visible, viewMode, sel, activeName, cutPaths, renaming, setRenaming,
  sortKey, sortDir, onSort, q, listRef, onKeyDown,
  onRowClick, onDoubleClick, onClearSel, onContextMenu,
  onCommitRename, onCancelRename, onDropToFolder, onExternalDrop,
  selectedEntries, onBoxSelect,
}) {
  const [dropDir, setDropDir] = useState('');
  const [extDragOver, setExtDragOver] = useState(false);
  const [box, setBox] = useState(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [viewport, setViewport] = useState({ w: 800, h: 600 });
  const boxStartRef = useRef(null);
  const scrollRafRef = useRef(0);
  const extDepthRef = useRef(0);

  useEffect(() => {
    const el = listRef.current;
    if (!el) return undefined;
    const measure = () => {
      setViewport((prev) => (
        Math.abs(prev.w - el.clientWidth) < 4 && Math.abs(prev.h - el.clientHeight) < 4
          ? prev
          : { w: el.clientWidth || 800, h: el.clientHeight || 600 }
      ));
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [listRef, locPath]);

  useEffect(() => {
    setScrollTop(0);
    setExtDragOver(false);
    extDepthRef.current = 0;
  }, [locPath, viewMode]);

  useEffect(() => () => {
    if (scrollRafRef.current) cancelAnimationFrame(scrollRafRef.current);
  }, []);

  const onScroll = (e) => {
    const nextTop = e.currentTarget.scrollTop;
    if (scrollRafRef.current) return;
    scrollRafRef.current = requestAnimationFrame(() => {
      scrollRafRef.current = 0;
      setScrollTop(nextTop);
    });
  };

  const virtual = visible.length > VIRT_THRESHOLD;
  const layout = useMemo(() => {
    const innerW = Math.max(140, viewport.w - 20);
    const cols = viewMode === 'grid' ? Math.max(1, Math.floor((innerW - 8 + 10) / 136)) : 1;
    const cardW = viewMode === 'grid' ? (innerW - 8 - (cols - 1) * 10) / cols : innerW;
    const rowH = viewMode === 'detail'
      ? DETAIL_ROW_H
      : viewMode === 'grid'
        ? Math.max(148, Math.round(cardW * 0.75 + 66) + 10)
        : LIST_ROW_H;
    const totalRows = Math.ceil(visible.length / cols);
    if (!virtual) {
      return { cols, rowH, startIdx: 0, endIdx: visible.length, topPad: 0, bottomPad: 0 };
    }
    const startRow = Math.max(0, Math.floor(scrollTop / rowH) - OVERSCAN_ROWS);
    const visibleRows = Math.ceil(viewport.h / rowH) + OVERSCAN_ROWS * 2;
    const endRow = Math.min(totalRows, startRow + visibleRows);
    return {
      cols,
      rowH,
      startIdx: startRow * cols,
      endIdx: Math.min(visible.length, endRow * cols),
      topPad: startRow * rowH,
      bottomPad: Math.max(0, (totalRows - endRow) * rowH),
    };
  }, [visible.length, viewMode, viewport.w, viewport.h, scrollTop, virtual]);

  // 键盘切换焦点时确保虚拟滚动窗口跟上目标行
  useEffect(() => {
    if (!virtual || !activeName || !listRef.current) return;
    const idx = visible.findIndex((e) => e.name === activeName);
    if (idx < 0) return;
    const row = Math.floor(idx / layout.cols);
    const itemTop = row * layout.rowH;
    const itemBottom = itemTop + layout.rowH;
    const el = listRef.current;
    if (itemTop < el.scrollTop) {
      el.scrollTop = itemTop;
    } else if (itemBottom > el.scrollTop + el.clientHeight) {
      el.scrollTop = Math.max(0, itemBottom - el.clientHeight + 12);
    }
  }, [activeName, virtual, visible, layout.cols, layout.rowH, listRef]);

  const rendered = useMemo(
    () => (virtual ? visible.slice(layout.startIdx, layout.endIdx) : visible),
    [virtual, visible, layout.startIdx, layout.endIdx],
  );

  const startDrag = (e, entry) => {
    const items = sel.has(entry.name) && selectedEntries.length
      ? selectedEntries
      : [entry];
    const payload = items.map(({ path, name, is_dir }) => ({ path, name, is_dir }));
    e.dataTransfer.setData('application/x-vigil-fm', JSON.stringify(payload));
    e.dataTransfer.effectAllowed = 'copyMove';
  };

  const folderDropProps = (entry) => {
    if (!entry.is_dir) return {};
    return {
      onDragOver: (e) => {
        if (!e.dataTransfer.types.includes('application/x-vigil-fm')) return;
        e.preventDefault();
        e.stopPropagation();
        e.dataTransfer.dropEffect = e.ctrlKey ? 'copy' : 'move';
        setDropDir(entry.path);
      },
      onDragLeave: () => { if (dropDir === entry.path) setDropDir(''); },
      onDrop: (e) => {
        setDropDir('');
        const raw = e.dataTransfer.getData('application/x-vigil-fm');
        if (!raw) return;
        e.preventDefault();
        e.stopPropagation();
        try {
          const items = JSON.parse(raw);
          if (Array.isArray(items) && items.length) {
            if (items.some((x) => samePath(x.path, entry.path))) return;
            onDropToFolder(items, entry.path, e.ctrlKey ? 'copy' : 'move');
          }
        } catch { /* ignore */ }
      },
    };
  };

  const isExternalFileDrag = (dt) => (
    dt && !dt.types.includes('application/x-vigil-fm') && dt.types.includes('Files')
  );

  const onContainerDragEnter = (e) => {
    if (!onExternalDrop || !isExternalFileDrag(e.dataTransfer)) return;
    e.preventDefault();
    extDepthRef.current += 1;
    setExtDragOver(true);
  };

  const onContainerDragOver = (e) => {
    if (!onExternalDrop || !isExternalFileDrag(e.dataTransfer)) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = 'copy';
  };

  const onContainerDragLeave = (e) => {
    if (!onExternalDrop || !extDragOver) return;
    e.preventDefault();
    extDepthRef.current = Math.max(0, extDepthRef.current - 1);
    if (extDepthRef.current === 0) setExtDragOver(false);
  };

  const onContainerDrop = (e) => {
    if (!onExternalDrop || !isExternalFileDrag(e.dataTransfer)) return;
    e.preventDefault();
    extDepthRef.current = 0;
    setExtDragOver(false);
    const files = Array.from(e.dataTransfer.files || []);
    if (files.length) onExternalDrop(files);
  };

  /* 框选：按下时快照坐标 + rAF 节流，避免每像素触发全量 DOM 回流 */
  const onPointerDown = (e) => {
    if (e.button !== 0 || e.target !== e.currentTarget) return;
    const container = listRef.current;
    if (!container) return;
    const rect = container.getBoundingClientRect();
    const sx = e.clientX - rect.left + container.scrollLeft;
    const sy = e.clientY - rect.top + container.scrollTop;
    const cachedRects = [];
    container.querySelectorAll('[data-name]').forEach((node) => {
      const nr = node.getBoundingClientRect();
      cachedRects.push({
        name: node.getAttribute('data-name'),
        x: nr.left - rect.left + container.scrollLeft,
        y: nr.top - rect.top + container.scrollTop,
        w: nr.width,
        h: nr.height,
      });
    });
    boxStartRef.current = {
      sx, sy, rectLeft: rect.left, rectTop: rect.top, cachedRects, raf: 0, lastEv: null,
    };

    const flush = () => {
      const s = boxStartRef.current;
      if (!s || !s.lastEv || !listRef.current) return;
      s.raf = 0;
      const ev = s.lastEv;
      const cx = ev.clientX - s.rectLeft + listRef.current.scrollLeft;
      const cy = ev.clientY - s.rectTop + listRef.current.scrollTop;
      const x = Math.min(s.sx, cx);
      const y = Math.min(s.sy, cy);
      const w = Math.abs(cx - s.sx);
      const h = Math.abs(cy - s.sy);
      if (w < 6 && h < 6) return;
      setBox({ x, y, w, h });
      const hits = new Set();
      for (const item of s.cachedRects) {
        if (item.x < x + w && item.x + item.w > x && item.y < y + h && item.y + item.h > y) {
          hits.add(item.name);
        }
      }
      onBoxSelect(hits);
    };

    const onMove = (ev) => {
      const s = boxStartRef.current;
      if (!s) return;
      s.lastEv = ev;
      if (!s.raf) s.raf = requestAnimationFrame(flush);
    };
    const onUp = () => {
      const s = boxStartRef.current;
      if (s?.raf) cancelAnimationFrame(s.raf);
      boxStartRef.current = null;
      setBox(null);
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  };

  const renderRenameInput = (entry) => (
    <Input
      size="small"
      className="fm-rename-input"
      autoFocus
      value={renaming.value}
      onClick={(e) => e.stopPropagation()}
      onDoubleClick={(e) => e.stopPropagation()}
      onChange={(e) => setRenaming({ key: entry.name, value: e.target.value })}
      onPressEnter={() => onCommitRename(entry, renaming.value)}
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          e.preventDefault();
          e.stopPropagation();
          onCancelRename();
        }
      }}
      onBlur={() => onCommitRename(entry, renaming.value)}
    />
  );

  const renderSortHead = (key, label) => (
    <button
      type="button"
      className={`fm-th${sortKey === key ? ' on' : ''}`}
      onClick={() => onSort(key)}
    >
      {label}
      {sortKey === key ? <span className="fm-th-arr">{sortArrow(sortDir)}</span> : null}
    </button>
  );

  return (
    <div
      className={`fm-list fm-scroll switch-enter fm-mode-${viewMode}${extDragOver ? ' ext-drop-over' : ''}`}
      ref={listRef}
      tabIndex={0}
      key={locPath}
      onScroll={onScroll}
      onKeyDown={onKeyDown}
      onMouseDown={onPointerDown}
      onDragEnter={onContainerDragEnter}
      onDragOver={onContainerDragOver}
      onDragLeave={onContainerDragLeave}
      onDrop={onContainerDrop}
      onClick={(e) => { if (e.target === e.currentTarget && !box) onClearSel(); }}
    >
      {extDragOver && (
        <div className="fm-ext-drop-overlay" aria-live="polite">
          <InboxOutlined />
          <span>松开鼠标将文件复制到当前目录</span>
        </div>
      )}

      {box && (
        <div
          className="fm-marquee"
          style={{ left: box.x, top: box.y, width: box.w, height: box.h }}
        />
      )}

      {viewMode === 'detail' && visible.length > 0 && (
        <div className="fm-detail-head">
          {renderSortHead('name', '名称')}
          {renderSortHead('mtime', '修改时间')}
          {renderSortHead('kind', '类型')}
          <div className="fm-th-r">{renderSortHead('size', '大小')}</div>
        </div>
      )}

      {visible.length === 0 ? (
        <div className="fm-empty">
          <span className="fm-empty-ico">{q ? <SearchOutlined /> : <FolderOpenOutlined />}</span>
          <span className="fm-empty-title">{q ? '没有匹配的文件' : '这个目录是空的'}</span>
          <span className="fm-empty-sub">{q ? '换个关键词，或清空过滤/类型筛选' : '可点「新建」创建文件夹，或直接从桌面拖入文件'}</span>
        </div>
      ) : viewMode === 'grid' ? (
        <>
          {layout.topPad > 0 && <div style={{ height: layout.topPad }} aria-hidden="true" />}
          <div className="fm-grid-cards">
            {rendered.map((entry) => {
              const [icon, tone] = fmIcon(entry.kind, entry.ext);
              const isSel = sel.has(entry.name);
              const isCut = cutPaths?.has(String(entry.path).toLowerCase());
              const isDrop = dropDir === entry.path;
              return (
                <div
                  key={entry.name}
                  data-name={entry.name}
                  draggable={renaming?.key !== entry.name}
                  onDragStart={(e) => startDrag(e, entry)}
                  {...folderDropProps(entry)}
                  className={`fm-gcard${isSel ? ' on' : ''}${activeName === entry.name ? ' act' : ''}${isCut ? ' fm-cut' : ''}${isDrop ? ' drop-target' : ''}`}
                  onClick={(ev) => onRowClick(ev, entry)}
                  onContextMenu={(ev) => onContextMenu(ev, entry)}
                  onDoubleClick={() => onDoubleClick(entry)}
                  title={entry.name}
                >
                  <div className="fm-gcard-thumb">
                    {entry.kind === 'image' ? (
                      <img src={thumbUrl(entry.path, entry.ext)} alt={entry.name} loading="lazy" decoding="async" />
                    ) : entry.kind === 'pdf' ? (
                      <img src={pdfThumbUrl(entry.path)} alt={entry.name} loading="lazy" decoding="async" />
                    ) : (
                      <span className={`fm-gcard-ico fm-t-${tone}`}>{icon}</span>
                    )}
                  </div>
                  <div className="fm-gcard-name">
                    {renaming?.key === entry.name ? renderRenameInput(entry) : (
                      <>{entry.name}{entry.is_link ? ' ↗' : ''}</>
                    )}
                  </div>
                  <div className="fm-gcard-sub">
                    {entry.is_dir ? '文件夹' : fmtBytes(entry.size)}
                  </div>
                </div>
              );
            })}
          </div>
          {layout.bottomPad > 0 && <div style={{ height: layout.bottomPad }} aria-hidden="true" />}
        </>
      ) : viewMode === 'detail' ? (
        <>
          {layout.topPad > 0 && <div style={{ height: layout.topPad }} aria-hidden="true" />}
          {rendered.map((entry) => {
            const [icon, tone] = fmIcon(entry.kind, entry.ext);
            const isSel = sel.has(entry.name);
            const isCut = cutPaths?.has(String(entry.path).toLowerCase());
            const isDrop = dropDir === entry.path;
            return (
              <div
                key={entry.name}
                data-name={entry.name}
                draggable={renaming?.key !== entry.name}
                onDragStart={(e) => startDrag(e, entry)}
                {...folderDropProps(entry)}
                className={`fm-detail-row${isSel ? ' on' : ''}${activeName === entry.name ? ' act' : ''}${isCut ? ' fm-cut' : ''}${isDrop ? ' drop-target' : ''}`}
                onClick={(ev) => onRowClick(ev, entry)}
                onContextMenu={(ev) => onContextMenu(ev, entry)}
                onDoubleClick={() => onDoubleClick(entry)}
              >
                <span className="fm-d-name" title={renaming?.key === entry.name ? undefined : entry.name}>
                  <span className={`fm-d-ico fm-t-${tone}`}>{icon}</span>
                  {renaming?.key === entry.name ? renderRenameInput(entry) : (
                    <span className="fm-d-nm">{entry.name}{entry.is_link ? ' ↗' : ''}</span>
                  )}
                </span>
                <span className="fm-d-meta">{fmtStamp(entry.mtime)}</span>
                <span className="fm-d-meta">{entry.is_dir ? '文件夹' : fmKindLabel(entry.kind, entry.ext)}</span>
                <span className="fm-d-size">{entry.is_dir ? '' : fmtBytes(entry.size)}</span>
              </div>
            );
          })}
          {layout.bottomPad > 0 && <div style={{ height: layout.bottomPad }} aria-hidden="true" />}
        </>
      ) : (
        <>
          {layout.topPad > 0 && <div style={{ height: layout.topPad }} aria-hidden="true" />}
          {rendered.map((entry) => {
            const [icon, tone] = fmIcon(entry.kind, entry.ext);
            const meta = entry.is_dir
              ? `文件夹 · ${fmtStamp(entry.mtime)}`
              : `${fmKindLabel(entry.kind, entry.ext)} · ${fmtBytes(entry.size)} · ${fmtStamp(entry.mtime)}`;
            const isSel = sel.has(entry.name);
            const isCut = cutPaths?.has(String(entry.path).toLowerCase());
            const isDrop = dropDir === entry.path;
            return (
              <div
                key={entry.name}
                data-name={entry.name}
                draggable={renaming?.key !== entry.name}
                onDragStart={(e) => startDrag(e, entry)}
                {...folderDropProps(entry)}
                className={`fm-row${isSel ? ' on' : ''}${activeName === entry.name ? ' act' : ''}${isCut ? ' fm-cut' : ''}${isDrop ? ' drop-target' : ''}`}
                onClick={(ev) => onRowClick(ev, entry)}
                onContextMenu={(ev) => onContextMenu(ev, entry)}
                onDoubleClick={() => onDoubleClick(entry)}
              >
                <span className={`fm-ico fm-t-${tone}`}>{icon}</span>
                <span className="fm-name" title={renaming?.key === entry.name ? undefined : entry.name}>
                  <span className="fm-nm">
                    {renaming?.key === entry.name ? renderRenameInput(entry) : (
                      <>{entry.name}{entry.is_link ? ' ↗' : ''}</>
                    )}
                  </span>
                  <span className="fm-sub">{meta}</span>
                </span>
              </div>
            );
          })}
          {layout.bottomPad > 0 && <div style={{ height: layout.bottomPad }} aria-hidden="true" />}
        </>
      )}
    </div>
  );
}
