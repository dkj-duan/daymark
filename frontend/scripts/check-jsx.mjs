/* 检查两类「构建能过、运行时才炸」的问题：
 * 1) JSX 里用了没导入/没定义的组件 → ReferenceError；
 * 2) 整条语句被行尾注释吞掉（改代码时误删换行，声明掉进注释里）——
 *    同样运行时 ReferenceError（如 skipWizard is not defined）。
 * Vite 两种都不报，应用又没有 Error Boundary：一抛错整棵树卸载、用户看到白屏。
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
  console.error(`\n${bad} 处问题：构建能过但运行时会 ReferenceError。`);
  process.exit(1);
}
console.log(`JSX 组件引用 + 注释吞语句检查通过（${files.length} 个文件）`);
