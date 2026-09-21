import React from 'react';

/* 全局搜索与命令面板共用的结果渲染工具 */

export function Hi({ text, q }) {
  const s = String(text ?? '');
  if (!q) return <>{s}</>;
  const lower = s.toLowerCase(), ql = q.toLowerCase();
  const parts = [];
  let i = 0;
  while (true) {
    const idx = lower.indexOf(ql, i);
    if (idx < 0) { if (i < s.length) parts.push({ t: s.slice(i) }); break; }
    if (idx > i) parts.push({ t: s.slice(i, idx) });
    parts.push({ t: s.slice(idx, idx + q.length), mark: true });
    i = idx + q.length;
  }
  return <>{parts.map((p, k) => p.mark ? <mark key={k} className="hl">{p.t}</mark> : <span key={k}>{p.t}</span>)}</>;
}

/** 搜索摘要：命中词附近截取，短文全文展示 */
export function searchSnippet(text, q, max = 120) {
  const s = String(text || '').replace(/\s+/g, ' ').trim();
  if (!s) return '';
  if (s.length <= max) return s;
  if (!q) return s.slice(0, max) + '…';
  const idx = s.toLowerCase().indexOf(q.toLowerCase());
  if (idx < 0) return s.slice(0, max) + '…';
  const pad = Math.max(0, Math.floor((max - q.length) / 2));
  const start = Math.max(0, idx - pad);
  const end = Math.min(s.length, start + max);
  return (start > 0 ? '…' : '') + s.slice(start, end) + (end < s.length ? '…' : '');
}

export function dueShort(ms, done) {
  const d = new Date(ms);
  const now = new Date();
  const p = (n) => String(n).padStart(2, '0');
  const hm = `${p(d.getHours())}:${p(d.getMinutes())}`;
  const day = d.toDateString() === now.toDateString()
    ? '今天'
    : `${d.getMonth() + 1}-${d.getDate()}`;
  if (done) return `${day} ${hm} 完成`;
  return (ms < now.getTime() ? '已逾期 ' : '') + `${day} ${hm}`;
}
