/* 全局拖放文件跨页面交棒队列（纯内存 + 可选后端暂存，单次消费即清空）。
 * 解决 GlobalDropOverlay 跳转至 UploadPage / LanPage / ProxyPage 等页面时，
 * 目标页能直接拿到用户刚刚拖入的原生 File 对象或已暂存的本机文件路径并自动填表。
 */

const pending = new Map();

export function setPendingDrop(target, payload) {
  if (!target) return;
  pending.set(String(target), { payload, at: Date.now() });
}

export function takePendingDrop(target, { maxAgeMs = 30000 } = {}) {
  const key = String(target || '');
  const entry = pending.get(key);
  if (!entry) return null;
  pending.delete(key);
  if (Date.now() - entry.at > maxAgeMs) return null;
  return entry.payload;
}

/* 通过 /api/launcher/import 把拖放文件流式落到暂存目录，换回目标页 ?in= 或后端可读的本机路径 */
export async function stageDroppedFile(file) {
  const qs = new URLSearchParams({ name: file.name || 'dropped.bin' }).toString();
  const resp = await fetch(`/api/launcher/import?${qs}`, {
    method: 'POST',
    credentials: 'same-origin',
    body: file,
  });
  let data = {};
  try { data = await resp.json(); } catch { /* ignore */ }
  if (!resp.ok || !data.path) {
    throw new Error(data.error || `暂存文件失败（HTTP ${resp.status}）`);
  }
  return data.path;
}
