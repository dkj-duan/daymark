import React, { useMemo } from 'react';

/* GitHub README 渲染器：兼容 GFM 语法 + 常见安全 HTML 标签（徽章 / kbd / align / details / table 等），
 * 所有输出均经 DOMParser 白名单消毒并自动补全仓库相对路径资源。 */

const DROP_TAGS = new Set([
  'script', 'style', 'iframe', 'object', 'embed', 'applet', 'form', 'input',
  'button', 'textarea', 'select', 'option', 'meta', 'link', 'base', 'noscript',
  'template', 'svg', 'math', 'canvas', 'audio', 'video',
]);

const ALLOWED_TAGS = new Set([
  'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'div', 'span', 'center', 'br', 'hr',
  'a', 'img', 'picture', 'source', 'kbd', 'sub', 'sup', 'b', 'strong', 'i', 'em',
  'u', 's', 'del', 'ins', 'mark', 'small', 'code', 'pre', 'blockquote',
  'ul', 'ol', 'li', 'dl', 'dt', 'dd', 'details', 'summary',
  'table', 'thead', 'tbody', 'tfoot', 'tr', 'th', 'td',
  'figure', 'figcaption', 'abbr',
]);

const GLOBAL_ATTRS = new Set(['align', 'valign', 'title']);
const TAG_ATTRS = {
  a: new Set(['href', 'name']),
  img: new Set(['src', 'alt', 'width', 'height', 'loading']),
  source: new Set(['srcset', 'media', 'type']),
  th: new Set(['colspan', 'rowspan']),
  td: new Set(['colspan', 'rowspan']),
  ol: new Set(['start', 'type']),
  details: new Set(['open']),
};

const BLOCK_HTML_OPEN = /^<(?:h[1-6]|p|div|center|table|thead|tbody|tfoot|tr|ul|ol|li|details|summary|blockquote|pre|figure|picture|hr)\b/i;

function escAttr(s) {
  return String(s).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function escHtml(s) {
  return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function cleanRelPath(url) {
  return String(url || '').replace(/^\.?\//, '').replace(/^\/+/, '');
}

function resolveImageUrl(rawUrl, repo, branch) {
  const u = String(rawUrl || '').trim();
  if (!u) return '';
  if (/^(javascript|vbscript):/i.test(u)) return '';
  if (/^data:/i.test(u)) {
    return /^data:image\/(png|jpeg|jpg|gif|webp|svg\+xml);/i.test(u) ? u : '';
  }
  if (/^https?:\/\//i.test(u)) {
    // github.com/owner/repo/blob/branch/path 图片转 raw
    const blob = u.match(/^https?:\/\/github\.com\/([^/]+\/[^/]+)\/blob\/([^?#]+)/i);
    if (blob) return `https://raw.githubusercontent.com/${blob[1]}/${blob[2]}`;
    return u;
  }
  if (u.startsWith('//')) return `https:${u}`;
  if (!repo) return '';
  const br = branch || 'HEAD';
  return `https://raw.githubusercontent.com/${repo}/${br}/${cleanRelPath(u)}`;
}

function resolveLinkUrl(rawUrl, repo, branch) {
  const u = String(rawUrl || '').trim();
  if (!u) return '';
  if (/^(javascript|vbscript|data):/i.test(u)) return '';
  if (u.startsWith('#')) return u;
  if (/^(https?:|mailto:)/i.test(u)) return u;
  if (u.startsWith('//')) return `https:${u}`;
  if (!repo) return '';
  const br = branch || 'HEAD';
  return `https://github.com/${repo}/blob/${br}/${cleanRelPath(u)}`;
}

/* 解析行内 Markdown，同时保留原始 HTML 标签与实体（后续统一交由 DOMParser 消毒） */
function parseInline(text, repo, branch) {
  const src = String(text || '');
  const tokens = [];
  const stash = (html) => {
    const idx = tokens.length;
    tokens.push(html);
    return `\x00T${idx}\x00`;
  };

  let out = src;
  // 1) 行内代码 `...`
  out = out.replace(/`([^`\n]+)`/g, (_m, c) => stash(`<code>${escHtml(c)}</code>`));
  // 2) 保留原生 HTML 标签（含 <a ...> / <img .../> / <kbd> 等）
  out = out.replace(/<\/?[a-zA-Z][a-zA-Z0-9-]*(?:\s+[^<>]*?)?\s*\/?>/g, (m) => stash(m));
  // 3) 保留 HTML 注释（丢弃）
  out = out.replace(/<!--[\s\S]*?-->/g, '');
  // 4) 图片 ![alt](url)
  out = out.replace(/!\[([^\]]*)\]\(([^)\s]+)(?:\s+"([^"]*)")?\)/g, (_m, alt, url, title) => {
    const srcUrl = resolveImageUrl(url, repo, branch);
    if (!srcUrl) return escHtml(alt);
    return stash(`<img src="${escAttr(srcUrl)}" alt="${escAttr(alt)}"${title ? ` title="${escAttr(title)}"` : ''} />`);
  });
  // 5) 链接 [label](url)（label 内可能嵌套刚才暂存的 <img>）
  out = out.replace(/\[((?:[^\]]|\x00T\d+\x00)+)\]\(([^)\s]+)(?:\s+"([^"]*)")?\)/g, (_m, label, url, title) => {
    const href = resolveLinkUrl(url, repo, branch);
    if (!href) return label;
    return stash(`<a href="${escAttr(href)}"${title ? ` title="${escAttr(title)}"` : ''}>${label}</a>`);
  });
  // 6) 转义剩余散落 < >（保留常见 HTML 实体如 &nbsp; &amp;）
  out = out
    .replace(/&(?!(?:#\d+|#x[0-9a-fA-F]+|[a-zA-Z]{2,8});)/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
  // 7) 强调 / 删除线 / 自动链接
  out = out
    .replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
    .replace(/__([^_\n]+)__/g, '<strong>$1</strong>')
    .replace(/~~([^~\n]+)~~/g, '<del>$1</del>')
    .replace(/(^|[^*\w])\*([^*\n]+)\*(?!\*)/g, '$1<em>$2</em>')
    .replace(/(^|[\s(>])(https?:\/\/[^\s<)]+)/g, (_m, pre, url) => (
      `${pre}<a href="${escAttr(url)}">${escHtml(url)}</a>`
    ));

  // 还原 token（可能存在嵌套，最多展开 4 轮）
  for (let pass = 0; pass < 4 && out.includes('\x00T'); pass += 1) {
    out = out.replace(/\x00T(\d+)\x00/g, (_m, i) => tokens[Number(i)] ?? '');
  }
  return out;
}

function mdToRawHtml(md, repo, branch) {
  const lines = String(md || '').replace(/\r\n/g, '\n').split('\n');
  const out = [];
  let i = 0;

  while (i < lines.length) {
    const raw = lines[i];
    const trimmed = raw.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    // HTML 注释（单行或多行）
    if (trimmed.startsWith('<!--')) {
      while (i < lines.length && !lines[i].includes('-->')) i += 1;
      i += 1;
      continue;
    }

    // 围栏代码块
    const fence = trimmed.match(/^(`{3,}|~{3,})\s*([^\s`]*)/);
    if (fence) {
      const marker = fence[1];
      const lang = fence[2] || '';
      const buf = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith(marker)) {
        buf.push(lines[i]);
        i += 1;
      }
      i += 1;
      out.push(`<pre><code${lang ? ` data-lang="${escAttr(lang)}"` : ''}>${escHtml(buf.join('\n'))}</code></pre>`);
      continue;
    }

    // 标题
    const h = trimmed.match(/^(#{1,6})\s+(.+?)\s*#*$/);
    if (h) {
      const lv = h[1].length;
      out.push(`<h${lv}>${parseInline(h[2], repo, branch)}</h${lv}>`);
      i += 1;
      continue;
    }

    // 分隔线
    if (/^(?:-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      out.push('<hr />');
      i += 1;
      continue;
    }

    // HTML 块：原样收集直通，内部遇到 ``` 或行内 Markdown 时适当保留
    if (BLOCK_HTML_OPEN.test(trimmed)) {
      const tagMatch = trimmed.match(/^<([a-zA-Z][a-zA-Z0-9-]*)/);
      const tagName = tagMatch ? tagMatch[1].toLowerCase() : '';
      const selfClosing = tagName === 'hr' || /\/>$/.test(trimmed) || new RegExp(`</${tagName}>`, 'i').test(trimmed);
      if (selfClosing) {
        out.push(trimmed);
        i += 1;
        continue;
      }
      let depth = 0;
      const buf = [];
      const openRe = new RegExp(`<${tagName}\\b(?![^>]*/>)`, 'gi');
      const closeRe = new RegExp(`</${tagName}\\s*>`, 'gi');
      while (i < lines.length) {
        const cur = lines[i];
        buf.push(cur);
        const opens = (cur.match(openRe) || []).length;
        const closes = (cur.match(closeRe) || []).length;
        depth += opens - closes;
        i += 1;
        if (depth <= 0) break;
      }
      // <details> 内部经常混写 Markdown；这里对非 <pre> 行做温和的行内解析
      if (tagName === 'details') {
        const inner = buf.slice(1, -1).join('\n');
        out.push(`${buf[0]}\n${mdToRawHtml(inner, repo, branch)}\n${buf[buf.length - 1]}`);
      } else {
        out.push(buf.join('\n'));
      }
      continue;
    }

    // 引用块
    if (trimmed.startsWith('>')) {
      const buf = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        buf.push(lines[i].trim().replace(/^>\s?/, ''));
        i += 1;
      }
      out.push(`<blockquote>${mdToRawHtml(buf.join('\n'), repo, branch)}</blockquote>`);
      continue;
    }

    // GFM 表格
    if (
      trimmed.includes('|')
      && i + 1 < lines.length
      && /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$/.test(lines[i + 1])
    ) {
      const splitRow = (r) => r.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim());
      const headers = splitRow(trimmed);
      const aligns = splitRow(lines[i + 1]).map((c) => {
        if (c.startsWith(':') && c.endsWith(':')) return 'center';
        if (c.endsWith(':')) return 'right';
        return 'left';
      });
      i += 2;
      const bodyRows = [];
      while (i < lines.length && lines[i].trim() && lines[i].includes('|')) {
        bodyRows.push(splitRow(lines[i]));
        i += 1;
      }
      const thead = `<thead><tr>${headers.map((c, idx) => `<th align="${aligns[idx] || 'left'}">${parseInline(c, repo, branch)}</th>`).join('')}</tr></thead>`;
      const tbody = bodyRows.length
        ? `<tbody>${bodyRows.map((row) => `<tr>${headers.map((_h, idx) => `<td align="${aligns[idx] || 'left'}">${parseInline(row[idx] || '', repo, branch)}</td>`).join('')}</tr>`).join('')}</tbody>`
        : '';
      out.push(`<div class="ghr-table-wrap"><table>${thead}${tbody}</table></div>`);
      continue;
    }

    // 列表（无序 / 有序 / 任务列表）
    const ulMatch = raw.match(/^\s*[-*+]\s+(.*)$/);
    const olMatch = raw.match(/^\s*\d+[.)]\s+(.*)$/);
    if (ulMatch || olMatch) {
      const ordered = Boolean(olMatch);
      const items = [];
      while (i < lines.length) {
        const line = lines[i];
        const m = ordered
          ? line.match(/^\s*\d+[.)]\s+(.*)$/)
          : line.match(/^\s*[-*+]\s+(.*)$/);
        if (!m) break;
        const task = m[1].match(/^\[( |x|X)\]\s+(.*)$/);
        if (task) {
          const checked = task[1].toLowerCase() === 'x';
          items.push(`<li class="ghr-task"><span class="ghr-box${checked ? ' done' : ''}"></span><span>${parseInline(task[2], repo, branch)}</span></li>`);
        } else {
          items.push(`<li>${parseInline(m[1], repo, branch)}</li>`);
        }
        i += 1;
      }
      out.push(ordered ? `<ol>${items.join('')}</ol>` : `<ul>${items.join('')}</ul>`);
      continue;
    }

    // 普通段落（连续非块级行合并，兼容纯 HTML 行如连续的 <a href><kbd><img/></kbd></a> &nbsp;）
    const pBuf = [];
    while (i < lines.length) {
      const l = lines[i];
      const lt = l.trim();
      if (!lt) break;
      if (/^(#{1,6}\s|```|~~~|>|-{3,}$|\*{3,}$|_{3,}$|\s*[-*+]\s+|\s*\d+[.)]\s+)/.test(lt)) break;
      if (BLOCK_HTML_OPEN.test(lt)) break;
      if (lt.startsWith('<!--')) break;
      pBuf.push(l);
      i += 1;
    }
    const joined = pBuf.join('\n');
    out.push(`<p>${parseInline(joined, repo, branch)}</p>`);
  }
  return out.join('\n');
}

function sanitizeDom(html, repo, branch) {
  if (typeof DOMParser === 'undefined') return '';
  const parser = new DOMParser();
  const doc = parser.parseFromString(html, 'text/html');

  const walk = (node) => {
    const children = Array.from(node.childNodes);
    for (const child of children) {
      if (child.nodeType === 8) {
        // 去掉注释
        node.removeChild(child);
        continue;
      }
      if (child.nodeType !== 1) continue;
      const tag = child.tagName.toLowerCase();

      if (DROP_TAGS.has(tag)) {
        node.removeChild(child);
        continue;
      }

      if (!ALLOWED_TAGS.has(tag)) {
        walk(child);
        while (child.firstChild) node.insertBefore(child.firstChild, child);
        node.removeChild(child);
        continue;
      }

      // 清洗属性
      const allowedForTag = TAG_ATTRS[tag];
      const keepGhrClass = tag === 'div' && child.className === 'ghr-table-wrap'
        || tag === 'li' && child.className === 'ghr-task'
        || tag === 'span' && /^ghr-box( done)?$/.test(child.className);
      const attrs = Array.from(child.attributes);
      for (const attr of attrs) {
        const name = attr.name.toLowerCase();
        if (name === 'class' && keepGhrClass) continue;
        if (name.startsWith('on') || name === 'style' || name === 'id') {
          child.removeAttribute(attr.name);
          continue;
        }
        if (!GLOBAL_ATTRS.has(name) && !(allowedForTag && allowedForTag.has(name))) {
          child.removeAttribute(attr.name);
          continue;
        }
        if (name === 'href') {
          const safe = resolveLinkUrl(attr.value, repo, branch);
          if (!safe) child.removeAttribute('href');
          else child.setAttribute('href', safe);
        } else if (name === 'src') {
          const safe = resolveImageUrl(attr.value, repo, branch);
          if (!safe) child.removeAttribute('src');
          else child.setAttribute('src', safe);
        } else if (name === 'srcset') {
          const parts = attr.value.split(',').map((p) => {
            const seg = p.trim().split(/\s+/);
            const u = resolveImageUrl(seg[0], repo, branch);
            return u ? [u, ...seg.slice(1)].join(' ') : '';
          }).filter(Boolean);
          if (parts.length) child.setAttribute('srcset', parts.join(', '));
          else child.removeAttribute('srcset');
        } else if (name === 'align') {
          const v = attr.value.toLowerCase();
          if (!['left', 'center', 'right', 'justify'].includes(v)) child.removeAttribute('align');
        } else if (name === 'valign') {
          const v = attr.value.toLowerCase();
          if (!['top', 'middle', 'bottom'].includes(v)) child.removeAttribute('valign');
        } else if (name === 'width' || name === 'height') {
          if (!/^\d{1,4}%?$/.test(attr.value.trim())) child.removeAttribute(attr.name);
        }
      }

      if (tag === 'a' && child.hasAttribute('href')) {
        const href = child.getAttribute('href') || '';
        if (!href.startsWith('#')) {
          child.setAttribute('target', '_blank');
          child.setAttribute('rel', 'noreferrer noopener');
        }
      }
      if (tag === 'img') {
        child.setAttribute('loading', 'lazy');
        child.setAttribute('referrerpolicy', 'no-referrer');
      }

      walk(child);
    }
  };

  walk(doc.body);
  return doc.body.innerHTML;
}

export default function GithubReadme({ text, repo, branch = 'HEAD' }) {
  const html = useMemo(() => {
    if (!text) return '';
    return sanitizeDom(mdToRawHtml(text, repo, branch), repo, branch);
  }, [text, repo, branch]);

  if (!html) return null;
  return (
    <div
      className="ghr-body"
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}
