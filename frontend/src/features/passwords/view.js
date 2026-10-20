/* 密码条目的展示辅助（列表、详情共用一份，别在组件里各写一套）。 */

export const AVATAR_TONES = ['blue', 'purple', 'green', 'orange', 'cyan', 'pink'];

/** 条目首字：没有标题时退回网址首字，再不行用 ?。 */
export function entryInitial(item) {
  const s = String(item?.title || item?.url || '').trim();
  return s ? Array.from(s)[0].toUpperCase() : '?';
}

/** 同一 id 永远同一色调：刷新/换页不会换色。 */
export function avatarTone(item) {
  const s = String(item?.id || item?.title || '');
  let h = 0;
  for (let i = 0; i < s.length; i += 1) h = (h * 31 + s.charCodeAt(i)) >>> 0;
  return AVATAR_TONES[h % AVATAR_TONES.length];
}

export function shortUrl(url) {
  return String(url || '').replace(/^https?:\/\//, '').replace(/\/$/, '');
}

export function safeUrl(url) {
  return /^https?:\/\//i.test(String(url || '')) ? String(url) : '';
}
