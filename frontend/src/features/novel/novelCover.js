/* 小说封面：读图 → base64 上传（后端落盘到数据目录 novels/covers/）→ 取图 URL。
   书架卡片与工作台书籍卡共用这一份，别各写一套。 */
import { api } from '../../lib/api.js';

/** 封面 URL；文件名带 token，所以用 v= 做缓存失效。没有封面返回空串。 */
export const coverUrl = (novel) => (
  novel && novel.cover
    ? `/api/novels/${novel.uid}/cover?v=${encodeURIComponent(novel.cover)}`
    : ''
);

export function readImageFile(file) {
  return new Promise((resolve, reject) => {
    const fr = new FileReader();
    fr.onload = () => resolve(String(fr.result || ''));
    fr.onerror = () => reject(new Error('读取图片失败'));
    fr.readAsDataURL(file);
  });
}

/** 上传/替换封面，返回更新后的 novel。 */
export async function uploadCover(uid, file) {
  const image = await readImageFile(file);
  const d = await api('POST', `/api/novels/${uid}/cover`, { image });
  return d.novel;
}

/** 移除封面，返回更新后的 novel。 */
export async function removeCover(uid) {
  const d = await api('DELETE', `/api/novels/${uid}/cover`);
  return d.novel;
}

export const COVER_ACCEPT = 'image/png,image/jpeg,image/webp,image/gif';
