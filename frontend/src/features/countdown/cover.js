export const COVER_TYPES = 'image/png,image/jpeg,image/webp,image/gif';

export async function readCover(file) {
  if (file.size > 20_000_000) throw new Error('请选择 20 MB 以内的图片');
  if (!file.size || (file.type && !COVER_TYPES.split(',').includes(file.type))) {
    throw new Error('请选择 PNG、JPEG、WebP 或 GIF 图片');
  }
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = reader.onabort = () => reject(new Error('读取图片失败，请重新选择'));
    reader.readAsDataURL(file);
  });
}

// 封面只能绑定已存在的日子。第二步失败时仍返回已保存的条目，重试沿用同一个 uid。
export async function saveCountdown(request, editor, payload) {
  const root = '/api/countdowns';
  const { item } = editor.uid
    ? await request('PUT', `${root}/${editor.uid}`, payload)
    : await request('POST', root, payload);
  const path = `${root}/${item.uid}/cover`;
  try {
    if (editor.pendingCover) {
      await request('POST', path, { image: editor.pendingCover });
    } else if (editor.pendingCover === '' && editor.cover_url) {
      await request('DELETE', path);
    }
  } catch (error) {
    return { item, coverError: error.message || '封面保存失败' };
  }
  return { item };
}
