import { api } from '../../lib/api.js';
import { allowUserPath } from '../../lib/util.js';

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

const MAX_WAVEFORM_CACHE = 32;
const pendingWaveforms = new Map();
const waveformCache = new Map();

export function loadWaveform(path) {
  if (waveformCache.has(path)) {
    const hit = waveformCache.get(path);
    waveformCache.delete(path);
    waveformCache.set(path, hit);
    return Promise.resolve(hit);
  }
  const cached = pendingWaveforms.get(path);
  if (cached) return cached;
  const task = allowUserPath(path)
    .then(() => api('POST', '/api/audio/waveform', { path }))
    .then((data) => {
      waveformCache.set(path, data);
      if (waveformCache.size > MAX_WAVEFORM_CACHE) {
        waveformCache.delete(waveformCache.keys().next().value);
      }
      return data;
    });
  pendingWaveforms.set(path, task);
  const cleanup = () => pendingWaveforms.delete(path);
  task.then(cleanup, cleanup);
  return task;
}
