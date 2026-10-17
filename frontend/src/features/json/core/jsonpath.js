/* JSONPath 子集（查询面板的唯一实现）。
 *
 * 支持：根 $、子属性 `.a` / `['a.b']`、数组下标（含负数）、切片 `[1:5:2]`、
 * 通配 `.*` / `[*]`、递归下降 `..key` / `..*`、联合 `[0,2]` / `['a','b']`，
 * 以及过滤 `[?(@.price < 10 && @.tag == "x")]`。
 *
 * 刻意不实现脚本表达式、函数与完整规范：那需要 eval 或一套表达式引擎，
 * 本地工具里不值得为它引入执行任意代码的风险。过滤表达式只做取值与比较，
 * 解析器遇到不认识的语法直接报错。
 */
import { getAtSegments, pathFromSegments, ROOT_PATH } from './path.js';

const MAX_RESULTS = 5000;

function fail(message) {
  throw new Error(message);
}

function nodeKey(node) {
  return pathFromSegments(node.segments);
}

function child(node, key) {
  if (Array.isArray(node.value) && typeof key === 'number') {
    const i = key < 0 ? node.value.length + key : key;
    if (i < 0 || i >= node.value.length) return null;
    return { value: node.value[i], segments: [...node.segments, i] };
  }
  if (node.value && typeof node.value === 'object' && !Array.isArray(node.value)
      && Object.prototype.hasOwnProperty.call(node.value, key)) {
    return { value: node.value[key], segments: [...node.segments, key] };
  }
  return null;
}

function splitTopLevel(raw, sep) {
  const out = [];
  let cur = '';
  let quote = null;
  let depth = 0;
  for (let i = 0; i < raw.length; i += 1) {
    const ch = raw[i];
    if (quote) {
      cur += ch;
      if (ch === '\\') {
        cur += raw[i + 1] ?? '';
        i += 1;
      } else if (ch === quote) {
        quote = null;
      }
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      cur += ch;
      continue;
    }
    if (ch === '(' || ch === '[') depth += 1;
    if (ch === ')' || ch === ']') depth -= 1;
    if (ch === sep && depth === 0) {
      out.push(cur);
      cur = '';
      continue;
    }
    cur += ch;
  }
  if (cur.trim()) out.push(cur);
  return out;
}

function parseQuoted(raw) {
  const s = raw.trim();
  const quote = s[0];
  if ((quote !== '"' && quote !== "'") || s[s.length - 1] !== quote) {
    fail(`引号没有闭合：${s}`);
  }
  const inner = s.slice(1, -1);
  if (quote === '"') {
    try {
      return JSON.parse(`"${inner}"`);
    } catch {
      fail(`字符串转义不合法：${s}`);
    }
  }
  return inner.replace(/\\'/g, "'").replace(/\\\\/g, '\\');
}

function parseBracketItem(raw) {
  const s = raw.trim();
  if (!s) fail('方括号里没有内容');
  if (s[0] === '"' || s[0] === "'") return { type: 'key', key: parseQuoted(s) };
  if (s === '*') return { type: 'wildcard' };
  if (/^-?\d+$/.test(s)) return { type: 'index', index: Number(s) };
  const slice = s.match(/^(-?\d*):(-?\d*)(?::(-?\d*))?$/);
  if (slice) {
    const int = (x, d) => (x === '' || x == null ? d : Number(x));
    const step = int(slice[3], 1);
    if (step === 0) fail('切片的步长不能为 0');
    return { type: 'slice', start: int(slice[1], 0), end: int(slice[2], undefined), step };
  }
  fail(`无法识别的选择器「${s}」`);
  return null;
}

function findMatching(raw, start, open, close) {
  let depth = 0;
  let quote = null;
  for (let i = start; i < raw.length; i += 1) {
    const ch = raw[i];
    if (quote) {
      if (ch === '\\') i += 1;
      else if (ch === quote) quote = null;
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      continue;
    }
    if (ch === open) depth += 1;
    if (ch === close) {
      depth -= 1;
      if (depth === 0) return i;
    }
  }
  return -1;
}

/* ---------- 过滤表达式 ---------- */
class FilterParser {
  constructor(raw) {
    this.s = raw;
    this.i = 0;
  }

  skip() {
    while (this.i < this.s.length && /\s/.test(this.s[this.i])) this.i += 1;
  }

  peek(word) {
    this.skip();
    return this.s.startsWith(word, this.i);
  }

  expect(ch) {
    this.skip();
    if (this.s[this.i] !== ch) fail(`过滤表达式缺少「${ch}」`);
    this.i += 1;
  }

  parse() {
    const ast = this.parseOr();
    this.skip();
    if (this.i < this.s.length) fail(`过滤表达式里有无法识别的内容「${this.s.slice(this.i)}」`);
    return ast;
  }

  parseOr() {
    let left = this.parseAnd();
    while (this.peek('||')) {
      this.i += 2;
      left = { op: '||', left, right: this.parseAnd() };
    }
    return left;
  }

  parseAnd() {
    let left = this.parseCmp();
    while (this.peek('&&')) {
      this.i += 2;
      left = { op: '&&', left, right: this.parseCmp() };
    }
    return left;
  }

  parseCmp() {
    this.skip();
    if (this.s[this.i] === '(') {
      this.i += 1;
      const inner = this.parseOr();
      this.expect(')');
      return inner;
    }
    const left = this.parseOperand();
    this.skip();
    const two = this.s.slice(this.i, this.i + 2);
    const one = this.s[this.i];
    const op = ['==', '!=', '>=', '<='].includes(two) ? two
      : (one === '>' || one === '<' ? one : null);
    if (!op) return { op: 'truthy', value: left };
    this.i += op.length;
    return { op: 'cmp', cmp: op, left, right: this.parseOperand() };
  }

  readPath() {
    const start = this.i;
    let quote = null;
    let depth = 0;
    while (this.i < this.s.length) {
      const ch = this.s[this.i];
      if (quote) {
        if (ch === '\\') this.i += 1;
        else if (ch === quote) quote = null;
        this.i += 1;
        continue;
      }
      if (ch === '"' || ch === "'") {
        quote = ch;
        this.i += 1;
        continue;
      }
      if (ch === '[') depth += 1;
      if (ch === ']') depth -= 1;
      if (depth === 0 && (ch === ')' || ch === '&' || ch === '|'
        || ch === '=' || ch === '!' || ch === '>' || ch === '<'
        || /\s/.test(ch))) break;
      this.i += 1;
    }
    return this.s.slice(start, this.i).trim();
  }

  parseOperand() {
    this.skip();
    const ch = this.s[this.i];
    if (ch === '@' || ch === '$') {
      this.i += 1;
      const tail = this.readPath();
      return { type: 'path', root: ch === '$', path: tail };
    }
    if (ch === '"' || ch === "'") {
      const quote = ch;
      let end = this.i + 1;
      let out = '';
      while (end < this.s.length) {
        const c = this.s[end];
        if (c === '\\') {
          out += this.s[end + 1] ?? '';
          end += 2;
          continue;
        }
        if (c === quote) break;
        out += c;
        end += 1;
      }
      if (this.s[end] !== quote) fail('过滤表达式里的字符串没有闭合');
      this.i = end + 1;
      return { type: 'literal', value: out };
    }
    const rest = this.s.slice(this.i);
    const num = rest.match(/^-?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?/);
    if (num) {
      this.i += num[0].length;
      return { type: 'literal', value: Number(num[0]) };
    }
    const word = rest.match(/^(true|false|null)\b/);
    if (word) {
      this.i += word[0].length;
      return { type: 'literal', value: word[1] === 'true' ? true : word[1] === 'false' ? false : null };
    }
    fail(`过滤表达式里无法识别「${rest.slice(0, 12)}」`);
    return null;
  }
}

function parseFilter(raw) {
  const body = raw.trim();
  if (!body) fail('过滤表达式不能为空');
  return new FilterParser(body).parse();
}

function evalOperand(operand, node, rootValue) {
  if (operand.type === 'literal') return { found: true, value: operand.value };
  const base = operand.root ? rootValue : node.value;
  const path = operand.path ? `$${operand.path}` : ROOT_PATH;
  // 过滤里的路径不会带通配符，复用 path.js 的解析
  let segments;
  try {
    segments = path === '$' ? [] : parseSimpleSegments(path);
  } catch (e) {
    fail(`过滤表达式路径不合法：${e.message}`);
  }
  return getAtSegments(base, segments);
}

function parseSimpleSegments(path) {
  const out = [];
  let i = 1;
  while (i < path.length) {
    if (path[i] === '.') {
      i += 1;
      const start = i;
      while (i < path.length && path[i] !== '.' && path[i] !== '[') i += 1;
      if (start === i) fail('路径里有空属性名');
      out.push(path.slice(start, i));
      continue;
    }
    if (path[i] === '[') {
      const end = findMatching(path, i, '[', ']');
      if (end < 0) fail('路径方括号没有闭合');
      const inner = path.slice(i + 1, end).trim();
      if ((inner[0] === '"' && inner[inner.length - 1] === '"')
        || (inner[0] === "'" && inner[inner.length - 1] === "'")) {
        out.push(parseQuoted(inner));
      } else if (/^-?\d+$/.test(inner)) {
        out.push(Number(inner));
      } else {
        fail(`不支持的过滤路径下标「${inner}」`);
      }
      i = end + 1;
      continue;
    }
    fail(`过滤路径里有无法识别的字符「${path[i]}」`);
  }
  return out;
}

function compare(op, left, right) {
  if (op === '==') return left === right;
  if (op === '!=') return left !== right;
  if (typeof left === 'number' && typeof right === 'number') {
    if (op === '>') return left > right;
    if (op === '>=') return left >= right;
    if (op === '<') return left < right;
    if (op === '<=') return left <= right;
  }
  if (typeof left === 'string' && typeof right === 'string') {
    if (op === '>') return left > right;
    if (op === '>=') return left >= right;
    if (op === '<') return left < right;
    if (op === '<=') return left <= right;
  }
  return false;
}

function evalFilter(ast, node, rootValue) {
  if (ast.op === '&&') return evalFilter(ast.left, node, rootValue) && evalFilter(ast.right, node, rootValue);
  if (ast.op === '||') return evalFilter(ast.left, node, rootValue) || evalFilter(ast.right, node, rootValue);
  if (ast.op === 'truthy') {
    const got = evalOperand(ast.value, node, rootValue);
    return got.found && !!got.value;
  }
  const a = evalOperand(ast.left, node, rootValue);
  const b = evalOperand(ast.right, node, rootValue);
  if (!a.found || !b.found) return false;
  return compare(ast.cmp, a.value, b.value);
}

/* ---------- 路径选择器 ---------- */
function parsePathExpr(raw) {
  const s = String(raw ?? '').trim();
  if (!s.startsWith('$')) fail('路径必须以 $ 开头');
  const steps = [];
  let i = 1;
  const readName = () => {
    const start = i;
    while (i < s.length && s[i] !== '.' && s[i] !== '[') i += 1;
    if (start === i) fail('路径里出现了空的属性名');
    return s.slice(start, i);
  };
  const readBracket = () => {
    const end = findMatching(s, i, '[', ']');
    if (end < 0) fail('路径的方括号没有闭合');
    const inner = s.slice(i + 1, end).trim();
    i = end + 1;
    if (inner.startsWith('?')) {
      if (!inner.startsWith('?(') || !inner.endsWith(')')) {
        fail('过滤选择器要写成 ?(...)');
      }
      return { type: 'filter', filter: parseFilter(inner.slice(2, -1)) };
    }
    const parts = splitTopLevel(inner, ',');
    if (parts.length > 1) {
      return { type: 'union', items: parts.map(parseBracketItem) };
    }
    return parseBracketItem(inner);
  };
  while (i < s.length) {
    if (s[i] === '.' && s[i + 1] === '.') {
      i += 2;
      let selector;
      if (s[i] === '*') {
        selector = { type: 'wildcard' };
        i += 1;
      } else if (s[i] === '[') {
        selector = readBracket();
      } else {
        selector = { type: 'key', key: readName() };
      }
      steps.push({ recursive: true, selector });
      continue;
    }
    if (s[i] === '.') {
      i += 1;
      if (s[i] === '*') {
        steps.push({ recursive: false, selector: { type: 'wildcard' } });
        i += 1;
      } else {
        steps.push({ recursive: false, selector: { type: 'key', key: readName() } });
      }
      continue;
    }
    if (s[i] === '[') {
      steps.push({ recursive: false, selector: readBracket() });
      continue;
    }
    fail(`路径里有无法识别的字符「${s[i]}」`);
  }
  return steps;
}

function descendants(node) {
  const out = [node];
  const stack = [node];
  while (stack.length) {
    const cur = stack.pop();
    if (Array.isArray(cur.value)) {
      for (let i = 0; i < cur.value.length; i += 1) {
        const childNode = { value: cur.value[i], segments: [...cur.segments, i] };
        out.push(childNode);
        stack.push(childNode);
      }
    } else if (cur.value && typeof cur.value === 'object') {
      for (const key of Object.keys(cur.value)) {
        const childNode = { value: cur.value[key], segments: [...cur.segments, key] };
        out.push(childNode);
        stack.push(childNode);
      }
    }
  }
  return out;
}

function selectOne(node, selector, rootValue) {
  if (selector.type === 'key') {
    return child(node, selector.key) ? [child(node, selector.key)] : [];
  }
  if (selector.type === 'index') {
    return child(node, selector.index) ? [child(node, selector.index)] : [];
  }
  if (selector.type === 'wildcard') {
    if (Array.isArray(node.value)) {
      return node.value.map((value, i) => ({ value, segments: [...node.segments, i] }));
    }
    if (node.value && typeof node.value === 'object') {
      return Object.keys(node.value).map((key) => ({
        value: node.value[key], segments: [...node.segments, key],
      }));
    }
    return [];
  }
  if (selector.type === 'slice') {
    if (!Array.isArray(node.value)) return [];
    const n = node.value.length;
    const step = selector.step;
    const norm = (x, d) => (x == null ? d : x < 0 ? Math.max(0, n + x) : Math.min(n, x));
    const start = norm(selector.start, step > 0 ? 0 : n - 1);
    const end = norm(selector.end, step > 0 ? n : -1);
    const out = [];
    if (step > 0) {
      for (let i = start; i < end; i += step) {
        out.push({ value: node.value[i], segments: [...node.segments, i] });
      }
    } else {
      for (let i = start; i > end; i += step) {
        out.push({ value: node.value[i], segments: [...node.segments, i] });
      }
    }
    return out;
  }
  if (selector.type === 'union') {
    const out = [];
    for (const item of selector.items) out.push(...selectOne(node, item, rootValue));
    return out;
  }
  if (selector.type === 'filter') {
    if (!Array.isArray(node.value)) return [];
    return node.value
      .map((value, i) => ({ value, segments: [...node.segments, i] }))
      .filter((childNode) => evalFilter(selector.filter, childNode, rootValue));
  }
  return [];
}

function dedupe(nodes, limit) {
  const seen = new Set();
  const out = [];
  let truncated = false;
  for (const node of nodes) {
    const key = nodeKey(node);
    if (seen.has(key)) continue;
    seen.add(key);
    if (out.length >= limit) {
      truncated = true;
      break;
    }
    out.push(node);
  }
  return { nodes: out, truncated };
}

/**
 * 返回 {ok, results:[{path,value}], error, truncated}。
 * 出错不抛异常，调用方直接把 error 显示在查询面板里。
 */
export function queryJsonPath(root, expression) {
  let steps;
  try {
    steps = parsePathExpr(expression);
  } catch (e) {
    return { ok: false, results: [], error: e.message, truncated: false };
  }
  let current = [{ value: root, segments: [] }];
  let truncated = false;
  try {
    for (const step of steps) {
      const next = [];
      const bases = step.recursive ? current.flatMap(descendants) : current;
      for (const node of bases) next.push(...selectOne(node, step.selector, root));
      const got = dedupe(next, MAX_RESULTS);
      current = got.nodes;
      truncated = truncated || got.truncated;
      if (!current.length) break;
    }
  } catch (e) {
    return { ok: false, results: [], error: e.message, truncated };
  }
  return {
    ok: true,
    results: current.map((n) => ({ path: nodeKey(n), value: n.value })),
    error: null,
    truncated,
  };
}

export const JSONPATH_HELP = [
  { expr: '$.data.items[0].name', text: '按属性取单个值' },
  { expr: '$.items[*].id', text: '取数组里每一项的 id' },
  { expr: '$..price', text: '递归找所有 price' },
  { expr: '$.rows[1:5]', text: '数组切片（含头不含尾）' },
  { expr: "$.rows[?(@.status == 'ok')]", text: '按字段过滤' },
  { expr: '$.rows[?(@.score >= 60 && @.tag != "x")]', text: '多条件过滤' },
];
