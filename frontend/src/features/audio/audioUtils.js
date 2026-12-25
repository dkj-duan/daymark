export const baseName = (p) => String(p || '').split(/[\\/]/).pop();
export const fileUrl = (p) => `/api/videos/file?path=${encodeURIComponent(p)}`;
export const isNcm = (p) => String(p || '').toLowerCase().endsWith('.ncm');

export const fmtTime = (s) => {
  const t = Math.max(0, Number(s) || 0);
  const m = Math.floor(t / 60);
  const sec = (t - m * 60).toFixed(3).padStart(6, '0');
  return `${String(m).padStart(2, '0')}:${sec}`;
};

export const fmtSize = (n) => {
  if (n == null) return '计算中';
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1024 / 1024).toFixed(2)} MB`;
};

export const selKeyOf = (s) => (s ? `${Number(s.start).toFixed(3)}-${Number(s.end).toFixed(3)}` : '');

export const FORMATS = ['mp3', 'm4a', 'wav', 'opus', 'flac', 'aac'];
export const BITRATES = ['320k', '256k', '192k', '128k', '96k'];
export const LOSSLESS = new Set(['wav', 'flac']);
export const SAMPLE_RATES = [
  { value: 0, label: '保留原采样率' }, { value: 48000, label: '48 kHz' },
  { value: 44100, label: '44.1 kHz' }, { value: 32000, label: '32 kHz' },
  { value: 22050, label: '22.05 kHz' },
];
export const EQ_BANDS = ['60Hz', '150Hz', '400Hz', '1kHz', '2.4kHz', '6kHz'];
export const EQ_PRESETS = [
  ['普通', [0, 0, 0, 0, 0, 0]],
  ['流行', [-1, 0, 2, 4, 3, 0]],
  ['摇滚', [5, 3, -1, -2, 3, 4]],
  ['古典', [3, 2, 0, 0, 2, 3]],
  ['舞曲', [6, 3, 1, 0, 3, 1]],
  ['民谣', [2, 3, 0, 2, 1, 2]],
  ['说唱', [5, 3, -2, 2, -1, 2]],
  ['爵士乐', [4, 2, -1, 1, 2, 3]],
  ['重低音', [9, 5, 0, -2, -1, 0]],
];

export const LOUDNORM_OPTIONS = [
  { value: '', label: '关闭' },
  { value: '-16', label: '播客 -16' },
  { value: '-14', label: '流媒体 -14' },
  { value: '-23', label: '广播 -23' },
];
export const SPEED_OPTIONS = [0.75, 1, 1.25, 1.5, 2];

/* 音频解码 / 波峰提取（转换行信息与合并多轨预览共用，按路径缓存） */
let sharedCtx = null;
const decodeCache = new Map();

export function decodeAudio(path) {
  if (decodeCache.has(path)) return decodeCache.get(path);
  const task = (async () => {
    const res = await fetch(fileUrl(path));
    if (!res.ok) throw new Error(`读取音频失败（HTTP ${res.status}）`);
    const buf = await res.arrayBuffer();
    sharedCtx = sharedCtx || new (window.AudioContext || window.webkitAudioContext)();
    const audio = await sharedCtx.decodeAudioData(buf);
    const ch0 = audio.getChannelData(0);
    const ch1 = audio.numberOfChannels > 1 ? audio.getChannelData(1) : null;
    const COLS = 900;
    const peaks = new Float32Array(COLS * 2);
    const step = Math.max(1, Math.floor(ch0.length / COLS));
    for (let c = 0; c < COLS; c += 1) {
      const head = c * step;
      const tail = Math.min(ch0.length, head + step);
      let lo = 0;
      let hi = 0;
      for (let i = head; i < tail; i += 1) {
        const v = ch1 ? (ch0[i] + ch1[i]) / 2 : ch0[i];
        if (v < lo) lo = v;
        if (v > hi) hi = v;
      }
      peaks[c * 2] = lo;
      peaks[c * 2 + 1] = hi;
    }
    return {
      peaks, duration: audio.duration, sampleRate: audio.sampleRate,
      channels: audio.numberOfChannels,
    };
  })();
  decodeCache.set(path, task);
  task.catch(() => decodeCache.delete(path));
  return task;
}
