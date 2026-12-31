/* 设计系统静态审计脚本（对照根目录 DESIGN.md）：
 * - 硬错误（exit 1）：transition: all、UI 裸 ease-in、scale(0)、未定义语义 Token
 * - 提醒（warnings，不阻断）：非标准圆角值、裸写中性色 hex、过小可读字号 (<10px)
 * 运行：cd frontend && npm run audit:design
 */
import fs from 'fs';
import path from 'path';

const STYLES_DIR = path.resolve('src/styles');

/* 运行时由 JS 内联 style 注入的变量，允许不在 CSS 文件里显式声明 */
const RUNTIME_VARS = new Set([
  '--d', '--i', '--r', '--row-i', '--card-i', '--bar-i', '--m-i', '--stagger-i',
  '--seg-i', '--seg-n', '--trd-tab-i', '--hue', '--tone', '--depth', '--cols',
  '--yaw', '--pitch', '--shade', '--shine', '--clearance', '--dice-half',
  '--cmd-r', '--json-split', '--notes-rail-w', '--chart-len', '--beat-delay',
  '--eyt-size', '--sh-first', '--sh-second', '--note',
]);

/* DESIGN.md 规定的标准圆角阶梯（含 0/50% 以外的 px 值） */
const ALLOWED_RADII = new Set(['0px', '2px', '3px', '4px', '6px', '8px', '10px', '12px', '14px', '16px', '18px', '99px', '999px']);

/* 常见中性色 hex（排除主题定义、纯白前景文字与带 ds-ignore 标记的特殊表面） */
const NEUTRAL_HEX_RE = /(?:background(?:-color)?|border-color|color)\s*:\s*#(?:fff|ffffff|000|000000|f8fafc|f9fafb|f3f4f6|f1f5f9|e5e7eb|e2e8f0|d1d5db|cbd5e1|94a3b8|64748b|475569|334155|1e293b|0f172a|111827|1f2937|374151|4b5563|6b7280|9ca3af|333|666|999|eee|ddd|ccc|aaa|bbb)\b/i;
const WHITE_TEXT_RE = /\bcolor\s*:\s*#fff(?:fff)?(?:\s*!important)?\s*[;}]/i;
const SPECIAL_SURFACE_FILES = new Set(['pin.css', 'qr.css']);

function readCssFiles() {
  return fs.readdirSync(STYLES_DIR)
    .filter((name) => name.endsWith('.css'))
    .sort()
    .map((name) => ({ name, content: fs.readFileSync(path.join(STYLES_DIR, name), 'utf8') }));
}

function collectDefinedVars(files) {
  const defined = new Set();
  for (const { content } of files) {
    for (const m of content.matchAll(/(?<![\w-])(--[a-zA-Z0-9-]+)\s*:/g)) {
      defined.add(m[1]);
    }
  }
  return defined;
}

const files = readCssFiles();
const defined = collectDefinedVars(files);

const errors = [];
const radiusWarn = new Map();
const hexWarn = new Map();
const tinyFontWarn = [];

for (const { name, content } of files) {
  const lines = content.split(/\r?\n/);
  let inRootBlock = false;

  for (let idx = 0; idx < lines.length; idx += 1) {
    const raw = lines[idx];
    const line = raw.replace(/\/\*.*?\*\//g, '');
    const ln = idx + 1;

    if (/^\s*(:root|html\[data-theme)/i.test(line)) inRootBlock = true;
    if (inRootBlock && line.includes('}') && !line.includes('{')) inRootBlock = false;

    if (/transition\s*:\s*all\b/i.test(line)) {
      errors.push(`[transition:all] ${name}:${ln} — ${raw.trim()}`);
    }
    if (/\bease-in\b(?!-out)/i.test(line)) {
      errors.push(`[ease-in] ${name}:${ln} — ${raw.trim()}`);
    }
    if (/scale\(\s*0\s*\)/i.test(line)) {
      errors.push(`[scale(0)] ${name}:${ln} — ${raw.trim()}`);
    }

    for (const m of line.matchAll(/var\(\s*(--[a-zA-Z0-9-]+)/g)) {
      const v = m[1];
      if (!defined.has(v) && !RUNTIME_VARS.has(v)) {
        errors.push(`[undefined-var] ${name}:${ln} — ${v}`);
      }
    }

    for (const m of line.matchAll(/border-radius\s*:\s*(\d+px)/gi)) {
      const val = m[1].toLowerCase();
      if (!ALLOWED_RADII.has(val)) {
        radiusWarn.set(val, (radiusWarn.get(val) || 0) + 1);
      }
    }

    if (!inRootBlock && !SPECIAL_SURFACE_FILES.has(name) && !/ds-ignore/i.test(raw)
        && NEUTRAL_HEX_RE.test(line) && !WHITE_TEXT_RE.test(line)) {
      hexWarn.set(name, (hexWarn.get(name) || 0) + 1);
    }

    const fm = line.match(/font-size\s*:\s*(\d+(?:\.\d+)?)\s*px/i);
    if (fm && Number(fm[1]) < 10) {
      tinyFontWarn.push(`${name}:${ln} (${fm[1]}px)`);
    }
  }
}

console.log(`设计规范审计完成（扫描 ${files.length} 个 CSS 文件）`);
console.log(`- 硬错误: ${errors.length}`);
if (errors.length) {
  errors.slice(0, 30).forEach((e) => console.log(`  ✗ ${e}`));
}

const radiusTotal = [...radiusWarn.values()].reduce((a, b) => a + b, 0);
console.log(`- [提醒] 非标准圆角 (DESIGN.md 外): ${radiusTotal} 处`);
if (radiusWarn.size) {
  const list = [...radiusWarn.entries()].sort((a, b) => b[1] - a[1]).map(([k, v]) => `${k}(${v})`).join(', ');
  console.log(`  ${list}`);
}

const hexTotal = [...hexWarn.values()].reduce((a, b) => a + b, 0);
console.log(`- [提醒] 非令牌中性色 hex (含特殊表面如 QR/Excel/终端，按需忽略): ${hexTotal} 处`);
if (hexWarn.size) {
  const top = [...hexWarn.entries()].sort((a, b) => b[1] - a[1]).slice(0, 8).map(([k, v]) => `${k}(${v})`).join(', ');
  console.log(`  Top: ${top}`);
}

console.log(`- [提醒] 小于 10px 字号: ${tinyFontWarn.length} 处`);
if (tinyFontWarn.length) {
  console.log(`  ${tinyFontWarn.slice(0, 10).join(', ')}${tinyFontWarn.length > 10 ? ' …' : ''}`);
}

if (errors.length > 0) {
  process.exit(1);
}
