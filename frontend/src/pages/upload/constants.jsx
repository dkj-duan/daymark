/* 文件库共享常量与工具：类型定义 / 图标 / 状态标签 / 大小格式化。 */
import {
  FileTextOutlined, FileImageOutlined, FileZipOutlined, FileOutlined,
  VideoCameraOutlined,
} from '@ant-design/icons';

export const TYPE_LABEL = { doc: '文档', img: '图片', video: '视频', zip: '压缩包', other: '其他' };

export const TYPE_OPTIONS = Object.entries(TYPE_LABEL).map(([value, label]) => ({ value, label }));

export const TYPE_GLYPH = {
  doc: <FileTextOutlined />, img: <FileImageOutlined />,
  video: <VideoCameraOutlined />, zip: <FileZipOutlined />, other: <FileOutlined />,
};

export const STATE_TAG = {
  done: { color: 'success', label: '完成' },
  uploading: { color: 'processing', label: '上传中' },
  error: { color: 'error', label: '失败' },
  cancelled: { color: 'default', label: '已取消' },
};

export function typeOf(name) {
  const ext = String(name || '').split('.').pop().toLowerCase();
  if (['pdf', 'doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx', 'txt', 'md',
    'csv', 'json', 'xml', 'log', 'yml', 'yaml'].includes(ext)) return 'doc';
  if (['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg', 'bmp', 'ico', 'tif', 'tiff'].includes(ext)) return 'img';
  if (['mp4', 'mov', 'mkv', 'avi', 'webm', 'wmv', 'flv', 'm4v', 'mp3', 'wav'].includes(ext)) return 'video';
  if (['zip', 'rar', '7z', 'tar', 'gz', 'xz', 'bz2'].includes(ext)) return 'zip';
  return 'other';
}

/* 记录的实际类型：优先存的 type（上传时/详情里设置），空或非法则按扩展名推断 */
export function rowType(row) {
  return TYPE_LABEL[row.type] ? row.type : typeOf(row.name);
}

export function fmtBytes(n) {
  if (!n && n !== 0) return '—';
  const units = ['B', 'KB', 'MB', 'GB'];
  let v = Number(n) || 0;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i += 1; }
  return `${v >= 10 || i === 0 ? Math.round(v) : v.toFixed(1)} ${units[i]}`;
}

/* ---------- 在线预览分发表 ----------
   预览能力按 kind 分派（image/video/pdf/text），新类型在
   previewKindOf 里加一行判定即可接入 FilePreviewModal。 */
export const AUDIO_EXTS = ['mp3', 'wav', 'm4a', 'ogg', 'flac', 'aac', 'wma'];
export const TEXT_EXTS = ['txt', 'md', 'csv', 'json', 'xml', 'log', 'yml', 'yaml',
  'sql', 'html', 'htm', 'js', 'ts', 'jsx', 'tsx', 'css', 'py', 'java', 'go', 'sh'];

export function extOf(name) {
  const s = String(name || '');
  return s.includes('.') ? s.split('.').pop().toLowerCase() : '';
}

export function previewKindOf(row) {
  if (!row || row.state !== 'done' || !row.url) return null;
  const ext = extOf(row.name);
  if (AUDIO_EXTS.includes(ext)) return 'audio';
  const kind = rowType(row);
  if (kind === 'img') return 'image';
  if (kind === 'video') return 'video';
  if (ext === 'pdf') return 'pdf';
  if (TEXT_EXTS.includes(ext)) return 'text';
  return null;
}
