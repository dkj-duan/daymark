/** Token 数量的输入与展示格式，供模型目录和功能页设置共用。 */
export function parseTokenCount(raw) {
  const text = String(raw ?? '').trim();
  if (!text) return 0;
  const match = text.match(/^(\d+(?:\.\d+)?)\s*([km]?)$/i);
  if (!match) return null;
  const multiplier = match[2].toLowerCase() === 'm' ? 1000000
    : match[2].toLowerCase() === 'k' ? 1000 : 1;
  const value = Math.round(Number(match[1]) * multiplier);
  return Number.isSafeInteger(value) && value >= 0 && value <= 1000000000
    ? value : null;
}

export function formatTokenCount(value) {
  const count = Number(value) || 0;
  return count >= 1000000 ? `${count / 1000000}M`
    : count >= 1000 ? `${count / 1000}K` : String(count || '');
}
