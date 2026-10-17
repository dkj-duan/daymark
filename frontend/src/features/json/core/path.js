/* JSON 路径（树视图与 schema 错误共用）。
 *
 * 统一形状：根是 `$`，属性优先点号（`$.user.name`），非标识符用
 * 单引号方括号（`$['a.b']`），数组用 `[0]`。只做「已存在路径」的解析，
 * 不支持通配符——通配符在 jsonpath.js 里另有一套完整语法。
 */

const IDENT_RE = /^[A-Za-z_$][A-Za-z0-9_$]*$/;

export const ROOT_PATH = '$';

export function isIdentifier(key) {
  return IDENT_RE.test(String(key));
}

function quoteKey(key) {
  return String(key)
    .replace(/\\/g, '\\\\')
    .replace(/'/g, "\\'");
}

export function keyPart(key) {
  return isIdentifier(key) ? `.${key}` : `['${quoteKey(key)}']`;
}

export function joinPath(parent, key) {
  if (typeof key === 'number') return `${parent}[${key}]`;
  return `${parent}${keyPart(key)}`;
}

export function pathFromSegments(segments) {
  let out = ROOT_PATH;
  for (const seg of segments || []) out = joinPath(out, seg);
  return out;
}

function readQuoted(path, start) {
  const quote = path[start];
  let i = start + 1;
  let out = '';
  while (i < path.length) {
    const ch = path[i];
    if (ch === quote) return { value: out, next: i + 1 };
    if (ch === '\\') {
      const esc = path[i + 1];
      if (esc == null) throw new Error('路径里的引号没有闭合');
      if (esc === 'u') {
        const hex = path.slice(i + 2, i + 6);
        if (!/^[0-9a-fA-F]{4}$/.test(hex)) throw new Error('路径里的 \\u 转义不完整');
        out += String.fromCharCode(parseInt(hex, 16));
        i += 6;
        continue;
      }
      const map = { n: '\n', r: '\r', t: '\t', b: '\b', f: '\f', '\\': '\\', "'": "'", '"': '"' };
      out += map[esc] ?? esc;
      i += 2;
      continue;
    }
    out += ch;
    i += 1;
  }
  throw new Error('路径里的引号没有闭合');
}

/** `$.a[0]['b.c']` → ['a', 0, 'b.c']；语法错误抛中文 Error。 */
export function parsePath(path) {
  const s = String(path ?? '').trim();
  if (!s.startsWith('$')) throw new Error('路径必须以 $ 开头');
  const segments = [];
  let i = 1;
  while (i < s.length) {
    if (s[i] === '.') {
      i += 1;
      const start = i;
      while (i < s.length && s[i] !== '.' && s[i] !== '[') i += 1;
      if (start === i) throw new Error('路径里出现了空的属性名');
      segments.push(s.slice(start, i));
      continue;
    }
    if (s[i] === '[') {
      i += 1;
      if (s[i] === "'" || s[i] === '"') {
        const got = readQuoted(s, i);
        segments.push(got.value);
        i = got.next;
        if (s[i] !== ']') throw new Error('路径的方括号没有闭合');
        i += 1;
        continue;
      }
      const end = s.indexOf(']', i);
      if (end < 0) throw new Error('路径的方括号没有闭合');
      const raw = s.slice(i, end).trim();
      if (!/^-?\d+$/.test(raw)) throw new Error(`无法识别的路径下标「${raw}」`);
      segments.push(Number(raw));
      i = end + 1;
      continue;
    }
    throw new Error(`路径里出现了多余的字符「${s[i]}」`);
  }
  return segments;
}

export function getAtSegments(root, segments) {
  let cur = root;
  for (const seg of segments || []) {
    if (Array.isArray(cur) && typeof seg === 'number') {
      if (seg < 0 || seg >= cur.length) return { found: false, value: undefined };
      cur = cur[seg];
      continue;
    }
    if (cur && typeof cur === 'object' && !Array.isArray(cur)
        && Object.prototype.hasOwnProperty.call(cur, seg)) {
      cur = cur[seg];
      continue;
    }
    return { found: false, value: undefined };
  }
  return { found: true, value: cur };
}

export function getAtPath(root, path) {
  return getAtSegments(root, parsePath(path));
}

/** 不可变写：返回新根，原对象不动（树视图改值后交给 stringify 落回编辑器）。 */
export function setAtSegments(root, segments, nextValue) {
  if (!segments.length) return nextValue;
  const [head, ...tail] = segments;
  if (Array.isArray(root)) {
    if (typeof head !== 'number' || head < 0 || head >= root.length) {
      throw new Error('数组下标越界');
    }
    const copy = root.slice();
    copy[head] = setAtSegments(root[head], tail, nextValue);
    return copy;
  }
  if (!root || typeof root !== 'object') throw new Error('路径父节点不是对象');
  const copy = { ...root };
  copy[head] = setAtSegments(root[head], tail, nextValue);
  return copy;
}

export function setAtPath(root, path, nextValue) {
  return setAtSegments(root, parsePath(path), nextValue);
}

/** 删除对象的键或数组的一项；同样返回新根。 */
export function removeAtSegments(root, segments) {
  if (!segments.length) throw new Error('不能删除根节点');
  const [head, ...tail] = segments;
  if (tail.length) {
    const child = Array.isArray(root) ? root[head] : root?.[head];
    return setAtSegments(root, [head], removeAtSegments(child, tail));
  }
  if (Array.isArray(root)) {
    if (typeof head !== 'number' || head < 0 || head >= root.length) {
      throw new Error('数组下标越界');
    }
    const copy = root.slice();
    copy.splice(head, 1);
    return copy;
  }
  if (!root || typeof root !== 'object') throw new Error('路径父节点不是对象');
  const copy = { ...root };
  delete copy[head];
  return copy;
}

export function removeAtPath(root, path) {
  return removeAtSegments(root, parsePath(path));
}

/** JSON Pointer（Ajv 错误里的 instancePath）→ 项目内路径。 */
export function pointerToPath(pointer) {
  const raw = String(pointer || '');
  if (!raw) return ROOT_PATH;
  const parts = raw.replace(/^\//, '').split('/').map(
    (x) => x.replace(/~1/g, '/').replace(/~0/g, '~'),
  );
  let out = ROOT_PATH;
  for (const part of parts) {
    out = /^\d+$/.test(part) ? joinPath(out, Number(part)) : joinPath(out, part);
  }
  return out;
}
