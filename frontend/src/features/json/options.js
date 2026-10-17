/* JSON 工作台的常量、示例与选项存取（页面与空态共用）。 */

export const OPT_KEY = 'vigil_json_opts';
export const DATA_LIMIT = 32 * 1024 * 1024;
export const DEFAULT_OPTS = { indent: 2, jsonl: 'auto', lenient: false, tab: 'tree', split: 56 };

export const MODE_TABS = [
  { value: 'edit', label: '编辑' },
  { value: 'diff', label: '结构对比' },
  { value: 'batch', label: '批量处理' },
];

export const INSPECT_TABS = [
  { value: 'tree', label: '树视图' },
  { value: 'query', label: '查询' },
  { value: 'convert', label: '转换' },
  { value: 'schema', label: '校验' },
  { value: 'stats', label: '统计' },
];

export const SAMPLE_API = `{
  "code": 0,
  "message": "ok",
  "data": {
    "user": { "id": 10086, "name": "日迹", "vip": true },
    "items": [
      { "id": 1, "title": "写周报", "status": "done", "score": 92 },
      { "id": 2, "title": "整理 JSON 工作台", "status": "doing", "score": 76 },
      { "id": 3, "title": "早睡", "status": "todo", "score": null }
    ],
    "total": 3
  }
}`;

export const SAMPLE_CONFIG = `{
  // JSONC：宽松模式允许注释与尾逗号
  "name": "daymark",
  "version": "1.0.0",
  "server": { "host": "127.0.0.1", "port": 8686 },
  "features": ["records", "todo", "novel", "files"],
  "debug": false,
}`;

export const SAMPLE_JSONL = `{"id":1,"name":"alpha","score":91}
{"id":2,"name":"beta","score":78}
{"id":3,"name":"gamma","score":85}`;

export const SAMPLES = [
  { key: 'api', label: 'API 响应示例', name: 'api-response.json', text: SAMPLE_API },
  { key: 'config', label: 'JSONC 配置示例', name: 'config.jsonc', text: SAMPLE_CONFIG },
  { key: 'jsonl', label: 'JSONL 示例', name: 'records.jsonl', text: SAMPLE_JSONL },
];

export function loadOpts() {
  try {
    const raw = JSON.parse(localStorage.getItem(OPT_KEY) || '{}');
    return {
      indent: raw.indent === 4 || raw.indent === '\t' ? raw.indent : 2,
      jsonl: ['auto', 'json', 'jsonl'].includes(raw.jsonl) ? raw.jsonl : 'auto',
      lenient: !!raw.lenient,
      tab: INSPECT_TABS.some((x) => x.value === raw.tab) ? raw.tab : 'tree',
      split: Math.max(32, Math.min(72, Number(raw.split) || 56)),
    };
  } catch {
    return DEFAULT_OPTS;
  }
}

export function docStatusText(doc) {
  if (doc.status === 'parsing') return '解析中';
  if (doc.status === 'empty') return '等待输入';
  if (doc.status === 'error') return '解析失败';
  if (doc.status === 'large') return '大文档 · 仅统计';
  if (doc.result?.mode === 'jsonl') return `JSONL · ${doc.result.jsonl?.total || 0} 行`;
  return 'JSON 有效';
}

export function docTone(doc) {
  if (doc.status === 'parsing') return 'busy';
  if (doc.status === 'error') return 'error';
  if (doc.status === 'empty') return 'idle';
  if (doc.status === 'large') return 'warn';
  return 'ok';
}

export function jsonlOption(value) {
  if (value === 'json') return false;
  if (value === 'jsonl') return true;
  return 'auto';
}
