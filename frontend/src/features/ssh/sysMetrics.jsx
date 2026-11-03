/* 系统指标展示件（SSH 域唯一实现）：仪表条 + 数值解析/格式化。
   「信息」页签的系统卡与左侧常驻栏的系统区共用这一份——同一件事只允许一种实现。 */
import React, { useEffect, useState } from 'react';

export const fmtMB = (mb) => (mb >= 1024 ? `${(mb / 1024).toFixed(1)}G` : `${mb}M`);

export const fmtRate = (bs) => {
  if (bs == null) return '—';
  if (bs < 1024) return `${bs} B/s`;
  if (bs < 1024 * 1024) return `${(bs / 1024).toFixed(1)} KB/s`;
  return `${(bs / 1024 / 1024).toFixed(2)} MB/s`;
};

/* "1 week 18 hours, 40 min" → "12 天"（不足一天退回小时/分钟） */
export const fmtUptimeDays = (s) => {
  const str = String(s || '');
  const w = str.match(/(\d+)\s*week/), d = str.match(/(\d+)\s*day/);
  const h = str.match(/(\d+)\s*hour/), m = str.match(/(\d+)\s*min/);
  if (w || d) return `${(w ? +w[1] * 7 : 0) + (d ? +d[1] : 0)} 天`;
  if (h) return `${h[1]} 小时`;
  if (m) return `${m[1]} 分钟`;
  return '—';
};

/** "8177/7701"（MB 或 GB）或 "42%" → {used,total,pct,unit} */
export const parseFrac = (s) => {
  const m = String(s || '').match(/^([\d.]+)\/([\d.]+)\s*(%?)/);
  if (!m) return null;
  const used = parseFloat(m[1]), total = parseFloat(m[2]);
  if (!total) return null;
  return { used, total, pct: m[3] === '%' ? used : (used / total) * 100, unit: m[3] === '%' ? '' : 'M' };
};

/** 磁盘字段 "42%" 或 "/ 42%" → {mount, pct} */
export const parseDisk = (s) => {
  const m = String(s || '').match(/^(\S+)?\s*(\d+)%$/);
  if (!m) return null;
  return { mount: m[1] || '/', pct: +m[2] };
};

/** 系统仪表条：数值变化时宽度动画，阈值变色（绿→琥珀→红） */
export function Meter({ label, pct, detail }) {
  const p = Math.max(0, Math.min(100, Math.round(pct || 0)));
  const [w, setW] = useState(0);
  useEffect(() => {
    const t = setTimeout(() => setW(p), 60);
    return () => clearTimeout(t);
  }, [p]);
  const level = p >= 85 ? 'hot' : p >= 60 ? 'warm' : 'cool';
  return (
    <div className="meter">
      <div className="meter-top">
        <span>{label}</span>
        <b>{detail != null ? detail : `${p}%`}</b>
      </div>
      <div className="meter-bar">
        <i className={level} style={{ width: `${w}%` }} />
      </div>
    </div>
  );
}
