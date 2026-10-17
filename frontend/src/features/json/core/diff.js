/* 结构差异（JSON 感知，不是逐行文本 diff）。
 *
 * 对象按并集键递归；数组分三种策略：
 *  1. 全是对象且都有唯一 id → 按 id 对齐（重排不产生一堆伪修改）；
 *  2. 全是原始值 → LCS 找最长公共子序列，增删定位更准；
 *  3. 其它（对象无 id / 嵌套数组 / 规模过大）→ 按下标比较。
 * 输出是扁平条目列表，路径与树视图同一套写法；上限 2000 条，
 * 超出明确标记 truncated，不悄悄少列。
 */
import { pathFromSegments } from './path.js';
import { typeOf } from './parse.js';

const MAX_ENTRIES = 2000;
const LCS_LIMIT = 250000;

function isPrimitive(v) {
  return v === null || typeof v !== 'object';
}

function samePrimitive(a, b) {
  return Object.is(a, b);
}

function alignById(a, b) {
  if (!a.length || !b.length) return null;
  if (!a.every((x) => x && typeof x === 'object' && !Array.isArray(x)
    && Object.prototype.hasOwnProperty.call(x, 'id'))) return null;
  if (!b.every((x) => x && typeof x === 'object' && !Array.isArray(x)
    && Object.prototype.hasOwnProperty.call(x, 'id'))) return null;
  const idOk = (x) => typeof x.id === 'string' || typeof x.id === 'number';
  if (![...a, ...b].every(idOk)) return null;
  const idsA = new Set(a.map((x) => String(x.id)));
  const idsB = new Set(b.map((x) => String(x.id)));
  if (idsA.size !== a.length || idsB.size !== b.length) return null;
  let common = 0;
  for (const id of idsA) if (idsB.has(id)) common += 1;
  if (!common) return null;
  return {
    aMap: new Map(a.map((x, i) => [String(x.id), { item: x, index: i }])),
    bMap: new Map(b.map((x, i) => [String(x.id), { item: x, index: i }])),
  };
}

function lcsOps(a, b) {
  const n = a.length;
  const m = b.length;
  if (!n || !m || n * m > LCS_LIMIT) return null;
  const dp = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
  for (let i = n - 1; i >= 0; i -= 1) {
    for (let j = m - 1; j >= 0; j -= 1) {
      dp[i][j] = samePrimitive(a[i], b[j])
        ? dp[i + 1][j + 1] + 1
        : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const ops = [];
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (samePrimitive(a[i], b[j])) {
      ops.push({ type: 'same', aIndex: i, bIndex: j });
      i += 1;
      j += 1;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      ops.push({ type: 'remove', aIndex: i });
      i += 1;
    } else {
      ops.push({ type: 'add', bIndex: j });
      j += 1;
    }
  }
  while (i < n) {
    ops.push({ type: 'remove', aIndex: i });
    i += 1;
  }
  while (j < m) {
    ops.push({ type: 'add', bIndex: j });
    j += 1;
  }
  return ops;
}

export function diffJson(a, b, { max = MAX_ENTRIES } = {}) {
  const entries = [];
  const stats = { added: 0, removed: 0, changed: 0, typeChanged: 0, reordered: 0 };
  let truncated = false;

  const push = (segments, kind, oldValue, newValue, extra = {}) => {
    if (entries.length >= max) {
      truncated = true;
      return false;
    }
    entries.push({
      path: pathFromSegments(segments),
      kind,
      oldValue,
      newValue,
      ...extra,
    });
    if (kind === 'add') stats.added += 1;
    else if (kind === 'remove') stats.removed += 1;
    else if (kind === 'type') stats.typeChanged += 1;
    else stats.changed += 1;
    return true;
  };

  const walk = (left, right, segments) => {
    if (entries.length >= max) {
      truncated = true;
      return;
    }
    const ta = typeOf(left);
    const tb = typeOf(right);
    if (ta !== tb) {
      push(segments, 'type', left, right);
      return;
    }
    if (ta === 'array') {
      diffArray(left, right, segments);
      return;
    }
    if (ta === 'object') {
      const keys = [...new Set([...Object.keys(left), ...Object.keys(right)])].sort();
      for (const key of keys) {
        const hasA = Object.prototype.hasOwnProperty.call(left, key);
        const hasB = Object.prototype.hasOwnProperty.call(right, key);
        if (!hasA) push([...segments, key], 'add', undefined, right[key]);
        else if (!hasB) push([...segments, key], 'remove', left[key], undefined);
        else walk(left[key], right[key], [...segments, key]);
        if (entries.length >= max) {
          truncated = true;
          return;
        }
      }
      return;
    }
    if (!samePrimitive(left, right)) push(segments, 'change', left, right);
  };

  const diffArray = (left, right, segments) => {
    const byId = alignById(left, right);
    if (byId) {
      const commonOrderA = left.map((x) => String(x.id)).filter((id) => byId.bMap.has(id));
      const commonOrderB = right.map((x) => String(x.id)).filter((id) => byId.aMap.has(id));
      if (commonOrderA.join('\u0000') !== commonOrderB.join('\u0000')) stats.reordered += 1;
      for (let i = 0; i < left.length; i += 1) {
        const id = String(left[i].id);
        const hit = byId.bMap.get(id);
        if (!hit) push([...segments, i], 'remove', left[i], undefined, { id });
        else walk(left[i], hit.item, [...segments, i]);
        if (entries.length >= max) {
          truncated = true;
          return;
        }
      }
      for (let j = 0; j < right.length; j += 1) {
        const id = String(right[j].id);
        if (!byId.aMap.has(id)) push([...segments, j], 'add', undefined, right[j], { id });
        if (entries.length >= max) {
          truncated = true;
          return;
        }
      }
      return;
    }
    if (left.every(isPrimitive) && right.every(isPrimitive)) {
      const ops = lcsOps(left, right);
      if (ops) {
        for (const op of ops) {
          if (op.type === 'remove') {
            push([...segments, op.aIndex], 'remove', left[op.aIndex], undefined);
          } else if (op.type === 'add') {
            push([...segments, op.bIndex], 'add', undefined, right[op.bIndex]);
          }
          if (entries.length >= max) {
            truncated = true;
            return;
          }
        }
        return;
      }
    }
    const n = Math.max(left.length, right.length);
    for (let i = 0; i < n; i += 1) {
      if (i >= left.length) push([...segments, i], 'add', undefined, right[i]);
      else if (i >= right.length) push([...segments, i], 'remove', left[i], undefined);
      else walk(left[i], right[i], [...segments, i]);
      if (entries.length >= max) {
        truncated = true;
        return;
      }
    }
  };

  walk(a, b, []);
  return { entries, stats, truncated };
}
