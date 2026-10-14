import { useCallback, useRef, useState } from 'react';
import { allowUserPath } from '../../lib/util.js';
import { MAX_SRCS } from './constants.jsx';

/**
 * 源视频列表：添加 / 拖放导入 / 系统对话框选择。
 */
export function useVideoSources({ message, setResults }) {
  const inputRef = useRef(null);
  const [srcs, setSrcs] = useState([]);
  const [activeIdx, setActiveIdx] = useState(0);
  const [dragOver, setDragOver] = useState(false);

  const addPaths = useCallback((paths) => {
    // 选中文件的父目录先进本会话媒体白名单（/api/videos/file 回显预览要它）
    for (const p of paths) allowUserPath(p);
    setSrcs((prev) => {
      const next = [...prev];
      for (const p of paths) {
        const s = String(p || '').trim();
        if (!s) continue;
        if (next.includes(s)) continue;
        if (next.length >= MAX_SRCS) {
          message.warning(`单次最多 ${MAX_SRCS} 个视频`);
          break;
        }
        next.push(s);
      }
      return next;
    });
    setResults([]);
  }, [message]);

  /** WebView2 拖放没有 file.path → 流式传到本机换绝对路径。 */
  const importDroppedFile = async (file) => {
    const res = await fetch(
      `/api/videos/import?name=${encodeURIComponent(file.name || 'clip.mp4')}`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/octet-stream' },
        body: file,
      },
    );
    if (res.status === 401) throw new Error('需要登录');
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data.path;
  };

  const onFiles = async (fileList) => {
    const arr = Array.from(fileList || []);
    if (!arr.length) return;
    const paths = [];
    const needUpload = [];
    for (const f of arr) {
      const p = f.path;
      const abs = typeof p === 'string'
        && (/^[a-zA-Z]:[\\/]/.test(p) || p.startsWith('/'));
      if (abs) paths.push(p);
      else needUpload.push(f);
    }
    if (needUpload.length) {
      const hide = message.loading(`正在导入 ${needUpload.length} 个视频…`, 0);
      try {
        for (const f of needUpload) {
          const p = await importDroppedFile(f);
          if (p) paths.push(p);
        }
      } catch (e) {
        message.error(e.message || '导入失败');
      } finally {
        hide();
      }
    }
    if (paths.length) {
      addPaths(paths);
      return;
    }
    message.warning('导入失败：请点「添加」用系统对话框选择视频/音频文件');
  };

  const pickFiles = async () => {
    const apiObj = window.pywebview?.api;
    // 桌面端：视频/音频/图片 过滤器的原生多选（勿再用 pick_note_files——
    // 那是笔记的「原生多选图片」对话框，视频页借它弹出的一直是图片过滤器）
    if (apiObj?.pick_video_files) {
      const files = await apiObj.pick_video_files();
      if (files?.length) {
        addPaths(Array.isArray(files) ? files : [files]);
        return;
      }
      // 用户取消对话框：不要落到隐藏的 browser input
      return;
    }
    inputRef.current?.click();
  };

  return {
    inputRef,
    srcs,
    setSrcs,
    activeIdx,
    setActiveIdx,
    dragOver,
    setDragOver,
    addPaths,
    importDroppedFile,
    onFiles,
    pickFiles,
  };
}
