export const EFFORTS = ['low', 'medium', 'high', 'xhigh', 'max'];
export const TOKEN_CHOICES = [2000, 4000, 8000, 16000, 32000, 64000, 128000];
export const TOKEN_LABEL = (value) => (
  value >= 1000000 ? `${value / 1000000}M`
    : value >= 1000 ? `${value / 1000}K` : String(value)
);
export const TEMPERATURE_OPTIONS = [-1, 0, 0.2, 0.3, 0.5, 0.7, 1, 1.5].map((value) => ({
  value, label: value < 0 ? '功能默认' : value.toFixed(1),
}));
export const AUTO_LIMIT_OPTIONS = {
  timeout_sec: [0, 30, 60, 120, 300, 600],
  flow_turns: [0, 3, 5, 8, 10, 20],
  tool_calls: [0, 4, 8, 12, 20, 50, 100],
  tool_turns: [0, 3, 6, 10, 20, 30],
  max_repairs: [0, 1, 2, 3, 5, 10],
  max_nodes: [0, 10, 30, 50, 100, 200],
  max_edges: [0, 20, 60, 100, 200, 400],
};
export const PROFILE_PRESETS = {
  persona_role: ['软件工程师', '全栈工程师', '产品经理', '项目负责人', '测试工程师', '运维工程师'],
  persona_audience: ['项目经理 / 团队', '管理层', '开发团队', '客户', '自己留档'],
  persona_style: ['结论先行、简洁清晰', '正式书面、客观准确', '技术细节充分', '轻松口语、易读易懂'],
};

export const TRANSLATE_PROVIDERS = {
  youdao: {
    label: '有道智云',
    short: '有道翻译',
    speed: '~0.2s',
    signup: 'https://ai.youdao.com/',
    signupTip: '打开有道智云控制台申请应用 Key（新用户赠体验包）',
    fields: [
      { key: 'app_key', label: 'AppKey', placeholder: '输入有道应用 ID / AppKey' },
      { key: 'app_secret', label: 'AppSecret', placeholder: '输入有道应用密钥', secret: true },
    ],
  },
  baidu: {
    label: '百度翻译',
    short: '百度翻译',
    speed: '~0.25s',
    signup: 'https://fanyi-api.baidu.com/',
    signupTip: '打开百度翻译开放平台申请免费 Key（个人版每月 100 万字符免费）',
    fields: [
      { key: 'app_id', label: 'AppID', placeholder: '输入百度翻译 AppID' },
      { key: 'secret_key', label: '密钥', placeholder: '输入百度翻译密钥', secret: true },
    ],
  },
  tencent: {
    label: '腾讯机器翻译',
    short: '腾讯翻译',
    speed: '~0.2s',
    signup: 'https://console.cloud.tencent.com/tmt',
    signupTip: '打开腾讯云 TMT 控制台开通（每月 500 万字符免费）',
    fields: [
      { key: 'secret_id', label: 'SecretId', placeholder: '输入腾讯云 SecretId' },
      { key: 'secret_key', label: 'SecretKey', placeholder: '输入腾讯云 SecretKey', secret: true },
    ],
  },
  google: {
    label: 'Google 翻译',
    short: 'Google 翻译',
    speed: '~0.3s',
    signup: 'https://console.cloud.google.com/apis/library/translate.googleapis.com',
    signupTip: '打开 Google Cloud 启用 Translation API（需代理，每月 50 万字符免费）',
    fields: [
      { key: 'api_key', label: 'API Key', placeholder: '输入 Google Cloud API Key', secret: true },
    ],
  },
};

export function openExternalUrl(url) {
  window.open(url, '_blank', 'noopener,noreferrer');
}

export function selectOptions(values, unit = '', current) {
  const choices = current > 0 && !values.includes(current)
    ? [...values, current].sort((a, b) => a - b) : values;
  return choices.map((value) => ({
    value, label: value === 0 ? '使用默认' : `${value.toLocaleString()}${unit}`,
  }));
}

export function sceneConfig(settings, scene, kind) {
  if (scene === 'report') {
    return {
      ...(settings?.report?.llm_by_kind?.[kind] || {}),
      compress_at: settings?.llm?.compress_at || 0,
    };
  }
  if (scene === 'devlog') {
    return {
      ...(settings?.devlog?.llm || {}),
      prompt: settings?.devlog?.prompt || '',
      examples: settings?.devlog?.examples || '',
      compress_at: settings?.llm?.compress_at || 0,
    };
  }
  const value = settings?.ai?.[scene] || {};
  return ['ssh', 'auto'].includes(scene)
    ? { ...value, compress_at: settings?.llm?.compress_at || 0 } : value;
}

export function updateBody(scene, kind, patch) {
  if (scene === 'report') {
    const { compress_at, ...report } = patch;
    return {
      report: { llm_by_kind: { [kind]: report } },
      ...(compress_at !== undefined ? { llm: { compress_at } } : {}),
    };
  }
  if (scene === 'devlog') {
    const { prompt, examples, compress_at, ...llm } = patch;
    return {
      devlog: {
        llm,
        ...(prompt !== undefined ? { prompt } : {}),
        ...(examples !== undefined ? { examples } : {}),
      },
      ...(compress_at !== undefined ? { llm: { compress_at } } : {}),
    };
  }
  const { compress_at, ...ai } = patch;
  return {
    ai: { [scene]: ai },
    ...(compress_at !== undefined ? { llm: { compress_at } } : {}),
  };
}
