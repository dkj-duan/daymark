/** 人生进度页的数字口径：只做显示格式化。
 *  日期数学一律在后端 vigil/life.py（农历 JS 侧没有库，周岁/闰年也容易算歪），
 *  这里再算一遍就会出现两套答案。
 */

/** 大数按中文读法收：12 亿比 1,196,674,560 好读，也比截断成科学计数法诚实。 */
export function fmtBig(n) {
  const v = Number(n) || 0;
  if (v >= 1e8) return `${(v / 1e8).toFixed(v >= 1e9 ? 0 : 1)} 亿`;
  if (v >= 1e4) return `${(v / 1e4).toFixed(1)} 万`;
  return v.toLocaleString('zh-CN');
}

/** 天数这种「要精确数」的量不缩写：还剩 17,678 天，写成 1.8 万反而像估算。 */
export function fmtDays(n) {
  return (Number(n) || 0).toLocaleString('zh-CN');
}

/** 百分比：整数就不带小数点（100.0% 看着像没算完）。 */
export function fmtPct(v) {
  const n = Number(v) || 0;
  return Number.isInteger(n) ? `${n}%` : `${n.toFixed(1)}%`;
}

/** 日期只按字面显示（后端给的就是 YYYY-MM-DD），不做任何加减。 */
export function md(iso) {
  return String(iso || '').slice(5).replace('-', '/');
}

/** 秒 → HH:MM:SS（今天/本周这类每秒都在走的行）。 */
export function fmtClock(sec) {
  const s = Math.max(0, Math.floor(Number(sec) || 0));
  const p = (n) => String(n).padStart(2, '0');
  return `${p(Math.floor(s / 3600))}:${p(Math.floor((s % 3600) / 60))}:${p(s % 60)}`;
}

/** 秒 →「5 天 12:34」（本周用；秒位对一周来说跳得太快，看着心慌）。 */
export function fmtDayClock(sec) {
  const s = Math.max(0, Math.floor(Number(sec) || 0));
  const d = Math.floor(s / 86400);
  const rest = s % 86400;
  const p = (n) => String(n).padStart(2, '0');
  const hm = `${p(Math.floor(rest / 3600))}:${p(Math.floor((rest % 3600) / 60))}`;
  return d ? `${d} 天 ${hm}` : hm;
}

/** 时钟面板用：补零到一个固定宽度。 */
export function pad2(n) {
  return String(n).padStart(2, '0');
}
