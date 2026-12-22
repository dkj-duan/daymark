/**
 * 网络抓包工具纯辅助函数（无 JSX）。
 */

export function fmtBytes(bytes) {
  const n = Number(bytes || 0);
  if (!n || n < 0) return '0 B';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(2)} MB`;
}

export function fmtDuration(ms) {
  const n = Number(ms || 0);
  if (!n || n < 0) return '-';
  if (n < 1) return '<1 ms';
  if (n < 1000) return `${Math.round(n)} ms`;
  return `${(n / 1000).toFixed(2)} s`;
}

export function fmtClock(tsMs) {
  if (!tsMs) return '';
  const d = new Date(tsMs);
  const pad = (x) => String(x).padStart(2, '0');
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}.${String(d.getMilliseconds()).padStart(3, '0')}`;
}

export function statusTone(code, state) {
  if (state === 'paused') return 'paused';
  if (state === 'error') return 'err';
  if (state === 'ws') return 'ws';
  if (state === 'tunnel') return 'info';
  if (state === 'pending' || !code) return 'pending';
  if (code >= 200 && code < 300) return 'ok';
  if (code >= 300 && code < 400) return 'redir';
  if (code >= 400 && code < 500) return 'warn';
  if (code >= 500) return 'err';
  return 'info';
}

export function methodTone(method) {
  const m = String(method || '').toUpperCase();
  if (m === 'GET') return 'get';
  if (m === 'POST') return 'post';
  if (m === 'PUT' || m === 'PATCH') return 'put';
  if (m === 'DELETE') return 'del';
  return 'other';
}

export function tryPrettyJson(text) {
  if (!text || typeof text !== 'string') return { ok: false, formatted: text || '', parsed: null };
  const s = text.trim();
  if (!s.startsWith('{') && !s.startsWith('[')) {
    return { ok: false, formatted: text, parsed: null };
  }
  try {
    const parsed = JSON.parse(s);
    return { ok: true, formatted: JSON.stringify(parsed, null, 2), parsed };
  } catch {
    return { ok: false, formatted: text, parsed: null };
  }
}

export function base64ToHexDump(b64, maxBytes = 4096) {
  if (!b64) return '';
  try {
    const bin = atob(b64);
    const len = Math.min(bin.length, maxBytes);
    const lines = [];
    for (let i = 0; i < len; i += 16) {
      const hex = [];
      let ascii = '';
      for (let j = 0; j < 16; j += 1) {
        if (i + j < len) {
          const code = bin.charCodeAt(i + j);
          hex.push(code.toString(16).padStart(2, '0'));
          ascii += (code >= 32 && code <= 126) ? String.fromCharCode(code) : '.';
        } else {
          hex.push('  ');
        }
      }
      const off = i.toString(16).padStart(8, '0');
      lines.push(`${off}  ${hex.slice(0, 8).join(' ')}  ${hex.slice(8).join(' ')}  |${ascii}|`);
    }
    if (bin.length > maxBytes) {
      lines.push(`...（已截断，仅展示前 ${maxBytes} 字节，总计 ${bin.length} 字节）`);
    }
    return lines.join('\n');
  } catch {
    return '(二进制解码失败)';
  }
}

export function textToHexDump(text, maxBytes = 4096) {
  if (!text) return '';
  const enc = new TextEncoder().encode(text);
  const len = Math.min(enc.length, maxBytes);
  const lines = [];
  for (let i = 0; i < len; i += 16) {
    const hex = [];
    let ascii = '';
    for (let j = 0; j < 16; j += 1) {
      if (i + j < len) {
        const code = enc[i + j];
        hex.push(code.toString(16).padStart(2, '0'));
        ascii += (code >= 32 && code <= 126) ? String.fromCharCode(code) : '.';
      } else {
        hex.push('  ');
      }
    }
    lines.push(`${i.toString(16).padStart(8, '0')}  ${hex.slice(0, 8).join(' ')}  ${hex.slice(8).join(' ')}  |${ascii}|`);
  }
  return lines.join('\n');
}

export function aggregateHosts(flows) {
  const map = new Map();
  for (const f of flows) {
    const host = f.host || '(未知主机)';
    const cur = map.get(host);
    if (cur) {
      cur.count += 1;
      if (f.status_code >= 400 || f.state === 'error') cur.errors += 1;
    } else {
      map.set(host, {
        host,
        scheme: f.scheme || 'http',
        count: 1,
        errors: (f.status_code >= 400 || f.state === 'error') ? 1 : 0,
      });
    }
  }
  return Array.from(map.values()).sort((a, b) => b.count - a.count || a.host.localeCompare(b.host));
}

export function aggregateProcesses(flows) {
  const map = new Map();
  for (const f of flows) {
    const name = (f.process && f.process.name) ? f.process.name : '未识别进程';
    const cur = map.get(name);
    if (cur) {
      cur.count += 1;
    } else {
      map.set(name, { name, count: 1, remote: !!(f.process && f.process.remote) });
    }
  }
  return Array.from(map.values()).sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));
}

export const CATEGORY_FILTERS = [
  { key: 'all', label: '全部' },
  { key: 'json', label: 'API / JSON' },
  { key: 'doc', label: '文档' },
  { key: 'js', label: 'JS' },
  { key: 'css', label: 'CSS' },
  { key: 'img', label: '图片' },
  { key: 'ws', label: 'WS / SSE' },
  { key: 'error', label: '异常 4xx/5xx' },
  { key: 'modified', label: '已改写 / Mock' },
];

export const TAG_META = {
  mock: { label: 'Mock', color: 'purple' },
  map_remote: { label: '转发', color: 'cyan' },
  rewrite: { label: '改写', color: 'geekblue' },
  breakpoint: { label: '断点', color: 'red' },
  ws: { label: 'WS', color: 'green' },
  sse: { label: 'SSE', color: 'gold' },
  replay: { label: '重放', color: 'blue' },
  compose: { label: '发包', color: 'blue' },
  har: { label: 'HAR', color: 'default' },
  offline: { label: '断网', color: 'volcano' },
  bypass: { label: '透传', color: 'default' },
  tls_err: { label: 'TLS 异常', color: 'red' },
};

export const RULE_TYPE_META = {
  map_local: { label: '本地 Mock', desc: '命中后直接返回自定义状态码与响应体或本地文件' },
  map_remote: { label: '远程转发', desc: '把目标地址透明转发到测试服或本地服务' },
  rewrite: { label: '请求/响应改写', desc: '自动增删改 Header、Query、状态码、Body 或补 CORS' },
  breakpoint: { label: '断点拦截', desc: '暂停匹配的请求或响应，人工修改后再放行' },
  bypass: { label: 'SSL 透传', desc: '跳过 HTTPS 解密直接透传（适合证书锁定应用）' },
};

export function diffTextLines(leftText, rightText) {
  const a = String(leftText || '').split('\n');
  const b = String(rightText || '').split('\n');
  const max = Math.max(a.length, b.length);
  const rows = [];
  for (let i = 0; i < max; i += 1) {
    const lv = i < a.length ? a[i] : null;
    const rv = i < b.length ? b[i] : null;
    rows.push({
      line: i + 1,
      left: lv,
      right: rv,
      same: lv === rv,
    });
  }
  return rows;
}
