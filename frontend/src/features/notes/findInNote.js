/** 返回文字命中的 ProseMirror 位置。连续格式可以跨过，段落和内嵌节点各自独立。 */
export function findNoteMatches(doc, query, limit = Infinity) {
  const text = String(query || '').trim();
  if (!text) return [];
  const matcher = new RegExp(text.replace(/[.*+?^$()|[\]{}\\]/g, '\\$&'), 'giu');
  const matches = [];
  doc.descendants((node, pos) => {
    if (matches.length >= limit) return false;
    if (!node.isTextblock) return undefined;
    let start = 0;
    let run = '';
    const flush = () => {
      matcher.lastIndex = 0;
      for (const match of run.matchAll(matcher)) {
        if (matches.length >= limit) break;
        const from = pos + 1 + start + match.index;
        matches.push({ from, to: from + match[0].length });
      }
      run = '';
    };
    node.forEach((child, offset) => {
      if (!child.isText) { flush(); return; }
      if (!run) start = offset;
      run += child.text;
    });
    flush();
    return false;
  });
  return matches;
}

/** 列表和全局搜索仍定位首个关键词，篇内查找使用完整字面内容。 */
export function findInNote(doc, query) {
  const token = String(query || '').trim().split(/\s+/)[0];
  return findNoteMatches(doc, token, 1)[0] || null;
}
