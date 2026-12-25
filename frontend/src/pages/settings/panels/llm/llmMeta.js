export const CONTEXT_PRESETS = [['256K', 256000], ['512K', 512000], ['1M', 1000000]];
export const OUTPUT_PRESETS = [['32K', 32000], ['64K', 64000], ['128K', 128000]];

export const GROUP_META = [
  { key: 'all', label: '全部' },
  { key: 'cn', label: '国内主流' },
  { key: 'agg', label: '聚合网关' },
  { key: 'intl', label: '海外主流' },
  { key: 'local', label: '本地部署' },
  { key: 'custom', label: '自定义' },
];

export const GROUP_BADGE = {
  cn: { bg: '#eff6ff', color: '#2563eb', text: '国内' },
  agg: { bg: '#f5f3ff', color: '#7c3aed', text: '聚合' },
  intl: { bg: '#ecfdf5', color: '#059669', text: '海外' },
  local: { bg: '#fff7ed', color: '#ea580c', text: '本地' },
  custom: { bg: '#f1f5f9', color: '#475569', text: '自定义' },
};

export const newId = () => `c${Math.random().toString(16).slice(2, 10)}`;

export function hostOf(url) {
  try {
    return new URL(url).host;
  } catch {
    return url || '自定义地址';
  }
}

export function monogramOf(p) {
  const s = String(p.id || p.label || '?');
  if (/^deepseek/i.test(s)) return 'DS';
  if (/^qwen/i.test(s)) return 'QW';
  if (/^zhipu/i.test(s)) return 'ZP';
  if (/^moonshot/i.test(s)) return 'KM';
  if (/^doubao/i.test(s)) return 'DB';
  if (/^mimo/i.test(s)) return 'MM';
  if (/^minimax/i.test(s)) return 'MX';
  if (/^stepfun/i.test(s)) return 'SF';
  if (/^hunyuan/i.test(s)) return 'HY';
  if (/^qianfan/i.test(s)) return 'QF';
  if (/^yi$/i.test(s)) return 'YI';
  if (/^baichuan/i.test(s)) return 'BC';
  if (/^siliconflow/i.test(s)) return 'SF';
  if (/^openrouter/i.test(s)) return 'OR';
  if (/^modelscope/i.test(s)) return 'MS';
  if (/^openai/i.test(s)) return 'OA';
  if (/^gemini/i.test(s)) return 'GM';
  if (/^xai/i.test(s)) return 'X';
  if (/^groq/i.test(s)) return 'GQ';
  if (/^mistral/i.test(s)) return 'MI';
  if (/^together/i.test(s)) return 'TG';
  if (/^fireworks/i.test(s)) return 'FW';
  if (/^cohere/i.test(s)) return 'CO';
  if (/^ollama/i.test(s)) return 'OL';
  if (/^lmstudio/i.test(s)) return 'LM';
  return 'AI';
}
