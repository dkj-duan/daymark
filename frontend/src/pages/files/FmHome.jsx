import React, { useEffect, useState } from 'react';
import {
  ClockCircleOutlined, FolderFilled, HddOutlined, StarFilled,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { fmIcon, fmtStamp, tailPath } from '../../features/files/fmShared.jsx';
import { fmtBytes } from '../upload/constants.jsx';

/** 起始页：驱动器（含彩色容量进度条）+ 常用位置/书签 + 最近打开（复用 /api/files/recent）。 */
export default function FmHome({ loading, home, marks, onOpenDir, onOpenFile }) {
  const [recent, setRecent] = useState([]);

  useEffect(() => {
    let alive = true;
    api('GET', '/api/files/recent')
      .then((d) => { if (alive) setRecent(d?.results || []); })
      .catch(() => {});
    return () => { alive = false; };
  }, []);

  if (loading) {
    return (
      <div className="fm-home fm-scroll">
        <div className="fm-skel" aria-label="加载中">
          {[0, 1, 2, 3].map((i) => <div className="fm-skel-row" key={i} />)}
        </div>
      </div>
    );
  }

  return (
    <div className="fm-home fm-scroll switch-enter">
      <div className="fm-home-title">驱动器</div>
      <div className="fm-home-grid">
        {home.drives.map((d) => {
          const used = Math.max(0, (d.total || 0) - (d.free || 0));
          const pct = d.total > 0 ? Math.min(100, Math.round((used / d.total) * 100)) : 0;
          const warn = pct >= 90 ? 'crit' : pct >= 80 ? 'warn' : '';
          return (
            <button
              type="button"
              className="fm-home-card"
              key={d.path}
              onClick={() => onOpenDir(d.path)}
            >
              <div className="fm-home-card-top">
                <HddOutlined className="fm-home-ico" />
                <span className="fm-home-pct">{d.total > 0 ? `${pct}%` : d.type}</span>
              </div>
              <span className="fm-home-name">{d.label || d.type} ({d.path.slice(0, 2)})</span>
              {d.total > 0 ? (
                <>
                  <div className="fm-drive-bar">
                    <i className={warn} style={{ width: `${pct}%` }} />
                  </div>
                  <span className="fm-home-sub">
                    可用 {fmtBytes(d.free)} / 共 {fmtBytes(d.total)}
                  </span>
                </>
              ) : (
                <span className="fm-home-sub">{d.type}</span>
              )}
            </button>
          );
        })}
      </div>

      <div className="fm-home-title">常用位置</div>
      <div className="fm-home-grid">
        {home.quick.map((r) => (
          <button
            type="button"
            className="fm-home-card fm-home-compact"
            key={r.path}
            onClick={() => onOpenDir(r.path)}
          >
            <FolderFilled className="fm-home-ico dir" />
            <span className="fm-home-body">
              <span className="fm-home-name">{r.name}</span>
              <span className="fm-home-sub" title={r.path}>{tailPath(r.path, 38)}</span>
            </span>
          </button>
        ))}
        {marks.map((m) => (
          <button
            type="button"
            className="fm-home-card fm-home-compact"
            key={`mark-${m.path}`}
            onClick={() => onOpenDir(m.path)}
          >
            <StarFilled className="fm-home-ico star" />
            <span className="fm-home-body">
              <span className="fm-home-name">{m.name}</span>
              <span className="fm-home-sub" title={m.path}>{tailPath(m.path, 38)}</span>
            </span>
          </button>
        ))}
      </div>

      {recent.length > 0 && (
        <>
          <div className="fm-home-title">
            <ClockCircleOutlined style={{ marginRight: 6 }} />
            最近打开
          </div>
          <div className="fm-recent-list">
            {recent.slice(0, 10).map((f) => {
              const [icon, tone] = fmIcon(f.kind, f.ext || '');
              return (
                <button
                  key={f.path}
                  type="button"
                  className="fm-recent-row"
                  onClick={() => onOpenFile(f)}
                  title={f.path}
                >
                  <span className={`fm-ico fm-t-${tone}`}>{icon}</span>
                  <span className="fm-recent-name">{f.name}</span>
                  <span className="fm-recent-dir">{tailPath(f.dir || '', 42)}</span>
                  <span className="fm-recent-time">{fmtStamp(f.used_at)}</span>
                </button>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
}
