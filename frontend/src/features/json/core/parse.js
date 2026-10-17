/* JSON / JSONL 解析与文本工具。
 *
 * 为什么不用 JSON.parse：它拿不到重复键（后值静默覆盖前值）、不安全整数
 * （超过 2^53 静默丢精度）、精确错误位置，也不认识 JSONC 的注释与尾逗号。
 * 这里的手写解析器在解析的同时收集这三类元信息，错误一律带行列号。
 *
 * 递归深度上限 512：再深的值即使能解析，树视图/字符串化也容易把栈打穿；
 * 明确报错比页面白屏好。解析器只认 JSON 语法（宽松模式额外允许注释与
 * 尾逗号，不认单引号——那会把一半非法配置悄悄放进来）。
 */
import { pathFromSegments } from './path.js';

const MAX_DEPTH = 512;
const NUMBER_RE = /-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?/y;
const DUP_LIMIT = 100;
const BIGINT_LIMIT = 100;

export class ParseFailure extends Error {
  constructor(message, index, line, column) {
    super(message);
    this.name = 'ParseFailure';
    this.index = index;
    this.line = line;
    this.column = column;
  }
}

export function emptyStats() {
  return {
    nodes: 0, objects: 0, arrays: 0, strings: 0, numbers: 0,
    booleans: 0, nulls: 0, keys: 0, maxDepth: 0, maxArray: 0, maxObject: 0,
  };
}

export function mergeStats(a, b) {
  const out = { ...a };
  for (const k of Object.keys(b)) out[k] = (out[k] || 0) + b[k];
  return out;
}

function linePosition(text, index) {
  let line = 1;
  let start = 0;
  const upto = Math.min(Math.max(0, index), text.length);
  for (let i = 0; i < upto; i += 1) {
    if (text.charCodeAt(i) === 10) {
      line += 1;
      start = i + 1;
    }
  }
  return { line, column: upto - start + 1 };
}

function lineTextAt(text, line) {
  const lines = text.split(/\r?\n/);
  const raw = lines[line - 1] || '';
  const trimmed = raw.replace(/\t/g, ' ').trimEnd();
  return trimmed.length > 180 ? `${trimmed.slice(0, 180)}…` : trimmed;
}

function toError(err, text) {
  if (err instanceof ParseFailure) {
    return {
      message: err.message,
      line: err.line,
      column: err.column,
      index: err.index,
      lineText: lineTextAt(text, err.line),
    };
  }
  const pos = linePosition(text, 0);
  return {
    message: err?.message || '解析失败',
    line: pos.line,
    column: pos.column,
    index: 0,
    lineText: lineTextAt(text, pos.line),
  };
}

export function stripBom(text) {
  return String(text ?? '').replace(/^\uFEFF/, '');
}

function lineCountOf(text) {
  let n = 1;
  for (let i = 0; i < text.length; i += 1) {
    if (text.charCodeAt(i) === 10) n += 1;
  }
  return n;
}

function isWs(code) {
  return code === 32 || code === 9 || code === 10 || code === 13;
}

class Parser {
  constructor(text, options = {}) {
    this.text = text;
    this.n = text.length;
    this.i = 0;
    this.line = 1;
    this.lineStart = 0;
    this.lenient = !!options.lenient;
    this.stats = emptyStats();
    this.duplicates = [];
    this.bigInts = [];
    this.path = [];
    this.sawComment = false;
  }

  fail(message) {
    throw new ParseFailure(message, this.i, this.line, this.i - this.lineStart + 1);
  }

  advance(count = 1) {
    const end = Math.min(this.n, this.i + count);
    while (this.i < end) {
      if (this.text.charCodeAt(this.i) === 10) {
        this.line += 1;
        this.lineStart = this.i + 1;
      }
      this.i += 1;
    }
  }

  currentPath() {
    return pathFromSegments(this.path);
  }

  skipSpace() {
    while (this.i < this.n) {
      const c = this.text.charCodeAt(this.i);
      if (isWs(c)) {
        this.advance();
        continue;
      }
      if (!this.lenient || c !== 47) break;
      const d = this.text.charCodeAt(this.i + 1);
      if (d === 47) {
        this.sawComment = true;
        this.advance(2);
        while (this.i < this.n && this.text.charCodeAt(this.i) !== 10) this.advance();
        continue;
      }
      if (d === 42) {
        this.sawComment = true;
        this.advance(2);
        let closed = false;
        while (this.i < this.n) {
          if (this.text.charCodeAt(this.i) === 42 && this.text.charCodeAt(this.i + 1) === 47) {
            this.advance(2);
            closed = true;
            break;
          }
          this.advance();
        }
        if (!closed) this.fail('块注释没有闭合');
        continue;
      }
      break;
    }
  }

  markValue(depth) {
    this.stats.nodes += 1;
    if (depth > this.stats.maxDepth) this.stats.maxDepth = depth;
    if (depth > MAX_DEPTH) this.fail(`嵌套超过 ${MAX_DEPTH} 层，无法安全处理`);
  }

  parseValue(depth) {
    this.skipSpace();
    if (this.i >= this.n) this.fail('这里还需要一个值');
    const c = this.text.charCodeAt(this.i);
    if (c === 123) return this.parseObject(depth);
    if (c === 91) return this.parseArray(depth);
    if (c === 34) return this.parseStringValue(depth);
    if (c === 116) return this.parseLiteral('true', true, depth);
    if (c === 102) return this.parseLiteral('false', false, depth);
    if (c === 110) return this.parseLiteral('null', null, depth);
    if (c === 45 || (c >= 48 && c <= 57)) return this.parseNumber(depth);
    this.fail(`无法识别的字符「${this.text[this.i]}」`);
    return undefined;
  }

  parseLiteral(word, value, depth) {
    if (!this.text.startsWith(word, this.i)) this.fail(`这里应该是 ${word}`);
    this.markValue(depth);
    if (value === null) this.stats.nulls += 1;
    else this.stats.booleans += 1;
    this.advance(word.length);
    return value;
  }

  parseString() {
    if (this.text.charCodeAt(this.i) !== 34) this.fail('字符串必须用双引号');
    this.advance();
    let out = '';
    let runStart = this.i;
    while (this.i < this.n) {
      const c = this.text.charCodeAt(this.i);
      if (c === 34) {
        out += this.text.slice(runStart, this.i);
        this.advance();
        return out;
      }
      if (c === 92) {
        out += this.text.slice(runStart, this.i);
        this.advance();
        if (this.i >= this.n) this.fail('字符串在转义符后结束');
        const esc = this.text[this.i];
        this.advance();
        if (esc === 'u') {
          const hex = this.text.slice(this.i, this.i + 4);
          if (!/^[0-9a-fA-F]{4}$/.test(hex)) this.fail('\\u 后面必须是 4 位十六进制');
          out += String.fromCharCode(parseInt(hex, 16));
          this.advance(4);
        } else {
          const map = { '"': '"', '\\': '\\', '/': '/', b: '\b', f: '\f', n: '\n', r: '\r', t: '\t' };
          if (map[esc] == null) this.fail(`无效的转义「\\${esc}」`);
          out += map[esc];
        }
        runStart = this.i;
        continue;
      }
      if (c < 32) this.fail('字符串里不能直接出现换行或控制字符');
      this.advance();
    }
    this.fail('字符串没有闭合');
    return out;
  }

  parseStringValue(depth) {
    this.markValue(depth);
    this.stats.strings += 1;
    return this.parseString();
  }

  parseNumber(depth) {
    this.markValue(depth);
    this.stats.numbers += 1;
    const start = this.i;
    NUMBER_RE.lastIndex = start;
    const match = NUMBER_RE.exec(this.text);
    if (!match) this.fail('数字格式不正确');
    const raw = match[0];
    const next = this.text.charCodeAt(start + raw.length);
    if (Number.isFinite(next) && !isWs(next) && next !== 44 && next !== 93 && next !== 125 && next !== 47) {
      this.i = start + raw.length;
      this.fail('数字后面存在多余字符');
    }
    this.advance(raw.length);
    const num = Number(raw);
    if (!Number.isFinite(num)) this.fail('数字超出可表示范围');
    if (/^-?\d+$/.test(raw) && !Number.isSafeInteger(num)) {
      if (this.bigInts.length < BIGINT_LIMIT) {
        this.bigInts.push({ path: this.currentPath(), raw, reason: 'precision' });
      }
    }
    return num;
  }

  parseObject(depth) {
    this.markValue(depth);
    this.stats.objects += 1;
    this.advance();
    const out = {};
    const seen = new Set();
    this.skipSpace();
    if (this.text.charCodeAt(this.i) === 125) {
      this.advance();
      return out;
    }
    while (true) {
      this.skipSpace();
      if (this.text.charCodeAt(this.i) !== 34) this.fail('对象的键必须是双引号字符串');
      const key = this.parseString();
      if (seen.has(key)) {
        if (this.duplicates.length < DUP_LIMIT) {
          this.duplicates.push({ path: pathFromSegments([...this.path, key]), key });
        }
      }
      seen.add(key);
      this.skipSpace();
      if (this.text.charCodeAt(this.i) !== 58) this.fail('对象键后面缺少冒号');
      this.advance();
      this.path.push(key);
      out[key] = this.parseValue(depth + 1);
      this.path.pop();
      this.stats.keys += 1;
      this.skipSpace();
      const c = this.text.charCodeAt(this.i);
      if (c === 44) {
        this.advance();
        this.skipSpace();
        if (this.text.charCodeAt(this.i) === 125) {
          if (!this.lenient) this.fail('对象末尾多了逗号（宽松模式可接受尾逗号）');
          this.advance();
          break;
        }
        continue;
      }
      if (c === 125) {
        this.advance();
        break;
      }
      this.fail('对象里缺少逗号或右花括号');
    }
    if (seen.size > this.stats.maxObject) this.stats.maxObject = seen.size;
    return out;
  }

  parseArray(depth) {
    this.markValue(depth);
    this.stats.arrays += 1;
    this.advance();
    const out = [];
    this.skipSpace();
    if (this.text.charCodeAt(this.i) === 93) {
      this.advance();
      return out;
    }
    while (true) {
      this.path.push(out.length);
      out.push(this.parseValue(depth + 1));
      this.path.pop();
      this.skipSpace();
      const c = this.text.charCodeAt(this.i);
      if (c === 44) {
        this.advance();
        this.skipSpace();
        if (this.text.charCodeAt(this.i) === 93) {
          if (!this.lenient) this.fail('数组末尾多了逗号（宽松模式可接受尾逗号）');
          this.advance();
          break;
        }
        continue;
      }
      if (c === 93) {
        this.advance();
        break;
      }
      this.fail('数组里缺少逗号或右方括号');
    }
    if (out.length > this.stats.maxArray) this.stats.maxArray = out.length;
    return out;
  }

  parseRoot() {
    this.skipSpace();
    if (this.i >= this.n) this.fail('内容为空');
    const value = this.parseValue(0);
    this.skipSpace();
    if (this.i < this.n) this.fail('JSON 结束后还有多余内容');
    return value;
  }
}

function baseResult(text, extra = {}) {
  return {
    ok: true,
    mode: 'json',
    data: undefined,
    error: null,
    stats: emptyStats(),
    duplicates: [],
    bigInts: [],
    jsonl: null,
    length: text.length,
    lines: lineCountOf(text),
    lenient: false,
    ...extra,
  };
}

function parseWhole(text, options) {
  const parser = new Parser(text, options);
  try {
    const data = parser.parseRoot();
    return baseResult(text, {
      data,
      stats: parser.stats,
      duplicates: parser.duplicates,
      bigInts: parser.bigInts,
      lenient: parser.lenient,
    });
  } catch (err) {
    return baseResult(text, {
      ok: false,
      error: toError(err, text),
      stats: parser.stats,
      duplicates: parser.duplicates,
      bigInts: parser.bigInts,
      lenient: parser.lenient,
    });
  }
}

function looksLikeJsonl(lines, options) {
  const nonEmpty = lines.filter((x) => x.text.trim());
  if (nonEmpty.length < 2) return false;
  const first = nonEmpty[0].text.trim();
  if (!/^[\[{"\-0-9tfn]/.test(first)) return false;
  const probe = new Parser(nonEmpty[0].text, options);
  try {
    probe.parseRoot();
    return true;
  } catch {
    return false;
  }
}

function parseJsonl(text, options, wholeError) {
  const lines = text.split(/\r?\n/);
  const items = [];
  const errors = [];
  const duplicates = [];
  const bigInts = [];
  let stats = emptyStats();
  let total = 0;
  for (let idx = 0; idx < lines.length; idx += 1) {
    const lineNo = idx + 1;
    const raw = lines[idx];
    const trimmed = raw.trim();
    if (!trimmed) continue;
    if (options.lenient && trimmed.startsWith('//')) continue;
    total += 1;
    const parser = new Parser(raw, options);
    try {
      const value = parser.parseRoot();
      items.push({ line: lineNo, value });
      stats = mergeStats(stats, parser.stats);
      for (const d of parser.duplicates) duplicates.push({ ...d, line: lineNo });
      for (const b of parser.bigInts) bigInts.push({ ...b, line: lineNo });
    } catch (err) {
      const e = toError(err, raw);
      errors.push({
        ...e,
        line: lineNo,
        message: `第 ${lineNo} 行：${e.message}`,
        lineText: raw.length > 180 ? `${raw.trim().slice(0, 180)}…` : raw,
      });
    }
  }
  const first = errors[0] || null;
  return baseResult(text, {
    ok: errors.length === 0,
    mode: 'jsonl',
    data: items.map((x) => x.value),
    error: first || wholeError,
    stats,
    duplicates,
    bigInts,
    jsonl: { total, valid: items.length, invalid: errors.length, errors, items },
  });
}

/**
 * 解析入口。jsonl = 'auto' | true | false：
 * auto 只在「整段不是合法 JSON，且第一行本身是合法值」时按 JSONL 处理，
 * 避免一份写坏的普通 JSON 被误判成逐行文档。
 */
export function parseJsonText(input, options = {}) {
  const text = stripBom(input);
  const jsonlMode = options.jsonl ?? 'auto';
  if (jsonlMode === true) return parseJsonl(text, options, null);
  const whole = parseWhole(text, options);
  if (whole.ok || jsonlMode === false) return whole;
  const lines = text.split(/\r?\n/).map((raw, i) => ({ text: raw, line: i + 1 }));
  if (!looksLikeJsonl(lines, options)) return whole;
  return parseJsonl(text, options, whole.error);
}

export function computeStats(value) {
  const stats = emptyStats();
  const stack = [{ value, depth: 0 }];
  while (stack.length) {
    const { value: v, depth } = stack.pop();
    stats.nodes += 1;
    if (depth > stats.maxDepth) stats.maxDepth = depth;
    if (v === null) {
      stats.nulls += 1;
    } else if (Array.isArray(v)) {
      stats.arrays += 1;
      if (v.length > stats.maxArray) stats.maxArray = v.length;
      for (let i = v.length - 1; i >= 0; i -= 1) stack.push({ value: v[i], depth: depth + 1 });
    } else if (typeof v === 'object') {
      stats.objects += 1;
      const keys = Object.keys(v);
      stats.keys += keys.length;
      if (keys.length > stats.maxObject) stats.maxObject = keys.length;
      for (let i = keys.length - 1; i >= 0; i -= 1) {
        stack.push({ value: v[keys[i]], depth: depth + 1 });
      }
    } else if (typeof v === 'string') {
      stats.strings += 1;
    } else if (typeof v === 'number') {
      stats.numbers += 1;
    } else if (typeof v === 'boolean') {
      stats.booleans += 1;
    }
  }
  return stats;
}

export function typeOf(value) {
  if (value === null) return 'null';
  if (Array.isArray(value)) return 'array';
  return typeof value;
}

export function sortKeysDeep(value) {
  if (Array.isArray(value)) return value.map(sortKeysDeep);
  if (!value || typeof value !== 'object') return value;
  const out = {};
  for (const key of Object.keys(value).sort()) out[key] = sortKeysDeep(value[key]);
  return out;
}

export function stringifyJson(value, { indent = 2, sortKeys = false } = {}) {
  const v = sortKeys ? sortKeysDeep(value) : value;
  return JSON.stringify(v, null, indent === '\t' ? '\t' : Number(indent) || 2);
}

export function minifyJson(value) {
  return JSON.stringify(value);
}

export function escapeJsonString(text) {
  return JSON.stringify(String(text ?? '')).slice(1, -1);
}

export function unescapeJsonString(text) {
  const raw = String(text ?? '');
  try {
    return JSON.parse(`"${raw}"`);
  } catch {
    throw new Error('转义内容不合法：只能包含 JSON 字符串内部的转义序列，不要带外层引号');
  }
}

export function base64Encode(text) {
  const bytes = new TextEncoder().encode(String(text ?? ''));
  let binary = '';
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

export function base64Decode(text) {
  const raw = String(text ?? '').replace(/\s+/g, '');
  try {
    const binary = atob(raw);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
    return new TextDecoder('utf-8', { fatal: true }).decode(bytes);
  } catch {
    throw new Error('不是合法的 Base64，或解码后不是 UTF-8 文本');
  }
}

export function previewValue(value, max = 120) {
  if (typeof value === 'string') {
    const s = JSON.stringify(value);
    return s.length > max ? `${s.slice(0, max)}…` : s;
  }
  if (value === null) return 'null';
  if (Array.isArray(value)) return `[${value.length} 项]`;
  if (typeof value === 'object') return `{${Object.keys(value).length} 个键}`;
  return String(value);
}

export function formatBytes(n) {
  if (n == null || !Number.isFinite(n)) return '—';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`;
}
