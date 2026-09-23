import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Button, Checkbox, Input, InputNumber, Slider, Space,
  Typography,
} from 'antd';
import {
  ClearOutlined, ColumnHeightOutlined, CompressOutlined, DeleteOutlined,
  DragOutlined, FolderOpenOutlined, FormatPainterOutlined, PictureOutlined,
  PlayCircleOutlined, RotateLeftOutlined, RotateRightOutlined, ScissorOutlined,
  SwapOutlined, ThunderboltOutlined, FileImageOutlined, FilePdfOutlined,
  GiftOutlined, DownloadOutlined, PlusOutlined, StopOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import '../styles/images.css';

const { Text } = Typography;
const MAX_FILES = 50;
const ACCEPT = '.png,.jpg,.jpeg,.webp,.gif,image/png,image/jpeg,image/webp,image/gif';

const TOOL_GROUPS = [
  {
    title: '编辑',
    items: [
      { key: 'compress', label: '图片压缩', icon: <CompressOutlined /> },
      { key: 'format', label: '格式转换', icon: <FormatPainterOutlined /> },
      { key: 'resize', label: '修改尺寸', icon: <ColumnHeightOutlined /> },
      { key: 'crop', label: '裁剪', icon: <ScissorOutlined /> },
      { key: 'rotate', label: '旋转', icon: <RotateRightOutlined /> },
      { key: 'flip', label: '翻转', icon: <SwapOutlined /> },
      { key: 'watermark', label: '添加水印', icon: <PictureOutlined /> },
      { key: 'rounded', label: '添加圆角', icon: <ThunderboltOutlined /> },
      { key: 'pad', label: '补边留白', icon: <DragOutlined /> },
    ],
  },
  {
    title: '合并',
    items: [
      { key: 'merge_image', label: '合并为图片', icon: <FileImageOutlined /> },
      { key: 'merge_pdf', label: '合并为 PDF', icon: <FilePdfOutlined /> },
      { key: 'merge_gif', label: '合并为 GIF', icon: <GiftOutlined /> },
    ],
  },
];
const TOOLS = TOOL_GROUPS.flatMap((g) => g.items);

const POSITIONS = [
  { value: 'top-left', label: '左上' },
  { value: 'top-center', label: '上中' },
  { value: 'top-right', label: '右上' },
  { value: 'middle-left', label: '左中' },
  { value: 'center', label: '居中' },
  { value: 'middle-right', label: '右中' },
  { value: 'bottom-left', label: '左下' },
  { value: 'bottom-center', label: '下中' },
  { value: 'bottom-right', label: '右下' },
];
const FORMAT_CHIPS = [
  { value: 'png', label: 'PNG' },
  { value: 'jpeg', label: 'JPEG' },
  { value: 'webp', label: 'WebP' },
];
const RESIZE_MODES = [
  { value: 'longest', label: '最长边' },
  { value: 'percent', label: '百分比' },
];
const PAD_FITS = [
  { value: 'contain', label: '完整放入' },
  { value: 'cover', label: '铺满裁切' },
  { value: 'stretch', label: '拉伸填满' },
];
const CROP_RATIOS = [
  { key: 'free', label: '自由', value: null },
  { key: '1:1', label: '1:1', value: 1 },
  { key: '4:3', label: '4:3', value: 4 / 3 },
  { key: '3:4', label: '3:4', value: 3 / 4 },
  { key: '16:9', label: '16:9', value: 16 / 9 },
  { key: '9:16', label: '9:16', value: 9 / 16 },
];

const PRESETS = {
  compress: [
    { label: '轻量 80', apply: { quality: 80, format: 'jpeg' } },
    { label: '标准 60', apply: { quality: 60, format: 'jpeg' } },
    { label: '极限 40', apply: { quality: 40, format: 'jpeg' } },
  ],
  format: [
    { label: '→ PNG', apply: { format: 'png' } },
    { label: '→ JPEG', apply: { format: 'jpeg', quality: 85 } },
    { label: '→ WebP', apply: { format: 'webp', quality: 85 } },
  ],
  resize: [
    { label: '50%', apply: { resizeMode: 'percent', resizeValue: 50 } },
    { label: '最长边 1080', apply: { resizeMode: 'longest', resizeValue: 1080 } },
    { label: '最长边 1920', apply: { resizeMode: 'longest', resizeValue: 1920 } },
    { label: '头像 500', apply: { resizeMode: 'longest', resizeValue: 500 } },
  ],
  rounded: [
    { label: '小 8', apply: { radius: 8 } },
    { label: '中 16', apply: { radius: 16 } },
    { label: '大 32', apply: { radius: 32 } },
  ],
  pad: [
    { label: '1:1 800', apply: { padW: 800, padH: 800 } },
    { label: '16:9 1920', apply: { padW: 1920, padH: 1080 } },
    { label: 'A4 横', apply: { padW: 1123, padH: 794 } },
  ],
  merge_image: [
    { label: '纵向', apply: { mergeDir: 'vertical' } },
    { label: '横向', apply: { mergeDir: 'horizontal' } },
  ],
};

function fileToBase64(file) {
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

function base64ToBlob(b64, type = 'application/octet-stream') {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) bytes[i] = bin.charCodeAt(i);
  return new Blob([bytes], { type });
}

function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function applyPresetToCrop(ratio, nat, current) {
  if (!ratio || !nat.w || !nat.h) return { x: 0, y: 0, w: nat.w, h: nat.h };
  // 最大内接比例矩形，居中
  let w = nat.w;
  let h = Math.round(w / ratio);
  if (h > nat.h) {
    h = nat.h;
    w = Math.round(h * ratio);
  }
  return {
    x: Math.round((nat.w - w) / 2),
    y: Math.round((nat.h - h) / 2),
    w,
    h,
  };
}

/**
 * 图片处理：顶栏预设 + 左工具 + 中大预览（悬浮快捷）+ 右参数 + 底操作
 */
export default function ImagesPage() {
  const { message } = AntApp.useApp();
  const inputRef = useRef(null);
  const wmFileRef = useRef(null);
  const imgRef = useRef(null);

  const [tool, setTool] = useState('compress');
  const [items, setItems] = useState([]);
  const [activeKey, setActiveKey] = useState(null);
  const [busy, setBusy] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const [targetDir, setTargetDir] = useState('');
  const [dataDir, setDataDir] = useState('');
  const [lastResult, setLastResult] = useState(null); // { count, path?, failed }
  const hasPicker = typeof window !== 'undefined' && !!window.pywebview?.api?.pick_folder;

  // 默认保存到应用数据目录
  useEffect(() => {
    api('GET', '/api/data-dir')
      .then((d) => {
        const base = d?.data_dir || '';
        if (base) {
          setDataDir(base);
          setTargetDir((prev) => prev || `${base}/images`);
        }
      })
      .catch(() => { /* 稍后手动填 */ });
  }, []);

  // params
  const [quality, setQuality] = useState(80);
  const [format, setFormat] = useState('keep');
  const [stripExif, setStripExif] = useState(true);
  const [resizeMode, setResizeMode] = useState('longest');
  const [resizeValue, setResizeValue] = useState(1920);
  const [noUpscale, setNoUpscale] = useState(true);
  const [wmText, setWmText] = useState('');
  const [wmPos, setWmPos] = useState('bottom-right');
  const [wmOpacity, setWmOpacity] = useState(45);
  const [wmFontSize, setWmFontSize] = useState(32);
  const [wmImage, setWmImage] = useState(null);
  const [wmScale, setWmScale] = useState(20);
  const [crop, setCrop] = useState({ x: 0, y: 0, w: 0, h: 0 });
  const [cropRatio, setCropRatio] = useState('free');
  const [imgNat, setImgNat] = useState({ w: 0, h: 0 });
  const [rotate, setRotate] = useState(0);
  const [flip, setFlip] = useState('horizontal');
  const [radius, setRadius] = useState(16);
  const [padW, setPadW] = useState(800);
  const [padH, setPadH] = useState(600);
  const [padBg, setPadBg] = useState('#ffffff');
  const [padFit, setPadFit] = useState('contain');
  const [mergeDir, setMergeDir] = useState('vertical');
  const [mergeGap, setMergeGap] = useState(8);
  const [mergeBg, setMergeBg] = useState('#ffffff');
  const [mergeDelay, setMergeDelay] = useState(120);

  const active = useMemo(() => items.find((x) => x.key === activeKey) || items[0] || null, [items, activeKey]);
  const isMerge = tool.startsWith('merge_');
  const toolMeta = TOOLS.find((t) => t.key === tool);
  const okCount = items.filter((x) => x.status === 'ok').length;
  const failCount = items.filter((x) => x.status === 'fail').length;
  const activePreset = PRESETS[tool] || [];

  const applyPreset = (p) => {
    const a = p.apply || {};
    if (a.quality != null) setQuality(a.quality);
    if (a.format != null) setFormat(a.format);
    if (a.resizeMode) setResizeMode(a.resizeMode);
    if (a.resizeValue != null) setResizeValue(a.resizeValue);
    if (a.radius != null) setRadius(a.radius);
    if (a.padW != null) setPadW(a.padW);
    if (a.padH != null) setPadH(a.padH);
    if (a.mergeDir) setMergeDir(a.mergeDir);
    message.success(`已应用预设：${p.label}`);
  };

  const addFiles = useCallback(async (fileList) => {
    const next = [];
    for (const file of Array.from(fileList || [])) {
      if (items.length + next.length >= MAX_FILES) {
        message.warning(`单次最多 ${MAX_FILES} 张`);
        break;
      }
      if (!file.type && !/\.(png|jpe?g|webp|gif)$/i.test(file.name)) continue;
      if (file.size > 20 * 1024 * 1024) {
        message.warning(`${file.name} 超过 20MB，已跳过`);
        continue;
      }
      try {
        const data = await fileToBase64(file);
        const key = `${file.name}-${file.size}-${file.lastModified}-${Math.random().toString(36).slice(2)}`;
        next.push({
          key, name: file.name, size: file.size, data,
          url: URL.createObjectURL(file),
          status: 'pending', error: '',
        });
      } catch { /* skip */ }
    }
    if (next.length) {
      setItems((prev) => {
        const merged = [...prev, ...next].slice(0, MAX_FILES);
        if (!activeKey) setActiveKey(merged[0].key);
        return merged;
      });
      setLastResult(null);
    }
  }, [items.length, message, activeKey]);

  const removeItem = (key) => {
    setItems((prev) => {
      const hit = prev.find((x) => x.key === key);
      if (hit?.url) URL.revokeObjectURL(hit.url);
      const rest = prev.filter((x) => x.key !== key);
      if (activeKey === key) setActiveKey(rest[0]?.key || null);
      return rest;
    });
  };

  const clearAll = () => {
    items.forEach((x) => x.url && URL.revokeObjectURL(x.url));
    setItems([]);
    setActiveKey(null);
    setLastResult(null);
  };

  const resetStatuses = () => {
    setItems((prev) => prev.map((it) => ({ ...it, status: 'pending', error: '' })));
    setLastResult(null);
  };

  // reset crop when preview image changes or tool changes to crop
  useEffect(() => {
    if (!active) {
      setImgNat({ w: 0, h: 0 });
      setCrop({ x: 0, y: 0, w: 0, h: 0 });
      return;
    }
    const im = new Image();
    im.onload = () => {
      const nat = { w: im.naturalWidth, h: im.naturalHeight };
      setImgNat(nat);
      const ratio = CROP_RATIOS.find((r) => r.key === cropRatio)?.value;
      setCrop(ratio
        ? applyPresetToCrop(ratio, nat, null)
        : { x: 0, y: 0, w: nat.w, h: nat.h });
    };
    im.src = active.url;
  }, [active?.key, active?.url, tool]); // eslint-disable-line react-hooks/exhaustive-deps

  const buildOptions = () => {
    const options = { tool, strip_exif: stripExif };
    if (tool === 'format') {
      options.format = format;
      options.quality = quality;
    }
    if (tool === 'compress') {
      options.format = format === 'keep' ? 'jpeg' : format;
      options.quality = quality;
    }
    if (tool === 'resize') {
      options.resize = {
        mode: resizeMode,
        value: Number(resizeValue),
        no_upscale: noUpscale,
      };
    }
    if (tool === 'watermark' && (wmText.trim() || wmImage)) {
      options.watermark = {
        enabled: true,
        text: wmText.trim()
          ? {
            content: wmText.trim(),
            position: wmPos,
            opacity: wmOpacity / 100,
            font_size: Number(wmFontSize) || 32,
          }
          : {},
        image: wmImage
          ? {
            data: wmImage.data,
            scale: wmScale / 100,
            position: wmPos,
            opacity: 0.85,
          }
          : {},
      };
    }
    if (tool === 'crop' && crop.w >= 1 && crop.h >= 1) {
      options.crop = {
        x: Math.round(crop.x),
        y: Math.round(crop.y),
        w: Math.round(crop.w),
        h: Math.round(crop.h),
      };
    }
    if (tool === 'rotate') options.rotate = Number(rotate);
    if (tool === 'flip') options.flip = flip;
    if (tool === 'rounded') {
      options.rounded = { radius: Number(radius) || 0 };
      options.format = (format === 'webp') ? 'webp' : 'png';
    }
    if (tool === 'pad') {
      options.pad = {
        width: Number(padW),
        height: Number(padH),
        background: padBg,
        fit: padFit,
        align: 'center',
      };
      options.format = (format === 'jpeg') ? 'jpeg' : (format === 'webp' ? 'webp' : 'png');
    }
    if (isMerge) {
      options.merge = {
        direction: mergeDir,
        gap: Number(mergeGap) || 0,
        background: mergeBg,
        delay_ms: Number(mergeDelay) || 120,
      };
      options.format = 'keep';
    }
    return options;
  };

  const markResults = useCallback((failedList) => {
    const failByName = new Map();
    (failedList || []).forEach((f) => {
      if (!failByName.has(f.name)) failByName.set(f.name, f.error || '处理失败');
    });
    setItems((prev) => {
      if (failByName.size === 0) {
        return prev.map((it) => ({ ...it, status: 'ok', error: '' }));
      }
      return prev.map((it) => (failByName.has(it.name)
        ? { ...it, status: 'fail', error: failByName.get(it.name) }
        : { ...it, status: 'ok', error: '' }));
    });
  }, []);

  const runProcess = async (delivery) => {
    if (!items.length) {
      message.warning('请先添加图片');
      return;
    }
    if (delivery === 'folder') {
      const dir = (targetDir || '').trim();
      // 留空 = 后端默认写入数据目录 images/
      if (dir && !hasPicker) {
        // 浏览器模式需绝对路径，由用户填写；有值才校验格式提示
      }
    }
    if (tool === 'crop' && (crop.w < 1 || crop.h < 1)) {
      message.warning('请在预览图上框选裁剪区域');
      return;
    }
    setBusy(true);
    setLastResult(null);
    setItems((prev) => prev.map((it) => ({ ...it, status: 'pending', error: '' })));
    try {
      const files = items.map((it) => ({ name: it.name, data: it.data }));
      const body = {
        files,
        options: buildOptions(),
        delivery,
      };
      if (delivery === 'folder') {
        const dir = (targetDir || '').trim();
        // 空路径交给后端回落到数据目录
        if (dir) body.target_dir = dir;
      }
      const d = await api('POST', '/api/images/process', body);
      markResults(d.failed);
      setLastResult({
        count: d.count,
        path: d.path || null,
        failed: d.failed?.length || 0,
        filename: d.filename || null,
      });
      if (d.failed?.length) {
        message.warning(
          delivery === 'folder'
            ? `${d.count} 个结果 → ${d.path}，${d.failed.length} 张失败`
            : `${d.count} 个结果，${d.failed.length} 张失败：${d.failed[0].error}`,
        );
      } else {
        message.success(delivery === 'folder' ? `已保存到 ${d.path}` : `已处理 ${d.count} 个结果`);
      }
      if (delivery === 'zip' && d.zip && d.filename) {
        downloadBlob(base64ToBlob(d.zip, 'application/zip'), d.filename);
      }
    } catch (e) {
      message.error(e.message);
      setItems((prev) => prev.map((it) => ({ ...it, status: 'fail', error: e.message })));
    } finally {
      setBusy(false);
    }
  };

  const pickFolder = async () => {
    if (hasPicker) {
      const dir = await window.pywebview.api.pick_folder();
      if (dir) setTargetDir(dir);
      return;
    }
    message.info('浏览器模式请粘贴目标文件夹完整路径');
  };

  const onWmFile = async (file) => {
    try {
      const data = await fileToBase64(file);
      setWmImage({ name: file.name, data });
    } catch (e) {
      message.error(e.message);
    }
  };

  const nudgeRotate = (delta) => {
    setRotate((r) => ((Number(r) + delta) % 360 + 360) % 360);
    // 裁剪依赖未旋转坐标系，点旋转时切到旋转工具便于确认
    if (tool !== 'rotate') setTool('rotate');
  };

  const quickFlip = (mode) => {
    setFlip(mode);
    if (tool !== 'flip') setTool('flip');
  };

  /* ---------- crop drag ---------- */
  const cropDrag = useRef(null);

  const stagePoint = (e) => {
    const el = imgRef.current;
    if (!el) return null;
    const rect = el.getBoundingClientRect();
    const scaleX = imgNat.w / rect.width;
    const scaleY = imgNat.h / rect.height;
    const x = (e.clientX - rect.left) * scaleX;
    const y = (e.clientY - rect.top) * scaleY;
    return {
      x: Math.max(0, Math.min(imgNat.w, x)),
      y: Math.max(0, Math.min(imgNat.h, y)),
    };
  };

  const constrainByRatio = (x0, y0, x1, y1) => {
    const ratio = CROP_RATIOS.find((r) => r.key === cropRatio)?.value;
    let x = Math.min(x0, x1);
    let y = Math.min(y0, y1);
    let w = Math.abs(x1 - x0);
    let h = Math.abs(y1 - y0);
    if (ratio) {
      // adjust h from w (or vice versa) keeping anchor at start
      if (w / Math.max(h, 1) > ratio) {
        h = Math.max(1, w / ratio);
      } else {
        w = Math.max(1, h * ratio);
      }
      // clamp to image from anchor
      const ax = x0 <= x1 ? x0 : x0 - w;
      const ay = y0 <= y1 ? y0 : y0 - h;
      // recompute with direction
      const dirX = x1 >= x0 ? 1 : -1;
      const dirY = y1 >= y0 ? 1 : -1;
      w = Math.min(w, dirX > 0 ? imgNat.w - x0 : x0);
      h = w / ratio;
      if (dirY > 0) h = Math.min(h, imgNat.h - y0);
      else h = Math.min(h, y0);
      w = h * ratio;
      if (dirX > 0) w = Math.min(w, imgNat.w - x0);
      else w = Math.min(w, x0);
      x = dirX > 0 ? x0 : x0 - w;
      y = dirY > 0 ? y0 : y0 - h;
      return { x: Math.max(0, x), y: Math.max(0, y), w, h };
    }
    x = Math.max(0, Math.min(imgNat.w, x));
    y = Math.max(0, Math.min(imgNat.h, y));
    w = Math.min(w, imgNat.w - x);
    h = Math.min(h, imgNat.h - y);
    return { x, y, w: Math.max(1, w), h: Math.max(1, h) };
  };

  const applyMove = (origin, q, startX, startY) => {
    const nx = Math.max(0, Math.min(imgNat.w - origin.w, origin.x + (q.x - startX)));
    const ny = Math.max(0, Math.min(imgNat.h - origin.h, origin.y + (q.y - startY)));
    return { ...origin, x: nx, y: ny };
  };

  const applyCorner = (mode, origin, q, startX, startY) => {
    if (mode === 'se') {
      let w = Math.max(1, Math.min(imgNat.w - origin.x, origin.w + (q.x - startX)));
      let h = Math.max(1, Math.min(imgNat.h - origin.y, origin.h + (q.y - startY)));
      const ratio = CROP_RATIOS.find((r) => r.key === cropRatio)?.value;
      if (ratio) {
        h = w / ratio;
        if (origin.y + h > imgNat.h) {
          h = imgNat.h - origin.y;
          w = h * ratio;
        }
        w = Math.min(w, imgNat.w - origin.x);
        h = w / ratio;
      }
      return { ...origin, w, h };
    }
    if (mode === 'nw') {
      const right = origin.x + origin.w;
      const bottom = origin.y + origin.h;
      let x = Math.max(0, Math.min(right - 1, q.x));
      let y = Math.max(0, Math.min(bottom - 1, q.y));
      let w = right - x;
      let h = bottom - y;
      const ratio = CROP_RATIOS.find((r) => r.key === cropRatio)?.value;
      if (ratio) {
        h = w / ratio;
        if (bottom - h < 0) {
          h = bottom;
          w = h * ratio;
        }
        x = right - w;
        y = bottom - h;
      }
      return { x, y, w, h };
    }
    if (mode === 'ne') {
      const left = origin.x;
      const bottom = origin.y + origin.h;
      const right = Math.min(imgNat.w, origin.w + (q.x - startX) + left);
      let y = Math.max(0, Math.min(bottom - 1, q.y));
      let w = Math.max(1, right - left);
      let h = bottom - y;
      const ratio = CROP_RATIOS.find((r) => r.key === cropRatio)?.value;
      if (ratio) {
        h = w / ratio;
        y = bottom - h;
        if (y < 0) {
          y = 0;
          h = bottom;
          w = h * ratio;
        }
      }
      return { x: left, y, w, h };
    }
    if (mode === 'sw') {
      const right = origin.x + origin.w;
      const top = origin.y;
      let x = Math.max(0, Math.min(right - 1, q.x));
      const bottom = Math.min(imgNat.h, origin.h + (q.y - startY) + top);
      let w = right - x;
      let h = Math.max(1, bottom - top);
      const ratio = CROP_RATIOS.find((r) => r.key === cropRatio)?.value;
      if (ratio) {
        h = w / ratio;
        if (top + h > imgNat.h) {
          h = imgNat.h - top;
          w = h * ratio;
        }
        x = right - w;
      }
      return { x, y: top, w, h };
    }
    return origin;
  };

  const beginDrag = (mode) => (e) => {
    e.stopPropagation();
    e.preventDefault();
    if (tool !== 'crop' || !imgNat.w) return;
    const p = stagePoint(e);
    if (!p) return;
    cropDrag.current = { mode, startX: p.x, startY: p.y, origin: { ...crop } };
    if (mode === 'new') {
      setCrop({ x: p.x, y: p.y, w: 1, h: 1 });
    }
    const onMove = (ev) => {
      const q = stagePoint(ev);
      if (!q || !cropDrag.current) return;
      const d = cropDrag.current;
      if (d.mode === 'new') {
        setCrop(constrainByRatio(d.startX, d.startY, q.x, q.y));
      } else if (d.mode === 'move') {
        setCrop(applyMove(d.origin, q, d.startX, d.startY));
      } else {
        setCrop(applyCorner(d.mode, d.origin, q, d.startX, d.startY));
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

  const resetCrop = () => {
    const ratio = CROP_RATIOS.find((r) => r.key === cropRatio)?.value;
    setCrop(ratio
      ? applyPresetToCrop(ratio, imgNat, null)
      : { x: 0, y: 0, w: imgNat.w, h: imgNat.h });
  };

  const setRatio = (key) => {
    setCropRatio(key);
    const ratio = CROP_RATIOS.find((r) => r.key === key)?.value;
    if (imgNat.w) {
      setCrop(ratio
        ? applyPresetToCrop(ratio, imgNat, null)
        : { x: 0, y: 0, w: imgNat.w, h: imgNat.h });
    }
  };

  const centerCrop = () => {
    const ratio = CROP_RATIOS.find((r) => r.key === cropRatio)?.value;
    if (!imgNat.w) return;
    setCrop(applyPresetToCrop(ratio || (crop.w / Math.max(crop.h, 1)), imgNat, crop));
  };

  // keyboard: crop nudge / reset / process
  useEffect(() => {
    const onKey = (e) => {
      const tag = (e.target && e.target.tagName) || '';
      if (tag === 'INPUT' || tag === 'TEXTAREA' || e.target?.isContentEditable) return;
      if (e.key === 'Escape' && tool === 'crop') {
        resetCrop();
        return;
      }
      if (e.key === 'Enter' && !busy && items.length) {
        e.preventDefault();
        runProcess('zip');
        return;
      }
      if (tool !== 'crop' || !imgNat.w) return;
      const step = e.shiftKey ? 16 : 4;
      const moves = {
        ArrowLeft: [-step, 0],
        ArrowRight: [step, 0],
        ArrowUp: [0, -step],
        ArrowDown: [0, step],
      };
      if (moves[e.key]) {
        e.preventDefault();
        const [dx, dy] = moves[e.key];
        setCrop((c) => {
          if (c.w < 1) return c;
          return {
            ...c,
            x: Math.max(0, Math.min(imgNat.w - c.w, c.x + dx)),
            y: Math.max(0, Math.min(imgNat.h - c.h, c.y + dy)),
          };
        });
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [tool, crop, imgNat, busy, items.length]); // eslint-disable-line react-hooks/exhaustive-deps

  const previewTransform = useMemo(() => {
    let t = '';
    // 裁剪时保持未旋转坐标系，避免选框与像素错位
    if (tool !== 'crop' && rotate) t += ` rotate(${rotate}deg)`;
    if (tool === 'flip') {
      if (flip === 'horizontal') t += ' scaleX(-1)';
      else if (flip === 'vertical') t += ' scaleY(-1)';
      else t += ' scale(-1, -1)';
    }
    return t.trim();
  }, [tool, rotate, flip]);

  const previewStyle = {
    transform: previewTransform || 'none',
    transformOrigin: 'center center',
    transition: 'transform .2s ease',
    borderRadius: tool === 'rounded' ? `${Math.min(radius, 60)}px` : undefined,
  };

  const cropBoxStyle = () => {
    if (!imgNat.w || !active || tool !== 'crop' || crop.w < 1) return null;
    return {
      left: `${(crop.x / imgNat.w) * 100}%`,
      top: `${(crop.y / imgNat.h) * 100}%`,
      width: `${(crop.w / imgNat.w) * 100}%`,
      height: `${(crop.h / imgNat.h) * 100}%`,
    };
  };

  const renderPresets = () => {
    if (!activePreset.length) return null;
    return (
      <div className="img-tools-presets">
        <span className="lab">预设</span>
        {activePreset.map((p) => (
          <button
            key={p.label}
            type="button"
            className="img-tools-chip"
            onClick={() => applyPreset(p)}
          >
            {p.label}
          </button>
        ))}
      </div>
    );
  };

  const renderParams = () => {
    switch (tool) {
      case 'compress':
        return (
          <>
            <h4>图片压缩 <span className="tag">质量</span></h4>
            <div className="img-tools-field">
              <div className="img-tools-field-label"><span>压缩质量</span><b>{quality}</b></div>
              <Slider min={1} max={100} value={quality} onChange={setQuality} />
              <div className="img-tools-hint">值越高越清晰，文件也越大</div>
            </div>
            <div className="img-tools-field">
              <div className="img-tools-field-label">输出格式</div>
              <div className="img-tools-chip-row">
                {FORMAT_CHIPS.map((o) => (
                  <button
                    key={o.value}
                    type="button"
                    className={`img-tools-chip${(format === 'keep' ? 'jpeg' : format) === o.value ? ' on' : ''}`}
                    onClick={() => setFormat(o.value)}
                  >
                    {o.label}
                  </button>
                ))}
              </div>
            </div>
            <Checkbox checked={stripExif} onChange={(e) => setStripExif(e.target.checked)}>去除 EXIF</Checkbox>
          </>
        );
      case 'format':
        return (
          <>
            <h4>格式转换</h4>
            <div className="img-tools-chip-row">
              {FORMAT_CHIPS.map((o) => (
                <button
                  key={o.value}
                  type="button"
                  className={`img-tools-chip${format === o.value ? ' on' : ''}`}
                  onClick={() => setFormat(o.value)}
                >
                  {o.label}
                </button>
              ))}
              <button
                type="button"
                className={`img-tools-chip${format === 'keep' ? ' on' : ''}`}
                onClick={() => setFormat('keep')}
              >
                保持原格式
              </button>
            </div>
            <div className="img-tools-field">
              <div className="img-tools-field-label"><span>质量</span><b>{quality}</b></div>
              <Slider min={1} max={100} value={quality} onChange={setQuality} />
            </div>
            <Checkbox checked={stripExif} onChange={(e) => setStripExif(e.target.checked)}>去除 EXIF</Checkbox>
          </>
        );
      case 'resize':
        return (
          <>
            <h4>修改尺寸</h4>
            <div className="img-tools-field">
              <div className="img-tools-field-label">方式</div>
              <div className="img-tools-chip-row">
                {RESIZE_MODES.map((o) => (
                  <button
                    key={o.value}
                    type="button"
                    className={`img-tools-chip${resizeMode === o.value ? ' on' : ''}`}
                    onClick={() => setResizeMode(o.value)}
                  >
                    {o.label}
                  </button>
                ))}
              </div>
            </div>
            <div className="img-tools-field">
              <div className="img-tools-field-label">数值</div>
              <InputNumber
                size="small"
                min={1}
                max={resizeMode === 'percent' ? 200 : 10000}
                value={resizeValue}
                onChange={(v) => setResizeValue(v ?? 0)}
                style={{ width: '100%' }}
                addonAfter={resizeMode === 'percent' ? '%' : 'px'}
              />
            </div>
            <Checkbox checked={noUpscale} onChange={(e) => setNoUpscale(e.target.checked)}>不放大</Checkbox>
            {imgNat.w > 0 && (
              <div className="img-tools-hint">
                {imgNat.w}×{imgNat.h}
                {resizeMode === 'percent'
                  ? ` → ${Math.round(imgNat.w * resizeValue / 100)}×${Math.round(imgNat.h * resizeValue / 100)}`
                  : ` → 最长边 ${resizeValue}`}
              </div>
            )}
          </>
        );
      case 'watermark':
        return (
          <>
            <h4>添加水印</h4>
            <div className="img-tools-field">
              <div className="img-tools-field-label">文字</div>
              <Input size="small" placeholder="水印文字" value={wmText} onChange={(e) => setWmText(e.target.value)} maxLength={80} />
            </div>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
              <Button size="small" onClick={() => wmFileRef.current?.click()}>
                {wmImage ? '更换图片' : '图片水印'}
              </Button>
              <input
                ref={wmFileRef}
                type="file"
                accept="image/png,image/webp,image/jpeg"
                style={{ display: 'none' }}
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) onWmFile(f);
                  e.target.value = '';
                }}
              />
              {wmImage && (
                <Button size="small" type="text" danger onClick={() => setWmImage(null)}>移除</Button>
              )}
            </div>
            {wmImage && (
              <div className="img-tools-field">
                <div className="img-tools-field-label"><span>图片缩放</span><b>{wmScale}%</b></div>
                <Slider min={5} max={80} value={wmScale} onChange={setWmScale} />
              </div>
            )}
            <div className="img-tools-field">
              <div className="img-tools-field-label">位置</div>
              <div className="img-tools-pos-grid" role="radiogroup" aria-label="水印位置">
                {POSITIONS.map((p) => (
                  <button
                    key={p.value}
                    type="button"
                    role="radio"
                    aria-checked={wmPos === p.value}
                    title={p.label}
                    className={`img-tools-pos-cell${wmPos === p.value ? ' on' : ''}`}
                    onClick={() => setWmPos(p.value)}
                  >
                    <span className="dot" />
                    <span className="lab">{p.label}</span>
                  </button>
                ))}
              </div>
            </div>
            <div className="img-tools-field">
              <div className="img-tools-field-label"><span>透明度</span><b>{wmOpacity}%</b></div>
              <Slider min={5} max={100} value={wmOpacity} onChange={setWmOpacity} />
            </div>
            <div className="img-tools-field">
              <div className="img-tools-field-label">字号</div>
              <InputNumber size="small" min={8} max={200} value={wmFontSize} onChange={(v) => setWmFontSize(v ?? 32)} style={{ width: '100%' }} />
            </div>
          </>
        );
      case 'crop':
        return (
          <>
            <h4>裁剪 <span className="tag">框选</span></h4>
            <div className="img-tools-field">
              <div className="img-tools-field-label">比例</div>
              <div className="img-tools-ratio-row">
                {CROP_RATIOS.map((r) => (
                  <button
                    key={r.key}
                    type="button"
                    className={`img-tools-chip${cropRatio === r.key ? ' on' : ''}`}
                    onClick={() => setRatio(r.key)}
                  >
                    {r.label}
                  </button>
                ))}
              </div>
            </div>
            <div className="img-tools-field">
              <div className="img-tools-field-label">区域（原图像素）</div>
              <Space.Compact>
                <InputNumber size="small" value={Math.round(crop.x)} onChange={(v) => setCrop((c) => ({ ...c, x: v ?? 0 }))} style={{ width: '25%' }} />
                <InputNumber size="small" value={Math.round(crop.y)} onChange={(v) => setCrop((c) => ({ ...c, y: v ?? 0 }))} style={{ width: '25%' }} />
                <InputNumber size="small" min={1} value={Math.round(crop.w)} onChange={(v) => setCrop((c) => ({ ...c, w: v ?? 1 }))} style={{ width: '25%' }} />
                <InputNumber size="small" min={1} value={Math.round(crop.h)} onChange={(v) => setCrop((c) => ({ ...c, h: v ?? 1 }))} style={{ width: '25%' }} />
              </Space.Compact>
              <div className="img-tools-hint">x / y / 宽 / 高</div>
            </div>
            <Space.Compact style={{ width: '100%' }}>
              <Button size="small" style={{ width: '50%' }} onClick={centerCrop} disabled={!imgNat.w}>居中</Button>
              <Button size="small" style={{ width: '50%' }} onClick={resetCrop} disabled={!imgNat.w}>全图</Button>
            </Space.Compact>
            <div className="img-tools-hint">
              拖拽框选 · 角点缩放 · 方向键微调（Shift×4）· Esc 全图 · Enter 处理
            </div>
          </>
        );
      case 'rotate':
        return (
          <>
            <h4>旋转 <span className="tag">{rotate}°</span></h4>
            <Space.Compact style={{ width: '100%' }}>
              <Button size="small" style={{ width: '33%' }} icon={<RotateLeftOutlined />} onClick={() => nudgeRotate(-90)}>左转</Button>
              <Button size="small" style={{ width: '33%' }} icon={<RotateRightOutlined />} onClick={() => nudgeRotate(90)}>右转</Button>
              <Button size="small" style={{ width: '34%' }} onClick={() => { setRotate(0); setTool('rotate'); }}>复位</Button>
            </Space.Compact>
            <div className="img-tools-field">
              <div className="img-tools-field-label"><span>角度</span><b>{rotate}°</b></div>
              <Slider min={0} max={359} value={rotate} onChange={setRotate} />
            </div>
          </>
        );
      case 'flip':
        return (
          <>
            <h4>翻转</h4>
            <div className="img-tools-chip-row">
              {[
                { v: 'horizontal', l: '水平' },
                { v: 'vertical', l: '垂直' },
                { v: 'both', l: '双向' },
              ].map((o) => (
                <button
                  key={o.v}
                  type="button"
                  className={`img-tools-chip${flip === o.v ? ' on' : ''}`}
                  onClick={() => setFlip(o.v)}
                >
                  {o.l}
                </button>
              ))}
            </div>
          </>
        );
      case 'rounded':
        return (
          <>
            <h4>添加圆角</h4>
            <div className="img-tools-field">
              <div className="img-tools-field-label"><span>圆角半径</span><b>{radius}px</b></div>
              <Slider min={0} max={80} value={radius} onChange={setRadius} />
              <div className="img-tools-hint">输出 PNG/WebP 保留透明角</div>
            </div>
          </>
        );
      case 'pad':
        return (
          <>
            <h4>补边留白</h4>
            <Space.Compact style={{ width: '100%' }}>
              <InputNumber size="small" min={1} value={padW} onChange={(v) => setPadW(v ?? 1)} style={{ width: '50%' }} addonAfter="宽" />
              <InputNumber size="small" min={1} value={padH} onChange={(v) => setPadH(v ?? 1)} style={{ width: '50%' }} addonAfter="高" />
            </Space.Compact>
            <div className="img-tools-field">
              <div className="img-tools-field-label">背景色</div>
              <input
                type="color"
                value={padBg}
                onChange={(e) => setPadBg(e.target.value)}
                style={{ width: '100%', height: 32, border: 'none', background: 'transparent', cursor: 'pointer' }}
              />
            </div>
            <div className="img-tools-field">
              <div className="img-tools-field-label">适配</div>
              <div className="img-tools-chip-row">
                {PAD_FITS.map((o) => (
                  <button
                    key={o.value}
                    type="button"
                    className={`img-tools-chip${padFit === o.value ? ' on' : ''}`}
                    onClick={() => setPadFit(o.value)}
                  >
                    {o.label}
                  </button>
                ))}
              </div>
            </div>
          </>
        );
      case 'merge_image':
      case 'merge_pdf':
      case 'merge_gif':
        return (
          <>
            <h4>{toolMeta?.label}</h4>
            {tool === 'merge_image' && (
              <>
                <div className="img-tools-chip-row">
                  <button
                    type="button"
                    className={`img-tools-chip${mergeDir === 'vertical' ? ' on' : ''}`}
                    onClick={() => setMergeDir('vertical')}
                  >
                    纵向
                  </button>
                  <button
                    type="button"
                    className={`img-tools-chip${mergeDir === 'horizontal' ? ' on' : ''}`}
                    onClick={() => setMergeDir('horizontal')}
                  >
                    横向
                  </button>
                </div>
                <div className="img-tools-field">
                  <div className="img-tools-field-label"><span>间距</span><b>{mergeGap}px</b></div>
                  <Slider min={0} max={40} value={mergeGap} onChange={setMergeGap} />
                </div>
                <div className="img-tools-field">
                  <div className="img-tools-field-label">背景色</div>
                  <input
                    type="color"
                    value={mergeBg}
                    onChange={(e) => setMergeBg(e.target.value)}
                    style={{ width: '100%', height: 32, border: 'none', background: 'transparent', cursor: 'pointer' }}
                  />
                </div>
              </>
            )}
            {tool === 'merge_gif' && (
              <div className="img-tools-field">
                <div className="img-tools-field-label"><span>帧间隔</span><b>{mergeDelay}ms</b></div>
                <Slider min={40} max={1000} step={10} value={mergeDelay} onChange={setMergeDelay} />
              </div>
            )}
            <div className="img-tools-hint">按列表顺序合并为 1 个输出。</div>
          </>
        );
      default:
        return null;
    }
  };

  return (
    <div className="img-tools-screen">
      {/* 顶栏 */}
      <header className="img-tools-top">
        <div className="title">
          <span className="ico"><PictureOutlined /></span>
          图片处理
        </div>
        <span className="count">{items.length}/{MAX_FILES} 张</span>
        <div className="spacer" />
        {renderPresets()}
        <Button
          size="small"
          type="primary"
          ghost
          icon={<PlusOutlined />}
          onClick={() => inputRef.current?.click()}
        >
          添加图片
        </Button>
        <Button
          size="small"
          icon={<ClearOutlined />}
          disabled={!items.length}
          onClick={clearAll}
        >
          清空
        </Button>
        <input
          ref={inputRef}
          type="file"
          accept={ACCEPT}
          multiple
          style={{ display: 'none' }}
          onChange={(e) => {
            addFiles(e.target.files);
            e.target.value = '';
          }}
        />
      </header>

      <div className="img-tools-body">
        {/* 左：工具栏 */}
        <nav className="img-tools-rail" aria-label="图片工具">
          {TOOL_GROUPS.map((g, gi) => (
            <React.Fragment key={g.title}>
              {gi > 0 && <div className="img-tools-rail-sep" />}
              <div className="img-tools-rail-sec">{g.title}</div>
              {g.items.map((t) => (
                <button
                  key={t.key}
                  type="button"
                  className={`img-tools-rail-btn${tool === t.key ? ' active' : ''}`}
                  onClick={() => setTool(t.key)}
                >
                  <span className="ico">{t.icon}</span>
                  <span>{t.label}</span>
                </button>
              ))}
            </React.Fragment>
          ))}
        </nav>

        {/* 中：预览 */}
        <section
          className="img-tools-preview"
          onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragOver(false);
            addFiles(e.dataTransfer.files);
          }}
        >
          <div className="img-tools-preview-toolbar">
            <Button
              size="small"
              type={tool === 'crop' ? 'primary' : 'default'}
              icon={<ScissorOutlined />}
              onClick={() => setTool('crop')}
            >
              裁剪
            </Button>
            <span className="sep" />
            <Button size="small" icon={<RotateLeftOutlined />} title="左转 90°" onClick={() => nudgeRotate(-90)} />
            <Button size="small" icon={<RotateRightOutlined />} title="右转 90°" onClick={() => nudgeRotate(90)} />
            <Button
              size="small"
              icon={<SwapOutlined />}
              title="水平翻转"
              onClick={() => quickFlip('horizontal')}
            />
            <span className="sep" />
            <Button
              size="small"
              disabled={!active}
              onClick={() => {
                if (tool === 'rotate') setRotate(0);
                if (tool === 'flip') setFlip('horizontal');
                if (tool === 'crop') resetCrop();
              }}
            >
              复位
            </Button>
            <span className="hint">
              {toolMeta?.label}
              {tool === 'crop' && crop.w >= 1 ? ` · ${Math.round(crop.w)}×${Math.round(crop.h)}` : ''}
              {tool === 'rotate' && rotate ? ` · ${rotate}°` : ''}
            </span>
          </div>

          <div className={`img-tools-preview-stage${dragOver ? ' drag-over' : ''}`}>
            {!active ? (
              <div className="img-tools-drop" onClick={() => inputRef.current?.click()}>
                <div className="title">拖放图片到这里</div>
                <Button
                  type="primary"
                  icon={<PictureOutlined />}
                  onClick={(e) => {
                    e.stopPropagation();
                    inputRef.current?.click();
                  }}
                >
                  选择文件
                </Button>
                <div className="sub">PNG / JPEG / WebP / GIF · 最多 {MAX_FILES} 张</div>
              </div>
            ) : (
              <>
                <div
                  className={`img-tools-canvas-wrap${tool === 'pad' ? ' pad-preview' : ''}`}
                  style={{ background: tool === 'pad' ? padBg : undefined }}
                  onMouseDown={tool === 'crop' ? beginDrag('new') : undefined}
                >
                  <img
                    ref={imgRef}
                    src={active.url}
                    alt={active.name}
                    style={previewStyle}
                    draggable={false}
                    onLoad={(e) => {
                      setImgNat({ w: e.target.naturalWidth, h: e.target.naturalHeight });
                    }}
                  />
                  {tool === 'crop' && cropBoxStyle() && (
                    <div
                      className="img-tools-crop-box"
                      style={cropBoxStyle()}
                      onMouseDown={beginDrag('move')}
                    >
                      <span className="img-tools-crop-size">
                        {Math.round(crop.w)}×{Math.round(crop.h)}
                      </span>
                      <span className="handle nw" onMouseDown={beginDrag('nw')} />
                      <span className="handle ne" onMouseDown={beginDrag('ne')} />
                      <span className="handle sw" onMouseDown={beginDrag('sw')} />
                      <span className="handle se" onMouseDown={beginDrag('se')} />
                    </div>
                  )}
                </div>
                {/* 悬浮快捷 */}
                <div className="img-tools-float" role="toolbar" aria-label="预览快捷操作">
                  <button type="button" title="左转 90°" onClick={() => nudgeRotate(-90)}>
                    <RotateLeftOutlined />
                  </button>
                  <button type="button" title="右转 90°" onClick={() => nudgeRotate(90)}>
                    <RotateRightOutlined />
                  </button>
                  <button
                    type="button"
                    title="水平翻转"
                    className={tool === 'flip' && flip === 'horizontal' ? 'on' : ''}
                    onClick={() => quickFlip('horizontal')}
                  >
                    <SwapOutlined />
                  </button>
                  <button
                    type="button"
                    title="裁剪"
                    className={tool === 'crop' ? 'on' : ''}
                    onClick={() => setTool('crop')}
                  >
                    <ScissorOutlined />
                  </button>
                  <button type="button" title="开始处理 (Enter)" onClick={() => runProcess('zip')}>
                    <PlayCircleOutlined />
                  </button>
                </div>
              </>
            )}
          </div>

          <div className="img-tools-thumbs">
            <Button size="small" type="dashed" icon={<PlusOutlined />} onClick={() => inputRef.current?.click()}>
              添加
            </Button>
            {items.map((it) => (
              <button
                key={it.key}
                type="button"
                className={`img-tools-thumb${active?.key === it.key ? ' active' : ''}`}
                onClick={() => setActiveKey(it.key)}
                title={it.name}
              >
                <img src={it.url} alt="" />
                <span
                  className="rm"
                  role="button"
                  aria-label="移除"
                  onClick={(e) => {
                    e.stopPropagation();
                    removeItem(it.key);
                  }}
                >
                  ×
                </span>
                {it.status === 'ok' && <span className="badge ok">✓</span>}
                {it.status === 'fail' && <span className="badge fail">✗</span>}
              </button>
            ))}
          </div>
        </section>

        {/* 右：参数 */}
        <aside className="img-tools-params">
          {renderParams()}

          {lastResult && (
            <div className="img-tools-done">
              <span>
                完成 {lastResult.count} 个
                {lastResult.failed ? ` · 失败 ${lastResult.failed}` : ''}
              </span>
              <Button size="small" type="link" onClick={resetStatuses}>
                继续下一批
              </Button>
            </div>
          )}

          <div className="img-tools-status">
            <div className="img-tools-status-head">
              <span>状态</span>
              <span>
                {okCount > 0 && <Text type="success">{okCount} 成功 </Text>}
                {failCount > 0 && <Text type="danger">{failCount} 失败</Text>}
                {!okCount && !failCount && <Text type="secondary">待处理</Text>}
              </span>
            </div>
            <div className="img-tools-hint">
              Enter 开始处理 · 在预览上可快捷旋转/翻转/裁剪
            </div>
          </div>
        </aside>
      </div>

      {/* 底栏 */}
      <footer className="img-tools-bottom">
        <span className="meta">
          当前工具 <b>{toolMeta?.label}</b>
        </span>
        <span className="meta">
          <b>{items.length}</b> 张
          {okCount > 0 ? ` · ${okCount} 成功` : ''}
          {failCount > 0 ? ` · ${failCount} 失败` : ''}
        </span>
        <div className="spacer" />
        <div className="img-tools-folder">
          <Input
            size="small"
            placeholder={dataDir ? `${dataDir}/images` : '默认数据目录/images'}
            value={targetDir}
            onChange={(e) => setTargetDir(e.target.value)}
            style={{ width: 200 }}
            title={dataDir ? `数据目录：${dataDir}` : '默认保存到软件数据目录'}
          />
          <Button size="small" icon={<FolderOpenOutlined />} onClick={pickFolder} title="选择文件夹（留空则存数据目录）" />
        </div>
        <Button
          size="small"
          icon={<DownloadOutlined />}
          loading={busy}
          disabled={!items.length}
          onClick={() => runProcess('folder')}
        >
          另存
        </Button>
        <Button
          type="primary"
          icon={busy ? <StopOutlined /> : <PlayCircleOutlined />}
          loading={busy}
          disabled={!items.length}
          onClick={() => runProcess('zip')}
        >
          开始处理
        </Button>
      </footer>
    </div>
  );
}
