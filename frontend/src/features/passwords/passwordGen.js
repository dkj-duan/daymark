/* 密码生成器与强度评估：只用 Web Crypto（绝不 Math.random 生成密码）。
 * 默认排除易混淆字符（l/1/O/0），每类至少取一个再打乱，保证包含所选字符集。
 */
const LOWER_CLEAN = 'abcdefghijkmnopqrstuvwxyz';
const LOWER_FULL = 'abcdefghijklmnopqrstuvwxyz';
const UPPER_CLEAN = 'ABCDEFGHJKLMNPQRSTUVWXYZ';
const UPPER_FULL = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';
const DIGITS_CLEAN = '23456789';
const DIGITS_FULL = '0123456789';
const SYMBOLS = '!@#$%^&*()-_=+[]{}:,.?';

const WORDS = [
  'amber', 'anchor', 'apple', 'atlas', 'autumn', 'bamboo', 'beacon', 'breeze',
  'bridge', 'canyon', 'cedar', 'cinder', 'cloud', 'cobalt', 'comet', 'coral',
  'crisp', 'crown', 'crystal', 'dawn', 'delta', 'dune', 'echo', 'ember',
  'falcon', 'fern', 'fjord', 'flame', 'flint', 'forest', 'frost', 'galaxy',
  'garden', 'glacier', 'granite', 'harbor', 'hazel', 'horizon', 'indigo', 'island',
  'ivory', 'jasper', 'juniper', 'kelp', 'lantern', 'laurel', 'linen', 'lotus',
  'lunar', 'maple', 'marble', 'meadow', 'meteor', 'mint', 'mist', 'nebula',
  'oasis', 'olive', 'onyx', 'opal', 'orbit', 'orchid', 'otter', 'pebble',
  'pepper', 'pine', 'planet', 'plume', 'prism', 'quartz', 'rain', 'raven',
  'reef', 'ridge', 'river', 'robin', 'saffron', 'sage', 'shadow', 'sierra',
  'silver', 'slate', 'solar', 'spark', 'spruce', 'star', 'stone', 'storm',
  'summit', 'sunlit', 'swift', 'timber', 'topaz', 'trail', 'tulip', 'valley',
  'velvet', 'verge', 'violet', 'voyage', 'walnut', 'wave', 'willow', 'zephyr',
];

const COMMON_WEAK = new Set([
  '123456', '12345678', 'password', 'qwerty', 'admin', 'abc123', '111111', '000000',
]);

export const PASSWORD_MIN_LEN = 12;
export const PASSWORD_MAX_LEN = 64;

function randomInt(max) {
  if (!globalThis.crypto?.getRandomValues) {
    throw new Error('当前环境不支持安全随机数，无法生成密码');
  }
  const limit = Math.floor(0x100000000 / max) * max;
  const buf = new Uint32Array(1);
  let value = 0;
  do {
    globalThis.crypto.getRandomValues(buf);
    value = buf[0];
  } while (value >= limit);
  return value % max;
}

export function generatePassword(
  length = 20,
  { lower = true, upper = true, digits = true, symbols = true, noAmbiguous = true } = {},
) {
  const size = Math.max(PASSWORD_MIN_LEN,
    Math.min(PASSWORD_MAX_LEN, Number(length) || 20));
  const pools = [];
  if (lower) pools.push(noAmbiguous ? LOWER_CLEAN : LOWER_FULL);
  if (upper) pools.push(noAmbiguous ? UPPER_CLEAN : UPPER_FULL);
  if (digits) pools.push(noAmbiguous ? DIGITS_CLEAN : DIGITS_FULL);
  if (symbols) pools.push(SYMBOLS);
  if (!pools.length) pools.push(LOWER_CLEAN, UPPER_CLEAN, DIGITS_CLEAN);

  const all = pools.join('');
  const chars = pools.map((pool) => pool[randomInt(pool.length)]);
  while (chars.length < size) chars.push(all[randomInt(all.length)]);
  for (let i = chars.length - 1; i > 0; i -= 1) {
    const j = randomInt(i + 1);
    [chars[i], chars[j]] = [chars[j], chars[i]];
  }
  return chars.join('');
}

export function generatePassphrase(wordCount = 4, sep = '-') {
  const count = Math.max(3, Math.min(8, Number(wordCount) || 4));
  const picked = [];
  for (let i = 0; i < count; i += 1) {
    const w = WORDS[randomInt(WORDS.length)];
    picked.push(i === 0 ? w[0].toUpperCase() + w.slice(1) : w);
  }
  const num = 100 + randomInt(900);
  return `${picked.join(sep)}${sep}${num}`;
}

export function passwordStrength(raw) {
  const s = String(raw || '');
  if (!s) return { level: 'none', label: '未输入', pct: 0, cls: 'none' };
  const low = s.toLowerCase();
  if (COMMON_WEAK.has(low) || s.length < 8) {
    return { level: 'weak', label: '较弱', pct: 25, cls: 'weak' };
  }
  const kinds = [
    /[a-z]/.test(s),
    /[A-Z]/.test(s),
    /\d/.test(s),
    /[^a-zA-Z0-9]/.test(s),
  ].filter(Boolean).length;
  let score = 0;
  if (s.length >= 8) score += 1;
  if (s.length >= 12) score += 1;
  if (s.length >= 16) score += 1;
  score += Math.max(0, kinds - 1);
  if (score <= 2) return { level: 'weak', label: '较弱', pct: 30, cls: 'weak' };
  if (score === 3) return { level: 'fair', label: '一般', pct: 55, cls: 'fair' };
  if (score <= 4) return { level: 'good', label: '良好', pct: 80, cls: 'good' };
  return { level: 'strong', label: '极强', pct: 100, cls: 'strong' };
}

export const STRENGTH_META = {
  weak: { label: '较弱', cls: 'weak' },
  fair: { label: '一般', cls: 'fair' },
  good: { label: '良好', cls: 'good' },
  strong: { label: '极强', cls: 'strong' },
};
