/* Markdown 标题提取：只服务笔记右侧大纲，不引入整棵 Markdown AST。
   围栏代码里的 # / === 不算标题；支持 ATX 与 Setext 两种写法。 */
function clean(text) {
  return String(text || '')
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/[*_~`]+/g, '')
    .trim();
}

export function markdownHeadings(md) {
  const lines = String(md || '').replace(/\r\n?/g, '\n').split('\n');
  const out = [];
  let fence = '';
  for (let i = 0; i < lines.length; i += 1) {
    const raw = lines[i];
    const line = raw.trim();
    const fenceMatch = line.match(/^(```+|~~~+)/);
    if (fenceMatch) {
      const mark = fenceMatch[1][0];
      if (!fence) fence = mark;
      else if (fence === mark) fence = '';
      continue;
    }
    if (fence) continue;

    const atx = raw.match(/^ {0,3}(#{1,6})\s+(.+?)\s*#*\s*$/);
    if (atx) {
      const text = clean(atx[2]);
      if (text) out.push({ level: atx[1].length, text });
      continue;
    }

    // Setext：上一行非空，当前行是 === / ---；横线前有空行时按分隔线处理
    const setext = raw.match(/^ {0,3}(=+|-+)\s*$/);
    if (setext && i > 0) {
      const prev = lines[i - 1];
      const prevText = prev.trim();
      if (prevText && !/^\s{4,}/.test(prev)
          && !/^ {0,3}(=+|-+)\s*$/.test(prev)
          && !/^ {0,3}#{1,6}\s+/.test(prev)) {
        const text = clean(prevText);
        if (text) out.push({ level: setext[1][0] === '=' ? 1 : 2, text });
      }
    }
  }
  return out;
}
