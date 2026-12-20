import React from 'react';
import { Hi, markHtml } from './search.jsx';

/* 行内标记：先转义 & 和 <，所以正文里的原始 HTML 不会被当成标签执行 */
function inline(s, q) {
  const html = String(s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_m, t, href) => (
      /^(https?:|mailto:)/i.test(href)
        ? `<a href="${href.replace(/"/g, '%22')}" target="_blank" rel="noreferrer">${t}</a>`
        : t
    ));
  return q ? markHtml(html, q) : html;
}

/* 极简 Markdown 渲染（标题/列表/任务项/代码块/表格/引用/粗体/行内码/链接） */
export function Markdown({ text, q }) {
  if (!text) return null;
  const lines = String(text).split('\n');
  const out = [];
  let list = null;
  let ordered = null;
  let code = null;
  const flushList = () => {
    if (list) { out.push(<ul key={out.length}>{list}</ul>); list = null; }
    if (ordered) { out.push(<ol key={out.length}>{ordered}</ol>); ordered = null; }
  };
  for (let line = 0; line < lines.length; line++) {
    const raw = lines[line];
    if (code) {
      if (raw.trim().startsWith('```')) {
        out.push(<pre key={out.length}><code><Hi text={code.join('\n')} q={q} /></code></pre>);
        code = null;
      } else code.push(raw);
      continue;
    }
    if (raw.trim().startsWith('```')) { flushList(); code = []; continue; }
    const s = raw.trim();
    const task = s.match(/^[-*]\s+\[( |x|X)\]\s+(.*)$/);
    if (task) {
      // 列表类型切换时必须先落地旧缓冲，直接置 null 会把已收集的 <li> 整段丢掉
      if (ordered) { out.push(<ol key={out.length}>{ordered}</ol>); ordered = null; }
      list = list || [];
      list.push(<li key={list.length} className="md-task">
        <span className={task[1] === ' ' ? 'md-box' : 'md-box done'} />
        <span dangerouslySetInnerHTML={{ __html: inline(task[2], q) }} />
      </li>);
      continue;
    }
    if (s.startsWith('- ') || s.startsWith('* ')) {
      if (ordered) { out.push(<ol key={out.length}>{ordered}</ol>); ordered = null; }
      list = list || [];
      list.push(<li key={list.length} dangerouslySetInnerHTML={{ __html: inline(s.slice(2), q) }} />);
      continue;
    }
    const oli = s.match(/^\d+[.)]\s+(.*)$/);
    if (oli) {
      if (list) { out.push(<ul key={out.length}>{list}</ul>); list = null; }
      ordered = ordered || [];
      ordered.push(<li key={ordered.length} dangerouslySetInnerHTML={{ __html: inline(oli[1], q) }} />);
      continue;
    }
    flushList();
    const h = s.match(/^(#{1,4})\s+(.*)$/);
    if (h) {
      const H = ['h1', 'h2', 'h3', 'h4'][Math.min(3, h[1].length - 1)];
      out.push(React.createElement(H, { key: out.length, dangerouslySetInnerHTML: { __html: inline(h[2], q) } }));
    } else if (s.startsWith('|') && s.endsWith('|')) {
      // 连续表格行共享一套列宽，分隔线后的内容用数据单元格。
      const rows = [];
      let row = s;
      while (row.startsWith('|') && row.endsWith('|')) {
        const cells = row.slice(1, -1).split('|').map(c => c.trim());
        if (!cells.every(c => /^:?-{3,}:?$/.test(c))) {
          const Cell = rows.length ? 'td' : 'th';
          rows.push(<tr key={rows.length}>{cells.map((c, i) =>
            <Cell key={i} dangerouslySetInnerHTML={{ __html: inline(c, q) }} />)}</tr>);
        }
        row = lines[line + 1]?.trim() || '';
        if (row.startsWith('|') && row.endsWith('|')) line++;
      }
      if (rows.length) out.push(<table key={out.length}><tbody>{rows}</tbody></table>);
    } else if (s.startsWith('>')) {
      out.push(<blockquote key={out.length} dangerouslySetInnerHTML={{ __html: inline(s.replace(/^>\s*/, ''), q) }} />);
    } else if (s === '---' || s === '***') {
      out.push(<hr key={out.length} />);
    } else if (s) {
      out.push(<p key={out.length} dangerouslySetInnerHTML={{ __html: inline(s, q) }} />);
    }
  }
  flushList();
  if (code) out.push(<pre key={out.length}><code><Hi text={code.join('\n')} q={q} /></code></pre>);
  return <div className="md-view">{out}</div>;
}

export default Markdown;
