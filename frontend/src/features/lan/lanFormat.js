/* 局域网传输页的展示格式化：体积 / 速度 / 剩余时间 / 时间戳 / 文件配色。 */

export const fmtSize = (n) => {
  const v = Number(n) || 0;
  if (v < 1024) return `${v} B`;
  if (v < 1024 * 1024) return `${(v / 1024).toFixed(1)} KB`;
  if (v < 1024 * 1024 * 1024) return `${(v / 1024 / 1024).toFixed(1)} MB`;
  return `${(v / 1024 / 1024 / 1024).toFixed(2)} GB`;
};

export const fmtSpeed = (bytesPerSec) => {
  const v = Number(bytesPerSec) || 0;
  if (v <= 0) return '';
  return `${fmtSize(v)}/s`;
};

export const fmtEta = (remainSec) => {
  const s = Math.max(0, Math.round(Number(remainSec) || 0));
  if (s <= 0) return '';
  if (s < 60) return `剩余 ${s} 秒`;
  const m = Math.floor(s / 60);
  if (m < 60) return `剩余 ${m} 分`;
  return `剩余 ${Math.floor(m / 60)} 小时`;
};

export const fmtTime = (ts) => {
  const d = new Date(Number(ts) || 0);
  if (!ts) return '';
  const p = (x) => String(x).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
};

/** 相对时间：设备带上「上次见到」用这个，比绝对时间省地方。 */
export const fmtAgo = (ts) => {
  const t = Number(ts) || 0;
  if (!t) return '';
  const d = Date.now() - t;
  if (d < 0) return fmtTime(t);
  if (d < 60000) return '刚刚';
  if (d < 3600000) return `${Math.floor(d / 60000)} 分钟前`;
  if (d < 86400000) return `${Math.floor(d / 3600000)} 小时前`;
  if (d < 7 * 86400000) return `${Math.floor(d / 86400000)} 天前`;
  return fmtTime(t);
};

export const fileTone = (name) => {
  const ext = String(name || '').toLowerCase().split('.').pop() || '';
  if (['png', 'jpg', 'jpeg', 'webp', 'gif', 'bmp', 'svg', 'heic'].includes(ext)) return 'image';
  if (['mp4', 'mkv', 'mov', 'avi', 'webm', 'flv'].includes(ext)) return 'video';
  if (['mp3', 'wav', 'flac', 'aac', 'm4a', 'ogg'].includes(ext)) return 'audio';
  if (['zip', 'rar', '7z', 'tar', 'gz', 'bz2'].includes(ext)) return 'archive';
  if (['pdf', 'doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx', 'txt', 'md', 'csv'].includes(ext)) return 'doc';
  return 'other';
};

export const basename = (p) => String(p || '').split(/[\\/]/).pop() || String(p || '');

/** 从对方「复制」出来的整段文本里拆出 IP / 端口 / 配对码。
 *  对方页面复制的是「ip:port」一行 + 「配对码 123456」一行，
 *  粘进来直接能填，省得抄错端口（端口是随机的，抄错就是 10061）。 */
export const parsePairText = (text) => {
  const s = String(text || '');
  const ipm = s.match(/(\d{1,3}(?:\.\d{1,3}){3})(?::(\d{1,5}))?/);
  const codem = s.match(/(?:^|\D)(\d{6})(?:\D|$)/);
  return {
    ip: ipm ? ipm[1] : '',
    port: ipm && ipm[2] ? ipm[2] : '',
    code: codem ? codem[1] : '',
  };
};
