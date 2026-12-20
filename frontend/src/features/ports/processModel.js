export function processIndex(rows) {
  const byPid = new Map();
  const children = new Map();
  for (const r of rows) {
    byPid.set(r.pid, r);
    if (!r.tree_parent) continue;
    if (!children.has(r.tree_parent)) children.set(r.tree_parent, []);
    children.get(r.tree_parent).push(r);
  }
  return { byPid, children };
}

export function ancestors(row, byPid) {
  const chain = [];
  const seen = new Set([row.pid]);
  let parent = row.tree_parent;
  while (parent && byPid.has(parent) && !seen.has(parent)) {
    const node = byPid.get(parent);
    seen.add(parent);
    chain.push(node);
    parent = node.tree_parent;
  }
  return chain.reverse();
}

export function isTreeView({ query, filter, sort }) {
  return !query.trim() && filter === 'all' && !sort;
}

export function processRows(rows, options, expanded) {
  // 输入是先父后子的深度优先序，折叠时一次跳过整条分支。
  if (isTreeView(options)) {
    const visible = [];
    let maxDepth = 0;
    for (const r of rows) {
      if (r.depth > maxDepth) continue;
      visible.push(r);
      maxDepth = r.depth + (expanded.has(r.key) ? 1 : 0);
    }
    return visible;
  }
  const { query, filter, sort } = options;
  const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const hits = rows.filter((r) => {
    if (filter === 'gui' && !r.gui) return false;
    if (filter === 'net' && !r.conns) return false;
    if (filter === 'listen' && !r.listen_ports.length) return false;
    return terms.every((t) => {
      if (t.startsWith('pid:')) return String(r.pid) === t.slice(4);
      if (t.startsWith('port:')) return r.listen_ports.includes(Number(t.slice(5)));
      return r.name.toLowerCase().includes(t) || String(r.pid).includes(t)
        || r.listen_ports.some((port) => String(port) === t);
    });
  });
  return hits.sort((a, b) => {
    const field = sort?.field || 'name';
    const diff = field === 'name' ? a.name.localeCompare(b.name, 'zh-CN', { numeric: true }) : a[field] - b[field];
    return (sort?.desc ? -diff : diff) || a.pid - b.pid;
  });
}

export function fmtMemory(mb) {
  if (mb >= 1024) return (mb / 1024).toFixed(1) + ' GB';
  if (mb >= 1) return mb.toFixed(1) + ' MB';
  return Math.round((mb || 0) * 1024) + ' KB';
}
