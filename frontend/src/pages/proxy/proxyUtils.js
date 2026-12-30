/**
 * 抓包发包器（Composer）纯函数工具：
 * - 环境变量 {{var}} 替换与持久化解析
 * - cURL 双向解析 / 生成
 * - 响应断言求值（状态码 / 耗时 / 响应体包含 / JSON 路径）
 */

export const ENV_STORAGE_KEY = 'vigil_proxy_envs_v1';

export const DEFAULT_ENVS = {
  dev: {
    label: '开发环境 (dev)',
    vars: { baseUrl: 'http://127.0.0.1:8080', token: '' },
  },
  staging: {
    label: '预发环境 (staging)',
    vars: { baseUrl: 'https://staging.example.com', token: '' },
  },
  prod: {
    label: '生产环境 (prod)',
    vars: { baseUrl: 'https://api.example.com', token: '' },
  },
};

export function parseVarsText(text) {
  const vars = {};
  for (const raw of String(text || '').split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith('#')) continue;
    const eq = line.indexOf('=');
    if (eq <= 0) continue;
    const k = line.slice(0, eq).trim();
    const v = line.slice(eq + 1).trim();
    if (k) vars[k] = v;
  }
  return vars;
}

export function formatVarsText(vars) {
  if (!vars || typeof vars !== 'object') return '';
  return Object.entries(vars).map(([k, v]) => `${k}=${v ?? ''}`).join('\n');
}

export function substituteVars(text, vars) {
  const src = String(text ?? '');
  if (!vars || typeof vars !== 'object') return src;
  return src.replace(/\{\{\s*([A-Za-z0-9_.-]+)\s*\}\}/g, (full, key) => {
    if (Object.prototype.hasOwnProperty.call(vars, key) && vars[key] !== undefined && vars[key] !== '') {
      return String(vars[key]);
    }
    return full;
  });
}

export function findUnresolvedVars(text, vars) {
  const missing = new Set();
  const src = String(text ?? '');
  const re = /\{\{\s*([A-Za-z0-9_.-]+)\s*\}\}/g;
  let m;
  while ((m = re.exec(src)) !== null) {
    const k = m[1];
    if (!vars || !Object.prototype.hasOwnProperty.call(vars, k) || vars[k] === '') {
      missing.add(k);
    }
  }
  return [...missing];
}

function tokenizeShell(raw) {
  const normalized = String(raw || '')
    .replace(/\\\r?\n/g, ' ')
    .replace(/\^\r?\n/g, ' ')
    .trim();
  const tokens = [];
  let cur = '';
  let quote = '';
  for (let i = 0; i < normalized.length; i += 1) {
    const ch = normalized[i];
    if (quote) {
      if (ch === '\\' && quote === '"' && i + 1 < normalized.length) {
        cur += normalized[i + 1];
        i += 1;
      } else if (ch === quote) {
        quote = '';
      } else {
        cur += ch;
      }
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
    } else if (/\s/.test(ch)) {
      if (cur) {
        tokens.push(cur);
        cur = '';
      }
    } else if (ch === '\\' && i + 1 < normalized.length) {
      cur += normalized[i + 1];
      i += 1;
    } else {
      cur += ch;
    }
  }
  if (cur) tokens.push(cur);
  return tokens;
}

export function parseCurlCommand(raw) {
  const tokens = tokenizeShell(raw);
  if (!tokens.length) return { ok: false, error: '内容为空' };
  let i = 0;
  if (tokens[0].toLowerCase() === 'curl' || tokens[0].toLowerCase() === 'curl.exe') {
    i = 1;
  }
  let method = '';
  let url = '';
  const headers = [];
  const dataParts = [];

  for (; i < tokens.length; i += 1) {
    const tok = tokens[i];
    if ((tok === '-X' || tok === '--request') && i + 1 < tokens.length) {
      method = tokens[++i].toUpperCase();
    } else if ((tok === '-H' || tok === '--header') && i + 1 < tokens.length) {
      const h = tokens[++i];
      const idx = h.indexOf(':');
      if (idx > 0) headers.push([h.slice(0, idx).trim(), h.slice(idx + 1).trim()]);
    } else if (
      ['-d', '--data', '--data-raw', '--data-binary', '--data-ascii', '--data-urlencode'].includes(tok)
      && i + 1 < tokens.length
    ) {
      dataParts.push(tokens[++i]);
    } else if ((tok === '-A' || tok === '--user-agent') && i + 1 < tokens.length) {
      headers.push(['User-Agent', tokens[++i]]);
    } else if ((tok === '-e' || tok === '--referer') && i + 1 < tokens.length) {
      headers.push(['Referer', tokens[++i]]);
    } else if ((tok === '-b' || tok === '--cookie') && i + 1 < tokens.length) {
      headers.push(['Cookie', tokens[++i]]);
    } else if ((tok === '-u' || tok === '--user') && i + 1 < tokens.length) {
      const cred = tokens[++i];
      try {
        const b64 = typeof btoa === 'function'
          ? btoa(unescape(encodeURIComponent(cred)))
          : Buffer.from(cred, 'utf8').toString('base64');
        headers.push(['Authorization', `Basic ${b64}`]);
      } catch {
        headers.push(['Authorization', `Basic ${cred}`]);
      }
    } else if (tok === '--url' && i + 1 < tokens.length) {
      url = tokens[++i];
    } else if (tok === '-I' || tok === '--head') {
      method = 'HEAD';
    } else if (tok === '-G' || tok === '--get') {
      method = 'GET';
    } else if (!tok.startsWith('-') && !url && /^https?:\/\//i.test(tok)) {
      url = tok;
    } else if (!tok.startsWith('-') && !url && /^[a-z0-9.-]+\.[a-z]{2,}(?::\d+)?(?:\/|$)/i.test(tok)) {
      url = `https://${tok}`;
    }
  }

  if (!url) return { ok: false, error: '未在 cURL 命令中识别到有效 URL' };
  const body = dataParts.join('&');
  const finalMethod = method || (body ? 'POST' : 'GET');
  return { ok: true, method: finalMethod, url, headers, body };
}

export function buildCurlCommand({ method = 'GET', url = '', headers = [], body = '' }) {
  const esc = (s) => `'${String(s ?? '').replace(/'/g, "'\\''")}'`;
  const parts = ['curl', '-X', String(method || 'GET').toUpperCase(), esc(url)];
  for (const [k, v] of headers || []) {
    if (k) parts.push('-H', esc(`${k}: ${v ?? ''}`));
  }
  if (body) parts.push('--data-raw', esc(body));
  return parts.join(' ');
}

function readJsonPath(obj, pathStr) {
  const clean = String(pathStr || '').trim().replace(/^\$\.?/, '');
  if (!clean) return obj;
  let cur = obj;
  for (const seg of clean.split('.')) {
    if (cur === null || cur === undefined) return undefined;
    const m = seg.match(/^([^\[]+)\[(\d+)\]$/);
    if (m) {
      cur = cur[m[1]];
      if (Array.isArray(cur)) cur = cur[Number(m[2])];
      else return undefined;
    } else if (/^\d+$/.test(seg) && Array.isArray(cur)) {
      cur = cur[Number(seg)];
    } else {
      cur = cur[seg];
    }
  }
  return cur;
}

export function evaluateAssertions(rules, result) {
  if (!Array.isArray(rules) || !rules.length || !result) return [];
  let parsedJson;
  let jsonTried = false;
  const getJson = () => {
    if (!jsonTried) {
      jsonTried = true;
      try { parsedJson = JSON.parse(result.body_text || ''); } catch { parsedJson = undefined; }
    }
    return parsedJson;
  };

  return rules.filter((r) => r && r.enabled !== false).map((rule) => {
    const type = rule.type || 'status';
    const expected = String(rule.expected ?? '').trim();
    if (type === 'status') {
      const actual = Number(result.status_code || 0);
      const pass = expected ? String(actual) === expected : (actual >= 200 && actual < 300);
      return { ...rule, pass, actual: String(actual), label: `状态码 = ${expected || '2xx'}` };
    }
    if (type === 'latency_lt') {
      const limitMs = Number(expected || 0);
      const actual = Number(result.duration_ms || 0);
      const pass = limitMs > 0 ? actual <= limitMs : true;
      return { ...rule, pass, actual: `${actual} ms`, label: `耗时 <= ${limitMs} ms` };
    }
    if (type === 'body_contains') {
      const bodyText = String(result.body_text || '');
      const pass = expected ? bodyText.includes(expected) : true;
      return { ...rule, pass, actual: pass ? '命中' : '未命中', label: `响应包含 "${expected}"` };
    }
    if (type === 'json_path') {
      const data = getJson();
      const val = data !== undefined ? readJsonPath(data, rule.target || '') : undefined;
      const actualStr = val === undefined ? '(未找到)' : (typeof val === 'object' ? JSON.stringify(val) : String(val));
      const pass = expected === '' ? val !== undefined : actualStr === expected;
      return { ...rule, pass, actual: actualStr, label: `JSON ${rule.target || '$'} = ${expected || '(存在)'}` };
    }
    return { ...rule, pass: false, actual: '未知规则', label: type };
  });
}
