import { useRef, useState } from 'react';
import { api } from '../../lib/api.js';
import { MAX_AVATAR_MB, fmtMb, readImageAsDataURL, shrinkAvatar } from './avatarUtils.js';

export function useSettingsAvatar({ setS, setAvatarUrl, onSaved, message }) {
  const [avatarBusy, setAvatarBusy] = useState(false);
  const avatarInputRef = useRef(null);

  const rejectTooLarge = (bytes) => {
    message.warning(
      `图片 ${fmtMb(bytes)} 超过 ${MAX_AVATAR_MB}MB 限制，无法上传，请压缩到 ${MAX_AVATAR_MB}MB 以内后再试`,
    );
  };

  const applyAvatarResult = (r) => {
    const url = r?.profile?.avatar_url || '';
    setAvatarUrl(url);
    setS((old) => ({ ...old, profile: { ...(old.profile || {}), ...(r.profile || {}) } }));
    const fmt = r?.format ? String(r.format).toUpperCase() : '';
    const kb = r?.bytes != null ? Math.max(1, Math.round(r.bytes / 1024)) : null;
    message.success(fmt && kb ? `头像已更新（${fmt} · ${kb}KB）` : '头像已更新');
    onSaved?.();
  };

  const startAvatarPick = async () => {
    const bridge = typeof window !== 'undefined' ? window.pywebview?.api : null;
    if (bridge?.pick_avatar_file && bridge?.upload_avatar_from_path) {
      setAvatarBusy(true);
      try {
        const path = await bridge.pick_avatar_file();
        if (!path) {
          setAvatarBusy(false);
          return;
        }
        const r = await bridge.upload_avatar_from_path(path);
        if (!r?.ok) {
          const err = r?.error || '上传失败';
          if (r?.size != null && r?.limit != null) rejectTooLarge(r.size);
          else message.error(err);
          setAvatarBusy(false);
          return;
        }
        applyAvatarResult(r);
      } catch (err) {
        message.error(err?.message || '上传失败');
      }
      setAvatarBusy(false);
      return;
    }
    avatarInputRef.current?.click();
  };

  const onPickAvatar = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    if (!/^image\//.test(file.type)) {
      message.warning('请选择图片文件（PNG / JPEG / WebP）');
      return;
    }
    if (file.size > MAX_AVATAR_MB * 1024 * 1024) {
      rejectTooLarge(file.size);
      return;
    }
    setAvatarBusy(true);
    try {
      const raw = await readImageAsDataURL(file);
      const image = await shrinkAvatar(raw, file.size > 200 * 1024);
      const r = await api('POST', '/api/profile/avatar', { image });
      if (!r?.ok && r?.error) {
        message.error(r.error);
        setAvatarBusy(false);
        return;
      }
      applyAvatarResult(r);
    } catch (err) {
      const text = String(err.message || '头像上传失败');
      const m = text.match(/(\d+(?:\.\d+)?)\s*MB/);
      if (/超过|20MB|图片过大/.test(text) && m) rejectTooLarge(parseFloat(m[1]) * 1024 * 1024);
      else message.error(text);
    }
    setAvatarBusy(false);
  };

  const removeAvatar = async () => {
    setAvatarBusy(true);
    try {
      await api('DELETE', '/api/profile/avatar');
      setAvatarUrl('');
      setS((old) => ({ ...old, profile: { ...(old.profile || {}), name: old.profile?.name || '', avatar_url: '' } }));
      message.success('已移除头像');
      onSaved?.();
    } catch (err) {
      message.error(err.message || '移除失败');
    }
    setAvatarBusy(false);
  };

  return { avatarBusy, avatarInputRef, startAvatarPick, onPickAvatar, removeAvatar };
}
