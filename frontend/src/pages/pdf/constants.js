import { MEDIA_TOOL_LABELS } from '../../features/media/toolLabels.js';

export const baseName = (p) => String(p || '').split(/[\\/]/).pop();
export const fileUrl = (p) => `/api/videos/file?path=${encodeURIComponent(p)}`;

export const fmtBytes = (n) => {
  if (n == null || Number.isNaN(n)) return '';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`;
};

export const MULTI_FILE_TOOLS = new Set(['merge', 'images']);
export const IMAGE_EXT_RE = /\.(png|jpe?g|webp|bmp|gif|tiff?)$/i;

export const TOOL_GROUPS = [
  {
    key: 'edit',
    label: '整理',
    tools: ['merge', 'split', 'pages', 'crop'],
  },
  {
    key: 'convert',
    label: '转换',
    tools: ['to-images', 'images', 'to-word', 'to-ppt', 'to-excel', 'to-md'],
  },
  {
    key: 'opt',
    label: '压缩提取',
    tools: ['compress', 'text', 'ocr'],
  },
  {
    key: 'mark',
    label: '标识',
    tools: ['watermark', 'pagenum', 'stamp'],
  },
  {
    key: 'sec',
    label: '安全属性',
    tools: ['redact', 'metadata', 'protect', 'unlock'],
  },
];

export const TOOL_LABEL = MEDIA_TOOL_LABELS.pdf;

export const GROUP_OF_TOOL = TOOL_GROUPS.reduce((acc, g) => {
  g.tools.forEach((t) => { acc[t] = g.key; });
  return acc;
}, {});

export const CHAIN_TARGETS = [
  'compress', 'pages', 'watermark', 'pagenum', 'stamp', 'crop',
  'redact', 'metadata', 'ocr', 'text', 'to-images', 'to-word',
  'to-ppt', 'to-excel', 'to-md', 'protect',
];

export const TOOL_HINTS = {
  merge: '按顺序拼接多个 PDF，可选书签与统一纸张',
  split: '按页码、每 N 页、区间组、奇偶页或目录拆分',
  pages: '多选、拖拽排序、旋转、复制、插入空白页与撤销重做',
  crop: '自动检测内容去除白边，或按四边毫米精准裁切',
  'to-images': '逐页高清渲染为 PNG / JPG，可调质量并打包 ZIP',
  images: '多张图片合成为 PDF，自动校正方向与纸张比例',
  'to-word': '版面解析生成可编辑 .docx，支持页内直接预览',
  'to-ppt': '高清位图居中入页，横竖混排不拉伸，支持页内预览',
  'to-excel': '自动识别表格导出 .xlsx，支持框线 / 文本对齐策略',
  'to-md': '提取段落与表格为结构化 Markdown 文档',
  compress: '字体子集化 + 内嵌图片重采样，实质降低体积',
  text: '抽取纯文字，扫描件智能 OCR 兜底及 TXT/MD 导出',
  ocr: '本地 RapidOCR：生成可搜索双层 PDF 或识别文字',
  watermark: '文字 / 图片水印，支持实时预览与置于文字下方',
  pagenum: '批量添加页码与页眉，支持 {page}/{total}/{name}',
  stamp: '透明签章 / 电子签名精准盖在指定页或末页',
  redact: '不可逆涂黑敏感信息，彻底删除底层文本防复制',
  metadata: '查看/修改标题作者关键词，一键清理隐藏信息与批注',
  protect: 'AES-256 加密打开口令，精细控制打印/复制/批注',
  unlock: '输入打开口令后移除加密保护',
};

export const SPLIT_MODES = [
  { value: 'range', label: '抽取页码' },
  { value: 'each', label: '每页一份' },
  { value: 'every', label: '每 N 页' },
  { value: 'groups', label: '区间组' },
  { value: 'odd_even', label: '奇偶页' },
  { value: 'toc', label: '按目录' },
];

export const COMPRESS_LEVELS = [
  { value: 'light', label: '轻度（高画质）' },
  { value: 'balanced', label: '均衡（推荐）' },
  { value: 'strong', label: '强力（小体积）' },
  { value: 'custom', label: '自定义' },
];

export const PAPER_SIZES = [
  { value: 'image', label: '适应原图' },
  { value: 'a4', label: 'A4' },
  { value: 'a3', label: 'A3' },
  { value: 'letter', label: 'Letter' },
];

export const PAGENUM_POSITIONS = [
  { value: 'bottom-center', label: '底部居中' },
  { value: 'bottom-right', label: '底部靠右' },
  { value: 'bottom-left', label: '底部靠左' },
  { value: 'top-center', label: '顶部居中' },
  { value: 'top-right', label: '顶部靠右' },
  { value: 'top-left', label: '顶部靠左' },
];

export const EXCEL_STRATEGIES = [
  { value: 'lines', label: '框线优先（推荐）' },
  { value: 'lines_strict', label: '严格框线' },
  { value: 'text', label: '文本对齐（无竖线表）' },
];

export const REDACT_RULES = [
  { value: 'phone', label: '手机号' },
  { value: 'idcard', label: '身份证号' },
  { value: 'email', label: '电子邮箱' },
  { value: 'bankcard', label: '银行卡号' },
];

export const STAMP_PRESETS = [
  { label: '右下角', x: 0.8, y: 0.82 },
  { label: '左下角', x: 0.2, y: 0.82 },
  { label: '正中央', x: 0.5, y: 0.5 },
  { label: '右上角', x: 0.8, y: 0.18 },
];

export const pwdStrength = (pwd) => {
  const s = String(pwd || '');
  if (!s) return { label: '', color: '' };
  let score = 0;
  if (s.length >= 6) score += 1;
  if (s.length >= 10) score += 1;
  if (/[A-Za-z]/.test(s) && /\d/.test(s)) score += 1;
  if (/[^A-Za-z0-9]/.test(s)) score += 1;
  if (score <= 1) return { label: '弱', color: '#ef4444' };
  if (score === 2) return { label: '中', color: '#f59e0b' };
  return { label: '强', color: '#10b981' };
};
