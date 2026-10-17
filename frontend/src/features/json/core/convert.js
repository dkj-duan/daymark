/* JSON 转换（全部纯函数，不联网、不引第三方解析器）：
 * YAML / CSV / TSV / TypeScript interface / JSON Schema draft-07 / JSONL。
 *
 * 都是「JSON 作为唯一输入」的单向转换。YAML 输出用 JSON 风格双引号兜住
 * 所有歧义字符串（yes/no、日期、带冒号的值），不追求最好看的 YAML，
 * 追求换任何 YAML 解析器都读成同一个值。CSV 嵌套对象默认点号扁平化，
 * 数组保留成 JSON 字符串——展开成多列会让行与行之间列数漂移。
 */
import { stringifyJson } from './parse.js';

function isPlainObject(v) {
  return !!v && typeof v === 'object' && !Array.isArray(v);
}

function pad(depth, indent) {
  return ' '.repeat(depth * indent);
}

/* ---------- YAML ---------- */

const YAML_AMBIGUOUS = /^(?:~|null|true|false|yes|no|on|off|y|n|[-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?|\d{4}-\d{2}-\d{2}(?:[T ].*)?)$/i;

function yamlPlainSafe(text) {
  const s = String(text);
  if (!s || s !== s.trim()) return false;
  if (YAML_AMBIGUOUS.test(s)) return false;
  if (/[\u0000-\u001f\u007f]/.test(s)) return false;
  if (/^[\[\]{}#&*!|>'"%@`]/.test(s)) return false;
  if (/^(?:-|\?|:)(?:\s|$)/.test(s)) return false;
  if (/: |\s#/.test(s)) return false;
  return true;
}

function yamlString(text) {
  const s = String(text);
  return yamlPlainSafe(s) ? s : JSON.stringify(s);
}

function yamlKey(key) {
  return yamlPlainSafe(key) ? key : JSON.stringify(String(key));
}

function yamlScalar(value) {
  if (value === null) return 'null';
  if (typeof value === 'string') return yamlString(value);
  if (typeof value === 'number') return Number.isFinite(value) ? String(value) : 'null';
  if (typeof value === 'boolean') return String(value);
  return yamlString(String(value));
}

function emitYaml(value, depth, indent) {
  if (Array.isArray(value)) {
    if (!value.length) return `${pad(depth, indent)}[]`;
    const lines = [];
    for (const item of value) {
      if (Array.isArray(item) || isPlainObject(item)) {
        if ((Array.isArray(item) && !item.length)
          || (isPlainObject(item) && !Object.keys(item).length)) {
          lines.push(`${pad(depth, indent)}- ${Array.isArray(item) ? '[]' : '{}'}`);
        } else {
          lines.push(`${pad(depth, indent)}-`);
          lines.push(emitYaml(item, depth + 1, indent));
        }
      } else {
        lines.push(`${pad(depth, indent)}- ${yamlScalar(item)}`);
      }
    }
    return lines.join('\n');
  }
  if (isPlainObject(value)) {
    const keys = Object.keys(value);
    if (!keys.length) return `${pad(depth, indent)}{}`;
    const lines = [];
    for (const key of keys) {
      const item = value[key];
      if (Array.isArray(item) || isPlainObject(item)) {
        if ((Array.isArray(item) && !item.length)
          || (isPlainObject(item) && !Object.keys(item).length)) {
          lines.push(`${pad(depth, indent)}${yamlKey(key)}: ${Array.isArray(item) ? '[]' : '{}'}`);
        } else {
          lines.push(`${pad(depth, indent)}${yamlKey(key)}:`);
          lines.push(emitYaml(item, depth + 1, indent));
        }
      } else {
        lines.push(`${pad(depth, indent)}${yamlKey(key)}: ${yamlScalar(item)}`);
      }
    }
    return lines.join('\n');
  }
  return `${pad(depth, indent)}${yamlScalar(value)}`;
}

export function toYaml(value, { indent = 2 } = {}) {
  return `${emitYaml(value, 0, Math.max(1, Number(indent) || 2))}\n`;
}

/* ---------- CSV / TSV ---------- */

function flattenRow(row, prefix = '', out = {}) {
  if (isPlainObject(row)) {
    for (const key of Object.keys(row)) {
      const label = prefix ? `${prefix}.${key}` : key;
      flattenRow(row[key], label, out);
    }
    return out;
  }
  if (Array.isArray(row) && row.length && row.every(isPlainObject)) {
    out[prefix || 'items'] = JSON.stringify(row);
    return out;
  }
  out[prefix || 'value'] = Array.isArray(row) || isPlainObject(row)
    ? JSON.stringify(row)
    : (row == null ? '' : row);
  return out;
}

function csvCell(value, delimiter) {
  if (value == null) return '';
  const text = typeof value === 'object' ? JSON.stringify(value) : String(value);
  if (text.includes('"') || text.includes(delimiter) || /[\r\n]/.test(text)) {
    return `"${text.replace(/"/g, '""')}"`;
  }
  return text;
}

export function toDelimited(value, {
  delimiter = ',', header = true, flatten = true,
} = {}) {
  const list = Array.isArray(value) ? value : [value];
  if (!list.length) return { text: '', columns: [], rows: 0 };
  const rows = list.map((item) => {
    if (flatten && isPlainObject(item)) return flattenRow(item);
    if (isPlainObject(item)) return item;
    if (Array.isArray(item)) {
      const obj = {};
      item.forEach((v, i) => { obj[String(i)] = Array.isArray(v) || isPlainObject(v) ? JSON.stringify(v) : v; });
      return obj;
    }
    return { value: item == null ? '' : item };
  });
  const columns = [];
  const seen = new Set();
  for (const row of rows) {
    for (const key of Object.keys(row)) {
      if (!seen.has(key)) {
        seen.add(key);
        columns.push(key);
      }
    }
  }
  const lines = [];
  if (header) lines.push(columns.map((c) => csvCell(c, delimiter)).join(delimiter));
  for (const row of rows) {
    lines.push(columns.map((c) => csvCell(row[c], delimiter)).join(delimiter));
  }
  return { text: lines.join('\n'), columns, rows: rows.length };
}

/* ---------- TypeScript interface ---------- */

function pascalCase(raw, fallback = 'Root') {
  const cleaned = String(raw || '').replace(/[^A-Za-z0-9]+(.)/g, (_, c) => c.toUpperCase());
  const name = cleaned.replace(/^[^A-Za-z]+/, '');
  if (!name) return fallback;
  return name[0].toUpperCase() + name.slice(1);
}

class TsGenerator {
  constructor() {
    this.interfaces = [];
    this.names = new Set();
  }

  uniqueName(raw) {
    const base = pascalCase(raw);
    let name = base;
    let n = 2;
    while (this.names.has(name)) {
      name = `${base}${n}`;
      n += 1;
    }
    this.names.add(name);
    return name;
  }

  propName(key) {
    return /^[A-Za-z_$][A-Za-z0-9_$]*$/.test(key) ? key : JSON.stringify(key);
  }

  union(types) {
    const flat = [];
    for (const t of types) {
      const parts = String(t).split(' | ').map((x) => x.trim()).filter(Boolean);
      for (const p of parts) if (!flat.includes(p)) flat.push(p);
    }
    return flat.join(' | ');
  }

  objectInterface(samples, hint) {
    const keys = [];
    const seen = new Set();
    for (const sample of samples) {
      for (const key of Object.keys(sample || {})) {
        if (!seen.has(key)) {
          seen.add(key);
          keys.push(key);
        }
      }
    }
    if (!keys.length) return 'Record<string, unknown>';
    const name = this.uniqueName(hint);
    const entry = { name, lines: [] };
    this.interfaces.push(entry);
    for (const key of keys) {
      const present = samples.filter((s) => Object.prototype.hasOwnProperty.call(s || {}, key));
      const values = present.map((s) => s[key]);
      let type;
      if (values.length > 1 && values.every(isPlainObject)) {
        type = this.objectInterface(values, `${hint}_${key}`);
      } else {
        type = this.union(values.map((v) => this.infer(v, `${hint}_${key}`)));
      }
      const optional = present.length < samples.length ? '?' : '';
      entry.lines.push(`  ${this.propName(key)}${optional}: ${type};`);
    }
    return name;
  }

  infer(value, hint) {
    if (value === null) return 'null';
    if (Array.isArray(value)) {
      if (!value.length) return 'unknown[]';
      const objects = value.every(isPlainObject);
      if (objects) {
        const name = this.objectInterface(value, `${hint}_item`);
        return `${name}[]`;
      }
      const item = this.union(value.map((v) => this.infer(v, `${hint}_item`)));
      return item.includes(' | ') ? `(${item})[]` : `${item}[]`;
    }
    if (isPlainObject(value)) {
      if (!Object.keys(value).length) return 'Record<string, unknown>';
      return this.objectInterface([value], hint);
    }
    if (typeof value === 'string') return 'string';
    if (typeof value === 'number') return 'number';
    if (typeof value === 'boolean') return 'boolean';
    return 'unknown';
  }

  generate(value, rootName = 'Root') {
    const hint = pascalCase(rootName);
    const rootType = this.infer(value, hint);
    const blocks = this.interfaces.map((it) => (
      `export interface ${it.name} {\n${it.lines.join('\n')}\n}`
    ));
    if (!this.interfaces.length || rootType !== hint) {
      blocks.unshift(`export type ${this.uniqueName(hint)} = ${rootType};`);
    }
    return `${blocks.join('\n\n')}\n`;
  }
}

export function toTypeScript(value, { name = 'Root' } = {}) {
  return new TsGenerator().generate(value, name);
}

/* ---------- JSON Schema ---------- */

function schemaType(value) {
  if (value === null) return 'null';
  if (Array.isArray(value)) return 'array';
  return typeof value === 'object' ? 'object' : typeof value;
}

function sameSchema(a, b) {
  return JSON.stringify(a) === JSON.stringify(b);
}

function mergeSchemas(schemas) {
  if (!schemas.length) return {};
  if (schemas.length === 1) return schemas[0];
  const first = schemas[0];
  if (schemas.every((s) => sameSchema(s, first))) return first;
  const types = [...new Set(schemas.map((s) => s.type))];
  if (types.length > 1) {
    const unique = [];
    for (const s of schemas) {
      if (!unique.some((x) => sameSchema(x, s))) unique.push(s);
    }
    return { anyOf: unique };
  }
  if (types[0] === 'object') {
    const keys = [];
    const seen = new Set();
    for (const s of schemas) {
      for (const key of Object.keys(s.properties || {})) {
        if (!seen.has(key)) {
          seen.add(key);
          keys.push(key);
        }
      }
    }
    const properties = {};
    const required = [];
    for (const key of keys) {
      const present = schemas.filter((s) => s.properties && s.properties[key]);
      properties[key] = mergeSchemas(present.map((s) => s.properties[key]));
      if (present.length === schemas.length) required.push(key);
    }
    const out = { type: 'object', properties };
    if (required.length) out.required = required;
    return out;
  }
  if (types[0] === 'array') {
    return { type: 'array', items: mergeSchemas(schemas.map((s) => s.items || {})) };
  }
  return { type: types[0] };
}

function inferSchema(value) {
  const type = schemaType(value);
  if (type === 'array') {
    const items = value.length ? mergeSchemas(value.map(inferSchema)) : {};
    return { type: 'array', items };
  }
  if (type === 'object') {
    const properties = {};
    const keys = Object.keys(value);
    for (const key of keys) properties[key] = inferSchema(value[key]);
    const out = { type: 'object', properties };
    if (keys.length) out.required = keys;
    return out;
  }
  return { type };
}

export function toJsonSchema(value, { title = 'Root' } = {}) {
  const body = inferSchema(value);
  const root = {
    $schema: 'http://json-schema.org/draft-07/schema#',
    title: String(title || 'Root'),
    ...body,
  };
  return `${JSON.stringify(root, null, 2)}\n`;
}

/* ---------- JSONL ---------- */

export function toJsonl(value) {
  const list = Array.isArray(value) ? value : [value];
  return list.map((item) => JSON.stringify(item)).join('\n');
}

/* ---------- 统一入口 ---------- */

export const CONVERT_TARGETS = [
  { value: 'yaml', label: 'YAML', ext: 'yaml' },
  { value: 'csv', label: 'CSV', ext: 'csv' },
  { value: 'tsv', label: 'TSV', ext: 'tsv' },
  { value: 'ts', label: 'TypeScript 接口', ext: 'ts' },
  { value: 'schema', label: 'JSON Schema', ext: 'schema.json' },
  { value: 'jsonl', label: 'JSONL', ext: 'jsonl' },
];

export function convertJson(value, target, options = {}) {
  if (target === 'yaml') return { text: toYaml(value, options), ext: 'yaml', label: 'YAML' };
  if (target === 'csv' || target === 'tsv') {
    const got = toDelimited(value, {
      delimiter: target === 'tsv' ? '\t' : ',',
      header: options.header !== false,
      flatten: options.flatten !== false,
    });
    return { ...got, ext: target, label: target.toUpperCase() };
  }
  if (target === 'ts') {
    return { text: toTypeScript(value, { name: options.name || 'Root' }), ext: 'ts', label: 'TypeScript' };
  }
  if (target === 'schema') {
    return {
      text: toJsonSchema(value, { title: options.name || 'Root' }),
      ext: 'schema.json',
      label: 'JSON Schema',
    };
  }
  if (target === 'jsonl') return { text: toJsonl(value), ext: 'jsonl', label: 'JSONL' };
  throw new Error(`不支持的转换目标「${target}」`);
}

/** 转换面板里给「复制/下载」用的紧凑文本（保留完整内容）。 */
export function compactConverted(text, max = 200000) {
  if (text.length <= max) return text;
  return `${text.slice(0, max)}\n…（预览截断，复制与下载仍是完整内容）`;
}

export { stringifyJson };
