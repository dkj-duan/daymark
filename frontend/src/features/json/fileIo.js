/* JSON 工作台的文件进出：统一 BOM 解码、文本下载与文件名处理。 */

export function decodeTextBuffer(buffer) {
  const bytes = new Uint8Array(buffer || []);
  if (bytes.length >= 2 && bytes[0] === 0xff && bytes[1] === 0xfe) {
    return new TextDecoder('utf-16le').decode(bytes);
  }
  if (bytes.length >= 2 && bytes[0] === 0xfe && bytes[1] === 0xff) {
    return new TextDecoder('utf-16be').decode(bytes);
  }
  return new TextDecoder('utf-8').decode(bytes);
}

export async function readFileText(file) {
  return decodeTextBuffer(await file.arrayBuffer());
}

export function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename || 'download';
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function downloadText(text, filename) {
  downloadBlob(new Blob([text ?? ''], { type: 'application/json;charset=utf-8' }), filename);
}

export function fileNameOf(path) {
  return String(path || '').split(/[\\/]/).pop() || '';
}

export function stripExt(name) {
  return String(name || '').replace(/\.[^.]+$/, '');
}

export function isJsonlName(name) {
  return /\.(jsonl|ndjson)$/i.test(String(name || ''));
}

/** 桌面端原生选择框（返回绝对路径）；浏览器模式返回空串，调用方退回 input。 */
export async function pickNativeJsonFile() {
  const apiObj = window.pywebview?.api;
  if (!apiObj?.pick_compare_file) return '';
  try {
    return await apiObj.pick_compare_file('text');
  } catch {
    return '';
  }
}

export async function pickNativeSavePath(startDir = '', defaultName = '') {
  const apiObj = window.pywebview?.api;
  if (!apiObj?.pick_save_path) return '';
  try {
    return await apiObj.pick_save_path(startDir, defaultName);
  } catch {
    return '';
  }
}
