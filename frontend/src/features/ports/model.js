export const watchKey = (row) => row.proto + ':' + row.port;
export const address = ({ addr, port }) => (addr.includes(':') ? '[' + addr + ']' : addr) + ':' + port;
export const scopes = { all: '所有接口', loopback: '本机回环', specific: '指定地址' };

export function matchesQuery(row, query) {
  return query.trim().toLowerCase().split(/\s+/).every((term) => {
    if (!term) return true;
    if (/^\d+$/.test(term)) return row.port === Number(term);
    if (term.startsWith('pid:')) return String(row.pid) === term.slice(4);
    const range = term.match(/^(\d+)-(\d+)$/);
    if (range) return row.port >= Number(range[1]) && row.port <= Number(range[2]);
    if (term === 'tcp' || term === 'udp') return row.proto === term;
    return row.name.toLowerCase().includes(term) || address(row).toLowerCase().includes(term);
  });
}

export function diffSnapshot(previous, current, watched) {
  const events = [];
  const alerts = [];
  if (!previous) return { events, alerts };
  const before = new Map(previous.ports.map((r) => [r.key, r]));
  const after = new Map(current.ports.map((r) => [r.key, r]));
  for (const [key, row] of after) {
    if (!before.has(key)) events.push({ row, added: true, at: current.at });
  }
  for (const [key, row] of before) {
    if (!after.has(key)) events.push({ row, added: false, at: current.at });
  }

  // 端点变化逐条展示。关注提醒按协议和端口聚合，不受双栈或多进程共享影响。
  if (events.length && watched.size) {
    const last = new Set(previous.ports.map(watchKey));
    const next = new Set(current.ports.map(watchKey));
    for (const key of watched) {
      if (last.has(key) !== next.has(key)) alerts.push({ key, added: next.has(key) });
    }
  }
  return { events, alerts };
}

export function sortRows(rows, field, desc) {
  const dir = desc ? -1 : 1;
  return [...rows].sort((a, b) => {
    const order = typeof a[field] === 'number'
      ? a[field] - b[field]
      : a[field].localeCompare(b[field], 'zh-CN', { numeric: true });
    return order * dir || a.port - b.port || a.key.localeCompare(b.key);
  });
}
