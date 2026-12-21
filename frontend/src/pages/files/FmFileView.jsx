import React, { useRef, useState } from 'react';
import { Input } from 'antd';
import { FolderOpenOutlined, SearchOutlined } from '@ant-design/icons';
import { fmIcon, fmKindLabel, fmtStamp } from '../../features/files/fmShared.jsx';
import { fmtBytes } from '../upload/constants.jsx';
import { samePath, sortArrow } from './fmPrefs.js';

const rawUrl = (p) => `/api/files/raw?path=${encodeURIComponent(p)}`;
const pdfThumbUrl = (p) => `/api/files/pdf-page?path=${encodeURIComponent(p)}&page=1&zoom=0.55`;

/** 三态文件视图（list 双行 / detail 详情表格 / grid 缩略图网格）：
 *  - 单一共享右键菜单回调（onContextMenu(e, entry)），消除 5000 个 Dropdown 实例；
 *  - 支持拖拽文件到任意文件夹行完成移动（按住 Ctrl 复制）；
 *  - 支持鼠标框选（Rubber-band Marquee）多选！ */
export default function FmFileView({
  locPath, visible, viewMode, sel, activeName, cutPaths, renaming, setRenaming,
  sortKey, sortDir, onSort, q, listRef, onKeyDown,
  onRowClick, onDoubleClick, onClearSel, onContextMenu,
  onCommitRename, onCancelRename, onDropToFolder,
  selectedEntries, onBoxSelect,
}) {
  const [dropDir, setDropDir] = useState('');
  const [box, setBox] = useState(null);
  const boxStartRef = useRef(null);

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

  /* 框选：仅在点击列表空白区域时启动 */
  const onPointerDown = (e) => {
    if (e.button !== 0 || e.target !== e.currentTarget) return;
    const rect = listRef.current?.getBoundingClientRect();
    if (!rect) return;
    const sx = e.clientX - rect.left + listRef.current.scrollLeft;
    const sy = e.clientY - rect.top + listRef.current.scrollTop;
    boxStartRef.current = { sx, sy, rectLeft: rect.left, rectTop: rect.top };

    const onMove = (ev) => {
      const s = boxStartRef.current;
      if (!s || !listRef.current) return;
      const cx = ev.clientX - s.rectLeft + listRef.current.scrollLeft;
      const cy = ev.clientY - s.rectTop + listRef.current.scrollTop;
      const x = Math.min(s.sx, cx);
      const y = Math.min(s.sy, cy);
      const w = Math.abs(cx - s.sx);
      const h = Math.abs(cy - s.sy);
      if (w < 6 && h < 6) return;
      setBox({ x, y, w, h });
      const cards = listRef.current.querySelectorAll('[data-name]');
      const hits = new Set();
      cards.forEach((node) => {
        const nr = node.getBoundingClientRect();
        const nx = nr.left - s.rectLeft + listRef.current.scrollLeft;
        const ny = nr.top - s.rectTop + listRef.current.scrollTop;
        const overlap = nx < x + w && nx + nr.width > x && ny < y + h && ny + nr.height > y;
        if (overlap) hits.add(node.getAttribute('data-name'));
      });
      onBoxSelect(hits);
    };
    const onUp = () => {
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
      className={`fm-list fm-scroll switch-enter fm-mode-${viewMode}`}
      ref={listRef}
      tabIndex={0}
      key={locPath}
      onKeyDown={onKeyDown}
      onMouseDown={onPointerDown}
      onClick={(e) => { if (e.target === e.currentTarget && !box) onClearSel(); }}
    >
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
          <span className="fm-empty-sub">{q ? '换个关键词，或清空过滤/类型筛选' : '可点「新建」创建文件夹或文本文件'}</span>
        </div>
      ) : viewMode === 'grid' ? (
        <div className="fm-grid-cards">
          {visible.map((entry) => {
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
                    <img src={rawUrl(entry.path)} alt={entry.name} loading="lazy" />
                  ) : entry.kind === 'pdf' ? (
                    <img src={pdfThumbUrl(entry.path)} alt={entry.name} loading="lazy" />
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
      ) : viewMode === 'detail' ? (
        visible.map((entry) => {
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
        })
      ) : (
        visible.map((entry) => {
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
        })
      )}
    </div>
  );
}
