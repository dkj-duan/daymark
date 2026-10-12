/* 检查三类「构建能过、运行时才炸」的问题：
 * 1) JSX 里用了没导入/没定义的组件 → ReferenceError；
 * 2) 整条语句被行尾注释吞掉（改代码时误删换行，声明掉进注释里）——
 *    同样运行时 ReferenceError（如 skipWizard is not defined）。
 * 3) 多出来的自闭合收尾「/>」——JSX 会把它当**纯文本**渲染，页面上凭空多出一行 "/>"
 *    （2026-10 真踩过：给 PageHead 补 acts 时手滑留了一个）。构建完全不报，只能静态查。
 * Vite 前两类都不报，应用又没有 Error Boundary：一抛错整棵树卸载、用户看到白屏。
 * 构建后跑一次：npm run check
 */
import fs from 'fs';
import path from 'path';

const root = 'src';
const BUILTIN = new Set(['Fragment', 'React']);

/* 行尾注释里混进整条语句的痕迹：注释前有代码、注释里出现声明/useState/return、
 * 且整行以分号收尾。整行注释（// 开头）不算。 */
function swallowedCode(line) {
  const i = line.indexOf('//');
  if (i <= 0) return false;
  if (!/;\s*$/.test(line)) return false;
  const tail = line.slice(i);
  return /\b(const|let|var)\s+[\w$[{]/.test(tail)
    || /\buseState\s*\(/.test(tail)
    || /\breturn\s+[\w$(]/.test(tail);
}

/* 4) 多出来的自闭合收尾：某行只有 "/>"，且上一非空行也以 "/>" 收尾。
 *    正常写法里不会连着两个自闭合收尾；多出来的那个会被当成 JSX 文本渲染出来。 */
function strayCloseHits(src) {
  const hits = [];
  let prev = '';
  src.split('\n').forEach((line, i) => {
    const t = line.trim();
    if (t === '/>' && prev.endsWith('/>')) {
      hits.push(`${i + 1} 行多了一个 "/>"（上一行也是自闭合收尾）`);
    }
    if (t) prev = t;
  });
  return hits;
}

/* 3) 渲染期「先用后声明」（TDZ）：**同一个函数块内**，函数体顶层语句（缩进 2）
 *    引用了后面才声明的顶层 const/let —— 渲染时立即求值，抛
 *    "Cannot access 'x' before initialization"，整棵树卸载＝白屏。
 *    只看缩进 2 的行，且只在同一个函数块内比较（别的函数里的同名局部变量
 *    不算——否则 charts.js 那种工具文件会满屏误报）。
 *    （2026-10 真踩过：matchStale = !!chapter?.… 写在 const chapter 之前） */
function tdzHits(src) {
  const lines = src.split('\n');
  const starts = [];
  lines.forEach((ln, i) => {
    if (/^(export\s+)?(default\s+)?(async\s+)?function\s+[A-Za-z_$]/.test(ln)) starts.push(i);
    else if (/^(export\s+)?const\s+[A-Za-z_$][\w$]*\s*=\s*(async\s*)?\([^)]*\)\s*=>/.test(ln)) starts.push(i);
  });
  const hits = [];
  const bounds = starts.concat([lines.length]);
  for (let b = 0; b < bounds.length - 1; b += 1) {
    const start = bounds[b];
    let end = bounds[b + 1];
    for (let i = start + 1; i < end; i += 1) {
      if (/^\}/.test(lines[i])) { end = i; break; }
    }
    const decl = new Map();
    for (let i = start + 1; i < end; i += 1) {
      const m = /^  (?:const|let)\s+(?:\[)?\s*([A-Za-z_$][\w$]*)/.exec(lines[i]);
      if (m && !decl.has(m[1])) decl.set(m[1], i + 1);
    }
    for (const [name, dline] of decl) {
      const safe = name.replace(/\$/g, '\\$');
      const re = new RegExp(`(?<![\\w$.])${safe}(?![\\w$])`);
      for (let i = start + 1; i < dline - 1; i += 1) {
        let ln = lines[i];
        if (!/^  \S/.test(ln)) continue;                 // 只看缩进 2 的语句
        if (/^  (\/\/|\*|\/\*)/.test(ln)) continue;      // 整行注释
        const cut = ln.indexOf('//');                    // 去掉行尾注释（保留 http://）
        if (cut > 0 && ln[cut - 1] !== ':') ln = ln.slice(0, cut);
        const m = re.exec(ln);
        if (!m) continue;
        const after = ln[m.index + name.length] || '';
        if (after === ':') continue;                     // 对象键/标签，不是引用
        const before = ln.slice(0, m.index);
        // 这一处本身是声明（const/let/for (let i…)），不是引用
        if (/(?:const|let|var|function|class)\s+$/.test(before)) continue;
        const quotes = (before.match(/(?<!\\)['"`]/g) || []).length;
        if (quotes % 2 === 1) continue;                  // 落在字符串字面量里
        if ((after === ',' || after === ')')
            && (ln.includes('=>') || before.includes('('))) continue;
        if (!ln.includes('=') && !ln.includes('(') && !ln.includes(')')) continue;
        hits.push(`${i + 1} 行引用了 ${name}（声明在 ${dline} 行）`);
        break;
      }
    }
  }
  return hits;
}

const files = [];
(function walk(dir) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full);
    else if (/\.(jsx|js)$/.test(entry.name)) files.push(full);
  }
})(root);

let bad = 0;
for (const file of files) {
  const src = fs.readFileSync(file, 'utf8');

  // ① 被行尾注释吞掉的语句（先查这个：它往往就是"未定义标识符"的真凶）
  src.split('\n').forEach((line, idx) => {
    if (swallowedCode(line)) {
      bad += 1;
      console.error(`${file}:${idx + 1}: 行尾注释里混进了整条语句`
        + `（语句被注释掉，运行时会 ReferenceError）：\n    ${line.trim()}`);
    }
  });

  // ③ 渲染期先用后声明（TDZ）——白屏级别，必须先查
  for (const hit of tdzHits(src)) {
    bad += 1;
    console.error(`${file}: ${hit}\n    渲染期立即求值 → TDZ 报错（Cannot access '…'`
      + ` before initialization）。把那段挪到声明之后，或改用已声明的数据源。`);
  }

  // ④ 多余的自闭合收尾：会被当纯文本渲染到页面上
  for (const hit of strayCloseHits(src)) {
    bad += 1;
    console.error(`${file}: ${hit}\n    JSX 会把它当纯文本渲染（页面上凭空多出一行 "/>"），删掉那一行即可。`);
  }

  const used = new Set();
  for (const m of src.matchAll(/<([A-Z][A-Za-z0-9_]*)/g)) used.add(m[1]);
  if (!used.size) continue;

  const known = new Set(BUILTIN);
  for (const m of src.matchAll(/import\s+([A-Za-z0-9_$]+)\s*(?:[,{]|from)/g)) known.add(m[1]);
  for (const m of src.matchAll(/import\s*\*\s*as\s+([A-Za-z0-9_$]+)/g)) known.add(m[1]);
  // 具名导入：兼容「import { a } from」与「import Default, { a } from」两种混合写法
  for (const m of src.matchAll(/import\s+(?:[A-Za-z0-9_$]+\s*,\s*)?\{([^}]*)\}\s*from/g)) {
    for (const part of m[1].split(',')) known.add(part.split(/\s+as\s+/).pop().trim());
  }
  for (const m of src.matchAll(/(?:function|class)\s+([A-Z][A-Za-z0-9_]*)/g)) known.add(m[1]);
  for (const m of src.matchAll(/(?:const|let|var)\s+([A-Z][A-Za-z0-9_]*)\s*=/g)) known.add(m[1]);
  // 解构出来的组件：const { Calendar } = props / antd 之类
  for (const m of src.matchAll(/(?:const|let|var)\s*\{([^}]*)\}\s*=/g)) {
    for (const part of m[1].split(',')) known.add(part.split(':').pop().split('=')[0].trim());
  }

  const missing = [...used].filter((n) => !known.has(n) && !src.includes(`${n}:`));
  if (missing.length) {
    bad += 1;
    console.error(`${file}: 用了未导入/未定义的组件 ${missing.join(', ')}`);
  }
}

if (bad) {
  console.error(`\n${bad} 处问题：构建能过但运行时会报错 / 页面上会多出东西。`);
  process.exit(1);
}
console.log(`JSX 组件引用 + 注释吞语句 + 自闭合收尾检查通过（${files.length} 个文件）`);
