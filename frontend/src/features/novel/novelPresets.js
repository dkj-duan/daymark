/* 小说预设：题材 / 写作风格 / 篇幅。书架新建弹窗与生成向导共用。 */

export const GENRE_PRESETS = [
  { value: '都市', desc: '现代都市、职场、校园' },
  { value: '玄幻', desc: '升级打怪、异世大陆' },
  { value: '仙侠', desc: '修仙、洪荒、古典神话' },
  { value: '奇幻', desc: '西方奇幻、魔法世界' },
  { value: '科幻', desc: '星际、未来、硬核科技' },
  { value: '悬疑', desc: '推理、刑侦、犯罪' },
  { value: '灵异', desc: '恐怖、灵异、民俗怪谈' },
  { value: '历史', desc: '架空历史、朝堂、争霸' },
  { value: '武侠', desc: '江湖、门派、武道' },
  { value: '游戏', desc: '网游、电竞、虚拟现实' },
  { value: '末世', desc: '丧尸、废土、求生' },
  { value: '言情', desc: '古言、现言、甜宠、虐恋' },
  { value: '轻小说', desc: '二次元、校园、日常' },
  { value: '现实', desc: '现实主义、家庭、成长' },
];

export const STYLE_PRESETS = [
  { value: 'fanqie', label: '番茄爽文',
    desc: '强冲突开场 · 满足点密集 · 悬念钩子 · 网文节奏' },
  { value: 'zhihu', label: '知乎短篇',
    desc: '第一人称 · 「」对话 · 冷峻短句 · 强情绪反转' },
  { value: 'literary', label: '通用文学',
    desc: '语言准确 · 人物真实 · 张弛有度' },
];

export const LENGTH_PRESETS = [
  { value: 'short', label: '短篇', target: 25000, desc: '1 卷 · 6-10 章 · 约 2-3 万字' },
  { value: 'medium', label: '中篇', target: 200000, desc: '2-3 卷 · 约 10-30 万字' },
  { value: 'long', label: '长篇', target: 500000, desc: '3-4 卷 · 50 万字以上' },
];

export const styleLabel = (v) =>
  (STYLE_PRESETS.find((x) => x.value === v) || {}).label || '';

export const lengthLabel = (v) =>
  (LENGTH_PRESETS.find((x) => x.value === v) || {}).label || '';

/* 篇幅档位的目标字数（书架进度条用；不在表里给 0） */
export const lengthTarget = (v) =>
  (LENGTH_PRESETS.find((x) => x.value === v) || {}).target || 0;

/* 题材 → 卡片角标色（稳定哈希，不靠库表存色） */
const GENRE_COLORS = [
  '#6366f1', '#0ea5e9', '#10b981', '#f59e0b', '#ef4444',
  '#8b5cf6', '#ec4899', '#14b8a6', '#f97316', '#3b82f6',
];
export const genreColor = (genre) => {
  const s = String(genre || '');
  if (!s) return '#94a3b8';
  let h = 0;
  for (let i = 0; i < s.length; i += 1) h = (h * 31 + s.charCodeAt(i)) >>> 0;
  return GENRE_COLORS[h % GENRE_COLORS.length];
};
