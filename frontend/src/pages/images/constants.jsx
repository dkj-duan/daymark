import {
  BgColorsOutlined, ColumnHeightOutlined, CompressOutlined, DragOutlined, FileImageOutlined,
  FilePdfOutlined, FormatPainterOutlined, GiftOutlined, HighlightOutlined,
  PictureOutlined, ScissorOutlined, ThunderboltOutlined, EditOutlined,
  AppstoreOutlined, BlockOutlined, UserOutlined,
} from '@ant-design/icons';

export const MAX_FILES = 50;
export const ACCEPT = '.png,.jpg,.jpeg,.webp,.gif,image/png,image/jpeg,image/webp,image/gif';

export const TOOL_GROUPS = [
  {
    title: 'AI 增强',
    items: [
      { key: 'nowm', label: 'AI 去水印', icon: <HighlightOutlined /> },
      { key: 'object', label: '物体消除', icon: <EditOutlined /> },
      { key: 'restore', label: '旧照修复', icon: <FileImageOutlined /> },
      { key: 'cutout', label: '人像抠图', icon: <UserOutlined /> },
    ],
  },
  {
    title: '编辑',
    items: [
      { key: 'compress', label: '图片压缩', icon: <CompressOutlined /> },
      { key: 'format', label: '格式转换', icon: <FormatPainterOutlined /> },
      { key: 'resize', label: '修改尺寸', icon: <ColumnHeightOutlined /> }, // 等比缩放像素
      { key: 'transform', label: '变换', icon: <ScissorOutlined /> },
      { key: 'adjust', label: '调色滤镜', icon: <BgColorsOutlined /> },
      { key: 'watermark', label: '添加水印', icon: <PictureOutlined /> },
      { key: 'rounded', label: '添加圆角', icon: <ThunderboltOutlined /> },
      { key: 'pad', label: '补边留白', icon: <DragOutlined /> },
    ],
  },
  {
    title: '创意',
    items: [
      { key: 'perler', label: '拼豆效果', icon: <AppstoreOutlined /> },
      { key: 'pixelate', label: '像素图', icon: <BlockOutlined /> },
    ],
  },
  {
    title: '合并',
    items: [
      { key: 'merge_image', label: '合并为图片', icon: <FileImageOutlined /> },
      { key: 'merge_pdf', label: '合并为 PDF', icon: <FilePdfOutlined /> },
      { key: 'merge_gif', label: '合并为 GIF', icon: <GiftOutlined /> },
    ],
  },
];
export const TOOLS = TOOL_GROUPS.flatMap((g) => g.items);
/* AI 工具：处理与保存分离（先预览，用户点「保存」才落盘） */
export const AI_TOOLS = ['nowm', 'object', 'restore', 'cutout'];

export const AI_LABELS = { nowm: '去水印中…', object: '消除中…', restore: '修复中…', cutout: '抠图中…' };

export const FORMAT_CHIPS = [
  { value: 'png', label: 'PNG' },
  { value: 'jpeg', label: 'JPEG' },
  { value: 'webp', label: 'WebP' },
];
export const RESIZE_MODES = [
  { value: 'longest', label: '最长边' },
  { value: 'percent', label: '百分比' },
];
export const CROP_RATIOS = [
  { key: 'free', label: '自由', value: null },
  { key: '1:1', label: '1:1', value: 1 },
  { key: '4:3', label: '4:3', value: 4 / 3 },
  { key: '3:4', label: '3:4', value: 3 / 4 },
  { key: '16:9', label: '16:9', value: 16 / 9 },
  { key: '9:16', label: '9:16', value: 9 / 16 },
];
export const COLOR_SWATCHES = [
  '#ffffff', '#f5f5f5', '#e0e0e0', '#9e9e9e', '#424242', '#000000',
  '#ffeb3b', '#ff9800', '#f44336', '#e91e63', '#9c27b0', '#3f51b5',
  '#2196f3', '#00bcd4', '#4caf50', '#8bc34a', '#795548', '#607d8b',
];

export const PRESETS = {
  compress: [
    { label: '轻量 80', apply: { quality: 80, format: 'jpeg' } },
    { label: '标准 60', apply: { quality: 60, format: 'jpeg' } },
    { label: 'WebP 省流', apply: { quality: 75, format: 'webp' } },
    { label: '极限 40', apply: { quality: 40, format: 'jpeg' } },
  ],
  adjust: [
    { label: '原图', apply: { adjust: { brightness: 1, contrast: 1, saturation: 1, sharpness: 1, blur: 0, grayscale: false, sepia: false, invert: false } } },
    { label: '柔和提亮', apply: { adjust: { brightness: 1.12, contrast: 1.05, saturation: 1.08, sharpness: 1.05, blur: 0, grayscale: false, sepia: false, invert: false } } },
    { label: '通透锐利', apply: { adjust: { brightness: 1.04, contrast: 1.16, saturation: 1.18, sharpness: 1.45, blur: 0, grayscale: false, sepia: false, invert: false } } },
    { label: '黑白胶片', apply: { adjust: { brightness: 1.02, contrast: 1.22, saturation: 0, sharpness: 1.15, blur: 0, grayscale: true, sepia: false, invert: false } } },
    { label: '复古怀旧', apply: { adjust: { brightness: 1.05, contrast: 0.96, saturation: 0.9, sharpness: 1, blur: 0, grayscale: false, sepia: true, invert: false } } },
  ],
  format: [
    { label: '→ PNG', apply: { format: 'png' } },
    { label: '→ JPEG', apply: { format: 'jpeg', quality: 85 } },
    { label: '→ WebP', apply: { format: 'webp', quality: 85 } },
  ],
  resize: [
    { label: '50%', apply: { resizeMode: 'percent', resizeValue: 50 } },
    { label: '最长边 1080', apply: { resizeMode: 'longest', resizeValue: 1080 } },
    { label: '最长边 1920', apply: { resizeMode: 'longest', resizeValue: 1920 } },
    { label: '头像 500', apply: { resizeMode: 'longest', resizeValue: 500 } },
  ],
  rounded: [
    { label: '小 8', apply: { radius: 8 } },
    { label: '中 16', apply: { radius: 16 } },
    { label: '大 32', apply: { radius: 32 } },
  ],
  pad: [
    { label: '均匀 40', apply: { padT: 40, padB: 40, padL: 40, padR: 40 } },
    { label: '均匀 80', apply: { padT: 80, padB: 80, padL: 80, padR: 80 } },
    { label: '上下 60 左右 20', apply: { padT: 60, padB: 60, padL: 20, padR: 20 } },
  ],
  merge_image: [
    { label: '纵向', apply: { mergeDir: 'vertical' } },
    { label: '横向', apply: { mergeDir: 'horizontal' } },
  ],
  pixelate: [
    { label: '插画 192', apply: { pixelBlocks: 192, pixelColors: '96', pixelDither: false,
      pixelGrid: false, pixelCell: 5, pixelSat: 1.2 } },
    { label: '头像 64', apply: { pixelBlocks: 64, pixelColors: '32', pixelDither: false,
      pixelGrid: false, pixelCell: 12, pixelSat: 1.15 } },
    { label: '复古 8 色', apply: { pixelBlocks: 96, pixelColors: '8', pixelDither: true,
      pixelGrid: false, pixelCell: 10, pixelSat: 1.25 } },
    { label: '标准 128', apply: { pixelBlocks: 128, pixelColors: '48', pixelDither: false,
      pixelGrid: false, pixelCell: 8, pixelSat: 1.15 } },
    { label: '细腻 256', apply: { pixelBlocks: 256, pixelColors: '64', pixelDither: false,
      pixelGrid: false, pixelCell: 4, pixelSat: 1.1 } },
    { label: '网格图纸', apply: { pixelBlocks: 64, pixelColors: '16', pixelDither: false,
      pixelGrid: true, pixelCell: 16, pixelSat: 1.15 } },
  ],
  perler: [
    { label: '经典 58', apply: { perlerBeads: 58, perlerPalette: '48', perlerBoard: 'cream',
      perlerBeadPx: 24, perlerDither: false, perlerSat: 1.2, perlerMaxColors: 0, perlerChart: false } },
    { label: '细腻 120', apply: { perlerBeads: 120, perlerPalette: '48', perlerBoard: 'cream',
      perlerBeadPx: 20, perlerDither: true, perlerSat: 1.25, perlerMaxColors: 0, perlerChart: false } },
    { label: '全彩 96', apply: { perlerBeads: 96, perlerPalette: 'free', perlerBoard: 'cream',
      perlerBeadPx: 18, perlerDither: false, perlerSat: 1.15, perlerMaxColors: 64, perlerChart: false } },
    { label: '大幅 200', apply: { perlerBeads: 200, perlerPalette: 'free', perlerBoard: 'dark',
      perlerBeadPx: 14, perlerDither: true, perlerSat: 1.2, perlerMaxColors: 48, perlerChart: false } },
    { label: '可拼图纸 58', apply: { perlerBeads: 58, perlerPalette: '48', perlerBoard: 'cream',
      perlerBeadPx: 26, perlerDither: false, perlerSat: 1.2, perlerMaxColors: 36, perlerChart: true } },
  ],
};
