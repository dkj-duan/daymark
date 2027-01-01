import { useCallback, useRef, useState } from 'react';
import { createMediaDraft } from '../../features/media/createMediaDraft.js';
import { allowUserPath } from '../../lib/util.js';
import { MAX_SRCS } from './constants.jsx';
import { formatBytes } from './utils.js';

/**
 * 源视频列表：添加 / 拖放导入 / 系统对话框选择。
 */
const useSourcesDraft = createMediaDraft();

export function useVideoSources({ message, setResults, kind = 'video' }) {
  const inputRef = useRef(null);
  const [srcs, setSrcs] = useSourcesDraft(`${kind}:srcs`, []);
  const [activeIdx, setActiveIdx] = useSourcesDraft(`${kind}:active`, 0);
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
  }, [message, setResults, setSrcs]);

  /** WebView2 拖放没有 file.path → 流式传到本机换绝对路径。
      用 XHR 而不是 fetch：只有 XHR 能报上传进度——拖一个几 GB 的视频进来时
      没有百分比，界面看着就像卡死了。 */
  const importDroppedFile = (file, onProgress) => new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST',
      `/api/videos/import?name=${encodeURIComponent(file.name || 'clip.mp4')}`);
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');
    if (onProgress) {
      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable) onProgress(e.loaded, e.total);
      };
    }
    xhr.onload = () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText || '{}'); } catch { /* 非 JSON */ }
      if (xhr.status === 401) { reject(new Error('需要登录')); return; }
      if (xhr.status >= 200 && xhr.status < 300 && data.path) {
        resolve(data.path);
        return;
      }
      reject(new Error(data.error || `HTTP ${xhr.status}`));
    };
    xhr.onerror = () => reject(new Error('导入中断（连接或磁盘写入失败）'));
    xhr.ontimeout = () => reject(new Error('导入超时'));
    xhr.send(file);
  });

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
      const key = 'vigil-video-import';
      const totalBytes = needUpload.reduce((n, f) => n + (f.size || 0), 0);
      // 大文件必须给进度：复制到临时目录要几十秒到几分钟，只转圈等于假死
      message.open({
        key, type: 'loading', duration: 0,
        content: needUpload.length > 1
          ? `正在导入 ${needUpload.length} 个视频（共 ${formatBytes(totalBytes)}）…`
          : `正在导入 ${formatBytes(totalBytes)}，大文件请稍候…`,
      });
      try {
        for (let i = 0; i < needUpload.length; i += 1) {
          const f = needUpload[i];
          let lastPct = -1;
          const onProgress = (loaded, total) => {
            const pct = Math.min(100, Math.round((loaded * 100) / (total || 1)));
            if (pct === lastPct || pct - lastPct < 4) return;   // 别刷太密
            lastPct = pct;
            message.open({
              key, type: 'loading', duration: 0,
              content: `正在导入（${i + 1}/${needUpload.length}）${f.name}`
                + ` · ${formatBytes(loaded)} / ${formatBytes(total)} · ${pct}%`,
            });
          };
          const p = await importDroppedFile(f, onProgress);
          if (p) paths.push(p);
        }
      } catch (e) {
        message.error(e.message || '导入失败');
      } finally {
        message.destroy(key);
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
