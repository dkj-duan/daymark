import { useCallback, useEffect, useState } from 'react';
import { api } from '../../lib/api.js';

/**
 * FFmpeg 探测 / 安装 / 自定义路径。
 * 返回值与原先组件内局部变量语义一致。
 */
export function useFfmpeg({ message, modal }) {
  const [ffmpeg, setFfmpeg] = useState(null);
  const [installing, setInstalling] = useState(false);
  const [ffPathDraft, setFfPathDraft] = useState('');

  const refreshFfmpeg = useCallback(async () => {
    try {
      const d = await api('GET', '/api/videos/ffmpeg');
      setFfmpeg(d);
      setInstalling(!!d?.installing);
      setFfPathDraft(d?.custom_path || '');
      return d;
    } catch {
      setFfmpeg(null);
      return null;
    }
  }, []);

  useEffect(() => { refreshFfmpeg(); }, [refreshFfmpeg]);

  useEffect(() => {
    if (!installing) return undefined;
    const t = setInterval(async () => {
      const d = await refreshFfmpeg();
      if (!d?.installing) {
        clearInterval(t);
        if (d?.available) message.success(d.hint || 'FFmpeg 已就绪');
        else if (d?.install?.status === 'error') {
          message.error(d.install.message || '安装失败');
        }
      }
    }, 2000);
    return () => clearInterval(t);
  }, [installing, refreshFfmpeg, message]);

  const installFfmpeg = async (method) => {
    try {
      const d = await api('POST', '/api/videos/ffmpeg/install', { method });
      message.info(d.message || '已开始安装');
      setInstalling(true);
      await refreshFfmpeg();
    } catch (e) {
      message.error(e.message);
    }
  };

  const saveFfmpegPath = async (path) => {
    try {
      const d = await api('POST', '/api/videos/ffmpeg', { path: path || '' });
      message.success(d.hint || '已保存');
      await refreshFfmpeg();
    } catch (e) {
      message.error(e.message);
    }
  };

  const pickFfmpegLocal = async () => {
    const apiObj = window.pywebview?.api;
    if (apiObj?.pick_ffmpeg_file) {
      // 传当前 ffmpeg 路径，对话框直接落在它所在目录（默认会落到上次访问的文件夹）
      const p = await apiObj.pick_ffmpeg_file(ffmpeg?.path || '');
      if (p) {
        setFfPathDraft(p);
        await saveFfmpegPath(p);
      }
      return;
    }
    modal.info({
      title: '选择本地 FFmpeg',
      content: '浏览器模式请粘贴 ffmpeg.exe 完整路径后点「保存路径」。桌面端可点「浏览」直接选文件。',
    });
  };

  return {
    ffmpeg,
    installing,
    ffPathDraft,
    setFfPathDraft,
    refreshFfmpeg,
    installFfmpeg,
    saveFfmpegPath,
    pickFfmpegLocal,
  };
}
