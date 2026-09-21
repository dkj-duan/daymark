import React from 'react';

/* 全局搜索、页内搜索与正文高亮共用的渲染工具 */

/** 查询串按空格拆词：与后端 like_all 的分词口径保持一致 */
export const tokensOf = (q) => String(q || '').split(/\s+/).filter(Boolean);

/** 找出所有命中词在文本里的区间，跨词的区间重叠时合并，避免生成嵌套标签 */
function hitRanges(lower, tokens) {
  const spans = [];
  for (const raw of tokens) {
    const t = raw.toLowerCase();
    if (!t) continue;
    let from = 0;
    for (;;) {
      const idx = lower.indexOf(t, from);
      if (idx < 0) break;
      spans.push([idx, idx + t.length]);
      from = idx + t.length;
    }
  }
  if (!spans.length) return [];
  spans.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const merged = [spans[0]];
  for (const [s, e] of spans.slice(1)) {
    const last = merged[merged.length - 1];
    if (s <= last[1]) last[1] = Math.max(last[1], e);
    else merged.push([s, e]);
  }
  return merged;
}

/** 把文本切成 [{ t, mark }] 片段；q 可以是查询串，也可以是已拆好的词数组 */
export function splitMarks(text, q) {
  const s = String(text ?? '');
  const tokens = Array.isArray(q) ? q : tokensOf(q);
  if (!s || !tokens.length) return [{ t: s, mark: false }];
  const ranges = hitRanges(s.toLowerCase(), tokens);
  if (!ranges.length) return [{ t: s, mark: false }];
  const out = [];
  let i = 0;
  for (const [s0, e0] of ranges) {
    if (s0 > i) out.push({ t: s.slice(i, s0), mark: false });
    out.push({ t: s.slice(s0, e0), mark: true });
    i = e0;
  }
  if (i < s.length) out.push({ t: s.slice(i), mark: false });
  return out;
}

export function Hi({ text, q }) {
  const parts = splitMarks(text, q);
  if (parts.length === 1 && !parts[0].mark) return <>{parts[0].t}</>;
  return <>{parts.map((p, k) => (p.mark
    ? <mark key={k} className="hl">{p.t}</mark>
    : <span key={k}>{p.t}</span>))}</>;
}

/**
 * 给「已经拼好的 HTML 片段」加高亮标签，只改标签外的文本，
 * 不会破坏 <b>/<code>/<a href>。传进来的 html 必须已自行转义。
 */
export function markHtml(html, q) {
  const tokens = tokensOf(q);
  if (!tokens.length || !html) return html;
  return String(html)
    .split(/(<[^>]+>)/g)
    .map((seg) => (seg.startsWith('<') ? seg : (
      splitMarks(seg, tokens).map((p) => (p.mark ? `<mark class="hl">${p.t}</mark>` : p.t)).join('')
    )))
    .join('');
}

/** 搜索摘要：截取离第一个命中词最近的一段，短文原样返回 */
export function searchSnippet(text, q, max = 120) {
  const s = String(text || '').replace(/\s+/g, ' ').trim();
  if (!s) return '';
  if (s.length <= max) return s;
  const ranges = hitRanges(s.toLowerCase(), tokensOf(q));
  if (!ranges.length) return s.slice(0, max) + '…';
  const idx = ranges[0][0];
  const pad = Math.max(0, Math.floor((max - (ranges[0][1] - ranges[0][0])) / 2));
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
