/* 内容对比共用纯工具函数（不含 JSX） */

export const fileUrl = (p) => `/api/videos/file?path=${encodeURIComponent(p)}`;

export const baseName = (p) => String(p || '').split(/[\\/]/).pop();

export const joinPath = (dir, rel) => `${String(dir || '').replace(/[\\/]+$/, '')}/${rel}`;

export function fmtSize(n) {
  if (n == null) return '';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`;
}

export function textStats(str) {
  const s = String(str || '');
  if (!s) return { lines: 0, chars: 0 };
  return { lines: s.split(/\r?\n/).length, chars: s.length };
}

/** 将 diff IR 导出为标准 unified diff 补丁文本 */
export function buildUnifiedDiff(blocks = [], labelA = 'A', labelB = 'B') {
  const lines = [`--- ${labelA}`, `+++ ${labelB}`];
  blocks.forEach((b) => {
    if (b.type === 'equal') {
      const rows = b.left || [];
      if (rows.length <= 6) {
        rows.forEach((r) => lines.push(` ${r[1]}`));
      } else {
        rows.slice(0, 2).forEach((r) => lines.push(` ${r[1]}`));
        lines.push(`... (${rows.length - 4} 行相同省略) ...`);
        rows.slice(-2).forEach((r) => lines.push(` ${r[1]}`));
      }
    } else if (b.type === 'delete') {
      (b.left || []).forEach((r) => lines.push(`-${r[1]}`));
    } else if (b.type === 'insert') {
      (b.right || []).forEach((r) => lines.push(`+${r[1]}`));
    } else if (b.type === 'replace') {
      (b.left || []).forEach((r) => lines.push(`-${r[1]}`));
      (b.right || []).forEach((r) => lines.push(`+${r[1]}`));
    }
  });
  return lines.join('\n');
}

/** 将对比结果组装为可读 Markdown 报告（可用于导出或存笔记） */
export function buildDiffMarkdown(result, labelA = 'A（原内容）', labelB = 'B（新内容）') {
  const s = result?.stats || { added: 0, removed: 0, changed: 0 };
  const patch = buildUnifiedDiff(result?.blocks || [], labelA, labelB);
  return [
    `# 内容对比报告`,
    '',
    `- **A 侧**：${labelA}`,
    `- **B 侧**：${labelB}`,
    `- **统计**：+${s.added} 新增 / -${s.removed} 删除 / ~${s.changed} 修改`,
    '',
    '```diff',
    patch,
    '```',
  ].join('\n');
}

export function downloadTextFile(filename, content) {
  const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
