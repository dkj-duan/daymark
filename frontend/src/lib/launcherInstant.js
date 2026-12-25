/* 启动器即时本地计算工具（纯前端零延迟：计算器 / 时间戳 / 色值 / 快捷前缀）
   不写 JSX，不依赖 eval/Function，安全递归下降求值。 */

function tokenizeMath(expr) {
  const s = String(expr || '')
    .replace(/×/g, '*')
    .replace(/÷/g, '/')
    .replace(/（/g, '(')
    .replace(/）/g, ')')
    .replace(/，/g, '')
    .replace(/\*\*/g, '^')
    .trim();
  const tokens = [];
  let i = 0;
  while (i < s.length) {
    const ch = s[i];
    if (/\s/.test(ch)) { i += 1; continue; }
    if (/[0-9.]/.test(ch)) {
      let j = i;
      let dots = 0;
      while (j < s.length && /[0-9.]/.test(s[j])) {
        if (s[j] === '.') dots += 1;
        j += 1;
      }
      if (dots > 1) return null;
      const num = Number(s.slice(i, j));
      if (!Number.isFinite(num)) return null;
      tokens.push({ t: 'num', v: num });
      i = j;
      continue;
    }
    if ('+-*/^()%'.includes(ch)) {
      tokens.push({ t: ch, v: ch });
      i += 1;
      continue;
    }
    return null;
  }
  return tokens.length ? tokens : null;
}

function evalMathExpr(raw) {
  const cleaned = String(raw || '').trim().replace(/^=\s*/, '');
  if (!cleaned || cleaned.length > 120) return null;
  // 必须至少含有一个运算符，避免把纯数字（如端口号 8080）当成计算式
  if (!/[+\-*/^%×÷()]/.test(cleaned)) return null;
  if (!/\d/.test(cleaned)) return null;
  // 排除类似日期 2026-12-25 或版本号 2.4.3
  if (/^\d{4}-\d{1,2}(-\d{1,2})?$/.test(cleaned)) return null;
  const tokens = tokenizeMath(cleaned);
  if (!tokens) return null;
  let pos = 0;
  const peek = () => tokens[pos];
  const consume = () => tokens[pos++];

  function parseAdd() {
    let left = parseMul();
    if (left === null) return null;
    while (peek() && (peek().t === '+' || peek().t === '-')) {
      const op = consume().t;
      const right = parseMul();
      if (right === null) return null;
      left = op === '+' ? left + right : left - right;
    }
    return left;
  }

  function parseMul() {
    let left = parsePow();
    if (left === null) return null;
    while (peek() && (peek().t === '*' || peek().t === '/')) {
      const op = consume().t;
      const right = parsePow();
      if (right === null) return null;
      if (op === '/' && right === 0) return null;
      left = op === '*' ? left * right : left / right;
    }
    return left;
  }

  function parsePow() {
    let base = parseUnary();
    if (base === null) return null;
    if (peek() && peek().t === '^') {
      consume();
      const exp = parsePow();
      if (exp === null) return null;
      base = Math.pow(base, exp);
    }
    return base;
  }

  function parseUnary() {
    if (peek() && (peek().t === '+' || peek().t === '-')) {
      const op = consume().t;
      const val = parseUnary();
      if (val === null) return null;
      return op === '-' ? -val : val;
    }
    let val = parsePrimary();
    if (val === null) return null;
    while (peek() && peek().t === '%') {
      consume();
      val /= 100;
    }
    return val;
  }

  function parsePrimary() {
    const tk = peek();
    if (!tk) return null;
    if (tk.t === 'num') { consume(); return tk.v; }
    if (tk.t === '(') {
      consume();
      const inner = parseAdd();
      if (inner === null || !peek() || peek().t !== ')') return null;
      consume();
      return inner;
    }
    return null;
  }

  const res = parseAdd();
  if (res === null || pos !== tokens.length || !Number.isFinite(res)) return null;
  // 去掉浮点尾差（如 0.1 + 0.2 = 0.30000000000000004）
  const rounded = Math.abs(res) < 1e15 ? Number(res.toPrecision(12)) : res;
  const formatted = Number.isInteger(rounded)
    ? String(rounded)
    : String(rounded).replace(/(\.\d*?[1-9])0+$/, '$1');
  const localeStr = Math.abs(rounded) >= 1000 && Math.abs(rounded) < 1e15
    ? rounded.toLocaleString('zh-CN', { maximumFractionDigits: 8 })
    : '';
  return {
    id: 'instant-calc',
    kind: 'instant-copy',
    instantType: 'calc',
    title: formatted,
    sub: localeStr && localeStr !== formatted
      ? `${cleaned} = ${localeStr} · 回车复制结果`
      : `${cleaned} · 回车复制计算结果`,
    copyText: formatted,
    badge: '计算',
  };
}

function pad2(n) { return String(n).padStart(2, '0'); }

function formatDateLocal(d) {
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} `
    + `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`;
}

function relativeTimeLabel(ms) {
  const diffSec = Math.round((ms - Date.now()) / 1000);
  const abs = Math.abs(diffSec);
  if (abs < 60) return '刚刚';
  const suffix = diffSec > 0 ? '后' : '前';
  if (abs < 3600) return `${Math.round(abs / 60)} 分钟${suffix}`;
  if (abs < 86400) return `${Math.round(abs / 3600)} 小时${suffix}`;
  const days = Math.round(abs / 86400);
  if (days < 365) return `${days} 天${suffix}`;
  return `${(days / 365).toFixed(1)} 年${suffix}`;
}

function evalTimestamp(raw) {
  const s = String(raw || '').trim();
  if (!s) return null;
  if (/^(now|时间戳|当前时间|timestamp)$/i.test(s)) {
    const now = new Date();
    const sec = Math.floor(now.getTime() / 1000);
    return {
      id: 'instant-now',
      kind: 'instant-copy',
      instantType: 'time',
      title: String(sec),
      sub: `${formatDateLocal(now)} · 毫秒 ${now.getTime()} · 回车复制秒级时间戳`,
      copyText: String(sec),
      badge: '时间戳',
    };
  }
  if (/^\d{10}$/.test(s) || /^\d{13}$/.test(s)) {
    const ms = s.length === 10 ? Number(s) * 1000 : Number(s);
    const d = new Date(ms);
    if (Number.isNaN(d.getTime()) || d.getFullYear() < 1970 || d.getFullYear() > 2200) return null;
    const text = formatDateLocal(d);
    return {
      id: 'instant-ts',
      kind: 'instant-copy',
      instantType: 'time',
      title: text,
      sub: `${s.length === 10 ? '秒级' : '毫秒级'}时间戳 · ${relativeTimeLabel(ms)} · 回车复制`,
      copyText: text,
      badge: '时间',
    };
  }
  return null;
}

function evalColor(raw) {
  const s = String(raw || '').trim();
  let r; let g; let b; let hex;
  const mHex = s.match(/^#([0-9a-f]{3}|[0-9a-f]{6})$/i);
  if (mHex) {
    let h = mHex[1];
    if (h.length === 3) h = h.split('').map((c) => c + c).join('');
    r = parseInt(h.slice(0, 2), 16);
    g = parseInt(h.slice(2, 4), 16);
    b = parseInt(h.slice(4, 6), 16);
    hex = `#${h.toUpperCase()}`;
    const rgb = `rgb(${r}, ${g}, ${b})`;
    return {
      id: 'instant-color',
      kind: 'instant-copy',
      instantType: 'color',
      swatch: hex,
      title: `${hex}  ·  ${rgb}`,
      sub: '颜色预览 · 回车复制 RGB 值',
      copyText: rgb,
      badge: '色值',
    };
  }
  const mRgb = s.match(/^rgba?\(\s*(\d{1,3})\s*[,\s]\s*(\d{1,3})\s*[,\s]\s*(\d{1,3})(?:\s*[,/]\s*[\d.]+%?)?\s*\)$/i);
  if (mRgb) {
    r = Number(mRgb[1]); g = Number(mRgb[2]); b = Number(mRgb[3]);
    if (r > 255 || g > 255 || b > 255) return null;
    const toHex = (n) => n.toString(16).padStart(2, '0').toUpperCase();
    hex = `#${toHex(r)}${toHex(g)}${toHex(b)}`;
    return {
      id: 'instant-color',
      kind: 'instant-copy',
      instantType: 'color',
      swatch: hex,
      title: `${hex}  ·  rgb(${r}, ${g}, ${b})`,
      sub: '颜色预览 · 回车复制 HEX 值',
      copyText: hex,
      badge: '色值',
    };
  }
  return null;
}

/** 解析快捷前缀：
 *  `> 内容` 或 `/note 内容` → 速记日报
 *  `t 内容` 或 `/todo 内容` → 新建待办
 *  `i 内容` 或 `/inbox 内容` → 存入收件箱
 */
export function parsePrefixAction(raw) {
  const s = String(raw || '').trim();
  if (!s) return null;
  let m = s.match(/^(?:>|\/note\s+|\/daily\s+)\s*(.+)$/i);
  if (m && m[1].trim()) {
    const text = m[1].trim();
    return {
      id: 'prefix-quick',
      kind: 'quick-save',
      title: `速记：${text.slice(0, 44)}${text.length > 44 ? '…' : ''}`,
      sub: '快捷前缀 · 直接保存为今日工作记录',
      text,
      href: '',
    };
  }
  m = s.match(/^(?:t\s+|\/todo\s+)(.+)$/i);
  if (m && m[1].trim()) {
    const text = m[1].trim();
    return {
      id: 'prefix-todo',
      kind: 'todo-add',
      title: `新建待办：${text.slice(0, 44)}${text.length > 44 ? '…' : ''}`,
      sub: '快捷前缀 · 截止今天/明天 18:00 并提前 2 小时提醒',
      text,
      href: '',
    };
  }
  m = s.match(/^(?:i\s+|\/inbox\s+)(.+)$/i);
  if (m && m[1].trim()) {
    const text = m[1].trim();
    return {
      id: 'prefix-inbox',
      kind: 'inbox-capture',
      title: `稍后整理：${text.slice(0, 44)}${text.length > 44 ? '…' : ''}`,
      sub: '快捷前缀 · 直接存入统一收件箱',
      text,
      href: '',
    };
  }
  return null;
}

/** 汇总所有即时卡片（最多返回 2 条，0ms 响应） */
export function buildInstantItems(raw) {
  const s = String(raw || '').trim();
  if (!s) return [];
  const out = [];
  const prefix = parsePrefixAction(s);
  if (prefix) out.push(prefix);
  const color = evalColor(s);
  if (color) out.push(color);
  const ts = evalTimestamp(s);
  if (ts) out.push(ts);
  const calc = evalMathExpr(s);
  if (calc) out.push(calc);
  return out;
}

/** 空查询时的页面归类，方便顶部胶囊快筛 */
const DAILY_HREFS = new Set([
  '#/', '#/inbox', '#/records', '#/reports', '#/todo', '#/notes', '#/clipboard', '#/memory',
]);
const WORK_HREFS = new Set([
  '#/git', '#/trending', '#/auto', '#/media-tasks', '#/ssh', '#/sites', '#/ports', '#/proxy',
]);

export function browseBucketOf(item) {
  if (!item) return 'other';
  if (item.kind === 'app' || (item.sub && item.sub.includes('最近使用'))) return 'recent';
  const href = String(item.href || '').split('?')[0];
  if (DAILY_HREFS.has(href) || item.kind === 'todo-new' || item.kind === 'form') return 'daily';
  if (WORK_HREFS.has(href)) return 'work';
  if (href === '#/settings' || href === '#/about' || href === '#/changelog' || item.kind === 'app-rescan') {
    return 'system';
  }
  return 'tools';
}

export function searchGroupOf(item) {
  if (!item) return 'other';
  const k = item.kind;
  if (k === 'instant-copy' || k === 'content-open') return 'instant';
  if (k === 'page' || k === 'todo-new' || k === 'form' || k === 'app-rescan') return 'page';
  if (k === 'app') return 'app';
  if (k === 'auto-run') return 'auto';
  if (k === 'quick-save' || k === 'todo-add' || k === 'inbox-capture') return 'capture';
  return 'data';
}
