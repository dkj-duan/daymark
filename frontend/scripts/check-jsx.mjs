/* 检查 JSX 里用到却没导入/没定义的组件。
 *
 * Vite 不会报这类错（未导入的标识符被当成全局变量），但运行时是
 * ReferenceError，而且应用没有 Error Boundary —— 一个页面抛错整棵树卸载，
 * 用户看到的是"整个应用白屏"。构建后跑一次：npm run check
 */
import fs from 'fs';
import path from 'path';

const root = 'src';
const BUILTIN = new Set(['Fragment', 'React']);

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
  console.error(`\n${bad} 个文件存在漏导入，构建能过但运行时会 ReferenceError。`);
  process.exit(1);
}
console.log(`JSX 组件引用检查通过（${files.length} 个文件）`);
