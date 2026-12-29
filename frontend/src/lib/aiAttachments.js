import { api } from './api.js';

export const AI_ATTACHMENT_ACCEPT = [
  'image/png', 'image/jpeg', 'image/webp', 'image/gif', 'image/bmp',
  '.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp',
  '.txt', '.md', '.json', '.yaml', '.yml', '.toml', '.ini', '.conf', '.cfg', '.csv', '.log',
  '.sql', '.xml', '.html', '.css', '.py', '.js', '.jsx', '.ts', '.tsx',
  '.go', '.rs', '.java', '.c', '.cpp', '.h', '.sh', '.ps1', '.bat',
  '.docx', '.xlsx', '.pptx', '.pdf',
].join(',');

export const MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024;

function extFromMime(mime) {
  const m = String(mime || '').toLowerCase();
  if (m.includes('png')) return '.png';
  if (m.includes('jpeg') || m.includes('jpg')) return '.jpg';
  if (m.includes('webp')) return '.webp';
  if (m.includes('gif')) return '.gif';
  if (m.includes('bmp')) return '.bmp';
  return '.png';
}

function makePasteImageName(mime, index = 0) {
  const now = new Date();
  const pad = (n) => String(n).padStart(2, '0');
  const stamp = `${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
  const suffix = index > 0 ? `-${index + 1}` : '';
  return `截图-${stamp}${suffix}${extFromMime(mime)}`;
}

export function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const res = String(reader.result || '');
      const idx = res.indexOf(',');
      resolve(idx >= 0 ? res.slice(idx + 1) : res);
    };
    reader.onerror = () => reject(new Error('读取文件失败'));
    reader.readAsDataURL(file);
  });
}

/**
 * 从粘贴事件中提取图片或文件（支持 Windows 截图、微信截图、资源管理器复制文件）。
 * 若剪贴板里只是普通文字则返回空数组，不干扰正常文本粘贴。
 */
export function clipboardFilesFromEvent(event) {
  const cd = event?.clipboardData;
  if (!cd) return [];
  const out = [];
  const seen = new Set();

  const pushFile = (f) => {
    if (!f) return;
    const rawName = String(f.name || '').trim();
    const isGenericImg = !rawName || /^image\.(png|jpe?g|webp|gif|bmp)$/i.test(rawName);
    let fileObj = f;
    if (isGenericImg && String(f.type || '').startsWith('image/')) {
      const named = makePasteImageName(f.type, out.length);
      try {
        fileObj = new File([f], named, { type: f.type || 'image/png', lastModified: Date.now() });
      } catch {
        fileObj = f;
      }
    }
    const sig = `${fileObj.name}:${fileObj.size}:${fileObj.type}`;
    if (seen.has(sig)) return;
    seen.add(sig);
    out.push(fileObj);
  };

  if (cd.items && cd.items.length) {
    for (const item of Array.from(cd.items)) {
      if (item.kind === 'file') {
        const f = item.getAsFile?.();
        if (f) pushFile(f);
      }
    }
  }
  if (!out.length && cd.files && cd.files.length) {
    for (const f of Array.from(cd.files)) {
      pushFile(f);
    }
  }
  return out;
}

/**
 * 调用后端统一解析图片（压缩 data URL + 本机 OCR）与本地文档（文本/代码/PDF/Office）。
 */
export async function extractAiAttachments(fileList, { maxCount = 4, onWarning, onError } = {}) {
  const files = Array.from(fileList || []).slice(0, maxCount);
  const parsed = [];
  for (const file of files) {
    const fname = String(file.name || '').trim() || makePasteImageName(file.type, parsed.length);
    if (file.size > MAX_ATTACHMENT_BYTES) {
      onWarning?.(`「${fname}」超过 10 MB，已跳过`);
      continue;
    }
    try {
      const b64 = await fileToBase64(file);
      const res = await api('POST', '/api/ai/history-qa/extract-file', {
        name: fname,
        data_base64: b64,
      });
      parsed.push({
        id: `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`,
        kind: res.kind === 'image' ? 'image' : 'file',
        name: res.name || fname,
        text: res.text || '',
        chars: Number(res.chars || 0),
        data_url: res.data_url || '',
        ocr_text: res.ocr_text || '',
        width: Number(res.width || 0),
        height: Number(res.height || 0),
        mime: res.mime || '',
      });
    } catch (err) {
      onError?.(`解析「${fname}」失败：${err.message || '不支持该文件格式'}`);
    }
  }
  return parsed;
}

export function attachmentToPayload(att) {
  if (!att) return null;
  if (att.kind === 'image' || att.data_url) {
    return {
      kind: 'image',
      name: att.name,
      data_url: att.data_url || '',
      ocr_text: att.ocr_text || att.text || '',
      width: att.width || 0,
      height: att.height || 0,
    };
  }
  return {
    kind: 'file',
    name: att.name,
    text: att.text || '',
  };
}
