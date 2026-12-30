/**
 * SSH 环境标签元数据、快捷命令变量模板与终端选中文本智能识别（纯函数，不含 JSX）。
 */

export const ENV_OPTIONS = [
  { value: '', label: '未标注', short: '', tone: '' },
  { value: 'prod', label: '生产环境 (Prod)', short: '生产', tone: 'danger' },
  { value: 'staging', label: '预发环境 (Staging)', short: '预发', tone: 'warn' },
  { value: 'test', label: '测试环境 (Test)', short: '测试', tone: 'blue' },
  { value: 'dev', label: '开发环境 (Dev)', short: '开发', tone: 'green' },
];

const ENV_MAP = new Map(ENV_OPTIONS.map((it) => [it.value, it]));

export function envMeta(tag) {
  return ENV_MAP.get(String(tag || '').toLowerCase()) || ENV_OPTIONS[0];
}

export function isProdEnv(tag) {
  return String(tag || '').toLowerCase() === 'prod';
}

const VAR_RE = /\{\{\s*([A-Za-z_][A-Za-z0-9_.-]*)\s*\}\}/g;

export function extractSnipVars(command) {
  const seen = [];
  const src = String(command || '');
  let m;
  VAR_RE.lastIndex = 0;
  while ((m = VAR_RE.exec(src)) !== null) {
    if (!seen.includes(m[1])) seen.push(m[1]);
  }
  return seen;
}

export function renderSnipVars(command, values) {
  const map = values || {};
  return String(command || '').replace(VAR_RE, (_, key) => String(map[key] ?? ''));
}

const URL_RE = /^https?:\/\/[^\s"'<>]+$/i;
const IPV4_RE = /^(?:(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\.){3}(?:25[0-5]|2[0-4]\d|[01]?\d\d?)$/;
const PATH_RE = /^\/(?:[A-Za-z0-9._-]+\/?)+$/;
const PORT_RE = /^(?:port\s*[:=]?\s*|:)?(\d{2,5})$/i;

export function detectSelectionTarget(raw) {
  const text = String(raw || '').trim();
  if (!text || text.includes('\n') || text.length > 260) return null;
  if (URL_RE.test(text)) return { kind: 'url', value: text };
  if (IPV4_RE.test(text)) return { kind: 'ip', value: text };
  if (PATH_RE.test(text)) return { kind: 'path', value: text };
  const pm = text.match(PORT_RE);
  if (pm) {
    const p = Number(pm[1]);
    if (p >= 1 && p <= 65535) return { kind: 'port', value: String(p) };
  }
  return null;
}

export function nextReconnectDelay(attempt) {
  // 指数退避：3s -> 6s -> 12s -> 24s -> 30s
  return Math.min(30, 3 * (2 ** Math.max(0, attempt)));
}
