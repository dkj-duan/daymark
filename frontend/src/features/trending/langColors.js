/**
 * GitHub 热榜纯工具函数与常量（无 JSX）。
 */

export const LANG_COLORS = {
  Python: '#3572A5',
  TypeScript: '#3178c6',
  JavaScript: '#f1e05a',
  Rust: '#dea584',
  Go: '#00ADD8',
  Java: '#b07219',
  'C++': '#f34b7d',
  C: '#555555',
  'C#': '#178600',
  Ruby: '#701516',
  PHP: '#4F5D95',
  Swift: '#F05138',
  Kotlin: '#A97BFF',
  Dart: '#00B4AB',
  Shell: '#89e051',
  Vue: '#41b883',
  Svelte: '#ff3e00',
  HTML: '#e34c26',
  CSS: '#563d7c',
  Jupyter: '#DA5B0B',
  'Jupyter Notebook': '#DA5B0B',
  Lua: '#000080',
  Zig: '#ec915c',
  Elixir: '#6e4a7e',
  Scala: '#c22d40',
};

export function langColor(lang) {
  return LANG_COLORS[lang] || '#8b949e';
}

export function fmtStars(n) {
  const v = Number(n || 0);
  if (v >= 10000) return `${(v / 1000).toFixed(v >= 100000 ? 0 : 1)}k`;
  if (v >= 1000) return `${(v / 1000).toFixed(1)}k`;
  return String(v);
}

export function fmtDelta(n) {
  const v = Number(n || 0);
  const a = Math.abs(v);
  const s = a >= 1000 ? `${(a / 1000).toFixed(a >= 10000 ? 0 : 1)}k` : String(a);
  if (v > 0) return `+${s}`;
  return v < 0 ? `-${s}` : '0';
}

export const FAV_STATUS_OPTIONS = [
  { value: '', label: '未标记', color: 'default' },
  { value: 'todo', label: '待试用', color: 'blue' },
  { value: 'using', label: '使用中', color: 'green' },
  { value: 'archived', label: '已归档', color: 'default' },
];

export function favStatusMeta(status) {
  return FAV_STATUS_OPTIONS.find((x) => x.value === (status || '')) || FAV_STATUS_OPTIONS[0];
}

export const SERIES_COLORS = ['#2563eb', '#16a34a', '#ea580c', '#9333ea'];

/** 判断某条仓库是否命中屏蔽规则，返回命中原因（空串 = 未屏蔽）。 */
export function matchBlockedReason(item, prefs) {
  if (!prefs) return '';
  const repo = String(item.full_name || item.repo || '').trim();
  const repoLower = repo.toLowerCase();
  const ownerLower = repoLower.split('/')[0] || '';
  const descLower = String(item.desc || '').toLowerCase();
  const topicsStr = (item.topics || []).join(' ').toLowerCase();
  const hay = `${repoLower} ${descLower} ${topicsStr}`;

  for (const r of prefs.blocked_repos || []) {
    if (String(r).trim().toLowerCase() === repoLower) return `已屏蔽仓库 ${r}`;
  }
  for (const o of prefs.blocked_owners || []) {
    if (String(o).trim().toLowerCase() === ownerLower) return `已屏蔽作者 ${o}`;
  }
  for (const kw of prefs.blocked_keywords || []) {
    const k = String(kw).trim().toLowerCase();
    if (k && hay.includes(k)) return `命中屏蔽词「${kw}」`;
  }
  return '';
}

/** 命中订阅关键词列表（用于高亮标记）。 */
export function matchSubKeywords(item, prefs) {
  const kws = prefs?.sub_keywords || [];
  if (!kws.length) return [];
  const hay = [
    item.full_name || item.repo || '',
    item.desc || '',
    item.lang || '',
    (item.topics || []).join(' '),
  ].join(' ').toLowerCase();
  return kws.filter((kw) => {
    const k = String(kw).trim().toLowerCase();
    return k && hay.includes(k);
  });
}

export function cloneCmd(repo) {
  const r = String(repo || '').trim();
  return r ? `git clone https://github.com/${r}.git` : '';
}
