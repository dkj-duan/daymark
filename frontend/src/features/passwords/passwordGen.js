/* 密码生成器：只用 Web Crypto（绝不 Math.random 生成密码）。
 * 默认排除易混淆字符（l/1/O/0），每类至少取一个再打乱，保证包含所选字符集。
 */
const LOWER = 'abcdefghijkmnopqrstuvwxyz';
const UPPER = 'ABCDEFGHJKLMNPQRSTUVWXYZ';
const DIGITS = '23456789';
const SYMBOLS = '!@#$%^&*()-_=+[]{}:,.?';

export const PASSWORD_MIN_LEN = 12;
export const PASSWORD_MAX_LEN = 64;

function randomInt(max) {
  if (!globalThis.crypto?.getRandomValues) {
    throw new Error('当前环境不支持安全随机数，无法生成密码');
  }
  // 拒绝采样，避免取模偏差
  const limit = Math.floor(0x100000000 / max) * max;
  const buf = new Uint32Array(1);
  let value = 0;
  do {
    globalThis.crypto.getRandomValues(buf);
    value = buf[0];
  } while (value >= limit);
  return value % max;
}

export function generatePassword(length = 20, { symbols = true } = {}) {
  const size = Math.max(PASSWORD_MIN_LEN,
    Math.min(PASSWORD_MAX_LEN, Number(length) || 20));
  const pools = [LOWER, UPPER, DIGITS];
  if (symbols) pools.push(SYMBOLS);
  const all = pools.join('');
  const chars = pools.map((pool) => pool[randomInt(pool.length)]);
  while (chars.length < size) chars.push(all[randomInt(all.length)]);
  for (let i = chars.length - 1; i > 0; i -= 1) {
    const j = randomInt(i + 1);
    [chars[i], chars[j]] = [chars[j], chars[i]];
  }
  return chars.join('');
}
