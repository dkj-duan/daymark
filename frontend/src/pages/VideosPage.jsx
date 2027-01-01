import { submitMediaTask, waitForMediaTask } from '../hooks/useMediaTaskPoll.js';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { usePagePending } from '../components/PagePreparation.jsx';
import {
  App as AntApp, Button, Input,
} from 'antd';
import {
  ClearOutlined, FolderOpenOutlined, PlayCircleOutlined,
  PlusOutlined, StopOutlined, VideoCameraOutlined,
  CloudDownloadOutlined, CheckCircleOutlined, ReloadOutlined,
} from '@ant-design/icons';
import MediaJobActions from '../features/media/MediaJobActions.jsx';
import { createMediaDraft } from '../features/media/createMediaDraft.js';
import { api } from '../lib/api.js';
import { revealSavedPath } from '../lib/downloads.js';
import { allowUserPath } from '../lib/util.js';
import Particles from '../components/Particles.jsx';
import PageHead from '../components/PageHead.jsx';
import SegTabs from '../components/SegTabs.jsx';
import HistoryPopover from '../features/media/HistoryPopover.jsx';
import '../styles/videos.css';
import { MAX_SRCS, ACCEPT, FRAME_COUNT, TOOLS, CROP_RATIOS, PRESETS } from './videos/constants.jsx';
import { baseName, fmtTime, formatBytes } from './videos/utils.js';
import { buildVideoOptions } from './videos/buildVideoOptions.js';
import ParamPanels from './videos/ParamPanels.jsx';
import { useFfmpeg } from './videos/useFfmpeg.js';
import { useVideoSources } from './videos/useVideoSources.js';
import { stripInParam } from '../features/files/fmShared.jsx';

/**
 * 视频处理：对齐图片处理设计语言——顶栏工具 + 大预览 + 右侧浮空坞 + 底栏。
 * 时长截取 = 缩略图时间轴拖选；画面裁剪 = 预览上框选（同图片变换）。
 */
const useDraft = createMediaDraft();

export default function VideosPage({ initialTool = null, initialIns = null }) {
  const { message, modal } = AntApp.useApp();
  const videoRef = useRef(null);
  const layerRef = useRef(null);
  const filmstripRef = useRef(null);

  // 支持 #/videos?tool=audio 这类深链（工具箱「音频处理」卡片直达音频转换）
  const [tool, setTool] = useDraft('tool',
    TOOLS.some((t) => t.key === initialTool) ? initialTool : 'compress',
  );
  const [busy, setBusy] = useDraft('busy', false);
  const [progress, setProgress] = useDraft('progress', 0);
  const [jobId, setJobId] = useDraft('jobId', '');
  const [canCancel, setCanCancel] = useDraft('canCancel', false);
  const [targetDir, setTargetDir] = useState('');
  const [preferencesReady, setPreferencesReady] = useState(false);
  const [dataDir, setDataDir] = useState('');
  usePagePending(!preferencesReady);
  const [results, setResults] = useDraft('results', []);
  const [opHistory, setOpHistory] = useDraft('opHistory', []);
  const [busyLabel, setBusyLabel] = useDraft('busyLabel', '处理中');
  const hasPicker = typeof window !== 'undefined' && !!window.pywebview?.api?.pick_folder;

  // FFmpeg 探测/安装
  const {
    ffmpeg, installing, ffPathDraft, setFfPathDraft,
    refreshFfmpeg, installFfmpeg, saveFfmpegPath, pickFfmpegLocal,
  } = useFfmpeg({ message, modal });

  // 源列表（含 inputRef / 拖放）
  const {
    inputRef, srcs, setSrcs, activeIdx, setActiveIdx,
    dragOver, setDragOver, addPaths, importDroppedFile, onFiles, pickFiles,
  } = useVideoSources({ message, setResults });

  /* 文件管理「发去视频处理」交棒：?in=<路径>（可多条，多选发送）→ 直接进源列表
     （addPaths 自带白名单登记与按路径去重，和拖放/对话框同一条入列链） */
  useEffect(() => {
    if (!initialIns || !initialIns.length) return undefined;
    addPaths(initialIns);
    stripInParam();
    return undefined;
  }, [initialIns]);  // eslint-disable-line react-hooks/exhaustive-deps


  // 记忆保存目录（localStorage + 服务端 settings）——与图片处理一致
  useEffect(() => {
    const remembered = (() => {
      try { return localStorage.getItem('vigil_videos_outdir') || ''; } catch { return ''; }
    })();
    if (remembered) setTargetDir(remembered);
    api('GET', '/api/settings')
      .then((d) => {
        const saved = d?.videos?.output_dir;
        if (saved && !remembered) setTargetDir(saved);
        return api('GET', '/api/data-dir');
      })
      .then((dd) => {
        const base = dd?.data_dir || '';
        if (base) {
          setDataDir(base);
          setTargetDir((prev) => prev || `${base}/videos`);
        }
      })
      .catch(() => { /* 稍后手动填 */ })
      .finally(() => setPreferencesReady(true));
  }, []);

  useEffect(() => {
    const dir = (targetDir || '').trim();
    if (!dir) return undefined;
    try { localStorage.setItem('vigil_videos_outdir', dir); } catch { /* ignore */ }
    const t = setTimeout(() => {
      api('POST', '/api/settings', { videos: { output_dir: dir } }).catch(() => { /* ignore */ });
    }, 400);
    return () => clearTimeout(t);
  }, [targetDir]);

  // video meta
  const [duration, setDuration] = useState(0);
  const [vidW, setVidW] = useState(0);
  const [vidH, setVidH] = useState(0);
  const [probe, setProbe] = useState(null); // {duration,width,height,video,audio,size}
  const [frames, setFrames] = useState([]); // [{t, url}]
  const [framesLoading, setFramesLoading] = useState(false);

  // params
  const [crf, setCrf] = useDraft('crf', 23);
  const [maxH, setMaxH] = useDraft('maxH', 0);
  const [trimStart, setTrimStart] = useDraft('trimStart', 0);
  const [trimEnd, setTrimEnd] = useDraft('trimEnd', 0);
  const [crop, setCrop] = useDraft('crop', { x: 0, y: 0, w: 0, h: 0 });
  const [cropRatio, setCropRatio] = useDraft('cropRatio', 'free');
  const [fmt, setFmt] = useDraft('fmt', 'mp4');
  const [resizeW, setResizeW] = useDraft('resizeW', 0);
  const [resizeH, setResizeH] = useDraft('resizeH', 0);
  const [rotate, setRotate] = useDraft('rotate', 0);
  const [flip, setFlip] = useDraft('flip', '');
  const [coverImage, setCoverImage] = useDraft('coverImage', '');
  const [audioFmt, setAudioFmt] = useDraft('audioFmt', 'mp3');
  const [audioBitrate, setAudioBitrate] = useDraft('audioBitrate', '192k');
  const [frameMode, setFrameMode] = useDraft('frameMode', 'fps');
  const [frameVal, setFrameVal] = useDraft('frameVal', 1);
  const [frameFmt, setFrameFmt] = useDraft('frameFmt', 'jpg');
  const [gifFps, setGifFps] = useDraft('gifFps', 10);
  const [gifWidth, setGifWidth] = useDraft('gifWidth', 480);
  const [speed, setSpeed] = useDraft('speed', 1);
  const [mute, setMute] = useDraft('mute', false);
  const [volume, setVolume] = useDraft('volume', 0);
  const [currentTime, setCurrentTime] = useState(0);
  const [geometrySource, setGeometrySource] = useDraft('geometrySource', '');
  const frameRequest = useRef(0);
  const [previewKey, setPreviewKey] = useState(0);
  const coverInputRef = useRef(null);
  const previewRetryRef = useRef('');   // 已做过 403 兜底重载的源路径

  const active = srcs[activeIdx] || '';
  useEffect(() => {
    if (TOOLS.some((entry) => entry.key === initialTool)) setTool(initialTool);
  }, [initialTool, setTool]);
  const videoUrl = active
    ? `/api/videos/file?path=${encodeURIComponent(active)}`
    : '';

  /* 预览按绝对路径回显：当前源与封面图（对话框/粘贴/浏览器任一来源）
     都登记进本会话媒体白名单，防 /api/videos/file 403。失败静默。 */
  useEffect(() => { if (active) allowUserPath(active); }, [active]);
  useEffect(() => { if (coverImage) allowUserPath(coverImage); }, [coverImage]);

  const pickFolder = async () => {
    if (hasPicker) {
      // 传当前输出目录，文件夹对话框从它开始而不是上次访问的位置
      const dir = await window.pywebview.api.pick_folder(targetDir || '');
      if (dir) setTargetDir(dir);
      return;
    }
    message.info('浏览器模式请粘贴输出目录绝对路径');
  };

  const pickCoverImage = async () => {
    const apiObj = window.pywebview?.api;
    // 桌面：复用图片选择对话框（头像同一能力）
    if (apiObj?.pick_avatar_file) {
      const p = await apiObj.pick_avatar_file();
      if (p) setCoverImage(p);
      return;
    }
    if (apiObj?.pick_image_file) {
      const p = await apiObj.pick_image_file();
      if (p) setCoverImage(p);
      return;
    }
    coverInputRef.current?.click();
  };

  const applyPreset = (p) => {
    const a = p.apply || {};
    if (a.crf != null) setCrf(a.crf);
    if (a.maxH != null) setMaxH(a.maxH);
    if (a.fmt) setFmt(a.fmt);
    if (a.resizeScale != null && vidW && vidH) {
      const s = Number(a.resizeScale) / 100;
      setResizeW(Math.max(2, Math.round(vidW * s)));
      setResizeH(Math.max(2, Math.round(vidH * s)));
    }
    message.success(`已应用预设：${p.label}`);
  };

  /* 胶片条：改由后端 ffmpeg 抽帧（/api/videos/frames），前端只负责显示图片。
     以前这里另开一个 <video> 设 preload=auto 再 seek 十几次——大视频等于让
     WebView 反复解码整段，渲染线程被按死（导入大文件就「卡死」的根源）。 */
  const captureFrames = useCallback(async (path) => {
    if (!path) {
      setFrames([]);
      return;
    }
    const request = ++frameRequest.current;
    setFramesLoading(true);
    setFrames([]);
    try {
      const d = await api('GET',
        `/api/videos/frames?path=${encodeURIComponent(path)}&count=${FRAME_COUNT}&delivery=file`);
      if (request === frameRequest.current) setFrames(Array.isArray(d?.frames) ? d.frames : []);
    } catch {
      if (request === frameRequest.current) setFrames([]);
    } finally {
      if (request === frameRequest.current) setFramesLoading(false);
    }
  }, []);

  // reset when active video changes
  useEffect(() => {
    setDuration(0);
    setVidW(0);
    setVidH(0);
    setProbe(null);
    setFrames([]);
    frameRequest.current += 1;
    setFramesLoading(false);
    if (geometrySource !== active) {
      setGeometrySource(active);
      setTrimStart(0);
      setTrimEnd(0);
      setResizeW(0);
      setResizeH(0);
      setCrop({ x: 0, y: 0, w: 0, h: 0 });
    }
    setPreviewKey((k) => k + 1);
  }, [active, tool]); // eslint-disable-line react-hooks/exhaustive-deps

  const onVideoMeta = async () => {
    const v = videoRef.current;
    if (!v) return;
    const d = Number.isFinite(v.duration) ? v.duration : 0;
    setDuration(d);
    setVidW(v.videoWidth || 0);
    setVidH(v.videoHeight || 0);
    if (v.videoWidth && v.videoHeight) {
      setResizeW((width) => width || v.videoWidth);
      setResizeH((height) => height || v.videoHeight);
    }
    if (tool === 'trim' && trimEnd <= 0) setTrimEnd(d || 10);
    if (tool === 'trim' && trimStart > 0 && trimEnd <= trimStart) setTrimEnd(d || 10);
    if (tool === 'crop') {
      setCrop((region) => region.w ? region : { x: 0, y: 0, w: v.videoWidth || 0, h: v.videoHeight || 0 });
    }
    if (active) {
      try {
        const p = await api('POST', '/api/videos/probe', { src: active });
        if (videoRef.current !== v) return;
        setProbe(p);
        if (p.duration) setDuration(p.duration);
        if (p.width) setVidW(p.width);
        if (p.height) setVidH(p.height);
        if (p.width && p.height) {
          setResizeW((width) => width || p.width);
          setResizeH((height) => height || p.height);
        }
      } catch {
        if (videoRef.current !== v) return;
        setProbe({
          duration: d || null,
          width: v.videoWidth || null,
          height: v.videoHeight || null,
          video: null,
          audio: null,
          size: 0,
        });
      }
      if (tool === 'trim') {
        captureFrames(active);
      }
    }
  };

  /* 纯音频源（音频文件输入）：视频类工具的编码参数对它不成立，只放行音频转换 */
  const activeIsAudio = !!(probe && !probe.video && probe.audio);
  useEffect(() => {
    if (activeIsAudio && !TOOLS.find((t) => t.key === tool)?.audioOk) {
      setTool('audio');
    }
  }, [activeIsAudio, tool]);

  const buildOptions = () => buildVideoOptions({
    tool, crf, maxH, trimStart, trimEnd, crop, fmt, resizeW, resizeH,
    rotate, flip, coverImage, srcs, audioFmt, audioBitrate, probe,
    frameMode, frameVal, frameFmt, gifFps, gifWidth,
    speed, mute, volume,
  });

  // 倍速 / 静音实时映射到播放器预览
  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    try { v.playbackRate = Math.max(0.25, Math.min(4, Number(speed) || 1)); } catch { /* ignore */ }
    v.muted = !!mute;
  }, [speed, mute, active, previewKey]);

  const setInAtCurrent = useCallback(() => {
    if (!duration) return;
    const t = videoRef.current?.currentTime ?? currentTime;
    setTrimStart(Math.max(0, Math.min(t, trimEnd - 0.1)));
  }, [duration, currentTime, trimEnd]);

  const setOutAtCurrent = useCallback(() => {
    if (!duration) return;
    const t = videoRef.current?.currentTime ?? currentTime;
    setTrimEnd(Math.min(duration, Math.max(t, trimStart + 0.1)));
  }, [duration, currentTime, trimStart]);

  // 键盘快捷键：Space 播放/暂停，I/O 设起止，←/→ 快退快进
  useEffect(() => {
    const onKey = (e) => {
      const tag = (e.target && e.target.tagName) || '';
      if (tag === 'INPUT' || tag === 'TEXTAREA' || e.target?.isContentEditable) return;
      const v = videoRef.current;
      if (!v || !active) return;
      if (e.code === 'Space') {
        e.preventDefault();
        if (v.paused) v.play().catch(() => {});
        else v.pause();
      } else if (tool === 'trim' && (e.key === 'i' || e.key === 'I')) {
        e.preventDefault();
        setInAtCurrent();
      } else if (tool === 'trim' && (e.key === 'o' || e.key === 'O')) {
        e.preventDefault();
        setOutAtCurrent();
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault();
        v.currentTime = Math.max(0, v.currentTime - (e.shiftKey ? 5 : 1));
      } else if (e.key === 'ArrowRight') {
        e.preventDefault();
        v.currentTime = Math.min(v.duration || duration || 0, v.currentTime + (e.shiftKey ? 5 : 1));
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [active, tool, duration, setInAtCurrent, setOutAtCurrent]);


  const recordOpHistory = useCallback((toolKey, count, failedCount, outPath) => {
    const meta = TOOLS.find((t) => t.key === toolKey);
    const now = new Date();
    const pad = (n) => String(n).padStart(2, '0');
    const time = `${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
    const summary = failedCount
      ? `${count} 成功 · ${failedCount} 失败`
      : `输出 ${count} 个文件`;
    setOpHistory((prev) => [{
      id: `${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      label: meta?.label || toolKey,
      time,
      summary,
      path: outPath || '',
    }, ...prev].slice(0, 30));
  }, []);

  const pollJob = useCallback(async (id, toolKey) => {
    const task = await waitForMediaTask('/api/videos/progress', id, (p) => {
      setProgress(p.percent || 0);
      setCanCancel(p.cancellable);
      if (p.status === 'queued' || p.status === 'running') setBusyLabel(p.status === 'queued' ? '已排队' : '处理中');
    });
    const result = task.result || {};
    setResults(result.results || []);
    setPreviewKey((k) => k + 1);
    const openDir = result.path || task.path;
    recordOpHistory(toolKey, result.count || 0, result.failed?.length || 0, openDir);
    if (task.status === 'cancelled') { message.info('已取消任务'); return; }
    if (task.error) throw new Error(task.error);
    if (result.failed?.length) {
      message.warning(`${result.count} 成功，${result.failed.length} 失败：${result.failed[0].error}`);
    } else {
      message.success(`已处理 ${result.count} 个结果 → ${openDir || ''}`);
    }
    setBusyLabel('已完成');
    await revealSavedPath(openDir, message);
  }, [message, recordOpHistory, setProgress, setBusyLabel, setResults, setCanCancel]);

  const process = async () => {
    if (busy) return;
    if (!srcs.length) {
      message.warning('请先添加视频路径');
      return;
    }
    if (!ffmpeg?.available) {
      message.error(ffmpeg?.hint || '未检测到 FFmpeg');
      return;
    }
    let options;
    try {
      options = buildOptions();
    } catch (e) {
      message.warning(e.message);
      return;
    }
    setBusy(true);
    setBusyLabel('处理中');
    setResults([]);
    setJobId('');
    setProgress(5);
    try {
      const body = {
        tool,
        srcs,
        options,
        delivery: 'folder',
      };
      if (targetDir.trim()) body.target_dir = targetDir.trim();
      const d = await submitMediaTask('/api/videos/process', body);
      setJobId(d.job_id);
      if (d.path) setTargetDir((prev) => prev || d.path);
      await pollJob(d.job_id, tool);
    } catch (e) {
      if (e.name === 'AbortError') { message.info(e.message); return; }
      message.error(e.message);
      setProgress(0);
      setBusyLabel('失败');
      await new Promise((r) => { setTimeout(r, 500); });
    } finally {
      setBusy(false);
      setCanCancel(false);
      setBusyLabel('处理中');
    }
  };

  /* ---------- trim timeline drag ---------- */
  const trimDrag = useRef(null);

  const timeFromClientX = (clientX) => {
    const el = filmstripRef.current;
    const v = videoRef.current;
    if (!el || !v || !duration) return 0;
    const rect = el.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
    return ratio * duration;
  };

  const onTrimPointerDown = (mode) => (e) => {
    if (tool !== 'trim' || !duration) return;
    e.preventDefault();
    e.stopPropagation();
    trimDrag.current = { mode, t0: timeFromClientX(e.clientX), s0: trimStart, e0: trimEnd };
    const onMove = (ev) => {
      const d = trimDrag.current;
      if (!d) return;
      const t = timeFromClientX(ev.clientX);
      if (d.mode === 'start') {
        const ns = Math.max(0, Math.min(d.e0 - 0.1, t));
        setTrimStart(ns);
      } else if (d.mode === 'end') {
        const ne = Math.max(d.s0 + 0.1, Math.min(duration, t));
        setTrimEnd(ne);
      } else {
        const delta = t - d.t0;
        let ns = d.s0 + delta;
        let ne = d.e0 + delta;
        const len = d.e0 - d.s0;
        if (ns < 0) { ns = 0; ne = len; }
        if (ne > duration) { ne = duration; ns = duration - len; }
        setTrimStart(Math.max(0, ns));
        setTrimEnd(Math.min(duration, ne));
      }
    };
    const onUp = () => {
      trimDrag.current = null;
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  };

  const setTrimPreset = (fracA, fracB) => {
    if (!duration) return;
    setTrimStart(duration * fracA);
    setTrimEnd(duration * fracB);
  };

  /* ---------- crop drag on video layer ---------- */
  const cropDrag = useRef(null);

  const stagePoint = (e) => {
    const layer = layerRef.current;
    if (!layer || !vidW) return null;
    const rect = layer.getBoundingClientRect();
    const sx = vidW / rect.width;
    const sy = vidH / rect.height;
    return {
      x: Math.max(0, Math.min(vidW, (e.clientX - rect.left) * sx)),
      y: Math.max(0, Math.min(vidH, (e.clientY - rect.top) * sy)),
    };
  };

  const constrainBox = (x0, y0, x1, y1) => {
    const ratio = CROP_RATIOS.find((r) => r.key === cropRatio)?.value;
    let x = Math.min(x0, x1);
    let y = Math.min(y0, y1);
    let w = Math.abs(x1 - x0);
    let h = Math.abs(y1 - y0);
    if (ratio) {
      const dirX = x1 >= x0 ? 1 : -1;
      const dirY = y1 >= y0 ? 1 : -1;
      w = dirX > 0 ? Math.min(w, vidW - x0) : Math.min(w, x0);
      h = w / ratio;
      if (dirY > 0) h = Math.min(h, vidH - y0);
      else h = Math.min(h, y0);
      w = h * ratio;
      if (dirX > 0) w = Math.min(w, vidW - x0);
      else w = Math.min(w, x0);
      x = dirX > 0 ? x0 : x0 - w;
      y = dirY > 0 ? y0 : y0 - h;
      return { x: Math.max(0, x), y: Math.max(0, y), w, h };
    }
    w = Math.min(w, dirXSafe(x0, vidW));
    h = Math.min(h, dirXSafe(y0, vidH));
    x = Math.max(0, Math.min(vidW - 1, x));
    y = Math.max(0, Math.min(vidH - 1, y));
    w = Math.max(1, Math.min(w, vidW - x));
    h = Math.max(1, Math.min(h, vidH - y));
    return { x, y, w, h };
  };

  function dirXSafe(origin, max) {
    return Math.max(1, origin > max / 2 ? origin : max - origin);
  }

  const beginCropDrag = (mode) => (e) => {
    if (tool !== 'crop' || !vidW) return;
    e.stopPropagation();
    e.preventDefault();
    const p = stagePoint(e);
    if (!p) return;
    cropDrag.current = { mode, startX: p.x, startY: p.y, origin: { ...crop } };
    if (mode === 'new') setCrop({ x: p.x, y: p.y, w: 1, h: 1 });
    const onMove = (ev) => {
      const q = stagePoint(ev);
      if (!q || !cropDrag.current) return;
      const d = cropDrag.current;
      if (d.mode === 'new') {
        setCrop(constrainBox(d.startX, d.startY, q.x, q.y));
      } else if (d.mode === 'move') {
        const nx = Math.max(0, Math.min(vidW - d.origin.w, d.origin.x + (q.x - d.startX)));
        const ny = Math.max(0, Math.min(vidH - d.origin.h, d.origin.y + (q.y - d.startY)));
        setCrop({ ...d.origin, x: nx, y: ny });
      } else if (d.mode === 'se') {
        const w = Math.max(2, Math.min(vidW - d.origin.x, d.origin.w + (q.x - d.startX)));
        const h = Math.max(2, Math.min(vidH - d.origin.y, d.origin.h + (q.y - d.startY)));
        setCrop({ ...d.origin, w, h });
      } else if (d.mode === 'nw') {
        const x = Math.max(0, Math.min(d.origin.x + d.origin.w - 2, q.x));
        const y = Math.max(0, Math.min(d.origin.y + d.origin.h - 2, q.y));
        setCrop({ x, y, w: d.origin.x + d.origin.w - x, h: d.origin.y + d.origin.h - y });
      } else if (d.mode === 'ne') {
        const right = Math.min(vidW, d.origin.x + d.origin.w + (q.x - d.startX));
        const y = Math.max(0, Math.min(d.origin.y + d.origin.h - 2, q.y));
        setCrop({ x: d.origin.x, y, w: Math.max(2, right - d.origin.x), h: d.origin.y + d.origin.h - y });
      } else if (d.mode === 'sw') {
        const x = Math.max(0, Math.min(d.origin.x + d.origin.w - 2, q.x));
        const bottom = Math.min(vidH, d.origin.y + d.origin.h + (q.y - d.startY));
        setCrop({ x, y: d.origin.y, w: d.origin.x + d.origin.w - x, h: Math.max(2, bottom - d.origin.y) });
      }
    };
    const onUp = () => {
      cropDrag.current = null;
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  };

  const applyCropRatio = (key) => {
    setCropRatio(key);
    const ratio = CROP_RATIOS.find((r) => r.key === key)?.value;
    if (!vidW) return;
    if (!ratio) {
      setCrop({ x: 0, y: 0, w: vidW, h: vidH });
      return;
    }
    let w = vidW;
    let h = Math.round(w / ratio);
    if (h > vidH) {
      h = vidH;
      w = Math.round(h * ratio);
    }
    setCrop({
      x: Math.round((vidW - w) / 2),
      y: Math.round((vidH - h) / 2),
      w, h,
    });
  };

  const cropBoxStyle = () => {
    if (!vidW || tool !== 'crop' || crop.w < 1) return null;
    return {
      left: `${(crop.x / vidW) * 100}%`,
      top: `${(crop.y / vidH) * 100}%`,
      width: `${(crop.w / vidW) * 100}%`,
      height: `${(crop.h / vidH) * 100}%`,
    };
  };

  const previewTransform = useMemo(() => {
    let t = '';
    if (tool === 'transform' && rotate) t += ` rotate(${rotate}deg)`;
    if (tool === 'transform' && flip) {
      if (flip === 'horizontal') t += ' scaleX(-1)';
      else if (flip === 'vertical') t += ' scaleY(-1)';
      else t += ' scale(-1, -1)';
    }
    return t.trim();
  }, [tool, rotate, flip]);

  /** 修改尺寸：目标画布 W×H；内容等比装入，多余黑边 */
  const resizeOut = useMemo(() => {
    if (resizeW >= 2 && resizeH >= 2) {
      return { w: Math.round(resizeW), h: Math.round(resizeH) };
    }
    if (vidW && vidH) return { w: vidW, h: vidH };
    return null;
  }, [resizeW, resizeH, vidW, vidH]);

  /** 画布内内容等比装入后的实际像素（letterbox 预览用） */
  const resizeFit = useMemo(() => {
    if (!resizeOut || !vidW || !vidH) return null;
    const s = Math.min(resizeOut.w / vidW, resizeOut.h / vidH, 1e9);
    const w = Math.max(2, Math.round(vidW * s));
    const h = Math.max(2, Math.round(vidH * s));
    return {
      w, h,
      padX: Math.max(0, Math.round((resizeOut.w - w) / 2)),
      padY: Math.max(0, Math.round((resizeOut.h - h) / 2)),
    };
  }, [resizeOut, vidW, vidH]);

  /** 画布宽高可独立设置（letterbox）；仍提供等比联动按钮 */
  const applyResizeW = (nextW) => {
    const w = Math.max(2, Math.round(Number(nextW) || 2));
    setResizeW(w);
  };

  const applyResizeH = (nextH) => {
    const h = Math.max(2, Math.round(Number(nextH) || 2));
    setResizeH(h);
  };

  const lockResizeToSource = () => {
    if (vidW && vidH) {
      setResizeW(vidW);
      setResizeH(vidH);
    }
  };

  const renderMetaBar = () => {
    if (!active) return null;
    const w = probe?.width || vidW;
    const h = probe?.height || vidH;
    const dur = probe?.duration || duration;
    const items = [];
    if (w && h) items.push(`${w}×${h}`);
    if (dur) items.push(fmtTime(dur));
    if (probe?.size) items.push(formatBytes(probe.size));
    if (probe?.video) items.push(probe.video.toUpperCase());
    if (probe?.audio) items.push(probe.audio);
    if (!items.length) return null;
    return (
      <div className="vid-meta-bar" title={active}>
        <span className="vid-meta-name">{baseName(active)}</span>
        {items.map((x) => (
          <span key={x} className="vid-meta-chip">{x}</span>
        ))}
      </div>
    );
  };

  const showFilmstrip = tool === 'trim';
  const trimLeft = duration ? (trimStart / duration) * 100 : 0;
  const trimWidth = duration ? Math.max(0.5, ((trimEnd - trimStart) / duration) * 100) : 0;
  const toolMeta = TOOLS.find((t) => t.key === tool);
  const VIDEO_GROUPS = useMemo(() => [
    { title: '编辑', items: TOOLS.filter((t) => !['merge', 'audio', 'frames', 'gif'].includes(t.key)) },
    { title: '导出', items: TOOLS.filter((t) => ['gif', 'audio', 'frames'].includes(t.key)) },
    { title: '合并', items: TOOLS.filter((t) => t.key === 'merge') },
  ], []);
  const activeGroup = VIDEO_GROUPS.find((g) => g.items.some((t) => t.key === tool)) || VIDEO_GROUPS[0];

  return (
    <div className="vid-tools-screen vid-v2">
      <PageHead
        icon={<VideoCameraOutlined />}
        title="视频处理"
        sub="批量视频处理 · 本地 FFmpeg 执行 · 数据不出本机"
        tools={(
          <SegTabs
            size="sm"
            items={VIDEO_GROUPS.map((g) => ({ value: g.title, label: g.title }))}
            value={activeGroup.title}
            onChange={(grpTitle) => {
              const g = VIDEO_GROUPS.find((x) => x.title === grpTitle);
              const first = g?.items?.find((tb) => !(activeIsAudio && !tb.audioOk));
              if (first) setTool(first.key);
            }}
            ariaLabel="视频工具分类"
          />
        )}
        acts={(
          <>
            {ffmpeg?.available && (
              <span className="vid-ff-pill" title={ffmpeg.path}>
                <CheckCircleOutlined style={{ color: 'var(--green)' }} /> FFmpeg 已就绪
                <Button
                  size="small"
                  type="text"
                  icon={<ReloadOutlined />}
                  onClick={refreshFfmpeg}
                  title="重新探测"
                />
              </span>
            )}
            <Button type="primary" icon={<PlusOutlined />} onClick={pickFiles}>
              添加视频
            </Button>
          </>
        )}
      />
      <div className="vid-subbar">
        <div className="vid-subtools" role="tablist" aria-label="视频子工具">
          {activeGroup.items.map((tb) => (
            <button
              key={tb.key}
              type="button"
              role="tab"
              aria-selected={tool === tb.key}
              className={`vid-subtool${tool === tb.key ? ' active' : ''}`}
              onClick={() => setTool(tb.key)}
              disabled={activeIsAudio && !tb.audioOk}
              title={activeIsAudio && !tb.audioOk ? `${tb.label}：音频文件不支持，请用「音频提取」` : tb.label}
            >
              {tb.icon}
              <span>{tb.label}</span>
            </button>
          ))}
        </div>
        {(srcs.length > 0 || opHistory.length > 0) && (
          <div className="vid-subbar-r">
            <HistoryPopover
              mode="records"
              records={opHistory}
              onOpenDir={(p) => revealSavedPath(p, message)}
              onClearRecords={() => setOpHistory([])}
            />
            {srcs.length > 0 && (
              <>
                <span className="count">{srcs.length}/{MAX_SRCS} 个源</span>
                <Button
                  size="small"
                  danger
                  type="text"
                  icon={<ClearOutlined />}
                  onClick={() => { setSrcs([]); setResults([]); setActiveIdx(0); }}
                >
                  清空
                </Button>
              </>
            )}
          </div>
        )}
      </div>
      <input
        ref={inputRef}
        type="file"
        accept={ACCEPT}
        multiple
        style={{ display: 'none' }}
        onChange={(e) => { onFiles(e.target.files); e.target.value = ''; }}
      />
      {busy && (
        <div className="vid-busy-overlay" role="status" aria-live="polite">
          <div className="vid-busy-card">
            {/* 等待动画：点阵聚成「播放按钮」，idle 自主流动，
                与图片处理浮层同语言 */}
            <div className="busy-pts" aria-hidden="true">
              <Particles shape="Play" idle grain="Coarse" reach={70} force={40} />
            </div>
            <div className="vid-busy-label">
              {busyLabel === '已完成' ? '处理完成'
                : busyLabel === '失败' ? '处理失败'
                  : busyLabel === '已排队' ? '等待后台队列' : '正在处理视频'}
            </div>
            <div className="vid-busy-sub">
              {busyLabel === '已完成'
                ? '已保存到目标目录，正在打开文件夹…'
                : busyLabel === '失败'
                  ? '请查看错误提示后重试'
                  : progress > 0 ? `进度 ${progress}%` : '正在调用 FFmpeg，请稍候…'}
            </div>
            <MediaJobActions id={jobId} cancellable={canCancel} message={message} />
            <div className="vid-busy-ticks" aria-hidden="true">
              {Array.from({ length: 24 }, (_, i) => (
                <i key={i} className={i < Math.round((progress || 0) / 100 * 24) ? ' on' : ''} />
              ))}
            </div>
          </div>
        </div>
      )}
      {/* ffmpeg 为 null 表示探测未回来：此时不能渲染横幅，否则已装好 FFmpeg
          的机器每次进页都会闪一下安装条（探测返回 available 后又立刻撤掉） */}
      {((ffmpeg && !ffmpeg.available) || installing) && (
        <div className="vid-tools-ffbar">
          {!ffmpeg?.available && !installing && (
            <span className="vid-tools-ffbar-tip">
              视频处理需要 FFmpeg：可一键安装，或选择你本地的 ffmpeg.exe。
            </span>
          )}
          {installing && (
            <span className="vid-tools-ffbar-tip">
              {ffmpeg?.install?.message || '正在安装…'}（可能需要 1–3 分钟）
            </span>
          )}
          <div className="vid-tools-ffbar-path">
            {!installing && (
              <>
                <Button size="small" type="primary" icon={<CloudDownloadOutlined />}
                  onClick={() => installFfmpeg('auto')}>一键安装</Button>
                <Button size="small" onClick={() => installFfmpeg('pip')}>pip 安装</Button>
              </>
            )}
            <Input size="small" placeholder="本地 ffmpeg.exe 路径"
              value={ffPathDraft} onChange={(e) => setFfPathDraft(e.target.value)}
              style={{ minWidth: 220 }} />
            <Button size="small" icon={<FolderOpenOutlined />} onClick={pickFfmpegLocal}>浏览</Button>
            <Button size="small" type="primary" disabled={!ffPathDraft.trim()}
              onClick={() => saveFfmpegPath(ffPathDraft)}>保存路径</Button>
          </div>
        </div>
      )}

      <div className="vid-workbench">
        {/* 左侧主舞台：纯净 Flex 纵向布局（画布 → 时间轴 → 元信息 → 队列） */}
        <section
          className="vid-stage-col"
          onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragOver(false);
            onFiles(e.dataTransfer.files);
          }}
        >
          <div className={`vid-tools-preview-stage${dragOver ? ' drag-over' : ''}`}>
            {!active && results.length === 0 ? (
              <div className="vid-tools-drop" onClick={pickFiles}>
                <div className="title">拖放视频到这里</div>
                <Button type="primary" icon={<PlusOutlined />} onClick={(e) => {
                  e.stopPropagation();
                  pickFiles();
                }}>
                  选择文件
                </Button>
                <div className="sub">MP4 / MOV / WebM / MKV / AVI · 最多 {MAX_SRCS} 个</div>
              </div>
            ) : active ? (
              <>
                <div className="vid-tools-canvas-wrap">
                  <div
                    ref={layerRef}
                    className="vid-tools-transform-layer"
                    onMouseDown={tool === 'crop' ? beginCropDrag('new') : undefined}
                  >
                    <video
                      key={`${active}-${previewKey}`}
                      ref={videoRef}
                      src={videoUrl}
                      controls={tool !== 'crop'}
                      preload="metadata"
                      onLoadedMetadata={onVideoMeta}
                      onTimeUpdate={(e) => setCurrentTime(e.currentTarget.currentTime || 0)}
                      onError={() => {
                        // 白名单登记（POST）与首帧请求赛跑时吃一次 403：
                        // 重新登记并换 key 重载一次；每条路径只兜一次底
                        if (!active || previewRetryRef.current === active) return;
                        previewRetryRef.current = active;
                        allowUserPath(active).then(() => setPreviewKey((k) => k + 1));
                      }}
                      style={{
                        transform: previewTransform || 'none',
                        transformOrigin: 'center center',
                        // 修改尺寸：用 CSS 缩放示意输出大小（相对预览区）
                        ...(tool === 'resize' && resizeOut && vidW
                          ? {
                            maxWidth: `${Math.min(100, Math.max(30, (resizeOut.w / vidW) * 100))}%`,
                          }
                          : {}),
                      }}
                    />
                    {tool === 'crop' && cropBoxStyle() && (
                      <div
                        className="vid-tools-crop-box"
                        style={cropBoxStyle()}
                        onMouseDown={beginCropDrag('move')}
                      >
                        <span className="vid-tools-crop-size">
                          {Math.round(crop.w)}×{Math.round(crop.h)}
                        </span>
                        <span className="handle nw" onMouseDown={beginCropDrag('nw')} />
                        <span className="handle ne" onMouseDown={beginCropDrag('ne')} />
                        <span className="handle sw" onMouseDown={beginCropDrag('sw')} />
                        <span className="handle se" onMouseDown={beginCropDrag('se')} />
                      </div>
                    )}
                  </div>
                </div>
                {renderMetaBar()}

                {showFilmstrip && duration > 0 && (
                  <div className="vid-timeline">
                    <div className="vid-timeline-labels">
                      <span>{fmtTime(trimStart)}</span>
                      <span>{fmtTime(trimEnd)}</span>
                    </div>
                    <div
                      ref={filmstripRef}
                      className="vid-filmstrip"
                      onClick={(e) => {
                        const v = videoRef.current;
                        if (!v || !duration) return;
                        const t = timeFromClientX(e.clientX);
                        v.currentTime = t;
                        setCurrentTime(t);
                      }}
                    >
                      {framesLoading && (
                        <div className="vid-filmstrip-loading">生成缩略帧…</div>
                      )}
                      {!framesLoading && frames.length === 0 && (
                        <div className="vid-filmstrip-loading">无法生成缩略帧，可用参数区滑条</div>
                      )}
                      {frames.map((f, i) => (
                        <button
                          key={`${f.t}-${i}`}
                          type="button"
                          className="vid-frame"
                          style={{ backgroundImage: `url(${f.url})` }}
                          title={fmtTime(f.t)}
                          onMouseDown={(e) => e.stopPropagation()}
                        />
                      ))}
                      <div
                        className="vid-playhead"
                        style={{ left: `${Math.max(0, Math.min(100, (currentTime / duration) * 100))}%` }}
                      />
                      <div
                        className="vid-trim-range"
                        style={{ left: `${trimLeft}%`, width: `${trimWidth}%` }}
                        onMouseDown={onTrimPointerDown('move')}
                      >
                        <span className="handle l" onMouseDown={onTrimPointerDown('start')} />
                        <span className="handle r" onMouseDown={onTrimPointerDown('end')} />
                        <span className="vid-trim-dur">
                          {Math.max(0, trimEnd - trimStart).toFixed(1)}s
                        </span>
                      </div>
                    </div>
                  </div>
                )}
              </>
            ) : (
              <div className="vid-tools-drop">
                <div className="title">处理完成</div>
                <div className="sub">结果见右侧状态 · 可继续添加视频</div>
              </div>
            )}
          </div>

          {/* 底部源列表（添加源在页头；没有源时整条不渲染，别留一个空玻璃条） */}
          {srcs.length > 0 && (
            <div className="vid-tools-thumbs">
              {srcs.map((p, i) => (
                <button
                  key={p}
                  type="button"
                  className={`vid-tools-thumb${i === activeIdx ? ' active' : ''}`}
                  onClick={() => setActiveIdx(i)}
                  title={p}
                >
                  <span className="name">{baseName(p)}</span>
                  <span
                    className="rm"
                    role="button"
                    aria-label="移除"
                    onClick={(e) => {
                      e.stopPropagation();
                      setSrcs((prev) => prev.filter((x) => x !== p));
                      if (i === activeIdx) setActiveIdx(0);
                    }}
                  >
                    ×
                  </span>
                </button>
              ))}
            </div>
          )}
        </section>

        {/* 右侧专注参数坞（对齐 PDF / 图片 / 音频） */}
        <aside className="vid-inspector">
          <div className="vid-tools-dock-head">
            <span className="dock-tool">{toolMeta?.label}</span>
            <div className="spacer" />
            <span className="dock-status">
              {srcs.length} 个源{results.length ? ` · ${results.length} 结果` : ' 待处理'}
            </span>
          </div>
          {PRESETS[tool] && (
            <div className="vid-presets-row">
              <div className="vid-tools-presets">
                <span className="lab">预设</span>
                {PRESETS[tool].map((p) => (
                  <button
                    key={p.label}
                    type="button"
                    className="vid-tools-chip"
                    onClick={() => applyPreset(p)}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            </div>
          )}

          <div className="vid-tools-dock-body">
            <ParamPanels
            tool={tool}
            crf={crf} setCrf={setCrf} maxH={maxH} setMaxH={setMaxH}
            trimStart={trimStart} setTrimStart={setTrimStart}
            trimEnd={trimEnd} setTrimEnd={setTrimEnd}
            duration={duration} setTrimPreset={setTrimPreset}
            crop={crop} setCrop={setCrop}
            cropRatio={cropRatio} applyCropRatio={applyCropRatio}
            vidW={vidW} vidH={vidH}
            fmt={fmt} setFmt={setFmt}
            resizeW={resizeW} resizeH={resizeH}
            setResizeW={setResizeW} setResizeH={setResizeH}
            applyResizeW={applyResizeW} applyResizeH={applyResizeH}
            lockResizeToSource={lockResizeToSource}
            resizeOut={resizeOut} resizeFit={resizeFit}
            rotate={rotate} setRotate={setRotate}
            flip={flip} setFlip={setFlip}
            coverImage={coverImage} setCoverImage={setCoverImage}
            pickCoverImage={pickCoverImage} coverInputRef={coverInputRef}
            importDroppedFile={importDroppedFile} message={message}
            srcs={srcs}
            audioFmt={audioFmt} setAudioFmt={setAudioFmt}
            audioBitrate={audioBitrate} setAudioBitrate={setAudioBitrate}
            probe={probe}
            frameMode={frameMode} setFrameMode={setFrameMode}
            frameVal={frameVal} setFrameVal={setFrameVal}
            frameFmt={frameFmt} setFrameFmt={setFrameFmt}
            gifFps={gifFps} setGifFps={setGifFps}
            gifWidth={gifWidth} setGifWidth={setGifWidth}
            speed={speed} setSpeed={setSpeed}
            mute={mute} setMute={setMute}
            volume={volume} setVolume={setVolume}
            currentTime={currentTime}
            setInAtCurrent={setInAtCurrent}
            setOutAtCurrent={setOutAtCurrent}
          />
          </div>

          <div className="vid-tools-dock-foot">
            <div className="vid-tools-folder">
              <Input
                size="small"
                placeholder={dataDir ? `${dataDir}/videos` : '默认数据目录/videos'}
                value={targetDir}
                onChange={(e) => setTargetDir(e.target.value)}
                title={dataDir ? `数据目录：${dataDir}` : '默认保存到软件数据目录'}
              />
              <Button size="small" icon={<FolderOpenOutlined />} onClick={pickFolder}
                title="选择文件夹（留空则存数据目录）" />
            </div>
            <div className="dock-actions">
              <Button
                type="primary"
                block
                icon={busy ? <StopOutlined /> : <PlayCircleOutlined />}
                loading={busy}
                disabled={!srcs.length || ffmpeg?.available === false}
                onClick={() => process()}
              >
                {busy ? `处理中 ${progress}%` : '开始处理'}
              </Button>
            </div>
            <div className="dock-hint">保存到上方目录 · 完成后自动打开文件夹</div>
          </div>
          {!busy && <MediaJobActions id={jobId} message={message} />}
        </aside>
      </div>
    </div>
  );
}
