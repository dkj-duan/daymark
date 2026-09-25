export function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const v = String(reader.result || '');
      resolve(v.includes(',') ? v.split(',')[1] : v);
    };
    reader.onerror = () => reject(new Error('读取文件失败'));
    reader.readAsDataURL(file);
  });
}

export function base64ToBlob(b64, type = 'application/octet-stream') {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) bytes[i] = bin.charCodeAt(i);
  return new Blob([bytes], { type });
}

export function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function formatBytes(n) {
  const b = Number(n) || 0;
  if (b >= 1024 * 1024 * 1024) return `${(b / (1024 ** 3)).toFixed(2)} GB`;
  if (b >= 1024 * 1024) return `${(b / (1024 * 1024)).toFixed(1)} MB`;
  if (b >= 1024) return `${(b / 1024).toFixed(0)} KB`;
  return `${b} B`;
}

// 抠图预览：后端灰度 alpha 掩膜（白=人物）→ 半透明绿色叠加层。
// 与画笔保留区同色 rgba(82,196,26,0.55)，叠在原图上高亮识别区域。
// 浏览器 mask-image 认 alpha 通道不认灰度，必须在 canvas 里逐像素转成 RGBA。
export const tintAlphaPng = (b64) => new Promise((resolve, reject) => {
  const im = new Image();
  im.onload = () => {
    try {
      const cv = document.createElement('canvas');
      cv.width = im.naturalWidth;
      cv.height = im.naturalHeight;
      const ctx = cv.getContext('2d');
      ctx.drawImage(im, 0, 0);
      const d = ctx.getImageData(0, 0, cv.width, cv.height);
      const px = d.data;
      for (let i = 0; i < px.length; i += 4) {
        const g = px[i]; // 灰度图 RGB 相等，取 R 作掩膜强度
        px[i] = 82; px[i + 1] = 196; px[i + 2] = 26;
        px[i + 3] = Math.round((g / 255) * 100); // 峰值约 39%，与画笔叠层一致
      }
      ctx.putImageData(d, 0, 0);
      resolve(cv.toDataURL('image/png'));
    } catch (err) {
      reject(err);
    }
  };
  im.onerror = () => reject(new Error('掩膜加载失败'));
  im.src = `data:image/png;base64,${b64}`;
});
