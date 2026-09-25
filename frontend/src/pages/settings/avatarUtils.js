/** 头像压缩/读取纯函数 */
export const MAX_AVATAR_MB = 20;

export const fmtMb = (bytes) => {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)}MB`;
  return `${Math.max(1, Math.round(bytes / 1024))}KB`;
};

export const readImageAsDataURL = (file) => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(String(reader.result || ''));
  reader.onerror = () => reject(new Error('读取图片失败'));
  reader.readAsDataURL(file);
});

export const shrinkAvatar = (dataUrl, preferWebp = false) => new Promise((resolve) => {
  const img = new Image();
  img.onload = () => {
    try {
      const side = Math.min(img.width, img.height);
      const canvas = document.createElement('canvas');
      canvas.width = 256; canvas.height = 256;
      const ctx = canvas.getContext('2d');
      const left = (img.width - side) / 2;
      const top = (img.height - side) / 2;
      ctx.drawImage(img, left, top, side, side, 0, 0, 256, 256);
      const png = canvas.toDataURL('image/png');
      if (!preferWebp) { resolve(png); return; }
      try {
        const webp = canvas.toDataURL('image/webp', 0.85);
        if (webp && webp.startsWith('data:image/webp') && webp.length < png.length) {
          resolve(webp);
          return;
        }
      } catch { /* 浏览器不支持 webp 时回落 PNG */ }
      resolve(png);
    } catch {
      resolve(dataUrl);
    }
  };
  img.onerror = () => resolve(dataUrl);
  img.src = dataUrl;
});
