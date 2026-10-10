/* 小说生成的前端镜像规则：与 vigil/novels.py、novels_flow.py 同口径。
   改这里的规则必须同步后端对应实现（strip_meta_tail / norm_body / card_gaps
   / parse_json_block），否则前后端会对同一段正文给出不同判断。 */

/* 模型只用单换行分段时（Markdown 渲染会合并成一段），统一升级为双换行。
   代码围栏内的换行不动（与 novels_flow.norm_body 同口径）。 */
export function normParagraphs(text) {
  if (!text) return text;
  return text.split('```')
    .map((seg, i) => (i % 2 ? seg
      : seg.replace(/(?<!\n)\n(?!\n)/g, '\n\n')))
    .join('```');
}

/* 模型偶尔在正文末尾补一块「本章存档/新人物登记」元信息——只裁尾部短块，
   宁可漏留也不误删正文（与 novels.py strip_meta_tail 同规则）。 */
export function stripMetaTail(md, limit = 4000) {
  const t = md || '';
  const m = t.match(/\s*\n?(?:【本章存档[^】]*】|【存档[^】]*】|【新人物登记】)[\s\S]*$/);
  if (!m || t.length - m.index > limit) return t;
  return t.slice(0, m.index).replace(/\n+$/, '');
}

/* 细纲（章节卡）结构性缺项——写正文前的质检门，缺项先自动补全细纲。
   outline 允许回落 chapter.outline（分卷落位时章纲只写在章节字段上）。
   与 novels.py card_gaps 同口径。 */
export function cardGaps(ch) {
  const c = ch?.card || {};
  const gaps = [];
  if (!String(c.outline || ch?.outline || '').trim()) gaps.push('章纲');
  if (!String(c.conflict || '').trim()) gaps.push('冲突');
  if (!Array.isArray(c.characters) || !c.characters.length) gaps.push('人物');
  return gaps;
}

/* 从 LLM 输出里抠 JSON：剥 ```json 围栏 → 平衡花括号截取 → JSON.parse。
   与 novels.py parse_json_block 同口径。 */
export function tryJson(text) {
  if (!text) return null;
  const t = text.trim();
  const fence = t.match(/```(?:json)?\s*([\s\S]*?)\s*```/);
  const candidates = [];
  if (fence) candidates.push(fence[1]);
  const start = t.indexOf('{');
  if (start >= 0) {
    let depth = 0; let inStr = false; let esc = false;
    for (let i = start; i < t.length; i++) {
      const ch = t[i];
      if (inStr) {
        if (esc) esc = false;
        else if (ch === '\\') esc = true;
        else if (ch === '"') inStr = false;
        continue;
      }
      if (ch === '"') inStr = true;
      else if (ch === '{') depth += 1;
      else if (ch === '}') {
        depth -= 1;
        if (depth === 0) { candidates.push(t.slice(start, i + 1)); break; }
      }
    }
  }
  for (const c of candidates) {
    try { return JSON.parse(c); } catch { /* next */ }
  }
  return null;
}

/* 流式灌入的分块器：第一个换行即段界（单/双换行都算）——小说生成禁了
   列表/标题/代码块，这样无论模型用单换行还是空行分段，编辑器里都是短段。 */
export function makeSplitBlocks() {
  const fences = (s) => (s.match(/^[ \t]*```/gm) || []).length;
  return (buffer) => {
    const blocks = [];
    for (;;) {
      let cut = -1;
      for (let i = 0; i < buffer.length; i++) {
        if (buffer.charCodeAt(i) === 10) {
          if (fences(buffer.slice(0, i)) % 2 === 0) cut = i;
          break;
        }
      }
      if (cut < 0) break;
      blocks.push(buffer.slice(0, cut));
      buffer = buffer.slice(cut + 1);
    }
    return { blocks, rest: buffer };
  };
}
