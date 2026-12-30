/**
 * 文件管理右键 / 更多菜单的纯统计与分发项组装（不含 JSX）。
 */

export function countByKind(list) {
  const files = (list || []).filter((e) => !e?.is_dir);
  const pdf = files.filter((e) => e.kind === 'pdf').length;
  const img = files.filter((e) => e.kind === 'image').length;
  return {
    files: files.length,
    img,
    pdfAll: pdf + img,
    audio: files.filter((e) => e.kind === 'audio').length,
    video: files.filter((e) => e.kind === 'video').length,
    json: files.filter((e) => /\.(json|jsonl|ndjson|jsonc)$/i.test(e.name || e.path || '')).length,
  };
}

export function withCount(label, n, unit) {
  return n > 1 ? `${label}（${n} ${unit}）` : label;
}

export function buildSendMenuItems(stats) {
  const s = stats || {};
  const out = [];
  if (s.img) {
    out.push({ key: 'to-images', label: withCount('发去图片处理', s.img, '张') });
    out.push({ key: 'to-qr', label: '发去二维码识别' });
  }
  if (s.json) out.push({ key: 'to-json', label: withCount('发去 JSON 处理', s.json, '个') });
  if (s.pdfAll) out.push({ key: 'to-pdf', label: withCount('发去 PDF 工具', s.pdfAll, '个') });
  if (s.audio) out.push({ key: 'to-audio', label: withCount('发去音频处理', s.audio, '个') });
  if (s.video) out.push({ key: 'to-video', label: withCount('发去视频处理', s.video, '个') });
  if (s.files) {
    out.push({ key: 'to-compare', label: withCount('发去内容对比', s.files, '个') });
    out.push({ key: 'to-lan', label: '发去局域网传输' });
    out.push({ key: 'to-upload', label: '发去文件上传 (OSS)' });
  }
  return out;
}
