import React, { useState } from 'react';
import { Button, Tooltip } from 'antd';
import {
  DeleteOutlined, DesktopOutlined, HddOutlined, HomeOutlined, StarFilled, StarOutlined,
} from '@ant-design/icons';
import { fmtBytes } from '../upload/constants.jsx';
import { samePath } from './fmPrefs.js';

/** 左侧导航栏：起始页 / 常用位置 / 驱动器（带容量进度条）/ 书签，支持拖入文件直接移动或复制。 */
export default function FmSidebar({
  home, locPath, marks, marked, onBrowse, onAddMark, onRemoveMark, onDropToDir,
}) {
  const [overPath, setOverPath] = useState('');

  const bindDrop = (targetPath) => ({
    onDragOver: (e) => {
      if (!targetPath || !e.dataTransfer.types.includes('application/x-vigil-fm')) return;
      if (samePath(targetPath, locPath)) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = e.ctrlKey ? 'copy' : 'move';
      setOverPath(targetPath);
    },
    onDragLeave: () => { if (overPath === targetPath) setOverPath(''); },
    onDrop: (e) => {
      setOverPath('');
      const raw = e.dataTransfer.getData('application/x-vigil-fm');
      if (!raw || samePath(targetPath, locPath)) return;
      e.preventDefault();
      e.stopPropagation();
      try {
        const items = JSON.parse(raw);
        if (Array.isArray(items) && items.length) {
          onDropToDir(items, targetPath, e.ctrlKey ? 'copy' : 'move');
        }
      } catch { /* ignore */ }
    },
  });

  return (
    <aside className="fm-rail fm-scroll">
      <div className="fm-rail-group">
        <button
          type="button"
          className={`fm-rail-item${!locPath ? ' on' : ''}`}
          onClick={() => onBrowse('')}
        >
          <HomeOutlined />
          <span className="fm-rail-name">起始页</span>
        </button>
      </div>

      <div className="fm-rail-group">
        <div className="fm-rail-head">位置</div>
        {home.quick.map((r) => (
          <button
            type="button"
            key={r.path}
            className={`fm-rail-item${samePath(locPath, r.path) ? ' on' : ''}${overPath === r.path ? ' drop-target' : ''}`}
            onClick={() => onBrowse(r.path)}
            title={`${r.path}（可拖入文件移动，按住 Ctrl 复制）`}
            {...bindDrop(r.path)}
          >
            <DesktopOutlined />
            <span className="fm-rail-name">{r.name}</span>
          </button>
        ))}
      </div>

      <div className="fm-rail-group">
        <div className="fm-rail-head">驱动器</div>
        {home.drives.map((d) => {
          const pct = d.total > 0 ? Math.min(100, Math.round(((d.total - d.free) / d.total) * 100)) : 0;
          const warn = pct >= 90 ? 'crit' : pct >= 80 ? 'warn' : '';
          return (
            <button
              type="button"
              key={d.path}
              className={`fm-rail-item fm-rail-drive${samePath(locPath, d.path) ? ' on' : ''}${overPath === d.path ? ' drop-target' : ''}`}
              onClick={() => onBrowse(d.path)}
              title={`${d.path} ${d.type}${d.total ? ` · 剩余 ${fmtBytes(d.free)} / ${fmtBytes(d.total)}` : ''}`}
              {...bindDrop(d.path)}
            >
              <HddOutlined />
              <span className="fm-rail-drive-body">
                <span className="fm-rail-name">{d.label || d.type} ({d.path.slice(0, 2)})</span>
                {d.total > 0 && (
                  <span className="fm-mini-bar">
                    <i className={warn} style={{ width: `${pct}%` }} />
                  </span>
                )}
              </span>
            </button>
          );
        })}
      </div>

      <div className="fm-rail-group">
        <div className="fm-rail-head">
          书签
          <Tooltip title={marked ? '此目录已在书签里' : '收藏当前目录'}>
            <Button
              size="small"
              type="text"
              icon={marked ? <StarFilled className="fm-mark-on" /> : <StarOutlined />}
              disabled={!locPath}
              onClick={() => onAddMark(locPath)}
            />
          </Tooltip>
        </div>
        {marks.map((m) => (
          <div
            key={m.path}
            className={`fm-rail-item fm-mark${samePath(locPath, m.path) ? ' on' : ''}${overPath === m.path ? ' drop-target' : ''}`}
            {...bindDrop(m.path)}
          >
            <button type="button" className="fm-rail-open" onClick={() => onBrowse(m.path)} title={`${m.path}（可拖入文件）`}>
              <StarOutlined />
              <span className="fm-rail-name">{m.name}</span>
            </button>
            <Button
              size="small"
              type="text"
              danger
              icon={<DeleteOutlined />}
              className="fm-mark-del"
              title="移除书签"
              onClick={() => onRemoveMark(m.path)}
            />
          </div>
        ))}
        {!marks.length ? <div className="fm-rail-hint">点右上星标收藏常用目录</div> : null}
      </div>
    </aside>
  );
}
