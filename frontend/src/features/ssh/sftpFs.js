/* SFTP 路径与文件展示的纯函数（文件管理器 + 目录树共用，唯一实现）。
   目录树和表格都要「规范化路径 / 拼子路径 / 格式化大小·时间·权限」——
   放在这里一份，别再在组件里各写一遍。 */

/** 归一化远端路径：去尾斜杠；空 → '/' */
export function normRemote(p) {
  const s = String(p || '').trim().replace(/\/+$/, '');
  return s || '/';
}

/** 拼子路径：joinRemote('/home', 'weida') → '/home/weida' */
export function joinRemote(dir, name) {
  const base = normRemote(dir);
  return base === '/' ? `/${name}` : `${base}/${name}`;
}

/** 父目录：'/home/weida' → '/home'；根的子目录仍是 '/' */
export function parentRemote(p) {
  const s = normRemote(p);
  if (s === '/') return '/';
  const i = s.lastIndexOf('/');
  return i <= 0 ? '/' : s.slice(0, i);
}

const fileNameOrder = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });
const fileSortKeys = { size: 'size', time: 'mtime' };

export function sortRemoteFiles(entries, key, direction) {
  const field = fileSortKeys[key];
  return [...entries].sort((left, right) => {
    const directoryOrder = Number(!!right.is_dir) - Number(!!left.is_dir);
    if (directoryOrder) return directoryOrder;
    const byName = fileNameOrder.compare(left.name, right.name);
    const result = field ? (Number(left[field]) || 0) - (Number(right[field]) || 0) : byName;
    return direction * result || byName;
  });
}

/** 字节数 → 「1.2 MB」；目录不传 size */
export function fmtSize(n) {
  if (n == null) return '';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`;
}

/** mtime（秒）→ 「MM-DD HH:mm」；无效则空串 */
export function fmtMtime(sec) {
  const n = Number(sec);
  if (!Number.isFinite(n) || n <= 0) return '';
  const d = new Date(n * 1000);
  if (Number.isNaN(d.getTime())) return '';
  const p = (x) => String(x).padStart(2, '0');
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

/** 权限位 → {u,g,o} 三组 {r,w,x}；mode 缺省按类型给 644/755 */
export function modeToBits(mode, isDir) {
  let m = Number(mode);
  if (!Number.isFinite(m) || m <= 0) m = isDir ? 0o755 : 0o644;
  m &= 0o777;
  const g = (shift) => ({
    r: !!(m & (4 << shift)),
    w: !!(m & (2 << shift)),
    x: !!(m & (1 << shift)),
  });
  return { u: g(6), g: g(3), o: g(0) };
}

export function bitsToMode(bits) {
  const one = (b) => (b.r ? 4 : 0) + (b.w ? 2 : 0) + (b.x ? 1 : 0);
  return (one(bits.u) << 6) | (one(bits.g) << 3) | one(bits.o);
}

/** 权限位 → 「rwxr-xr-x」展示 */
export function fmtMode(m) {
  let v = Number(m);
  if (!Number.isFinite(v) || v < 0) return '--------';
  v &= 0o777;
  const one = (shift) => {
    const n = (v >> shift) & 7;
    return `${n & 4 ? 'r' : '-'}${n & 2 ? 'w' : '-'}${n & 1 ? 'x' : '-'}`;
  };
  return one(6) + one(3) + one(0);
}

/** 带文件类型位的完整权限串（目录 d 开头，符号链接 l 开头）——表格「权限」列用 */
export function fmtModeFull(m, isDir) {
  return `${isDir ? 'd' : '-'}${fmtMode(m)}`;
}

/** 文件类型列：文件夹 / PNG 文件 / 无扩展名 → 文件 */
export function typeLabel(entry) {
  if (entry?.is_dir) return '文件夹';
  const m = String(entry?.name || '').match(/\.([A-Za-z0-9]{1,6})$/);
  return m ? `${m[1].toUpperCase()} 文件` : '文件';
}

/** 疑似绝对/相对远端路径（用于「路径直达」）：含 / 或以 ~ 开头 */
export function looksLikePath(q) {
  const s = String(q || '').trim();
  return s.includes('/') || s === '~' || s === '.' || s === '..';
}

export function resolveRemoteAddress(input, current) {
  const address = input.trim();
  if (!address) return '';
  if (address === '~' || address.startsWith('~/')) return normRemote(`.${address.slice(1)}`);
  if (address.startsWith('/')) return normRemote(address);
  return normRemote(joinRemote(current, address));
}

// 只有服务端成功返回的真实路径才进入历史。失败和被中止的请求不移动游标。
export function visitDirectory(history = { paths: [], index: -1 }, path, step = 0) {
  const { paths, index } = history;
  if (paths[index] === path) return history;
  if (step && paths[index + step] === path) return { paths, index: index + step };
  const next = [...paths.slice(0, index + 1), path].slice(-50);
  return { paths: next, index: next.length - 1 };
}

export function pathSegments(path) {
  const parts = path.split('/').filter(Boolean);
  return [{ name: '/', path: '/' }, ...parts.map((name, i) => ({
    name, path: '/' + parts.slice(0, i + 1).join('/'),
  }))];
}
