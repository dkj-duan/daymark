/**
 * 剪贴板智能敏感凭据识别、脱敏预览与 {{var}} 变量模板纯函数工具。
 */

export const CLIP_TEMPLATES_KEY = 'vigil_clip_templates_v1';

export const DEFAULT_CLIP_TEMPLATES = [
  {
    id: 'tpl-troubleshoot',
    name: '线上排障简报',
    body: '【现象】{{issue}}\n【影响范围】{{scope}}\n【定位原因】{{cause}}\n【处理方案】{{fix}}',
  },
  {
    id: 'tpl-curl-bearer',
    name: 'Bearer 调试请求',
    body: 'curl -sS -H "Authorization: Bearer {{token}}" "{{url}}"',
  },
  {
    id: 'tpl-sql-check',
    name: '只读排查 SQL',
    body: 'SELECT * FROM {{table}} WHERE {{column}} = \'{{value}}\' ORDER BY id DESC LIMIT 20;',
  },
  {
    id: 'tpl-release-note',
    name: '发版通知模板',
    body: '【发版通知】{{service}} {{version}} 已发布\n变更内容：{{changes}}\n回归验证：{{verify}}',
  },
];

const SECRET_PATTERNS = [
  {
    kind: 'private_key',
    label: '私钥内容',
    re: /-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----/,
  },
  {
    kind: 'jwt',
    label: 'JWT 令牌',
    re: /\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b/,
  },
  {
    kind: 'api_key',
    label: 'API 密钥',
    re: /(?:^|[\s"'=:,;({\[])(?:AQ\.[A-Za-z0-9._~+/=-]{12,}|tf[._-][A-Za-z0-9._-]{10,}|tf(?=[A-Za-z0-9._-]*(?:\d|[A-Z]))[A-Za-z0-9._-]{14,}|(?:sk|pk|rk|csk|pplx|nvapi|tvly|ms|ds)-[A-Za-z0-9._-]{12,}|(?:ghp|gho|ghu|ghs|glpat|gsk|hf|r8|tfp|tfr)_[A-Za-z0-9._-]{12,}|github_pat_[A-Za-z0-9_]{16,}|AKIA[0-9A-Z]{16}|LTAI[A-Za-z0-9]{14,}|xox[baprs]-[A-Za-z0-9-]{14,}|AIza[0-9A-Za-z_-]{24,}|ya29\.[A-Za-z0-9._-]{20,})(?=$|[\s"',;)}\]])/,
  },
  {
    kind: 'bearer',
    label: '认证令牌',
    re: /\b(?:Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{12,}\b/i,
  },
  {
    kind: 'db_uri',
    label: '含密连接串',
    re: /\b(?:mysql|postgres(?:ql)?|mongodb(?:\+srv)?|redis|amqp):\/\/[^:\s/]*:[^@\s/]{3,}@[^\s]+/i,
  },
  {
    kind: 'kv_secret',
    label: '密码/密钥配置',
    re: /(?:(?:^|[\s&;,{"'【（(])(?:password|passwd|pwd|pass|secret|api_?key|access_?key|private_?key|client_?secret|app_?secret|token)|(?:密码|口令|密钥|秘钥|令牌))\s*[:：=]\s*["']?([^\s"',;}{）)】]{6,})["']?/i,
  },
];

export function detectSecret(text) {
  const src = String(text || '');
  if (!src || src.length < 9) return { isSecret: false, kind: '', label: '' };
  // 过长的普通日志/文档不做误报，只检查 20KB 以内内容
  const sample = src.length > 20000 ? src.slice(0, 20000) : src;
  for (const rule of SECRET_PATTERNS) {
    if (rule.re.test(sample)) {
      return { isSecret: true, kind: rule.kind, label: rule.label };
    }
  }
  return { isSecret: false, kind: '', label: '' };
}

export function maskSecretText(text) {
  const src = String(text || '');
  if (!src) return '';
  if (/-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----/.test(src)) {
    return '-----BEGIN PRIVATE KEY----- •••••••• (已隐藏敏感私钥) -----END PRIVATE KEY-----';
  }
  let out = src;
  out = out.replace(
    /(^|[\s"'=:,;({\[])(AQ\.[A-Za-z0-9._~+/=-]{3})[A-Za-z0-9._~+/=-]{6,}([A-Za-z0-9._~+/=-]{3})(?=$|[\s"',;)}\]])/g,
    '$1$2••••••••$3',
  );
  out = out.replace(
    /(^|[\s"'=:,;({\[])(tf(?:[._-][A-Za-z0-9]{2}|(?=[A-Za-z0-9._-]*(?:\d|[A-Z]))[A-Za-z0-9]{2}))[A-Za-z0-9._-]{6,}([A-Za-z0-9._-]{3})(?=$|[\s"',;)}\]])/g,
    '$1$2••••••••$3',
  );
  out = out.replace(
    /\b((?:sk|pk|rk|csk|pplx|nvapi|tvly|ms|ds)-[A-Za-z0-9_-]{3})[A-Za-z0-9._-]{6,}([A-Za-z0-9._-]{3})\b/g,
    '$1••••••••$2',
  );
  out = out.replace(
    /\b((?:ghp|gho|ghu|ghs|glpat|gsk|hf|r8|tfp|tfr)_|github_pat_|AKIA|LTAI|xox[baprs]-|AIza|ya29\.)[A-Za-z0-9._-]{8,}([A-Za-z0-9._-]{3})\b/g,
    '$1••••••••$2',
  );
  out = out.replace(
    /\b(eyJ[A-Za-z0-9_-]{6})[A-Za-z0-9_-]*\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b/g,
    '$1••••.••••.••••',
  );
  out = out.replace(
    /\b((?:Bearer|Basic)\s+)([A-Za-z0-9._~+/=-]{4})[A-Za-z0-9._~+/=-]{5,}([A-Za-z0-9._~+/=-]{3})\b/gi,
    '$1$2••••••••$3',
  );
  out = out.replace(
    /\b((?:mysql|postgres(?:ql)?|mongodb(?:\+srv)?|redis|amqp):\/\/[^:\s/]*:)([^@\s/]{3,})(@)/gi,
    '$1••••••••$3',
  );
  out = out.replace(
    /((?:password|passwd|pwd|pass|secret|api_?key|access_?key|private_?key|client_?secret|app_?secret|token|密码|口令|密钥|秘钥|令牌)\s*[:：=]\s*["']?)([^\s"',;}{）)】]{2})([^\s"',;}{）)】]{2,})([^\s"',;}{）)】]{2})(["']?)/gi,
    '$1$2••••••$4$5',
  );
  if (out === src && src.length > 8) {
    return `${src.slice(0, 4)}••••••••${src.slice(-3)}`;
  }
  return out;
}

export function extractTemplateVars(text) {
  const src = String(text || '');
  const seen = new Set();
  const out = [];
  const re = /\{\{\s*([A-Za-z0-9_\u4e00-\u9fa5.-]+)\s*\}\}/g;
  let m;
  while ((m = re.exec(src)) !== null) {
    const k = m[1];
    if (!seen.has(k)) {
      seen.add(k);
      out.push(k);
    }
  }
  return out;
}

export function renderTemplateVars(text, values) {
  const map = values || {};
  return String(text || '').replace(/\{\{\s*([A-Za-z0-9_\u4e00-\u9fa5.-]+)\s*\}\}/g, (full, key) => {
    const val = map[key];
    return val !== undefined && val !== null && String(val) !== '' ? String(val) : full;
  });
}

export function loadClipTemplates() {
  try {
    const raw = localStorage.getItem(CLIP_TEMPLATES_KEY);
    if (raw) {
      const arr = JSON.parse(raw);
      if (Array.isArray(arr) && arr.length) return arr;
    }
  } catch { /* ignore */ }
  return DEFAULT_CLIP_TEMPLATES;
}
