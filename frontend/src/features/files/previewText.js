// 优先在换行处分段，避免把一个 Unicode 字符拆到两段。
export function textPages(text, limit = 24000) {
  if (limit < 2) throw new RangeError('每段至少包含两个字符');
  const pages = [0];
  let start = 0;
  while (start + limit < text.length) {
    let end = start + limit;
    const newline = text.slice(start + Math.floor(limit / 2), end).lastIndexOf('\n');
    if (newline >= 0) end = start + Math.floor(limit / 2) + newline + 1;
    if (/[\uD800-\uDBFF]/.test(text[end - 1])) end--;
    start = end;
    pages.push(end);
  }
  return pages;
}

export function textMatches(text, term) {
  if (!term) return [];
  const re = new RegExp(term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'gi');
  const matches = [];
  for (let m; matches.length < 5000 && (m = re.exec(text));) matches.push(m.index);
  return matches;
}

export function formattedJson(text) {
  if (text.length > 100000) return '';
  try {
    // 只用解析器检查语法，原样保留大整数、重复字段和转义字符。
    JSON.parse(text);
  } catch { return ''; }
  let out = '';
  let depth = 0;
  let previous = '';
  const tokens = text.match(/"(?:\\.|[^"\\])*"|[{}[\],:]|[^\s{}[\],:"]+/g) || [];
  for (const token of tokens) {
    const close = token === '}' || token === ']';
    const opened = previous === '{' || previous === '[';
    if (close) depth--;
    if (depth > 64 || out.length > 200000) return '';
    if (previous === ',' || (close !== opened)) out += '\n' + '  '.repeat(depth);
    out += token === ':' ? ': ' : token;
    if (token === '{' || token === '[') depth++;
    previous = token;
  }
  return out;
}
