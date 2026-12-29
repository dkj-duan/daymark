/**
 * 开发者离线工具台核心算法库（零外部依赖，纯前端运行）。
 * 涵盖：编解码、JWT 解析、正则高亮与捕获、Cron 中文翻译与未来触发预测、
 * 纯 JS MD5 / WebCrypto SHA & HMAC、UUID / ULID / 随机密钥、HEX / RGB / HSL 色值转换。
 */

const utf8Encoder = new TextEncoder();
const utf8Decoder = new TextDecoder('utf-8', { fatal: false });

/* ── 1. 编解码（Base64 / URL / Unicode / HTML） ──────────────────── */

export function encodeBase64(text, urlSafe = false) {
  const bytes = utf8Encoder.encode(String(text ?? ''));
  let bin = '';
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    bin += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  let out = btoa(bin);
  if (urlSafe) {
    out = out.replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  }
  return out;
}

export function decodeBase64(input) {
  const clean = String(input ?? '').trim().replace(/\s+/g, '');
  if (!clean) return '';
  let b64 = clean.replace(/-/g, '+').replace(/_/g, '/');
  while (b64.length % 4) b64 += '=';
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) bytes[i] = bin.charCodeAt(i);
  return utf8Decoder.decode(bytes);
}

export function encodeUrl(text, fullUri = false) {
  const s = String(text ?? '');
  return fullUri ? encodeURI(s) : encodeURIComponent(s);
}

export function decodeUrl(input, fullUri = false) {
  const s = String(input ?? '');
  return fullUri ? decodeURI(s) : decodeURIComponent(s.replace(/\+/g, ' '));
}

export function encodeUnicode(text, asciiOnly = true) {
  let out = '';
  for (const ch of String(text ?? '')) {
    const cp = ch.codePointAt(0);
    if (asciiOnly && cp < 0x80) {
      out += ch;
    } else if (cp <= 0xffff) {
      out += `\\u${cp.toString(16).padStart(4, '0')}`;
    } else {
      const hi = Math.floor((cp - 0x10000) / 0x400) + 0xd800;
      const lo = ((cp - 0x10000) % 0x400) + 0xdc00;
      out += `\\u${hi.toString(16).padStart(4, '0')}\\u${lo.toString(16).padStart(4, '0')}`;
    }
  }
  return out;
}

export function decodeUnicode(input) {
  const s = String(input ?? '');
  const withBraces = s.replace(/\\u\{([0-9a-fA-F]{1,6})\}/g, (_, hex) => {
    const cp = parseInt(hex, 16);
    return Number.isFinite(cp) && cp <= 0x10ffff ? String.fromCodePoint(cp) : _;
  });
  return withBraces.replace(/\\u([0-9a-fA-F]{4})/g, (_, hex) => String.fromCharCode(parseInt(hex, 16)));
}

const HTML_ENC_MAP = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;',
};

export function encodeHtml(text) {
  return String(text ?? '').replace(/[&<>"']/g, (ch) => HTML_ENC_MAP[ch] || ch);
}

const HTML_DEC_MAP = {
  amp: '&',
  lt: '<',
  gt: '>',
  quot: '"',
  apos: "'",
  nbsp: '\u00a0',
  copy: '\u00a9',
  reg: '\u00ae',
  mdash: '\u2014',
  ndash: '\u2013',
};

export function decodeHtml(input) {
  return String(input ?? '').replace(/&(#x[0-9a-fA-F]+|#[0-9]+|[a-zA-Z]+);/g, (m, entity) => {
    if (entity.startsWith('#x') || entity.startsWith('#X')) {
      const cp = parseInt(entity.slice(2), 16);
      return Number.isFinite(cp) && cp <= 0x10ffff ? String.fromCodePoint(cp) : m;
    }
    if (entity.startsWith('#')) {
      const cp = parseInt(entity.slice(1), 10);
      return Number.isFinite(cp) && cp <= 0x10ffff ? String.fromCodePoint(cp) : m;
    }
    return HTML_DEC_MAP[entity.toLowerCase()] ?? m;
  });
}

export function utf8ByteLength(text) {
  return utf8Encoder.encode(String(text ?? '')).length;
}

/* ── 2. JWT 离线解析 ──────────────────────────────────────────────── */

export const JWT_CLAIM_LABELS = {
  iss: '签发者 (Issuer)',
  sub: '主体 (Subject)',
  aud: '受众 (Audience)',
  exp: '过期时间 (Expiration)',
  nbf: '生效时间 (Not Before)',
  iat: '签发时间 (Issued At)',
  jti: '唯一编号 (JWT ID)',
  role: '角色',
  scope: '权限范围',
  name: '姓名 / 昵称',
  email: '邮箱',
};

export function parseJwtToken(raw) {
  const token = String(raw ?? '').trim().replace(/^Bearer\s+/i, '');
  if (!token) return { empty: true };
  const parts = token.split('.');
  if (parts.length < 2 || parts.length > 3) {
    return { error: `JWT 应由 3 段（Header.Payload.Signature）用点号分隔组成，当前检测到 ${parts.length} 段。` };
  }
  let header;
  let payload;
  try {
    header = JSON.parse(decodeBase64(parts[0]));
  } catch (e) {
    return { error: `Header 段 Base64URL/JSON 解析失败：${e.message}` };
  }
  try {
    payload = JSON.parse(decodeBase64(parts[1]));
  } catch (e) {
    return { error: `Payload 段 Base64URL/JSON 解析失败：${e.message}` };
  }
  const sig = parts[2] || '';
  return {
    token,
    parts: { header: parts[0], payload: parts[1], signature: sig },
    header,
    payload,
    signatureBytes: sig ? Math.floor((sig.length * 3) / 4) : 0,
  };
}

export function formatLocalDateTime(sec) {
  const n = Number(sec);
  if (!Number.isFinite(n)) return '';
  const ms = Math.abs(n) > 1e12 ? n : n * 1000;
  const d = new Date(ms);
  if (Number.isNaN(d.getTime())) return '';
  const pad = (v) => String(v).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

export function formatDurationZh(diffSec) {
  const abs = Math.max(0, Math.floor(Math.abs(diffSec)));
  const days = Math.floor(abs / 86400);
  const hours = Math.floor((abs % 86400) / 3600);
  const mins = Math.floor((abs % 3600) / 60);
  const secs = abs % 60;
  const parts = [];
  if (days > 0) parts.push(`${days} 天`);
  if (hours > 0) parts.push(`${hours} 小时`);
  if (mins > 0 && days < 30) parts.push(`${mins} 分`);
  if (days === 0 && hours === 0) parts.push(`${secs} 秒`);
  return parts.join(' ') || '0 秒';
}

export function buildSampleJwt() {
  const now = Math.floor(Date.now() / 1000);
  const header = { alg: 'HS256', typ: 'JWT' };
  const payload = {
    sub: 'usr_daymark_001',
    name: 'Daymark Dev',
    role: 'admin',
    scope: 'notes:read notes:write ssh:inspect',
    iss: 'https://auth.daymark.local',
    iat: now - 300,
    exp: now + 7200,
    jti: 'jwt_demo_9f8e7d6c',
  };
  const h = encodeBase64(JSON.stringify(header), true);
  const p = encodeBase64(JSON.stringify(payload), true);
  return `${h}.${p}.demo_signature_not_verified_offline_256bit`;
}

/* ── 3. 正则实验室 ────────────────────────────────────────────────── */

export const REGEX_PRESETS = [
  {
    id: 'phone',
    label: '手机号',
    pattern: '1[3-9]\\d{9}',
    flags: 'g',
    sample: '客服电话：13800138000，备用联系 18612345678（座机 010-88886666 不应命中）。',
  },
  {
    id: 'email',
    label: '邮箱',
    pattern: '([a-zA-Z0-9._%+-]+)@([a-zA-Z0-9.-]+\\.[a-zA-Z]{2,})',
    flags: 'g',
    sample: '抄送：dev.ops@daymark.io、alice_01@company.com.cn，无效地址 test@localhost。',
  },
  {
    id: 'ipv4',
    label: 'IPv4 地址',
    pattern: '\\b(?:(?:25[0-5]|2[0-4]\\d|1\\d\\d|[1-9]?\\d)\\.){3}(?:25[0-5]|2[0-4]\\d|1\\d\\d|[1-9]?\\d)\\b',
    flags: 'g',
    sample: '上游节点 10.0.12.8:6379、公网入口 47.98.120.45，错误配置 999.1.2.3 被忽略。',
  },
  {
    id: 'url',
    label: 'URL 链接',
    pattern: '(https?):\\/\\/([^\\s\\/:]+)(?::(\\d+))?([^\\s?#]*)?',
    flags: 'g',
    sample: '文档 https://docs.daymark.dev:8443/guide/sync 和本地 http://127.0.0.1:8765/api/status。',
  },
  {
    id: 'zh',
    label: '中文字符',
    pattern: '[\\u4e00-\\u9fa5]+',
    flags: 'g',
    sample: 'Daymark 日迹 v2.6.0 支持 Local-First 本地检索与离线工具台。',
  },
  {
    id: 'date',
    label: '日期 YYYY-MM-DD',
    pattern: '(?<year>\\d{4})-(?<month>0[1-9]|1[0-2])-(?<day>0[1-9]|[12]\\d|3[01])',
    flags: 'g',
    sample: '发版窗口：2026-12-28 灰度验证，2026-12-29 正式发布（2026-13-40 非法）。',
  },
  {
    id: 'log',
    label: '日志行解析',
    pattern: '^(\\d{4}-\\d{2}-\\d{2} \\d{2}:\\d{2}:\\d{2}) \\[(INFO|WARNING|ERROR)\\] ([^:]+): (.+)$',
    flags: 'gm',
    sample: '2026-12-29 09:40:06 [INFO] vigil.api: 启动监听 127.0.0.1:8765\n2026-12-29 09:41:12 [ERROR] vigil.ssh: 连接超时 host=prod-01',
  },
  {
    id: 'hex',
    label: 'HEX 色值',
    pattern: '#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\\b',
    flags: 'g',
    sample: '品牌主色 #2563EB，成功 #10B981，告警 #F59E0B，浅灰 #fff。',
  },
];

export function runRegexLab(pattern, flags, text, replaceExpr = '') {
  if (!pattern) return { ok: true, matches: [], segments: [{ text, matchIndex: -1 }], replaced: text };
  const cleanFlags = [...new Set(String(flags || '').split('').filter((f) => 'gimsu'.includes(f)))].join('');
  let re;
  try {
    re = new RegExp(pattern, cleanFlags);
  } catch (e) {
    return { ok: false, error: e.message, matches: [], segments: [{ text, matchIndex: -1 }], replaced: text };
  }

  const matches = [];
  const MAX_MATCHES = 500;
  let truncated = false;

  if (cleanFlags.includes('g')) {
    let m;
    while ((m = re.exec(text)) !== null) {
      matches.push({
        index: matches.length,
        start: m.index,
        end: m.index + m[0].length,
        full: m[0],
        groups: m.slice(1),
        named: m.groups ? { ...m.groups } : null,
      });
      if (m[0].length === 0) re.lastIndex += 1;
      if (matches.length >= MAX_MATCHES) {
        truncated = true;
        break;
      }
    }
  } else {
    const m = re.exec(text);
    if (m) {
      matches.push({
        index: 0,
        start: m.index,
        end: m.index + m[0].length,
        full: m[0],
        groups: m.slice(1),
        named: m.groups ? { ...m.groups } : null,
      });
    }
  }

  const segments = [];
  let cursor = 0;
  for (const item of matches) {
    if (item.start > cursor) {
      segments.push({ text: text.slice(cursor, item.start), matchIndex: -1 });
    }
    if (item.end > item.start) {
      segments.push({ text: text.slice(item.start, item.end), matchIndex: item.index });
    }
    cursor = Math.max(cursor, item.end);
  }
  if (cursor < text.length) {
    segments.push({ text: text.slice(cursor), matchIndex: -1 });
  }

  let replaced = text;
  if (replaceExpr !== '') {
    try {
      replaced = text.replace(new RegExp(pattern, cleanFlags), replaceExpr);
    } catch {
      replaced = text;
    }
  }

  return { ok: true, matches, segments, replaced, truncated };
}

/* ── 4. Cron 5 字段解析器 + 中文语义翻译 + 未来 10 次触发预览 ──────── */

const WEEK_NAMES = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];
const MONTH_ALIASES = {
  JAN: 1, FEB: 2, MAR: 3, APR: 4, MAY: 5, JUN: 6,
  JUL: 7, AUG: 8, SEP: 9, OCT: 10, NOV: 11, DEC: 12,
};
const DOW_ALIASES = {
  SUN: 0, MON: 1, TUE: 2, WED: 3, THU: 4, FRI: 5, SAT: 6,
};

export const CRON_PRESETS = [
  { group: '高频轮询', label: '每 5 分钟', expr: '*/5 * * * *' },
  { group: '高频轮询', label: '每 15 分钟', expr: '*/15 * * * *' },
  { group: '高频轮询', label: '每小时整点', expr: '0 * * * *' },
  { group: '高频轮询', label: '每 2 小时', expr: '0 */2 * * *' },
  { group: '每日定时', label: '每天 09:00（巡检）', expr: '0 9 * * *' },
  { group: '每日定时', label: '每天 18:30（日报）', expr: '30 18 * * *' },
  { group: '每日定时', label: '每天凌晨 03:00', expr: '0 3 * * *' },
  { group: '工作日与周报', label: '工作日 09:00', expr: '0 9 * * 1-5' },
  { group: '工作日与周报', label: '工作日 18:00', expr: '0 18 * * 1-5' },
  { group: '工作日与周报', label: '每周五 17:30（周报）', expr: '30 17 * * 5' },
  { group: '月初月末', label: '每月 1 日 09:00', expr: '0 9 1 * *' },
  { group: '月初月末', label: '每季度首日 09:00', expr: '0 9 1 1,4,7,10 *' },
];

function parseCronField(raw, min, max, aliases = null, wrap7To0 = false) {
  const token = String(raw ?? '').trim().toUpperCase();
  if (!token) throw new Error('字段不能为空');
  const values = new Set();
  const segments = token.split(',');
  const norm = (valStr) => {
    if (aliases && Object.prototype.hasOwnProperty.call(aliases, valStr)) {
      return aliases[valStr];
    }
    if (!/^\d+$/.test(valStr)) throw new Error(`无效数值 "${valStr}"`);
    let n = parseInt(valStr, 10);
    if (wrap7To0 && n === 7) n = 0;
    if (n < min || n > max) throw new Error(`数值 ${n} 超出范围 ${min}-${max}`);
    return n;
  };

  for (const seg of segments) {
    if (!seg) throw new Error('包含空的逗号分段');
    const [rangePart, stepPart, extra] = seg.split('/');
    if (extra !== undefined) throw new Error(`多余的步进符 "${seg}"`);
    let step = 1;
    if (stepPart !== undefined) {
      if (!/^\d+$/.test(stepPart) || parseInt(stepPart, 10) <= 0) {
        throw new Error(`步进值无效 "${stepPart}"`);
      }
      step = parseInt(stepPart, 10);
    }

    if (rangePart === '*') {
      for (let v = min; v <= max; v += step) values.add(v);
    } else if (rangePart.includes('-')) {
      const [aRaw, bRaw, extraDash] = rangePart.split('-');
      if (extraDash !== undefined) throw new Error(`无效范围 "${rangePart}"`);
      let a = norm(aRaw);
      let b = norm(bRaw);
      if (wrap7To0 && b === 0 && a > 0 && bRaw === '7') {
        for (let v = a; v <= 6; v += step) values.add(v);
        if ((7 - a) % step === 0) values.add(0);
      } else {
        if (a > b) throw new Error(`范围起点大于终点 "${rangePart}"`);
        for (let v = a; v <= b; v += step) values.add(v);
      }
    } else {
      const start = norm(rangePart);
      if (stepPart !== undefined) {
        for (let v = start; v <= max; v += step) values.add(v);
      } else {
        values.add(start);
      }
    }
  }
  return { raw: String(raw ?? '').trim(), isWild: token === '*', values };
}

function describeFieldZh(field, unit, nameMap = null) {
  const raw = field.raw;
  if (raw === '*') return '';
  if (/^\*\/(\d+)$/.test(raw)) return `每 ${raw.slice(2)} ${unit}`;
  const list = [...field.values].sort((a, b) => a - b);
  const fmt = (v) => (nameMap ? nameMap[v] : `${v}`);
  if (raw.includes('-') && !raw.includes(',') && !raw.includes('/')) {
    const [a, b] = raw.split('-');
    const na = nameMap ? (nameMap[parseInt(a, 10) % 7] ?? a) : a;
    const nb = nameMap ? (nameMap[parseInt(b, 10) % 7] ?? b) : b;
    return `${na}至${nb}${nameMap ? '' : unit}`;
  }
  return `${list.map(fmt).join('、')}${nameMap ? '' : unit}`;
}

export function parseCronExpression(expr, count = 10, fromDate = new Date()) {
  const parts = String(expr ?? '').trim().split(/\s+/).filter(Boolean);
  if (parts.length !== 5) {
    return {
      ok: false,
      error: parts.length === 6
        ? '检测到 6 段表达式（含秒字段）。标准 Cron 与日迹定时任务使用 5 段格式：分 时 日 月 周。'
        : `需要 5 段空格分隔的字段（分 时 日 月 周），当前为 ${parts.length} 段。`,
      runs: [],
    };
  }

  const labels = ['分钟', '小时', '日期', '月份', '星期'];
  const specs = [
    [0, 59, null, false],
    [0, 23, null, false],
    [1, 31, null, false],
    [1, 12, MONTH_ALIASES, false],
    [0, 6, DOW_ALIASES, true],
  ];
  const parsed = [];
  for (let i = 0; i < 5; i += 1) {
    try {
      parsed.push(parseCronField(parts[i], ...specs[i]));
    } catch (e) {
      return { ok: false, error: `${labels[i]}字段（第 ${i + 1} 段 "${parts[i]}"）有误：${e.message}`, runs: [] };
    }
  }

  const [minF, hourF, domF, monF, dowF] = parsed;
  const pad2 = (n) => String(n).padStart(2, '0');

  // 生成简洁自然的中文语义描述
  const chunks = [];
  if (!monF.isWild) chunks.push(`每年 ${describeFieldZh(monF, '月')}`);
  if (!domF.isWild && !dowF.isWild) {
    chunks.push(`当日期为 ${describeFieldZh(domF, '日')} 或 ${describeFieldZh(dowF, '', WEEK_NAMES)}`);
  } else if (!domF.isWild) {
    chunks.push(`${monF.isWild ? '每月 ' : ''}${describeFieldZh(domF, '日')}`);
  } else if (!dowF.isWild) {
    if (dowF.raw === '1-5') chunks.push('每个工作日（周一至周五）');
    else if (dowF.raw === '0,6' || dowF.raw === '6,0') chunks.push('每个周末（周六、周日）');
    else chunks.push(`每${describeFieldZh(dowF, '', WEEK_NAMES)}`);
  }

  if (hourF.isWild && minF.isWild) {
    chunks.push('每分钟');
  } else if (hourF.isWild && /^\*\/(\d+)$/.test(minF.raw)) {
    chunks.push(`每隔 ${minF.raw.slice(2)} 分钟`);
  } else if (hourF.isWild) {
    chunks.push(`每小时第 ${[...minF.values].sort((a, b) => a - b).join('、')} 分`);
  } else if (/^\*\/(\d+)$/.test(hourF.raw)) {
    const mins = [...minF.values].sort((a, b) => a - b);
    const minStr = mins.length === 1 && mins[0] === 0 ? '整点' : `第 ${mins.join('、')} 分`;
    chunks.push(`每隔 ${hourF.raw.slice(2)} 小时的${minStr}`);
  } else {
    const hours = [...hourF.values].sort((a, b) => a - b);
    const mins = [...minF.values].sort((a, b) => a - b);
    if (hours.length <= 4 && mins.length <= 3) {
      const times = [];
      for (const h of hours) {
        for (const m of mins) times.push(`${pad2(h)}:${pad2(m)}`);
      }
      if (!chunks.length) chunks.push('每天');
      chunks.push(times.join('、'));
    } else {
      if (!chunks.length) chunks.push('每天');
      chunks.push(`${describeFieldZh(hourF, '点')} ${minF.isWild ? '每分钟' : describeFieldZh(minF, '分')}`);
    }
  }
  const summary = `${chunks.join(' ')} 执行`;

  // 计算未来 N 次触发时间（最多向后扫描 4 年）
  const runs = [];
  const cursor = new Date(fromDate.getTime());
  cursor.setSeconds(0, 0);
  cursor.setMinutes(cursor.getMinutes() + 1);
  const maxYear = cursor.getFullYear() + 4;
  let guard = 0;

  while (runs.length < count && cursor.getFullYear() <= maxYear && guard < 300000) {
    guard += 1;
    if (!monF.values.has(cursor.getMonth() + 1)) {
      cursor.setMonth(cursor.getMonth() + 1, 1);
      cursor.setHours(0, 0, 0, 0);
      continue;
    }
    const domMatch = domF.values.has(cursor.getDate());
    const dowMatch = dowF.values.has(cursor.getDay());
    const dayOk = (!domF.isWild && !dowF.isWild)
      ? (domMatch || dowMatch)
      : (domMatch && dowMatch);
    if (!dayOk) {
      cursor.setDate(cursor.getDate() + 1);
      cursor.setHours(0, 0, 0, 0);
      continue;
    }
    if (!hourF.values.has(cursor.getHours())) {
      cursor.setHours(cursor.getHours() + 1, 0, 0, 0);
      continue;
    }
    if (!minF.values.has(cursor.getMinutes())) {
      cursor.setMinutes(cursor.getMinutes() + 1, 0, 0);
      continue;
    }
    const ts = cursor.getTime();
    runs.push({
      ts,
      text: `${cursor.getFullYear()}-${pad2(cursor.getMonth() + 1)}-${pad2(cursor.getDate())} ${pad2(cursor.getHours())}:${pad2(cursor.getMinutes())}`,
      weekday: WEEK_NAMES[cursor.getDay()],
      relative: formatDurationZh((ts - fromDate.getTime()) / 1000) + '后',
    });
    cursor.setMinutes(cursor.getMinutes() + 1, 0, 0);
  }

  return {
    ok: true,
    fields: parts,
    summary,
    runs,
  };
}

/* ── 5. 哈希（纯 JS MD5 + WebCrypto SHA / HMAC） ──────────────────── */

const MD5_S = [
  7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22,
  5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20,
  4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23,
  6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21,
];
const MD5_K = Array.from({ length: 64 }, (_, i) => Math.floor(Math.abs(Math.sin(i + 1)) * 0x100000000) >>> 0);

export function md5Bytes(inputBytes) {
  const bytes = inputBytes instanceof Uint8Array ? inputBytes : new Uint8Array(inputBytes);
  const bitLen = bytes.length * 8;
  const padLen = (((bytes.length + 8) >> 6) + 1) * 64;
  const buf = new Uint8Array(padLen);
  buf.set(bytes);
  buf[bytes.length] = 0x80;
  const dv = new DataView(buf.buffer);
  dv.setUint32(padLen - 8, bitLen >>> 0, true);
  dv.setUint32(padLen - 4, Math.floor(bitLen / 0x100000000) >>> 0, true);

  let a0 = 0x67452301;
  let b0 = 0xefcdab89;
  let c0 = 0x98badcfe;
  let d0 = 0x10325476;
  const M = new Uint32Array(16);

  for (let off = 0; off < padLen; off += 64) {
    for (let j = 0; j < 16; j += 1) M[j] = dv.getUint32(off + j * 4, true);
    let A = a0;
    let B = b0;
    let C = c0;
    let D = d0;
    for (let i = 0; i < 64; i += 1) {
      let F;
      let g;
      if (i < 16) {
        F = (B & C) | (~B & D);
        g = i;
      } else if (i < 32) {
        F = (D & B) | (~D & C);
        g = (5 * i + 1) % 16;
      } else if (i < 48) {
        F = B ^ C ^ D;
        g = (3 * i + 5) % 16;
      } else {
        F = C ^ (B | ~D);
        g = (7 * i) % 16;
      }
      const sum = (A + F + MD5_K[i] + M[g]) >>> 0;
      const rot = (sum << MD5_S[i]) | (sum >>> (32 - MD5_S[i]));
      A = D;
      D = C;
      C = B;
      B = (B + rot) >>> 0;
    }
    a0 = (a0 + A) >>> 0;
    b0 = (b0 + B) >>> 0;
    c0 = (c0 + C) >>> 0;
    d0 = (d0 + D) >>> 0;
  }

  const out = new Uint8Array(16);
  const outView = new DataView(out.buffer);
  outView.setUint32(0, a0, true);
  outView.setUint32(4, b0, true);
  outView.setUint32(8, c0, true);
  outView.setUint32(12, d0, true);
  return bytesToHex(out);
}

function bytesToHex(buf) {
  const arr = buf instanceof Uint8Array ? buf : new Uint8Array(buf);
  let hex = '';
  for (let i = 0; i < arr.length; i += 1) {
    hex += arr[i].toString(16).padStart(2, '0');
  }
  return hex;
}

export async function computeHashes(inputBytes, hmacKey = '') {
  const bytes = inputBytes instanceof Uint8Array ? inputBytes : utf8Encoder.encode(String(inputBytes ?? ''));
  const res = {
    MD5: md5Bytes(bytes),
    'SHA-1': '',
    'SHA-256': '',
    'SHA-512': '',
  };
  if (globalThis.crypto?.subtle) {
    const [s1, s256, s512] = await Promise.all([
      crypto.subtle.digest('SHA-1', bytes),
      crypto.subtle.digest('SHA-256', bytes),
      crypto.subtle.digest('SHA-512', bytes),
    ]);
    res['SHA-1'] = bytesToHex(s1);
    res['SHA-256'] = bytesToHex(s256);
    res['SHA-512'] = bytesToHex(s512);

    if (hmacKey) {
      const keyBytes = utf8Encoder.encode(hmacKey);
      const sign = async (algo) => {
        const key = await crypto.subtle.importKey('raw', keyBytes, { name: 'HMAC', hash: algo }, false, ['sign']);
        const sig = await crypto.subtle.sign('HMAC', key, bytes);
        return bytesToHex(sig);
      };
      res['HMAC-SHA1'] = await sign('SHA-1');
      res['HMAC-SHA256'] = await sign('SHA-256');
      res['HMAC-SHA512'] = await sign('SHA-512');
    }
  }
  return res;
}

/* ── 6. UUID / ULID / 安全随机密钥 ────────────────────────────────── */

const CROCKFORD = '0123456789ABCDEFGHJKMNPQRSTVWXYZ';

export function generateUuidV4({ hyphens = true, upper = false } = {}) {
  let out;
  if (globalThis.crypto?.randomUUID) {
    out = crypto.randomUUID();
  } else {
    const b = new Uint8Array(16);
    crypto.getRandomValues(b);
    b[6] = (b[6] & 0x0f) | 0x40;
    b[8] = (b[8] & 0x3f) | 0x80;
    const h = bytesToHex(b);
    out = `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
  }
  if (!hyphens) out = out.replace(/-/g, '');
  return upper ? out.toUpperCase() : out.toLowerCase();
}

export function generateUlid(now = Date.now()) {
  let t = Math.floor(now);
  let timeStr = '';
  for (let i = 0; i < 10; i += 1) {
    timeStr = CROCKFORD[t % 32] + timeStr;
    t = Math.floor(t / 32);
  }
  const rand = new Uint8Array(16);
  crypto.getRandomValues(rand);
  let randStr = '';
  for (let i = 0; i < 16; i += 1) {
    randStr += CROCKFORD[rand[i] & 31];
  }
  return timeStr + randStr;
}

export function generateSecretKey(length = 32, format = 'base64url') {
  const len = Math.max(8, Math.min(128, Number(length) || 32));
  if (format === 'hex') {
    const bytes = new Uint8Array(Math.ceil(len / 2));
    crypto.getRandomValues(bytes);
    return bytesToHex(bytes).slice(0, len);
  }
  if (format === 'base64url') {
    const bytes = new Uint8Array(Math.ceil((len * 3) / 4));
    crypto.getRandomValues(bytes);
    let bin = '';
    for (let i = 0; i < bytes.length; i += 1) bin += String.fromCharCode(bytes[i]);
    return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '').slice(0, len);
  }
  const alphabet = format === 'strong'
    ? 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789!@#$%^&*-_=+'
    : 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789';
  const bytes = new Uint8Array(len * 2);
  crypto.getRandomValues(bytes);
  let out = '';
  for (let i = 0; i < bytes.length && out.length < len; i += 1) {
    const maxValid = Math.floor(256 / alphabet.length) * alphabet.length;
    if (bytes[i] < maxValid) out += alphabet[bytes[i] % alphabet.length];
  }
  return out.slice(0, len);
}

/* ── 7. HEX / RGB / HSL 色值转换与 WCAG 对比度 ───────────────────── */

export function clamp(n, min, max) {
  return Math.min(max, Math.max(min, n));
}

export function rgbToHex(r, g, b) {
  const p = (v) => clamp(Math.round(v), 0, 255).toString(16).padStart(2, '0');
  return `#${p(r)}${p(g)}${p(b)}`.toUpperCase();
}

export function hexToRgb(hex) {
  const clean = String(hex ?? '').trim().replace(/^#/, '');
  if (/^[0-9a-fA-F]{3}$/.test(clean)) {
    return {
      r: parseInt(clean[0] + clean[0], 16),
      g: parseInt(clean[1] + clean[1], 16),
      b: parseInt(clean[2] + clean[2], 16),
      a: 1,
    };
  }
  if (/^[0-9a-fA-F]{6}$/.test(clean)) {
    return {
      r: parseInt(clean.slice(0, 2), 16),
      g: parseInt(clean.slice(2, 4), 16),
      b: parseInt(clean.slice(4, 6), 16),
      a: 1,
    };
  }
  if (/^[0-9a-fA-F]{8}$/.test(clean)) {
    return {
      r: parseInt(clean.slice(0, 2), 16),
      g: parseInt(clean.slice(2, 4), 16),
      b: parseInt(clean.slice(4, 6), 16),
      a: Math.round((parseInt(clean.slice(6, 8), 16) / 255) * 100) / 100,
    };
  }
  return null;
}

export function rgbToHsl(r, g, b) {
  const rn = clamp(r, 0, 255) / 255;
  const gn = clamp(g, 0, 255) / 255;
  const bn = clamp(b, 0, 255) / 255;
  const max = Math.max(rn, gn, bn);
  const min = Math.min(rn, gn, bn);
  const l = (max + min) / 2;
  let h = 0;
  let s = 0;
  if (max !== min) {
    const d = max - min;
    s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
    if (max === rn) h = ((gn - bn) / d + (gn < bn ? 6 : 0)) / 6;
    else if (max === gn) h = ((bn - rn) / d + 2) / 6;
    else h = ((rn - gn) / d + 4) / 6;
  }
  return { h: Math.round(h * 360), s: Math.round(s * 100), l: Math.round(l * 100) };
}

export function hslToRgb(h, s, l) {
  const hn = (((Number(h) || 0) % 360) + 360) % 360 / 360;
  const sn = clamp(Number(s) || 0, 0, 100) / 100;
  const ln = clamp(Number(l) || 0, 0, 100) / 100;
  if (sn === 0) {
    const v = Math.round(ln * 255);
    return { r: v, g: v, b: v };
  }
  const hue2rgb = (p, q, t) => {
    let tt = t;
    if (tt < 0) tt += 1;
    if (tt > 1) tt -= 1;
    if (tt < 1 / 6) return p + (q - p) * 6 * tt;
    if (tt < 1 / 2) return q;
    if (tt < 2 / 3) return p + (q - p) * (2 / 3 - tt) * 6;
    return p;
  };
  const q = ln < 0.5 ? ln * (1 + sn) : ln + sn - ln * sn;
  const p = 2 * ln - q;
  return {
    r: Math.round(hue2rgb(p, q, hn + 1 / 3) * 255),
    g: Math.round(hue2rgb(p, q, hn) * 255),
    b: Math.round(hue2rgb(p, q, hn - 1 / 3) * 255),
  };
}

export function contrastRatio(rgbA, rgbB) {
  const lum = ({ r, g, b }) => {
    const ch = [r, g, b].map((v) => {
      const n = v / 255;
      return n <= 0.03928 ? n / 12.92 : ((n + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
  };
  const l1 = lum(rgbA);
  const l2 = lum(rgbB);
  return Math.round(((Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05)) * 100) / 100;
}

export function formatBytesCompact(n) {
  const v = Number(n) || 0;
  if (v < 1024) return `${v} B`;
  if (v < 1024 * 1024) return `${(v / 1024).toFixed(1)} KB`;
  return `${(v / (1024 * 1024)).toFixed(2)} MB`;
}
