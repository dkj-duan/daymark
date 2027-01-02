// Keep tool names consistent between their editors and the persisted task history.
export const MEDIA_TOOL_LABELS = {
  image: {
    export: '图片导出', merge_image: '图片拼接', merge_pdf: '合并为 PDF', merge_gif: '合成 GIF',
    nowm: '去水印', object: '物体消除', restore: '旧照修复', cutout: '人像抠图',
    perler: '拼豆效果', pixelate: '像素图',
  },
  audio: {
    edit: '音频编辑', convert: '格式转换', merge: '音频合并', separate: '人声伴奏分离',
    denoise: '音频降噪', trim: '时长截取', fade: '淡入淡出', eq: '音频均衡',
  },
  video: {
    compress: '视频压缩', trim: '时长截取', crop: '画面裁剪', format: '格式转换',
    resize: '修改尺寸', transform: '旋转/翻转', cover: '视频封面', gif: '转为动图',
    merge: '视频合并', audio: '音频提取', frames: '帧提取',
  },
  pdf: {
    merge: '合并', split: '拆分', pages: '页面编辑', crop: '裁剪白边',
    compress: '压缩', 'to-images': '转图片', text: '提取文字', ocr: 'OCR 识别',
    protect: '加密', unlock: '解密', redact: '真脱敏', metadata: '属性清理',
    images: '图片转 PDF', 'to-word': '转 Word', 'to-ppt': '转 PPT',
    'to-excel': '转 Excel', 'to-md': '转 Markdown',
    watermark: '加水印', pagenum: '页码/页眉', stamp: '签名盖章',
  },
};
