import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Button, Input, Slider, Space,
} from 'antd';
import {
  ClearOutlined, FolderOpenOutlined, PlayCircleOutlined,
  PlusOutlined, StopOutlined, VideoCameraOutlined, ScissorOutlined,
  ColumnHeightOutlined, FormatPainterOutlined, CompressOutlined,
  SwapOutlined, PictureOutlined, FileImageOutlined, CloudDownloadOutlined,
  CheckCircleOutlined, ReloadOutlined, AudioOutlined, CameraOutlined,
  GiftOutlined, EditOutlined, ArrowUpOutlined, ArrowDownOutlined,
  DeleteOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import '../styles/videos.css';

const MAX_SRCS = 20;
const ACCEPT = '.mp4,.mov,.webm,.mkv,.avi,.m4v,video/*';
const FRAME_COUNT = 12;

const TOOLS = [
  { key: 'edit', label: '剪辑', icon: <EditOutlined /> },
  { key: 'compress', label: '视频压缩', icon: <CompressOutlined /> },
  { key: 'trim', label: '时长截取', icon: <ScissorOutlined /> },
  { key: 'crop', label: '画面裁剪', icon: <PictureOutlined /> },
  { key: 'format', label: '格式转换', icon: <FormatPainterOutlined /> },
  { key: 'resize', label: '修改尺寸', icon: <ColumnHeightOutlined /> },
  { key: 'transform', label: '旋转/翻转', icon: <SwapOutlined /> },
  { key: 'cover', label: '视频封面', icon: <FileImageOutlined /> },
  { key: 'gif', label: '转为动图', icon: <GiftOutlined /> },
  { key: 'merge', label: '视频合并', icon: <VideoCameraOutlined /> },
  { key: 'audio', label: '音频提取', icon: <AudioOutlined /> },
  { key: 'frames', label: '帧提取', icon: <CameraOutlined /> },
];

const CROP_RATIOS = [
  { key: 'free', label: '自由', value: null },
  { key: '1:1', label: '1:1', value: 1 },
  { key: '4:3', label: '4:3', value: 4 / 3 },
  { key: '16:9', label: '16:9', value: 16 / 9 },
  { key: '9:16', label: '9:16', value: 9 / 16 },
];

const PRESETS = {
  compress: [
    { label: '轻量 28', apply: { crf: 28 } },
    { label: '标准 23', apply: { crf: 23 } },
    { label: '清晰 18', apply: { crf: 18 } },
  ],
  format: [
    { label: '→ MP4', apply: { fmt: 'mp4' } },
    { label: '→ WebM', apply: { fmt: 'webm' } },
    { label: '→ MKV', apply: { fmt: 'mkv' } },
  ],
  resize: [
    { label: '50%', apply: { resizeScale: 50 } },
    { label: '75%', apply: { resizeScale: 75 } },
    { label: '100%', apply: { resizeScale: 100 } },
  ],
};

function baseName(p) {
  return String(p || '').split(/[\\/]/).pop() || String(p);
}

function fmtTime(sec) {
  if (!Number.isFinite(sec) || sec < 0) return '0:00';
  const s = Math.floor(sec % 60);
  const m = Math.floor(sec / 60) % 60;
  const h = Math.floor(sec / 3600);
  const mm = String(m).padStart(2, '0');
  const ss = String(s).padStart(2, '0');
  return h > 0 ? `${h}:${mm}:${ss}` : `${m}:${ss}`;
}

/**
 * 视频处理：对齐图片处理设计语言——顶栏工具 + 大预览 + 右侧浮空坞 + 底栏。
 * 时长截取 = 缩略图时间轴拖选；画面裁剪 = 预览上框选（同图片变换）。
 */
export default function VideosPage() {
  const { message, modal } = AntApp.useApp();
  const inputRef = useRef(null);
  const videoRef = useRef(null);
  const layerRef = useRef(null);
  const filmstripRef = useRef(null);

  const [tool, setTool] = useState('compress');
  const [srcs, setSrcs] = useState([]);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState(0);
  const [jobId, setJobId] = useState('');
  const [dragOver, setDragOver] = useState(false);
  const [ffmpeg, setFfmpeg] = useState(null);
  const [installing, setInstalling] = useState(false);
  const [ffPathDraft, setFfPathDraft] = useState('');
  const [targetDir, setTargetDir] = useState('');
  const [dataDir, setDataDir] = useState('');
  const [results, setResults] = useState([]);
  const [activeIdx, setActiveIdx] = useState(0);
  const [busyLabel, setBusyLabel] = useState('处理中');
  const hasPicker = typeof window !== 'undefined' && !!window.pywebview?.api?.pick_folder;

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
      .catch(() => { /* 稍后手动填 */ });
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
  const [crf, setCrf] = useState(23);
  const [maxH, setMaxH] = useState(0);
  const [trimStart, setTrimStart] = useState(0);
  const [trimEnd, setTrimEnd] = useState(0);
  // 剪辑模式：片段决策列表（EDL）——预览选区采集、导出拼接的唯一数据源
  const [segments, setSegments] = useState([]); // [{id, src, start, end}]
  const [editMode, setEditMode] = useState('auto'); // auto / fast / precise
  const [bgmCfg, setBgmCfg] = useState({ path: '', volume: 0.8, keep_original: true, fade_out: false });
  const [titleCfg, setTitleCfg] = useState({ text: '', start: 0, end: 0, size: 48, color: 'white' });
  const [fadeDur, setFadeDur] = useState(0); // 转场时长（0=关闭，仅精确模式）
  const [crop, setCrop] = useState({ x: 0, y: 0, w: 0, h: 0 });
  const [cropRatio, setCropRatio] = useState('free');
  const [fmt, setFmt] = useState('mp4');
  const [resizeW, setResizeW] = useState(0);
  const [resizeH, setResizeH] = useState(0);
  const [rotate, setRotate] = useState(0);
  const [flip, setFlip] = useState('');
  const [coverImage, setCoverImage] = useState('');
  const [audioFmt, setAudioFmt] = useState('mp3');
  const [audioBitrate, setAudioBitrate] = useState('192k');
  const [frameMode, setFrameMode] = useState('fps');
  const [frameVal, setFrameVal] = useState(1);
  const [frameFmt, setFrameFmt] = useState('jpg');
  const [gifFps, setGifFps] = useState(10);
  const [gifWidth, setGifWidth] = useState(480);
  const [previewKey, setPreviewKey] = useState(0);
  const coverInputRef = useRef(null);

  const active = srcs[activeIdx] || '';
  const videoUrl = active
    ? `/api/videos/file?path=${encodeURIComponent(active)}`
    : '';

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

  const addPaths = useCallback((paths) => {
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
    message.warning('导入失败：请点「添加」用系统对话框选择视频');
  };

  const pickFiles = async () => {
    const apiObj = window.pywebview?.api;
    if (apiObj?.pick_note_files) {
      const files = await apiObj.pick_note_files();
      if (files?.length) {
        addPaths(files.map((f) => f.path || f.fullPath || f).filter(Boolean));
        return;
      }
      // 用户取消对话框：不要落到隐藏的 browser input
      return;
    }
    if (apiObj?.pick_video_files) {
      const files = await apiObj.pick_video_files();
      if (files?.length) {
        addPaths(Array.isArray(files) ? files : [files]);
        return;
      }
      return;
    }
    inputRef.current?.click();
  };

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
    if (a.fmt) setFmt(a.fmt);
    if (a.resizeScale != null && vidW && vidH) {
      const s = Number(a.resizeScale) / 100;
      setResizeW(Math.max(2, Math.round(vidW * s)));
      setResizeH(Math.max(2, Math.round(vidH * s)));
    }
    message.success(`已应用预设：${p.label}`);
  };

  /* ---------- filmstrip frame capture ---------- */
  const captureFrames = useCallback(async (url) => {
    if (!url) {
      setFrames([]);
      return;
    }
    setFramesLoading(true);
    setFrames([]);
    try {
      const v = document.createElement('video');
      v.preload = 'auto';
      v.muted = true;
      v.crossOrigin = 'anonymous';
      v.src = url;
      await new Promise((resolve, reject) => {
        v.onloadedmetadata = () => resolve();
        v.onerror = () => reject(new Error('无法读取视频元数据'));
      });
      const dur = v.duration;
      if (!Number.isFinite(dur) || dur <= 0) {
        setFrames([]);
        return;
      }
      const canvas = document.createElement('canvas');
      const scale = Math.min(1, 96 / (v.videoWidth || 96));
      canvas.width = Math.max(1, Math.round((v.videoWidth || 96) * scale));
      canvas.height = Math.max(1, Math.round((v.videoHeight || 96) * scale));
      const ctx = canvas.getContext('2d');
      const out = [];
      for (let i = 0; i < FRAME_COUNT; i += 1) {
        const t = (dur * i) / FRAME_COUNT + 0.01;
        v.currentTime = Math.min(t, Math.max(0, dur - 0.05));
        await new Promise((resolve) => {
          const done = () => { v.removeEventListener('seeked', done); resolve(); };
          v.addEventListener('seeked', done);
          setTimeout(done, 400);
        });
        try {
          ctx.drawImage(v, 0, 0, canvas.width, canvas.height);
          out.push({ t, url: canvas.toDataURL('image/jpeg', 0.7) });
        } catch {
          /* tainted or decode fail */
        }
      }
      v.src = '';
      setFrames(out);
    } catch {
      setFrames([]);
    } finally {
      setFramesLoading(false);
    }
  }, []);

  // reset when active video changes
  useEffect(() => {
    setDuration(0);
    setVidW(0);
    setVidH(0);
    setProbe(null);
    setFrames([]);
    if (tool === 'trim') setTrimStart(0);
    if (tool === 'trim') setTrimEnd(0);
    // crop full by default after meta
    setCrop({ x: 0, y: 0, w: 0, h: 0 });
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
      setResizeW(v.videoWidth);
      setResizeH(v.videoHeight);
    }
    if (tool === 'trim' && trimEnd <= 0) setTrimEnd(d || 10);
    if (tool === 'trim' && trimStart > 0 && trimEnd <= trimStart) setTrimEnd(d || 10);
    if (tool === 'edit' && trimEnd <= 0) setTrimEnd(d || 10);
    if (tool === 'edit' && trimStart > 0 && trimEnd <= trimStart) setTrimEnd(d || 10);
    if (tool === 'crop' && (!crop.w || crop.w >= vidW)) {
      setCrop({ x: 0, y: 0, w: v.videoWidth || 0, h: v.videoHeight || 0 });
    }
    if (active) {
      try {
        const p = await api('POST', '/api/videos/probe', { src: active });
        setProbe(p);
        if (p.duration) setDuration(p.duration);
        if (p.width) setVidW(p.width);
        if (p.height) setVidH(p.height);
        if (p.width && p.height) {
          setResizeW(p.width);
          setResizeH(p.height);
        }
      } catch {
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
        captureFrames(videoUrl);
      }
    }
  };

  const buildOptions = () => {
    const options = {};
    if (tool === 'compress') {
      options.crf = crf;
      if (maxH > 0) options.max_height = maxH;
    } else if (tool === 'trim') {
      options.start = Number(trimStart) || 0;
      options.end = Number(trimEnd);
      if (!(options.end > options.start)) {
        throw new Error('结束时间需大于开始时间');
      }
    } else if (tool === 'edit') {
      if (!segments.length) {
        throw new Error('请先在时间轴上调出选区，点「加入片段」');
      }
      const srcSet = new Set(srcs);
      const usable = segments.filter((s) => srcSet.has(s.src));
      if (!usable.length) {
        throw new Error('片段引用的源视频已被移除，请重新截取');
      }
      if (usable.length < segments.length) {
        message.warning(`${segments.length - usable.length} 个片段的源视频已被移除，已跳过`);
      }
      options.mode = editMode;
      options.segments = usable.map(({ src, start, end }) => ({ src, start, end }));
      if (bgmCfg.path.trim()) options.bgm = { ...bgmCfg, path: bgmCfg.path.trim() };
      if (titleCfg.text.trim()) options.title = { ...titleCfg, text: titleCfg.text.trim() };
      if (fadeDur > 0 && usable.length >= 2) options.transition = { fade: fadeDur };
    } else if (tool === 'crop') {
      const w = Math.round(crop.w);
      const h = Math.round(crop.h);
      if (w < 2 || h < 2) throw new Error('请在预览上框选裁剪区域');
      options.w = w;
      options.h = h;
      options.width = w;
      options.height = h;
      options.x = Math.round(crop.x) || 0;
      options.y = Math.round(crop.y) || 0;
    } else if (tool === 'format') {
      options.format = fmt;
      // VP9 过低 CRF 极慢（卡在 15% 的根因之一）
      let formatCrf = crf;
      if (fmt === 'webm') formatCrf = Math.max(15, Math.min(crf, 50));
      options.crf = formatCrf;
    } else if (tool === 'resize') {
      const w = Math.round(resizeW);
      const h = Math.round(resizeH);
      if (w < 2 || h < 2) throw new Error('请设置有效的视频宽高');
      options.width = w;
      options.height = h;
      options.w = w;
      options.h = h;
      options.mode = 'wh';
      options.value = w;
    } else if (tool === 'transform') {
      options.rotate = Number(rotate);
      if (flip) options.flip = flip;
      if (!options.rotate && !options.flip) {
        throw new Error('请选择旋转或翻转');
      }
    } else if (tool === 'cover') {
      const img = String(coverImage || '').trim();
      if (!img) throw new Error('请选择封面图片');
      options.image = img;
    } else if (tool === 'merge') {
      if (srcs.length < 2) throw new Error('合并至少需要两个视频');
    } else if (tool === 'audio') {
      options.format = audioFmt;
      if (audioFmt !== 'wav' && audioFmt !== 'flac') {
        options.bitrate = audioBitrate;
      }
      if (probe && probe.audio === null && probe.video) {
        // 后端仍会校验；这里提前提示
      }
    } else if (tool === 'frames') {
      options.mode = frameMode;
      options.value = Number(frameVal);
      options.format = frameFmt;
      if (!(Number(frameVal) > 0)) throw new Error('请设置有效的抽帧参数');
    } else if (tool === 'gif') {
      options.fps = Number(gifFps) || 10;
      options.width = Number(gifWidth) || 0;
      if (options.fps < 1 || options.fps > 30) throw new Error('GIF 帧率需在 1–30');
      if (options.width < 0 || options.width > 4096) throw new Error('GIF 宽度需在 0–4096');
    }
    return options;
  };

  const pollJob = useCallback(async (id) => {
    for (let i = 0; i < 600; i += 1) {
      await new Promise((r) => { setTimeout(r, 800); });
      try {
        const p = await api('GET', `/api/videos/progress?job_id=${encodeURIComponent(id)}`);
        setProgress(p.percent || 0);
        if (p.status === 'done') {
          const d = p.result || {};
          setResults(d.results || []);
          setPreviewKey((k) => k + 1);
          if (d.failed?.length) {
            message.warning(`${d.count} 成功，${d.failed.length} 失败：${d.failed[0].error}`);
          } else {
            message.success(`已处理 ${d.count} 个结果 → ${d.path || p.path || ''}`);
          }
          const openDir = d.path || p.path;
          setBusyLabel('已完成');
          if (window.pywebview?.api?.open_path && openDir) {
            try { window.pywebview.api.open_path(openDir); } catch { /* ignore */ }
          }
          await new Promise((r) => { setTimeout(r, 420); });
          return;
        }
        if (p.status === 'error') {
          message.error(p.error || '处理失败');
          setBusyLabel('失败');
          await new Promise((r) => { setTimeout(r, 500); });
          return;
        }
      } catch (e) {
        message.error(e.message);
        return;
      }
    }
    message.warning('任务超时，请稍后刷新查看输出目录');
  }, [message]);

  const process = async () => {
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
    setProgress(5);
    try {
      const body = {
        tool,
        srcs,
        options,
        delivery: 'folder',
      };
      if (targetDir.trim()) body.target_dir = targetDir.trim();
      const d = await api('POST', '/api/videos/process', body);
      if (d.job_id) {
        setJobId(d.job_id);
        if (d.path) setTargetDir((prev) => prev || d.path);
        await pollJob(d.job_id);
      } else {
        setResults(d.results || []);
        setProgress(100);
        setPreviewKey((k) => k + 1);
        message.success(`已处理 ${d.count} 个结果 → ${d.path || ''}`);
        setBusyLabel('已完成');
        if (window.pywebview?.api?.open_path && d.path) {
          try { window.pywebview.api.open_path(d.path); } catch { /* ignore */ }
        }
        await new Promise((r) => { setTimeout(r, 420); });
      }
    } catch (e) {
      message.error(e.message);
      setProgress(0);
      setBusyLabel('失败');
      await new Promise((r) => { setTimeout(r, 500); });
    } finally {
      setBusy(false);
      setJobId('');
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

  /* ---------- 剪辑：片段决策列表操作 ---------- */
  const addSegment = () => {
    const a = Number(trimStart) || 0;
    const b = Number(trimEnd) || 0;
    if (!active) {
      message.warning('请先添加视频');
      return;
    }
    if (!(b > a) || b - a < 0.1) {
      message.warning('选区时长过短（至少 0.1s）');
      return;
    }
    setSegments((prev) => [
      ...prev,
      {
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        src: active, start: a, end: b,
      },
    ]);
    message.success(`已加入片段 ${fmtTime(a)} – ${fmtTime(b)}（${(b - a).toFixed(1)}s）`);
  };

  const moveSegment = (i, dir) => setSegments((prev) => {
    const j = i + dir;
    if (j < 0 || j >= prev.length) return prev;
    const next = [...prev];
    [next[i], next[j]] = [next[j], next[i]];
    return next;
  });

  const delSegment = (i) => setSegments((prev) => prev.filter((_, idx) => idx !== i));

  const nudgeSegment = (i, field, delta) => setSegments((prev) => prev.map((s, idx) => {
    if (idx !== i) return s;
    const v = Math.max(0, (s[field] || 0) + delta);
    const next = { ...s, [field]: v };
    if (next.end - next.start < 0.1) return s; // 越界调整直接忽略
    return next;
  }));

  const pickBgmFile = async () => {
    const apiObj = window.pywebview?.api;
    if (apiObj?.pick_audio_file) {
      const p = await apiObj.pick_audio_file(bgmCfg.path || '');
      if (p) setBgmCfg((prev) => ({ ...prev, path: p }));
      return;
    }
    message.info('浏览器模式请粘贴音频文件完整路径');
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

  const formatBytes = (n) => {
    const b = Number(n) || 0;
    if (b >= 1024 * 1024 * 1024) return `${(b / (1024 ** 3)).toFixed(2)} GB`;
    if (b >= 1024 * 1024) return `${(b / (1024 * 1024)).toFixed(1)} MB`;
    if (b >= 1024) return `${(b / 1024).toFixed(0)} KB`;
    return `${b} B`;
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

  const renderParams = () => {
    switch (tool) {
      case 'compress':
        return (
          <>
            <h4>视频压缩</h4>
            <div className="vid-tools-field">
              <div className="vid-tools-field-label"><span>质量 CRF</span><b>{crf}</b></div>
              <Slider min={0} max={51} value={crf} onChange={setCrf} />
              <div className="vid-tools-hint">越小越清晰、文件越大；推荐 18–28</div>
            </div>
            <div className="vid-tools-field">
              <div className="vid-tools-field-label">
                <span>最大高度</span>
                <b>{maxH || '不限'}</b>
              </div>
              <div className="vid-tools-chip-row">
                {[0, 720, 1080, 1440, 2160].map((n) => (
                  <button key={n} type="button"
                    className={`vid-tools-chip${maxH === n ? ' on' : ''}`}
                    onClick={() => setMaxH(n)}>
                    {n === 0 ? '不限' : n}
                  </button>
                ))}
              </div>
            </div>
          </>
        );
      case 'trim':
        return (
          <>
            <h4>时长截取</h4>
            <div className="vid-tools-hint">
              在下方时间轴上拖动选区；左右手柄调起止。当前
              {' '}
              <b>{fmtTime(trimStart)}</b> – <b>{fmtTime(trimEnd)}</b>
              {' '}（{Math.max(0, trimEnd - trimStart).toFixed(1)}s）
            </div>
            <div className="vid-tools-chip-row">
              <button type="button" className="vid-tools-chip" onClick={() => setTrimPreset(0, 0.25)}>前 25%</button>
              <button type="button" className="vid-tools-chip" onClick={() => setTrimPreset(0.25, 0.5)}>中段</button>
              <button type="button" className="vid-tools-chip" onClick={() => setTrimPreset(0.75, 1)}>后 25%</button>
              <button type="button" className="vid-tools-chip" onClick={() => { setTrimStart(0); setTrimEnd(duration); }}>全片</button>
            </div>
            <div className="vid-tools-field" style={{ marginTop: 8 }}>
              <div className="vid-tools-field-label"><span>起点</span><b>{fmtTime(trimStart)}</b></div>
              <Slider min={0} max={Math.max(1, duration)} step={0.1} value={trimStart}
                onChange={(v) => setTrimStart(Math.min(v, trimEnd - 0.1))} />
              <div className="vid-tools-field-label"><span>终点</span><b>{fmtTime(trimEnd)}</b></div>
              <Slider min={0} max={Math.max(1, duration)} step={0.1} value={trimEnd}
                onChange={(v) => setTrimEnd(Math.max(v, trimStart + 0.1))} />
            </div>
          </>
        );
      case 'edit':
        return (
          <>
            <h4>剪辑</h4>
            <div className="vid-tools-hint">
              ① 下方时间轴调出一段选区 → ② 点「加入片段」→ ③ 继续调下一段；
              片段可排序/微调，按顺序拼接导出。当前选区
              {' '}<b>{fmtTime(trimStart)}</b> – <b>{fmtTime(trimEnd)}</b>
              {' '}（{Math.max(0, trimEnd - trimStart).toFixed(1)}s）
            </div>
            <div className="vid-tools-field">
              <div className="vid-tools-field-label"><span>选区（当前视频）</span></div>
              <Slider min={0} max={Math.max(1, duration)} step={0.1} value={trimStart}
                onChange={(v) => setTrimStart(Math.min(v, trimEnd - 0.1))} />
              <Slider min={0} max={Math.max(1, duration)} step={0.1} value={trimEnd}
                onChange={(v) => setTrimEnd(Math.max(v, trimStart + 0.1))} />
              <div className="vid-tools-chip-row">
                <button type="button" className="vid-tools-chip" onClick={() => setTrimPreset(0, 0.25)}>前 25%</button>
                <button type="button" className="vid-tools-chip" onClick={() => setTrimPreset(0.25, 0.5)}>中段</button>
                <button type="button" className="vid-tools-chip" onClick={() => setTrimPreset(0.75, 1)}>后 25%</button>
                <button type="button" className="vid-tools-chip on" onClick={addSegment}>
                  <PlusOutlined /> 加入片段
                </button>
              </div>
            </div>
            <div className="vid-tools-field">
              <div className="vid-tools-field-label"><span>片段序列（{segments.length}）</span></div>
              {segments.length === 0 && (
                <div className="vid-tools-hint">还没有片段。选中左侧视频后，用选区「加入片段」。</div>
              )}
              {segments.map((s, i) => (
                <div key={s.id} className="vid-tools-field" style={{ marginBottom: 8 }}>
                  <div className="vid-tools-chip-row" style={{ alignItems: 'center', flexWrap: 'nowrap' }}>
                    <span className="vid-tools-chip on" style={{ minWidth: 24, textAlign: 'center' }}>{i + 1}</span>
                    <span title={s.src}
                      style={{ flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', fontSize: 12 }}>
                      {baseName(s.src)}
                    </span>
                    <span style={{ fontSize: 12, color: 'var(--text3)' }}>
                      {fmtTime(s.start)}–{fmtTime(s.end)}（{(s.end - s.start).toFixed(1)}s）
                    </span>
                    <Button size="small" type="text" icon={<ArrowUpOutlined />} disabled={i === 0}
                      onClick={() => moveSegment(i, -1)} />
                    <Button size="small" type="text" icon={<ArrowDownOutlined />}
                      disabled={i === segments.length - 1}
                      onClick={() => moveSegment(i, 1)} />
                    <Button size="small" type="text" danger icon={<DeleteOutlined />}
                      onClick={() => delSegment(i)} />
                  </div>
                  <div className="vid-tools-chip-row" style={{ marginTop: 4 }}>
                    <button type="button" className="vid-tools-chip"
                      onClick={() => nudgeSegment(i, 'start', -0.1)}>起 −0.1</button>
                    <button type="button" className="vid-tools-chip"
                      onClick={() => nudgeSegment(i, 'start', 0.1)}>起 +0.1</button>
                    <button type="button" className="vid-tools-chip"
                      onClick={() => nudgeSegment(i, 'end', -0.1)}>止 −0.1</button>
                    <button type="button" className="vid-tools-chip"
                      onClick={() => nudgeSegment(i, 'end', 0.1)}>止 +0.1</button>
                  </div>
                </div>
              ))}
            </div>
            <div className="vid-tools-field">
              <div className="vid-tools-field-label"><span>导出模式</span></div>
              <div className="vid-tools-chip-row">
                {[['auto', '自动'], ['fast', '快速无损'], ['precise', '精确']].map(([k, label]) => (
                  <button key={k} type="button"
                    className={`vid-tools-chip${editMode === k ? ' on' : ''}`}
                    onClick={() => setEditMode(k)}>{label}</button>
                ))}
              </div>
              <div className="vid-tools-hint">
                快速无损按关键帧对齐（秒级完成，边界可能差零点几秒）；精确重编码到帧级边界（慢）。
                跨源素材参数不一致时，自动模式会改用精确并提示。
              </div>
            </div>
            <div className="vid-tools-field">
              <div className="vid-tools-field-label">
                <span>转场（相邻段淡入淡出）</span><b>{fadeDur > 0 ? `${fadeDur.toFixed(1)}s` : '关闭'}</b>
              </div>
              <Slider min={0} max={2} step={0.1} value={fadeDur} onChange={setFadeDur} />
              <div className="vid-tools-hint">
                仅精确模式生效（开启后导出自动重编码）；相邻两段重叠转场，总时长相应缩短。
              </div>
            </div>
            <div className="vid-tools-field">
              <div className="vid-tools-field-label"><span>BGM 配乐（可选）</span></div>
              <Space.Compact style={{ width: '100%' }}>
                <Input size="small" placeholder="音频文件路径（mp3 / m4a / wav…）"
                  value={bgmCfg.path}
                  onChange={(e) => setBgmCfg((prev) => ({ ...prev, path: e.target.value }))} />
                <Button size="small" icon={<FolderOpenOutlined />} onClick={pickBgmFile}>浏览</Button>
              </Space.Compact>
              <div className="vid-tools-field-label"><span>音量</span><b>{bgmCfg.volume.toFixed(2)}</b></div>
              <Slider min={0} max={1.5} step={0.05} value={bgmCfg.volume}
                onChange={(v) => setBgmCfg((prev) => ({ ...prev, volume: v }))} />
              <div className="vid-tools-chip-row">
                <button type="button" className={`vid-tools-chip${bgmCfg.keep_original ? ' on' : ''}`}
                  onClick={() => setBgmCfg((prev) => ({ ...prev, keep_original: !prev.keep_original }))}>
                  {bgmCfg.keep_original ? '✓ 保留原声' : '替换原声'}
                </button>
                <button type="button" className={`vid-tools-chip${bgmCfg.fade_out ? ' on' : ''}`}
                  onClick={() => setBgmCfg((prev) => ({ ...prev, fade_out: !prev.fade_out }))}>
                  {bgmCfg.fade_out ? '✓ 片尾淡出' : '片尾淡出'}
                </button>
              </div>
              {bgmCfg.path.trim() && (
                <audio controls style={{ width: '100%', marginTop: 6 }}
                  src={`/api/videos/file?path=${encodeURIComponent(bgmCfg.path.trim())}`} />
              )}
            </div>
            <div className="vid-tools-field">
              <div className="vid-tools-field-label"><span>文字标题（可选，默认全程居中）</span></div>
              <Input size="small" maxLength={200} placeholder="标题文字"
                value={titleCfg.text}
                onChange={(e) => setTitleCfg((prev) => ({ ...prev, text: e.target.value }))} />
              {titleCfg.text.trim() && (
                <>
                  <div className="vid-tools-field-label"><span>字号</span><b>{titleCfg.size}</b></div>
                  <Slider min={12} max={160} step={2} value={titleCfg.size}
                    onChange={(v) => setTitleCfg((prev) => ({ ...prev, size: v }))} />
                  <div className="vid-tools-chip-row">
                    {['white', 'black', 'yellow', 'red', 'cyan', 'green'].map((c) => (
                      <button key={c} type="button"
                        className={`vid-tools-chip${titleCfg.color === c ? ' on' : ''}`}
                        onClick={() => setTitleCfg((prev) => ({ ...prev, color: c }))}>{c}</button>
                    ))}
                  </div>
                </>
              )}
              <div className="vid-tools-hint">
                标题与 BGM 导出时自动走精确模式（重编码）；预览为近似效果，以成片为准。
              </div>
            </div>
          </>
        );
      case 'crop':
        return (
          <>
            <h4>画面裁剪</h4>
            <div className="vid-tools-hint">在预览上拖拽框选；拖动选框移动，角点缩放。</div>
            <div className="vid-tools-field">
              <div className="img-tools-field-label" style={{ fontSize: 12, color: 'var(--text3)' }}>比例</div>
              <div className="vid-tools-chip-row">
                {CROP_RATIOS.map((r) => (
                  <button key={r.key} type="button"
                    className={`vid-tools-chip${cropRatio === r.key ? ' on' : ''}`}
                    onClick={() => applyCropRatio(r.key)}>{r.label}</button>
                ))}
              </div>
            </div>
            <div className="vid-tools-field">
              <div className="vid-tools-field-label">
                <span>区域（原图像素）</span>
                <b>{Math.round(crop.w)}×{Math.round(crop.h)}</b>
              </div>
              <div className="vid-tools-hint">
                x={Math.round(crop.x)} y={Math.round(crop.y)}
                {vidW ? ` · 源 ${vidW}×${vidH}` : ''}
              </div>
            </div>
            <Space.Compact style={{ width: '100%' }}>
              <Button size="small" style={{ width: '50%' }}
                onClick={() => vidW && setCrop({ x: 0, y: 0, w: vidW, h: vidH })}>
                全画幅
              </Button>
              <Button size="small" style={{ width: '50%' }}
                onClick={() => applyCropRatio(cropRatio)}>
                居中
              </Button>
            </Space.Compact>
          </>
        );
      case 'format':
        return (
          <>
            <h4>格式转换</h4>
            <div className="vid-tools-chip-row">
              {['mp4', 'mov', 'webm', 'mkv', 'avi'].map((f) => (
                <button key={f} type="button"
                  className={`vid-tools-chip${fmt === f ? ' on' : ''}`}
                  onClick={() => {
                    setFmt(f);
                    if (f === 'webm' && crf < 15) setCrf(32);
                  }}>{f}</button>
              ))}
            </div>
            <div className="vid-tools-field">
              <div className="vid-tools-field-label">
                <span>CRF{fmt === 'webm' ? '（WebM 建议 15–50）' : ''}</span>
                <b>{fmt === 'webm' ? Math.max(15, Math.min(crf, 50)) : crf}</b>
              </div>
              <Slider
                min={fmt === 'webm' ? 15 : 0}
                max={fmt === 'webm' ? 50 : 51}
                value={fmt === 'webm' ? Math.max(15, Math.min(crf, 50)) : crf}
                onChange={setCrf}
              />
              {fmt === 'webm' && (
                <div className="vid-tools-hint">VP9 编码较慢；CRF 越低越清晰也越慢</div>
              )}
            </div>
          </>
        );
      case 'resize':
        return (
          <>
            <h4>修改尺寸</h4>
            <div className="vid-tools-hint">
              输出画布为宽×高（可大于源尺寸放大）；画面等比缩入，不足处自动黑边
            </div>
            <div className="vid-tools-field">
              <div className="vid-tools-field-label">
                <span>视频宽度</span>
                <b>{resizeW || '—'} px</b>
              </div>
              <Slider
                min={2}
                max={7680}
                step={2}
                value={Math.min(resizeW || vidW || 16, 7680)}
                onChange={applyResizeW}
                disabled={!vidW && !resizeW}
              />
            </div>
            <div className="vid-tools-field">
              <div className="vid-tools-field-label">
                <span>视频高度</span>
                <b>{resizeH || '—'} px</b>
              </div>
              <Slider
                min={2}
                max={4320}
                step={2}
                value={Math.min(resizeH || vidH || 16, 4320)}
                onChange={applyResizeH}
                disabled={!vidH && !resizeH}
              />
            </div>
            <div className="vid-tools-chip-row">
              <button type="button" className="vid-tools-chip" onClick={lockResizeToSource}
                disabled={!vidW}>
                原尺寸
              </button>
              {[
                { l: '50%', s: 0.5 },
                { l: '75%', s: 0.75 },
                { l: '100%', s: 1 },
                { l: '1.5×', s: 1.5 },
                { l: '2×', s: 2 },
              ].map((o) => (
                <button
                  key={o.l}
                  type="button"
                  className="vid-tools-chip"
                  disabled={!vidW}
                  onClick={() => {
                    if (!vidW || !vidH) return;
                    setResizeW(Math.max(2, Math.round(vidW * o.s)));
                    setResizeH(Math.max(2, Math.round(vidH * o.s)));
                  }}
                >
                  {o.l}
                </button>
              ))}
            </div>
            {resizeOut && vidW > 0 && (
              <div className="vid-resize-preview">
                <div
                  className="vid-resize-canvas"
                  style={{
                    aspectRatio: `${resizeOut.w} / ${resizeOut.h}`,
                    width: `${Math.min(100, Math.max(40, (resizeOut.w / Math.max(vidW, resizeOut.w)) * 80))}%`,
                  }}
                >
                  {resizeFit && (
                    <div
                      className="vid-resize-content"
                      style={{
                        width: `${(resizeFit.w / resizeOut.w) * 100}%`,
                        height: `${(resizeFit.h / resizeOut.h) * 100}%`,
                      }}
                    />
                  )}
                </div>
                <div className="vid-resize-text">
                  <span className="from">源 {vidW}×{vidH}</span>
                  <span className="arrow">→</span>
                  <b>画布 {resizeOut.w}×{resizeOut.h}</b>
                </div>
                <div className="vid-tools-hint">
                  深色为黑边；画面保持原比例居中
                  {resizeFit && resizeFit.padY > 0 ? '（上下黑边）' : ''}
                  {resizeFit && resizeFit.padX > 0 ? '（左右黑边）' : ''}
                </div>
              </div>
            )}
            {!vidW && (
              <div className="vid-tools-hint">打开视频后可拖动宽高滑块预览</div>
            )}
          </>
        );
      case 'transform':
        return (
          <>
            <h4>旋转 / 翻转</h4>
            <div className="vid-tools-chip-row">
              {[0, 90, 180, 270].map((r) => (
                <button key={r} type="button"
                  className={`vid-tools-chip${rotate === r ? ' on' : ''}`}
                  onClick={() => setRotate(r)}>{r}°</button>
              ))}
            </div>
            <div className="vid-tools-chip-row">
              {[
                { v: '', l: '不翻转' },
                { v: 'horizontal', l: '水平' },
                { v: 'vertical', l: '垂直' },
                { v: 'both', l: '双向' },
              ].map((o) => (
                <button key={o.v || 'none'} type="button"
                  className={`vid-tools-chip${flip === o.v ? ' on' : ''}`}
                  onClick={() => setFlip(o.v)}>{o.l}</button>
              ))}
            </div>
          </>
        );
      case 'cover':
        return (
          <>
            <h4>视频封面</h4>
            <div className="vid-tools-hint">
              选择一张图片嵌入视频作为封面（不是从视频截帧）。输出仍是视频文件。
            </div>
            <div className="vid-tools-field">
              <div className="vid-tools-field-label"><span>封面图片路径</span></div>
              <div className="vid-tools-folder" style={{ display: 'flex', gap: 6 }}>
                <Input
                  size="small"
                  placeholder="JPG / PNG 绝对路径…"
                  value={coverImage}
                  onChange={(e) => setCoverImage(e.target.value)}
                  style={{ flex: 1 }}
                />
                <Button size="small" icon={<FolderOpenOutlined />} onClick={pickCoverImage}>
                  选择
                </Button>
              </div>
            </div>
            {coverImage.trim() && (
              <div className="vid-tools-field">
                <div className="vid-tools-field-label"><span>预览</span></div>
                <img
                  src={`/api/videos/file?path=${encodeURIComponent(coverImage.trim())}`}
                  alt="封面预览"
                  style={{
                    width: '100%',
                    maxHeight: 160,
                    objectFit: 'contain',
                    borderRadius: 8,
                    background: '#000',
                    border: '1px solid var(--border)',
                  }}
                  onError={(e) => { e.currentTarget.style.display = 'none'; }}
                />
              </div>
            )}
            <input
              ref={coverInputRef}
              type="file"
              accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp"
              style={{ display: 'none' }}
              onChange={async (e) => {
                const f = e.target.files?.[0];
                e.target.value = '';
                if (!f) return;
                if (f.path) {
                  setCoverImage(f.path);
                  return;
                }
                try {
                  const p = await importDroppedFile(f);
                  if (p) setCoverImage(p);
                } catch (err) {
                  message.error(err.message || '导入封面图失败');
                }
              }}
            />
          </>
        );
      case 'merge':
        return (
          <>
            <h4>视频合并</h4>
            <div className="vid-tools-hint">
              按列表顺序拼接，至少 2 个文件（当前 {srcs.length} 个）。输出 mp4。
            </div>
          </>
        );
      case 'audio':
        return (
          <>
            <h4>音频提取</h4>
            <div className="vid-tools-hint">
              从视频中抽出音轨（去掉画面）。无音轨的视频会报错。
            </div>
            <div className="vid-tools-field">
              <div className="vid-tools-field-label"><span>输出格式</span></div>
              <div className="vid-tools-chip-row">
                {['mp3', 'm4a', 'wav', 'opus', 'aac', 'flac'].map((f) => (
                  <button key={f} type="button"
                    className={`vid-tools-chip${audioFmt === f ? ' on' : ''}`}
                    onClick={() => setAudioFmt(f)}>{f}</button>
                ))}
              </div>
            </div>
            {(audioFmt === 'mp3' || audioFmt === 'm4a' || audioFmt === 'aac' || audioFmt === 'opus') && (
              <div className="vid-tools-field">
                <div className="vid-tools-field-label"><span>码率</span></div>
                <div className="vid-tools-chip-row">
                  {['128k', '192k', '256k', '320k'].map((b) => (
                    <button key={b} type="button"
                      className={`vid-tools-chip${audioBitrate === b ? ' on' : ''}`}
                      onClick={() => setAudioBitrate(b)}>{b}</button>
                  ))}
                </div>
              </div>
            )}
            {probe && (
              <div className="vid-tools-hint">
                源音轨：{probe.audio ? probe.audio.toUpperCase() : '无'}
              </div>
            )}
          </>
        );
      case 'frames':
        return (
          <>
            <h4>帧提取</h4>
            <div className="vid-tools-hint">
              按规则导出连续帧图片，输出到独立文件夹。
            </div>
            <div className="vid-tools-field">
              <div className="vid-tools-field-label"><span>方式</span></div>
              <div className="vid-tools-chip-row">
                {[
                  { v: 'fps', l: '每秒 N 帧' },
                  { v: 'interval', l: '每 N 秒 1 帧' },
                  { v: 'count', l: '均匀 N 帧' },
                ].map((o) => (
                  <button key={o.v} type="button"
                    className={`vid-tools-chip${frameMode === o.v ? ' on' : ''}`}
                    onClick={() => {
                      setFrameMode(o.v);
                      if (o.v === 'fps') setFrameVal(1);
                      else if (o.v === 'interval') setFrameVal(2);
                      else setFrameVal(10);
                    }}>{o.l}</button>
                ))}
              </div>
            </div>
            <div className="vid-tools-field">
              <div className="vid-tools-field-label">
                <span>{frameMode === 'fps' ? '每秒帧数' : frameMode === 'interval' ? '间隔秒数' : '总帧数'}</span>
                <b>{frameVal}</b>
              </div>
              <Slider
                min={frameMode === 'interval' ? 0.1 : 1}
                max={frameMode === 'count' ? 200 : frameMode === 'interval' ? 30 : 30}
                step={frameMode === 'interval' ? 0.1 : 1}
                value={frameVal}
                onChange={setFrameVal}
              />
            </div>
            <div className="vid-tools-field">
              <div className="vid-tools-field-label"><span>图片格式</span></div>
              <div className="vid-tools-chip-row">
                {['jpg', 'png'].map((f) => (
                  <button key={f} type="button"
                    className={`vid-tools-chip${frameFmt === f ? ' on' : ''}`}
                    onClick={() => setFrameFmt(f)}>{f}</button>
                ))}
              </div>
            </div>
          </>
        );
      case 'gif':
        return (
          <>
            <h4>转为动图</h4>
            <div className="vid-tools-hint">
              输出 GIF（无声音）。帧率越高越流畅、文件越大；宽度控制输出尺寸。
            </div>
            <div className="vid-tools-field">
              <div className="vid-tools-field-label">
                <span>帧率 FPS</span>
                <b>{gifFps}</b>
              </div>
              <Slider min={1} max={30} step={1} value={gifFps} onChange={setGifFps} />
              <div className="vid-tools-chip-row">
                {[8, 10, 12, 15, 20, 24].map((n) => (
                  <button key={n} type="button"
                    className={`vid-tools-chip${gifFps === n ? ' on' : ''}`}
                    onClick={() => setGifFps(n)}>{n}</button>
                ))}
              </div>
            </div>
            <div className="vid-tools-field">
              <div className="vid-tools-field-label">
                <span>输出宽度（px，高度等比）</span>
                <b>{gifWidth || '自适应'}</b>
              </div>
              <Slider
                min={0}
                max={Math.max(vidW || 1280, 640)}
                step={2}
                value={gifWidth}
                onChange={setGifWidth}
              />
              <div className="vid-tools-chip-row">
                {[0, 240, 320, 480, 640, 720].map((n) => (
                  <button key={n} type="button"
                    className={`vid-tools-chip${gifWidth === n ? ' on' : ''}`}
                    onClick={() => setGifWidth(n)}>
                    {n === 0 ? '自适应' : n}
                  </button>
                ))}
              </div>
              <div className="vid-tools-hint">
                0 = 最长边不超过 480px；源 {vidW || '?'}×{vidH || '?'}
                {gifWidth > 0 && vidW ? ` → ${gifWidth}×约${Math.round(gifWidth * (vidH / vidW))}` : ''}
              </div>
            </div>
          </>
        );
      default:
        return null;
    }
  };

  const showFilmstrip = tool === 'trim' || tool === 'edit';
  const trimLeft = duration ? (trimStart / duration) * 100 : 0;
  const trimWidth = duration ? Math.max(0.5, ((trimEnd - trimStart) / duration) * 100) : 0;
  const toolMeta = TOOLS.find((t) => t.key === tool);

  return (
    <div className="vid-tools-screen">
      {busy && (
        <div className="vid-busy-overlay" role="status" aria-live="polite">
          <div className="vid-busy-card">
            <div className="vid-busy-ring" aria-hidden="true">
              <i /><i /><i />
            </div>
            <div className="vid-busy-label">
              {busyLabel === '已完成' ? '处理完成'
                : busyLabel === '失败' ? '处理失败'
                  : '正在处理视频'}
            </div>
            <div className="vid-busy-sub">
              {busyLabel === '已完成'
                ? '已保存到目标目录，正在打开文件夹…'
                : busyLabel === '失败'
                  ? '请查看错误提示后重试'
                  : progress > 0 ? `进度 ${progress}%` : '正在调用 FFmpeg，请稍候…'}
            </div>
            <div className="vid-busy-bar">
              <span style={{ width: `${Math.max(8, progress)}%` }} />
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

      <div className="vid-tools-main">
        {/* 全屏预览 + 时间轴 */}
        <section
          className="vid-tools-stage"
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
                    {tool === 'edit' && titleCfg.text.trim() && (
                      <div style={{ position: 'absolute', inset: 0, display: 'flex',
                        alignItems: 'center', justifyContent: 'center', pointerEvents: 'none' }}>
                        <span style={{
                          color: titleCfg.color,
                          fontSize: `${Math.max(14, Math.round(titleCfg.size / 3))}px`,
                          fontWeight: 600,
                          textShadow: '0 1px 4px rgba(0,0,0,.55)',
                        }}>{titleCfg.text}</span>
                      </div>
                    )}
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

          {/* 底部源列表 */}
          <div className="vid-tools-thumbs">
            <Button size="small" type="dashed" icon={<PlusOutlined />} onClick={pickFiles}>
              添加
            </Button>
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
        </section>

        {/* 右侧浮空工具坞 */}
        <aside className="vid-tools-dock">
          <div className="vid-tools-dock-top">
            <div className="title">
              <span className="ico"><VideoCameraOutlined /></span>
              视频处理
            </div>
            <span className="count">{srcs.length}/{MAX_SRCS}</span>
            <div className="spacer" />
            <Button size="small" type="primary" icon={<PlusOutlined />} onClick={pickFiles}>
              添加
            </Button>
            <Button
              size="small"
              icon={<ClearOutlined />}
              disabled={!srcs.length}
                onClick={() => { setSrcs([]); setResults([]); setActiveIdx(0); setSegments([]); }}
            >
              清空
            </Button>
            <input
              ref={inputRef}
              type="file"
              accept={ACCEPT}
              multiple
              style={{ display: 'none' }}
              onChange={(e) => { onFiles(e.target.files); e.target.value = ''; }}
            />
            {ffmpeg && !ffmpeg.available && !installing && (
              <span className="warn">{ffmpeg.hint}</span>
            )}
            {installing && <span className="warn">正在安装 FFmpeg…</span>}
            {ffmpeg?.available && (
              <span className="ff-ok" title={ffmpeg.path}>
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
            {ffmpeg?.custom_path && (
              <Button size="small" icon={<FolderOpenOutlined />} onClick={pickFfmpegLocal}>
                FFmpeg 路径
              </Button>
            )}
          </div>

          <div className="vid-tools-toolbar" role="tablist" aria-label="视频工具">
            <div className="tool-group-label">编辑</div>
            {TOOLS.filter((t) => !['merge', 'audio', 'frames', 'gif'].includes(t.key)).map((tb) => (
              <button
                key={tb.key}
                type="button"
                role="tab"
                aria-selected={tool === tb.key}
                className={`vid-tool-tab${tool === tb.key ? ' active' : ''}`}
                onClick={() => setTool(tb.key)}
                title={tb.label}
              >
                {tb.icon}
                <span>{tb.label}</span>
              </button>
            ))}
            <span className="tool-sep" />
            <div className="tool-group-label">导出</div>
            {TOOLS.filter((t) => ['gif', 'audio', 'frames'].includes(t.key)).map((tb) => (
              <button
                key={tb.key}
                type="button"
                role="tab"
                aria-selected={tool === tb.key}
                className={`vid-tool-tab${tool === tb.key ? ' active' : ''}`}
                onClick={() => setTool(tb.key)}
                title={tb.label}
              >
                {tb.icon}
                <span>{tb.label}</span>
              </button>
            ))}
            <span className="tool-sep" />
            <div className="tool-group-label">合并</div>
            {TOOLS.filter((t) => t.key === 'merge').map((tb) => (
              <button
                key={tb.key}
                type="button"
                role="tab"
                aria-selected={tool === tb.key}
                className={`vid-tool-tab${tool === tb.key ? ' active' : ''}`}
                onClick={() => setTool(tb.key)}
                title={tb.label}
              >
                {tb.icon}
                <span>{tb.label}</span>
              </button>
            ))}
          </div>

          <div className="vid-tools-dock-head">
            <span className="dock-tool">{toolMeta?.label}</span>
            {PRESETS[tool] && (
              <div className="vid-tools-presets">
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
            )}
            <div className="spacer" />
            <span className="dock-status">
              {srcs.length} 个源{results.length ? ` · ${results.length} 结果` : ' 待处理'}
            </span>
          </div>

          <div className="vid-tools-dock-body">{renderParams()}</div>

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
        </aside>
      </div>
    </div>
  );
}
