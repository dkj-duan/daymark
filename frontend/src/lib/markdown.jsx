import React, { useState } from 'react';
import { Hi, markHtml } from './search.jsx';

function MdCodeBlock({ code, lang, q }) {
  const [copied, setCopied] = useState(false);
  const handleCopy = () => {
    navigator.clipboard?.writeText(code).then(() => {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    }).catch(() => { /* ignore */ });
  };
  return (
    <div className="md-code-wrap">
      <div className="md-code-head">
        <span className="md-code-lang">{lang || 'text'}</span>
        <button type="button" className="md-code-copy" onClick={handleCopy}>
          {copied ? '✓ 已复制' : '复制代码'}
        </button>
      </div>
      <pre><code><Hi text={code} q={q} /></code></pre>
    </div>
  );
}

/* 行内标记：先转义 & 和 <，所以正文里的原始 HTML 不会被当成标签执行 */
function inline(s, q, citations = null) {
  let html = String(s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
    .replace(/~~(.+?)~~/g, '<del>$1</del>')
    .replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, '$1<em>$2</em>')
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_m, t, href) => (
      /^(https?:|mailto:)/i.test(href)
        ? `<a href="${href.replace(/"/g, '%22')}" target="_blank" rel="noreferrer">${t}</a>`
        : t
    ))
    .replace(/<code>.*?<\/code>|<a\b[^>]*>.*?<\/a>|(https?:\/\/[^\s<>"'()（）\u4e00-\u9fa5]+)/gi, (m, url) => {
      if (!url) return m;
      const clean = url.replace(/[.,;:!?，。；：！？]+$/, '');
      const tail = url.slice(clean.length);
      return `<a href="${clean.replace(/"/g, '%22')}" target="_blank" rel="noreferrer">${clean}</a>${tail}`;
    });
  if (Array.isArray(citations) && citations.length > 0) {
    html = html.replace(/<code>.*?<\/code>|<a\b[^>]*>.*?<\/a>|(?<![\\!a-zA-Z0-9_])\[([1-9]\d?)\](?![(:])/g, (m, numStr) => {
      if (!numStr) return m;
      const idx = Number(numStr);
      const hit = citations.find((c) => c.index === idx);
      if (!hit) return m;
      const tip = `${hit.source_label} · ${hit.title}`.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;');
      return `<a href="#cite-${idx}" class="qa-cite-ref" data-cite="${idx}" title="${tip}">${idx}</a>`;
    });
  }
  return q ? markHtml(html, q) : html;
}

/* 极简 Markdown 渲染（标题/列表/任务项/代码块/表格/引用/粗体/行内码/链接） */
export function Markdown({ text, q, citations = null }) {
  if (!text) return null;
  const lines = String(text).split('\n');
  const out = [];
  let list = null;
  let ordered = null;
  let code = null;
  let codeLang = '';
  const flushList = () => {
    if (list) { out.push(<ul key={out.length}>{list}</ul>); list = null; }
    if (ordered) { out.push(<ol key={out.length}>{ordered}</ol>); ordered = null; }
  };
  for (let line = 0; line < lines.length; line++) {
    const raw = lines[line];
    if (code) {
      if (raw.trim().startsWith('```')) {
        out.push(<MdCodeBlock key={out.length} code={code.join('\n')} lang={codeLang} q={q} />);
        code = null;
        codeLang = '';
      } else code.push(raw);
      continue;
    }
    if (raw.trim().startsWith('```')) {
      flushList();
      code = [];
      codeLang = raw.trim().slice(3).trim().split(/\s+/)[0] || '';
      continue;
    }
    const s = raw.trim();
    const task = s.match(/^[-*]\s+\[( |x|X)\]\s+(.*)$/);
    if (task) {
      // 列表类型切换时必须先落地旧缓冲，直接置 null 会把已收集的 <li> 整段丢掉
      if (ordered) { out.push(<ol key={out.length}>{ordered}</ol>); ordered = null; }
      list = list || [];
      list.push(<li key={list.length} className="md-task">
        <span className={task[1] === ' ' ? 'md-box' : 'md-box done'} />
        <span dangerouslySetInnerHTML={{ __html: inline(task[2], q, citations) }} />
      </li>);
      continue;
    }
    if (s.startsWith('- ') || s.startsWith('* ')) {
      if (ordered) { out.push(<ol key={out.length}>{ordered}</ol>); ordered = null; }
      list = list || [];
      list.push(<li key={list.length} dangerouslySetInnerHTML={{ __html: inline(s.slice(2), q, citations) }} />);
      continue;
    }
    const oli = s.match(/^\d+[.)]\s+(.*)$/);
    if (oli) {
      if (list) { out.push(<ul key={out.length}>{list}</ul>); list = null; }
      ordered = ordered || [];
      ordered.push(<li key={ordered.length} dangerouslySetInnerHTML={{ __html: inline(oli[1], q, citations) }} />);
      continue;
    }
    flushList();
    const h = s.match(/^(#{1,4})\s+(.*)$/);
    if (h) {
      const H = ['h1', 'h2', 'h3', 'h4'][Math.min(3, h[1].length - 1)];
      out.push(React.createElement(H, { key: out.length, dangerouslySetInnerHTML: { __html: inline(h[2], q, citations) } }));
    } else if (s.startsWith('|') && s.endsWith('|')) {
      // 连续表格行共享一套列宽，分隔线后的内容用数据单元格。
      const rows = [];
      let row = s;
      while (row.startsWith('|') && row.endsWith('|')) {
        const cells = row.slice(1, -1).split('|').map(c => c.trim());
        if (!cells.every(c => /^:?-{3,}:?$/.test(c))) {
          const Cell = rows.length ? 'td' : 'th';
          rows.push(<tr key={rows.length}>{cells.map((c, i) =>
            <Cell key={i} dangerouslySetInnerHTML={{ __html: inline(c, q, citations) }} />)}</tr>);
        }
        row = lines[line + 1]?.trim() || '';
        if (row.startsWith('|') && row.endsWith('|')) line++;
      }
      if (rows.length) out.push(<table key={out.length}><tbody>{rows}</tbody></table>);
    } else if (s.startsWith('>')) {
      out.push(<blockquote key={out.length} dangerouslySetInnerHTML={{ __html: inline(s.replace(/^>\s*/, ''), q, citations) }} />);
    } else if (s === '---' || s === '***') {
      out.push(<hr key={out.length} />);
    } else if (s) {
      out.push(<p key={out.length} dangerouslySetInnerHTML={{ __html: inline(s, q, citations) }} />);
    }
  }
  flushList();
  if (code) out.push(<MdCodeBlock key={out.length} code={code.join('\n')} lang={codeLang} q={q} />);
  return <div className="md-view">{out}</div>;
}

export default Markdown;
