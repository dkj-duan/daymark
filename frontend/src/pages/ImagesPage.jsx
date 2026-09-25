import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Button, Checkbox, Input, Slider, Space,
  Typography,
} from 'antd';
import {
  ClearOutlined, ColumnHeightOutlined, CompressOutlined, DeleteOutlined,
  DragOutlined, FolderOpenOutlined, FormatPainterOutlined, PictureOutlined,
  PlayCircleOutlined, RotateLeftOutlined, RotateRightOutlined, ScissorOutlined,
  SwapOutlined, ThunderboltOutlined, FileImageOutlined, FilePdfOutlined,
  GiftOutlined, PlusOutlined, StopOutlined, CheckOutlined, HighlightOutlined,
  UndoOutlined, EditOutlined, UserOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import '../styles/images.css';

const { Text } = Typography;
const MAX_FILES = 50;
const ACCEPT = '.png,.jpg,.jpeg,.webp,.gif,image/png,image/jpeg,image/webp,image/gif';

// 抠图预览：后端灰度 alpha 掩膜（白=人物）→ 半透明蓝色叠加层。
// 浏览器 mask-image 认 alpha 通道不认灰度，必须在 canvas 里逐像素转成 RGBA。
const tintAlphaPng = (b64) => new Promise((resolve, reject) => {
  const im = new Image();
  im.onload = () => {
    try {
      const cv = document.createElement('canvas');
      cv.width = im.naturalWidth;
      cv.height = im.naturalHeight;
      const ctx = cv.getContext('2d');
      ctx.drawImage(im, 0, 0);
      const d = ctx.getImageData(0, 0, cv.width, cv.height);
      const px = d.data;
      for (let i = 0; i < px.length; i += 4) {
        const g = px[i]; // 灰度图 RGB 相等，取 R 作掩膜强度
        px[i] = 37; px[i + 1] = 99; px[i + 2] = 235;
        px[i + 3] = Math.round((g / 255) * 140); // 峰值约 55% 不透明
      }
      ctx.putImageData(d, 0, 0);
      resolve(cv.toDataURL('image/png'));
    } catch (err) {
      reject(err);
    }
  };
  im.onerror = () => reject(new Error('掩膜加载失败'));
  im.src = `data:image/png;base64,${b64}`;
});

const TOOL_GROUPS = [
  {
    title: 'AI 增强',
    items: [
      { key: 'nowm', label: 'AI 去水印', icon: <HighlightOutlined /> },
      { key: 'object', label: '物体消除', icon: <EditOutlined /> },
      { key: 'restore', label: '旧照修复', icon: <FileImageOutlined /> },
      { key: 'cutout', label: '人像抠图', icon: <UserOutlined /> },
    ],
  },
  {
    title: '编辑',
    items: [
      { key: 'compress', label: '图片压缩', icon: <CompressOutlined /> },
      { key: 'format', label: '格式转换', icon: <FormatPainterOutlined /> },
      { key: 'resize', label: '修改尺寸', icon: <ColumnHeightOutlined /> }, // 等比缩放像素
      { key: 'transform', label: '变换', icon: <ScissorOutlined /> },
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
/* AI 工具：处理与保存分离（先预览，用户点「保存」才落盘） */
const AI_TOOLS = ['nowm', 'object', 'restore', 'cutout'];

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
const COLOR_SWATCHES = [
  '#ffffff', '#f5f5f5', '#e0e0e0', '#9e9e9e', '#424242', '#000000',
  '#ffeb3b', '#ff9800', '#f44336', '#e91e63', '#9c27b0', '#3f51b5',
  '#2196f3', '#00bcd4', '#4caf50', '#8bc34a', '#795548', '#607d8b',
];

function ColorField({ label, value, onChange }) {
  return (
    <div className="img-color-field">
      <div className="img-color-label">
        <span>{label}</span>
        <i className="cur" style={{ background: value }} title={value} />
      </div>
      <div className="img-color-swatches" role="radiogroup" aria-label={label}>
        {COLOR_SWATCHES.map((c) => (
          <button
            key={c}
            type="button"
            role="radio"
            aria-checked={(value || '').toLowerCase() === c}
            className={`img-swatch${(value || '').toLowerCase() === c ? ' on' : ''}`}
            style={{ background: c }}
            onClick={() => onChange(c)}
            title={c}
          />
        ))}
        <label className="img-swatch custom" style={{ background: value || '#ccc' }} title="自定义颜色">
          <input
            type="color"
            value={value || '#ffffff'}
            onChange={(e) => onChange(e.target.value)}
            aria-label="自定义颜色"
          />
        </label>
      </div>
    </div>
  );
}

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
    { label: '均匀 40', apply: { padT: 40, padB: 40, padL: 40, padR: 40 } },
    { label: '均匀 80', apply: { padT: 80, padB: 80, padL: 80, padR: 80 } },
    { label: '上下 60 左右 20', apply: { padT: 60, padB: 60, padL: 20, padR: 20 } },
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
  const layerRef = useRef(null);
  const stageRef = useRef(null);
  const [stageBox, setStageBox] = useState({ w: 0, h: 0 });
  const [mergeNats, setMergeNats] = useState({});
  const [roundScale, setRoundScale] = useState(1);

  const [tool, setTool] = useState('compress');
  const [items, setItems] = useState([]);
  const [activeKey, setActiveKey] = useState(null);
  const [busy, setBusy] = useState(false);
  const [busyLabel, setBusyLabel] = useState('处理中');
  const [dragOver, setDragOver] = useState(false);
  const [targetDir, setTargetDir] = useState('');
  const [dataDir, setDataDir] = useState('');
  const [lastResult, setLastResult] = useState(null); // { count, path?, failed }
  // 去水印：框选区域（原图像素）、算法/半径、OpenCV 可用性
  const [nowmAreas, setNowmAreas] = useState([]); // [{x,y,w,h}]
  const [nowmAlgo, setNowmAlgo] = useState('lama');
  const [nowmRadius, setNowmRadius] = useState(4);
  const [nowmDrag, setNowmDrag] = useState(null); // 拖拽中的矩形（原图像素）
  const nowmDragRef = useRef(null);
  const [cvReady, setCvReady] = useState(null);
  const [cvShiftmap, setCvShiftmap] = useState(false);
  const [cvLama, setCvLama] = useState(false);
  const [cvCutout, setCvCutout] = useState(false);
  // 抠图预览：自动识别掩膜的着色叠加层与识别状态
  const [cutoutAlpha, setCutoutAlpha] = useState('');
  const [cutoutAlphaState, setCutoutAlphaState] = useState('idle'); // idle|loading|ok|fail
  const [savingResults, setSavingResults] = useState(false);
  // 旧照修复：损伤灵敏度；AI 处理后与原图滑动对比
  const [restoreSens, setRestoreSens] = useState(28);
  const [aiCompareMap, setAiCompareMap] = useState([]); // [{key, originalUrl}]
  const [compareOn, setCompareOn] = useState(true);
  const [aiComparePos, setAiComparePos] = useState(50);
  // AI 消除：画笔笔画（原图像素坐标），掩膜画布即涂即显
  const [eraseStrokes, setEraseStrokes] = useState([]); // {points, erase, size}
  const [eraseSize, setEraseSize] = useState(40);
  const [eraseErase, setEraseErase] = useState(false); // 橡皮模式
  const eraseDrawRef = useRef(null);
  const eraseCanvasRef = useRef(null);
  const brushCircleRef = useRef(null);
  const [installingCv, setInstallingCv] = useState(false);
  const hasPicker = typeof window !== 'undefined' && !!window.pywebview?.api?.pick_folder;

  // 默认保存到应用数据目录；优先恢复记忆的输出目录
  const runCurrent = () => {
    if (AI_TOOLS.includes(tool)) return runAi(tool);
    return runProcess('folder');
  };

  useEffect(() => {
    const remembered = (() => {
      try { return localStorage.getItem('vigil_images_outdir') || ''; } catch { return ''; }
    })();
    if (remembered) setTargetDir(remembered);
    api('GET', '/api/settings')
      .then((d) => {
        const saved = d?.images?.output_dir;
        if (saved && !remembered) setTargetDir(saved);
        if (d?.data_dir || true) {
          return api('GET', '/api/data-dir');
        }
        return null;
      })
      .then((dd) => {
        const base = dd?.data_dir || '';
        if (base) {
          setDataDir(base);
          setTargetDir((prev) => prev || `${base}/images`);
        }
      })
      .catch(() => { /* 稍后手动填 */ });
  }, []);

  // 记忆保存目录（localStorage + 服务端 settings）
  useEffect(() => {
    const dir = (targetDir || '').trim();
    if (!dir) return undefined;
    try { localStorage.setItem('vigil_images_outdir', dir); } catch { /* ignore */ }
    const t = setTimeout(() => {
      api('POST', '/api/settings', { images: { output_dir: dir } }).catch(() => { /* ignore */ });
    }, 400);
    return () => clearTimeout(t);
  }, [targetDir]);

  // params
  const [quality, setQuality] = useState(80);
  const [format, setFormat] = useState('keep');
  const [stripExif, setStripExif] = useState(true);
  const [resizeMode, setResizeMode] = useState('longest');
  const [resizeValue, setResizeValue] = useState(1920);
  const [noUpscale, setNoUpscale] = useState(true);
  const [wmText, setWmText] = useState('');
  const [wmPos, setWmPos] = useState('bottom-right'); // 回落预设
  // 拖拽定位：相对原图的百分比（左上角）
  const [wmX, setWmX] = useState(62);
  const [wmY, setWmY] = useState(72);
  const [wmOpacity, setWmOpacity] = useState(45);
  const [wmFontSize, setWmFontSize] = useState(32);
  const [wmImage, setWmImage] = useState(null);
  const [wmImgNat, setWmImgNat] = useState({ w: 0, h: 0 });
  // 相对水印原图分辨率：100% = 原图原始像素
  const [wmScale, setWmScale] = useState(100);
  const [crop, setCrop] = useState({ x: 0, y: 0, w: 0, h: 0 });
  const [cropRatio, setCropRatio] = useState('free');
  const [imgNat, setImgNat] = useState({ w: 0, h: 0 });
  const [rotate, setRotate] = useState(0);
  const [flip, setFlip] = useState(null);
  const [radius, setRadius] = useState(16);
  // 四边外边距（px），原图不缩放
  const [padT, setPadT] = useState(40);
  const [padB, setPadB] = useState(40);
  const [padL, setPadL] = useState(40);
  const [padR, setPadR] = useState(40);
  const [padBg, setPadBg] = useState('#ffffff');
  const padW = (imgNat?.w || 0) + padL + padR;
  const padH = (imgNat?.h || 0) + padT + padB;
  const [mergeDir, setMergeDir] = useState('vertical');
  const [mergeGap, setMergeGap] = useState(8);
  const [mergeBg, setMergeBg] = useState('#ffffff');
  const [mergeDelay, setMergeDelay] = useState(120);

  const active = useMemo(() => items.find((x) => x.key === activeKey) || items[0] || null, [items, activeKey]);
  const isMerge = tool.startsWith('merge_');
  const isBrushTool = tool === 'object' || tool === 'cutout'; // 共用画笔涂抹机制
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
    if (a.padT != null) setPadT(a.padT);
    if (a.padB != null) setPadB(a.padB);
    if (a.padL != null) setPadL(a.padL);
    if (a.padR != null) setPadR(a.padR);
    if (a.mergeDir) setMergeDir(a.mergeDir);
    message.success(`已应用预设：${p.label}`);
  };

  const setWMFontSizeSafe = (v) => setWmFontSize(Number(v) || 32);

  /* ---------- AI 增强 ---------- */
  // 切到 AI 工具时探测引擎（OpenCV + LaMa）；选区/换图时清掉不适用的框选
  useEffect(() => {
    if (!AI_TOOLS.includes(tool)) return undefined;
    let alive = true;
    api('GET', '/api/images/cv').then((d) => {
      if (!alive) return;
      setCvReady(!!d?.available);
      setCvShiftmap(!!d?.shiftmap);
      setCvLama(!!d?.lama);
      setCvCutout(!!d?.cutout);
      if (!d?.lama) setNowmAlgo((a) => (a === 'lama' ? (d?.shiftmap ? 'shiftmap' : 'telea') : a));
    }).catch(() => { if (alive) setCvReady(false); });
    return () => { alive = false; };
  }, [tool]);

  useEffect(() => {
    setNowmAreas([]); setNowmDrag(null); setEraseStrokes([]);
    setEraseErase(false); // 橡皮模式不带进下一个工具（抠图笔画纯增量）
    setCutoutAlpha('');
    setCutoutAlphaState('idle');
  }, [activeKey, tool]);

  // 抠图：进入工具或换图后自动跑一次人像分割，蓝色叠加显示识别区域。
  // 结果图（cutout- 前缀 key）不再二次识别。
  useEffect(() => {
    if (tool !== 'cutout' || !active?.data || !cvCutout || busy
        || String(activeKey || '').startsWith('cutout-')) {
      return undefined;
    }
    let alive = true;
    setCutoutAlphaState('loading');
    const t = setTimeout(() => {
      api('POST', '/api/images/cutout-preview', {
        files: [{ name: active.name, data: active.data }],
      }).then(async (d) => {
        if (!alive) return;
        const url = d?.alpha_png
          ? await tintAlphaPng(d.alpha_png).catch(() => '') : '';
        if (!alive) return;
        setCutoutAlpha(url);
        setCutoutAlphaState(url ? 'ok' : 'fail');
      }).catch(() => {
        if (alive) setCutoutAlphaState('fail');
      });
    }, 150);
    return () => { alive = false; clearTimeout(t); };
  }, [tool, activeKey, active?.data, active?.name, cvCutout]); // eslint-disable-line react-hooks/exhaustive-deps

  const installCv = async () => {
    setInstallingCv(true);
    try {
      const d = await api('POST', '/api/images/cv/install', {});
      if (d.ok) {
        message.success(d.message || '去水印引擎安装成功');
        setCvReady(true);
        setCvShiftmap(true);
        if (!cvLama) setNowmAlgo('shiftmap');
      } else {
        message.error(d.message || '安装失败');
      }
    } catch (e) {
      message.error(e.message);
    } finally {
      setInstallingCv(false);
    }
  };

  // 在预览图上拖拽框选（原图像素坐标，与裁剪的 stagePoint 同一套换算）
  const beginNowmDrag = (e) => {
    if (tool !== 'nowm' || !imgNat.w) return;
    e.stopPropagation();
    e.preventDefault();
    const p = stagePoint(e);
    if (!p) return;
    nowmDragRef.current = { startX: p.x, startY: p.y };
    setNowmDrag({ x: p.x, y: p.y, w: 1, h: 1 });
    const onMove = (ev) => {
      const q = stagePoint(ev);
      if (!q || !nowmDragRef.current) return;
      const { startX, startY } = nowmDragRef.current;
      setNowmDrag({
        x: Math.min(startX, q.x),
        y: Math.min(startY, q.y),
        w: Math.abs(q.x - startX),
        h: Math.abs(q.y - startY),
      });
    };
    const onUp = () => {
      nowmDragRef.current = null;
      setNowmDrag((cur) => {
        if (cur && cur.w >= 4 && cur.h >= 4) {
          setNowmAreas((prev) => [...prev, cur]);
        }
        return null;
      });
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  };

  const AI_LABELS = { nowm: '去水印中…', object: '消除中…', restore: '修复中…', cutout: '抠图中…' };

  /* AI 工具统一入口：处理与保存分离——结果先在页面预览（未保存状态），
     用户点「保存」调 /api/images/save-results 才写入目录 */
  const runAi = async (kind) => {
    if (!items.length) { message.warning('请先添加图片'); return; }
    if (!cvReady) { message.warning('AI 引擎未就绪，请先安装'); return; }
    const isNowm = kind === 'nowm';
    const isAuto = kind === 'restore';
    const isCutout = kind === 'cutout';
    if (isNowm && !nowmAreas.length) {
      message.warning('请先在预览图上拖拽框选水印区域');
      return;
    }
    if (!isNowm && !isAuto && !isCutout && !eraseStrokes.length) {
      message.warning('请先在预览图上涂抹要处理的区域');
      return;
    }
    if (isCutout && !cvCutout) {
      message.warning('人像分割模型未就绪（完整安装包自带模型）');
      return;
    }
    const preItems = items;
    const options = isAuto
      ? { algo: nowmAlgo, auto: true, sensitivity: restoreSens }
      : { algo: nowmAlgo, radius: nowmRadius, tighten: isNowm,
          areas: isNowm ? nowmAreas : [{ type: 'stroke', png: exportEraseMaskPng() }] };
    // 抠图：笔画为"追加保留区"（原图像素点数组），与 AI 识别区域取并集
    const cutoutOptions = {
      strokes: eraseStrokes
        .filter((s) => !s.erase && s.points?.length)
        .map((s) => ({ points: s.points, size: s.size })),
    };
    setBusy(true);
    setBusyLabel(AI_LABELS[kind] || 'AI 处理中…');
    try {
      const endpoint = isCutout ? '/api/images/cutout' : '/api/images/remove-watermark';
      const d = await api('POST', endpoint, {
        files: items.map((it) => ({ name: it.name, data: it.data })),
        options: isCutout ? cutoutOptions : options,
      });
      const results = (d.results || []).map((r, i) => ({
        key: `${kind}-${Date.now()}-${i}`,
        name: r.name,
        data: r.data,
        url: `data:image/png;base64,${r.data}`,
        status: 'ok', error: '',
      }));
      setItems(results);
      setActiveKey(results[0]?.key || null);
      setNowmAreas([]);
      setEraseStrokes([]);
      setCutoutAlpha('');
      setCutoutAlphaState('idle');
      // 结果与原图按序配对，供滑动对比
      setAiCompareMap(results.map((r, i) => ({
        key: r.key, originalUrl: preItems[i]?.url || '',
      })));
      setCompareOn(true);
      setLastResult({ count: d.count, path: null,
                      failed: d.failed?.length || 0, saved: false });
      if (d.failed?.length) {
        message.warning(`${d.count} 张已处理，${d.failed.length} 张失败：${d.failed[0].error}`);
      } else {
        message.success(`已处理 ${d.count} 张，请在下方点「保存」写入目录`);
      }
    } catch (e) {
      message.error(e.message);
    } finally {
      setBusy(false);
      setBusyLabel('');
    }
  };

  const saveAiResults = async () => {
    if (!items.length) { message.warning('没有可保存的结果'); return; }
    setSavingResults(true);
    try {
      const d = await api('POST', '/api/images/save-results', {
        files: items.map((it) => ({ name: it.name, data: it.data })),
        target_dir: (targetDir || '').trim(),
      });
      setLastResult((prev) => (prev ? { ...prev, path: d.path, saved: true }
                                  : { count: d.count, path: d.path, failed: 0 }));
      message.success(`已保存 ${d.count} 张 → ${d.path}`);
      if (window.pywebview?.api?.open_path) {
        try { window.pywebview.api.open_path(d.path); } catch { /* ignore */ }
      }
    } catch (e) {
      message.error(e.message);
    } finally {
      setSavingResults(false);
    }
  };

  /* ---------- AI 消除 / 抠图补充：画笔涂抹掩膜 → LaMa 重建 / U²-Net 并集 ---------- */
  // 掩膜画布（原图分辨率）上的通用笔画重放：display=半透明红（消除）/绿（抠图保留），
  // mask=黑白（仅消除工具用）
  const replayStrokes = (ctx, strokes, mode) => {
    const paint = mode === 'mask' ? '#ffffff'
      : (tool === 'cutout' ? 'rgba(82,196,26,0.55)' : 'rgba(255,59,48,0.55)');
    const erase = mode === 'mask' ? '#000000' : null;
    ctx.clearRect(0, 0, ctx.canvas.width, ctx.canvas.height);
    if (mode === 'mask') {
      ctx.fillStyle = '#000000';
      ctx.fillRect(0, 0, ctx.canvas.width, ctx.canvas.height);
    }
    for (const s of strokes) {
      if (!s.points.length) continue;
      ctx.globalCompositeOperation = 'source-over';
      if (mode === 'display' && s.erase) {
        ctx.globalCompositeOperation = 'destination-out';
        ctx.strokeStyle = 'rgba(0,0,0,1)';
      } else {
        ctx.strokeStyle = s.erase ? erase : paint;
      }
      ctx.lineWidth = s.size;
      ctx.lineCap = 'round';
      ctx.lineJoin = 'round';
      ctx.beginPath();
      ctx.moveTo(s.points[0][0], s.points[0][1]);
      for (let i = 1; i < s.points.length; i += 1) {
        ctx.lineTo(s.points[i][0], s.points[i][1]);
      }
      if (s.points.length === 1) {
        // 单点点击也要留下圆点
        ctx.arc(s.points[0][0], s.points[0][1], s.size / 2, 0, Math.PI * 2);
        ctx.fillStyle = ctx.strokeStyle;
        ctx.fill();
      } else {
        ctx.stroke();
      }
    }
    ctx.globalCompositeOperation = 'source-over';
  };

  const redrawEraseDisplay = (strokes) => {
    const cv = eraseCanvasRef.current;
    if (!cv) return;
    const ctx = cv.getContext('2d');
    replayStrokes(ctx, strokes, 'display');
  };

  // 掩膜导出：白=消除区，黑=保留（原图分辨率 PNG base64）
  const exportEraseMaskPng = () => {
    const cv = eraseCanvasRef.current;
    if (!cv) return '';
    const off = document.createElement('canvas');
    off.width = cv.width;
    off.height = cv.height;
    const ctx = off.getContext('2d');
    replayStrokes(ctx, [...eraseStrokes, ...(eraseDrawRef.current
      ? [eraseDrawRef.current] : [])], 'mask');
    return off.toDataURL('image/png').split(',')[1] || '';
  };

  const erasePos = (e) => {
    const cv = eraseCanvasRef.current;
    if (!cv) return null;
    const r = cv.getBoundingClientRect();
    if (!r.width || !r.height) return null;
    const k = cv.width / r.width; // 显示 → 原图像素
    return [
      Math.round((e.clientX - r.left) * k),
      Math.round((e.clientY - r.top) * k),
    ];
  };

  const beginErasePaint = (e) => {
    if (!isBrushTool || busy || !imgNat.w) return;
    e.preventDefault();
    const p = erasePos(e);
    if (!p) return;
    try { e.currentTarget.setPointerCapture(e.pointerId); } catch { /* ignore */ }
    eraseDrawRef.current = { points: [p], erase: eraseErase, size: eraseSize };
    redrawEraseDisplay([...eraseStrokes, eraseDrawRef.current]);
  };

  const moveBrushCircle = (e) => {
    const cv = eraseCanvasRef.current;
    const circle = brushCircleRef.current;
    if (!cv || !circle) return;
    const r = cv.getBoundingClientRect();
    if (!r.width) return;
    circle.style.left = `${e.clientX - r.left}px`;
    circle.style.top = `${e.clientY - r.top}px`;
    circle.style.display = busy ? 'none' : 'block';
  };

  const moveErasePaint = (e) => {
    moveBrushCircle(e);
    const s = eraseDrawRef.current;
    if (!s) return;
    const p = erasePos(e);
    if (!p) return;
    s.points.push(p);
    redrawEraseDisplay([...eraseStrokes, s]);
  };

  const endErasePaint = () => {
    const s = eraseDrawRef.current;
    if (!s) return;
    eraseDrawRef.current = null;
    setEraseStrokes((prev) => [...prev, s]);
    if (brushCircleRef.current) brushCircleRef.current.style.display = 'none';
  };

  useEffect(() => {
    if (!isMerge) return undefined;
    let cancelled = false;
    const next = {};
    let pending = items.length;
    if (!pending) {
      setMergeNats({});
      return undefined;
    }
    items.forEach((it) => {
      const im = new Image();
      im.onload = () => {
        if (cancelled) return;
        next[it.key] = { w: im.naturalWidth, h: im.naturalHeight };
        pending -= 1;
        if (pending <= 0) setMergeNats({ ...next });
      };
      im.onerror = () => {
        if (cancelled) return;
        pending -= 1;
        if (pending <= 0) setMergeNats({ ...next });
      };
      im.src = it.url;
    });
    return () => { cancelled = true; };
  }, [isMerge, items]);

  const mergeLayout = useMemo(() => {
    if (!isMerge || !items.length) return null;
    const sizes = items.map((it) => mergeNats[it.key] || null);
    if (sizes.some((s) => !s || !s.w || !s.h)) return null;
    const isImageMerge = tool === 'merge_image';
    const dir = isImageMerge ? mergeDir : 'vertical';
    const gap = isImageMerge ? Math.max(0, Number(mergeGap) || 0) : 0;
    let canvasW;
    let canvasH;
    let cellPos;
    if (dir === 'horizontal') {
      const targetH = Math.max(...sizes.map((s) => s.h));
      const scaled = sizes.map((s) => ({
        w: Math.max(1, Math.round(s.w * targetH / s.h)),
        h: targetH,
      }));
      canvasW = scaled.reduce((s, x) => s + x.w, 0) + gap * (scaled.length - 1);
      canvasH = targetH;
      let x = 0;
      cellPos = scaled.map((s) => {
        const pos = { x, y: 0, w: s.w, h: s.h };
        x += s.w + gap;
        return pos;
      });
    } else if (tool === 'merge_gif') {
      const tw = Math.max(...sizes.map((s) => s.w));
      const th = Math.max(...sizes.map((s) => s.h));
      canvasW = tw;
      canvasH = th * sizes.length;
      cellPos = sizes.map((s, i) => ({
        x: Math.floor((tw - s.w) / 2),
        y: i * th + Math.floor((th - s.h) / 2),
        w: s.w,
        h: s.h,
        frameY: i * th,
        frameW: tw,
        frameH: th,
      }));
    } else {
      const targetW = Math.max(...sizes.map((s) => s.w));
      const scaled = sizes.map((s) => ({
        w: targetW,
        h: Math.max(1, Math.round(s.h * targetW / s.w)),
      }));
      canvasH = scaled.reduce((s, x) => s + x.h, 0) + gap * (scaled.length - 1);
      canvasW = targetW;
      let y = 0;
      cellPos = scaled.map((s) => {
        const pos = { x: 0, y, w: s.w, h: s.h };
        y += s.h + gap;
        return pos;
      });
    }
    const maxW = Math.max(120, (stageBox.w || 720) - 2);
    const maxH = Math.max(120, (stageBox.h || 520) - 2);
    const scale = Math.min(maxW / canvasW, maxH / canvasH, 1);
    return {
      dir,
      gap,
      isImageMerge,
      canvasW,
      canvasH,
      scale,
      bg: isImageMerge ? mergeBg : '#ffffff',
      cells: cellPos,
    };
  }, [isMerge, tool, items, mergeNats, mergeDir, mergeGap, mergeBg, stageBox]);

  useEffect(() => {
    const el = stageRef.current;
    if (!el) return undefined;
    const sync = () => {
      const cs = window.getComputedStyle(el);
      const padX = (parseFloat(cs.paddingLeft) || 0) + (parseFloat(cs.paddingRight) || 0);
      const padY = (parseFloat(cs.paddingTop) || 0) + (parseFloat(cs.paddingBottom) || 0);
      const w = Math.max(80, el.clientWidth - padX);
      const h = Math.max(80, el.clientHeight - padY);
      setStageBox((prev) => (
        Math.abs(prev.w - w) < 1 && Math.abs(prev.h - h) < 1 ? prev : { w, h }
      ));
    };
    sync();
    const ro = new ResizeObserver(sync);
    ro.observe(el);
    window.addEventListener('resize', sync);
    return () => {
      ro.disconnect();
      window.removeEventListener('resize', sync);
    };
  }, []);

  const isPartialCrop = () => {
    if (crop.w < 1 || crop.h < 1 || !imgNat.w) return false;
    return !(crop.x <= 0 && crop.y <= 0 && crop.w >= imgNat.w && crop.h >= imgNat.h);
  };

  const singleFit = useMemo(() => {
    if (!stageBox.w || !stageBox.h || !imgNat.w || !imgNat.h) {
      return { w: null, h: null };
    }
    const rot = ((Number(rotate) % 360) + 360) % 360;
    const swap = tool === 'transform' && (rot === 90 || rot === 270);
    const availW = swap ? stageBox.h : stageBox.w;
    const availH = swap ? stageBox.w : stageBox.h;
    const scale = Math.min(availW / imgNat.w, availH / imgNat.h);
    return {
      w: Math.max(1, Math.floor(imgNat.w * scale)),
      h: Math.max(1, Math.floor(imgNat.h * scale)),
    };
  }, [stageBox, imgNat, rotate, tool]);

  // 掩膜画布显示尺寸/笔画变化时重放（图切换、窗口缩放后 CSS 尺寸变了但
  // 画布分辨率不变，内容不丢，只需重绘对齐）。
  // 必须在 singleFit 声明之后：依赖数组每次渲染都会求值，放在它前面就是
  // TDZ 崩溃（"Cannot access before initialization" 实测教训）。
  useEffect(() => {
    if (!isBrushTool) return;
    redrawEraseDisplay([...eraseStrokes, ...(eraseDrawRef.current
      ? [eraseDrawRef.current] : [])]);
  }, [isBrushTool, eraseStrokes, singleFit.w, singleFit.h, imgNat.w]);

  useEffect(() => {
    const el = imgRef.current;
    if (!el || tool !== 'rounded') return undefined;
    const sync = () => {
      if (el.naturalWidth) setRoundScale(el.clientWidth / el.naturalWidth);
    };
    sync();
    const ro = new ResizeObserver(sync);
    ro.observe(el);
    window.addEventListener('resize', sync);
    return () => {
      ro.disconnect();
      window.removeEventListener('resize', sync);
    };
  }, [tool, active?.key, radius, imgNat.w]);

  const addFiles = useCallback(async (fileList) => {
    const next = [];
    for (const file of Array.from(fileList || [])) {
      if (items.length + next.length >= MAX_FILES) {
        message.warning(`单次最多 ${MAX_FILES} 张`);
        break;
      }
      if (!file.type && !/\.(png|jpe?g|webp|gif)$/i.test(file.name)) continue;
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
            x: Math.round((wmX / 100) * (imgNat.w || 1)),
            y: Math.round((wmY / 100) * (imgNat.h || 1)),
            opacity: Math.max(0.05, wmOpacity / 100),
            font_size: Number(wmFontSize) || 32,
          }
          : {},
        image: wmImage
          ? {
            data: wmImage.data,
            scale_self: wmScale / 100,
            position: wmPos,
            x: Math.round((wmX / 100) * (imgNat.w || 1)),
            y: Math.round((wmY / 100) * (imgNat.h || 1)),
            opacity: 0.85,
          }
          : {},
      };
      // 水印默认 PNG，避免 JPEG 底色影响白字可见性
      options.format = 'png';
    }
    if (tool === 'transform') {
      if (isPartialCrop()) {
        options.crop = {
          x: Math.round(crop.x),
          y: Math.round(crop.y),
          w: Math.round(crop.w),
          h: Math.round(crop.h),
        };
      }
      if (rotate) options.rotate = Number(rotate);
      if (flip) options.flip = flip;
    }
    if (tool === 'rounded') {
      options.rounded = { radius: Number(radius) || 0 };
      options.format = (format === 'webp') ? 'webp' : 'png';
    }
    if (tool === 'pad') {
      options.pad = {
        margins: {
          top: Number(padT) || 0,
          bottom: Number(padB) || 0,
          left: Number(padL) || 0,
          right: Number(padR) || 0,
        },
        background: padBg,
      };
      options.format = 'png';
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

  const runProcess = async (delivery = 'folder') => {
    if (!items.length) {
      message.warning('请先添加图片');
      return;
    }
    // 统一：处理成功即写入目标目录并打开文件夹（取消「另存」）
    const mode = delivery === 'zip' ? 'zip' : 'folder';
    setBusy(true);
    setBusyLabel(mode === 'folder' ? '保存中…' : '处理中…');
    setLastResult(null);
    setItems((prev) => prev.map((it) => ({ ...it, status: 'pending', error: '' })));
    try {
      const files = items.map((it) => ({ name: it.name, data: it.data }));
      const body = {
        files,
        options: buildOptions(),
        delivery: mode,
      };
      if (mode === 'folder') {
        const dir = (targetDir || '').trim();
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
          mode === 'folder'
            ? `${d.count} 个结果 → ${d.path}，${d.failed.length} 张失败`
            : `${d.count} 个结果，${d.failed.length} 张失败：${d.failed[0].error}`,
        );
      } else {
        message.success(mode === 'folder' ? `已保存到 ${d.path}` : `已处理 ${d.count} 个结果`);
      }
      if (mode === 'zip' && d.zip && d.filename) {
        downloadBlob(base64ToBlob(d.zip, 'application/zip'), d.filename);
      }
      // 成功后自动打开所在文件夹
      if (mode === 'folder' && d.path && window.pywebview?.api?.open_path) {
        try {
          window.pywebview.api.open_path(d.path);
        } catch { /* 用户可手动打开 */ }
      }
      setBusyLabel(mode === 'folder' ? '已保存' : '处理完成');
    } catch (e) {
      message.error(e.message);
      setBusyLabel('失败');
      setItems((prev) => prev.map((it) => ({ ...it, status: 'fail', error: e.message })));
    } finally {
      setTimeout(() => setBusy(false), 420);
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
      const url = URL.createObjectURL(file);
      setWmImage({ name: file.name, data, url });
      setWmScale(100); // 默认原分辨率
      // 读取水印原图分辨率
      const probe = new Image();
      probe.onload = () => setWmImgNat({ w: probe.naturalWidth, h: probe.naturalHeight });
      probe.src = url;
    } catch (e) {
      message.error(e.message);
    }
  };

  /* ---------- watermark drag / resize ---------- */
  const wmDrag = useRef(null);

  const beginWmDrag = (mode) => (e) => {
    e.preventDefault();
    e.stopPropagation();
    const layer = layerRef.current;
    if (!layer || !imgNat.w || !imgNat.h) return;
    const rect = layer.getBoundingClientRect();
    wmDrag.current = {
      mode,
      startX: e.clientX,
      startY: e.clientY,
      originX: wmX,
      originY: wmY,
      originScale: wmScale,
      originFont: wmFontSize,
      rectW: rect.width || 1,
      rectH: rect.height || 1,
    };
    const onMove = (ev) => {
      const d = wmDrag.current;
      if (!d) return;
      const dx = ((ev.clientX - d.startX) / d.rectW) * 100;
      const dy = ((ev.clientY - d.startY) / d.rectH) * 100;
      if (d.mode === 'move') {
        setWmX(Math.max(0, Math.min(96, d.originX + dx)));
        setWmY(Math.max(0, Math.min(96, d.originY + dy)));
      } else {
        const delta = (dx + dy) / 2;
        if (wmImage) {
          setWmScale(Math.max(10, Math.min(300, Math.round(d.originScale + delta))));
        } else {
          const pxPerPct = imgNat.w / 100;
          setWmFontSize(Math.max(8, Math.min(400, Math.round(d.originFont + delta * pxPerPct))));
        }
      }
    };
    const onUp = () => {
      wmDrag.current = null;
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  };

  const nudgeRotate = (delta) => {
    setRotate((r) => ((Number(r) + delta) % 360 + 360) % 360);
    if (tool !== 'transform') setTool('transform');
  };

  const quickFlip = (mode) => {
    setFlip((cur) => (cur === mode ? null : mode));
    if (tool !== 'transform') setTool('transform');
  };

  /* ---------- crop drag ---------- */
  const cropDrag = useRef(null);

  const stagePoint = (e) => {
    const layer = layerRef.current;
    if (!layer || !imgNat.w) return null;
    const rad = (Number(rotate) * Math.PI) / 180;
    const sx = flip === 'horizontal' || flip === 'both' ? -1 : 1;
    const sy = flip === 'vertical' || flip === 'both' ? -1 : 1;
    const cos = Math.cos(rad);
    const sin = Math.sin(rad);
    const ma = sx * cos;
    const mb = sy * sin;
    const mc = -sx * sin;
    const md = sy * cos;
    const det = ma * md - mb * mc;
    if (!det) return null;
    const rect = layer.getBoundingClientRect();
    const vx = e.clientX - (rect.left + rect.width / 2);
    const vy = e.clientY - (rect.top + rect.height / 2);
    const ix = (md * vx - mc * vy) / det;
    const iy = (-mb * vx + ma * vy) / det;
    const lw = layer.offsetWidth || 1;
    const lh = layer.offsetHeight || 1;
    const x = ((ix + lw / 2) / lw) * imgNat.w;
    const y = ((iy + lh / 2) / lh) * imgNat.h;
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
    if (tool !== 'transform' || !imgNat.w) return;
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
      if (e.key === 'Escape' && tool === 'transform') {
        resetCrop();
        return;
      }
      if (e.key === 'Enter' && !busy && items.length) {
        e.preventDefault();
        runCurrent();
        return;
      }
      if (tool !== 'transform' || !imgNat.w) return;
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
    if (tool !== 'transform') return '';
    let t = '';
    if (flip === 'horizontal') t += 'scaleX(-1) ';
    else if (flip === 'vertical') t += 'scaleY(-1) ';
    else if (flip === 'both') t += 'scale(-1, -1) ';
    if (rotate) t += `rotate(${rotate}deg)`;
    return t.trim();
  }, [tool, rotate, flip]);

  const previewStyle = {
    transform: previewTransform || 'none',
    transformOrigin: 'center center',
    transition: 'transform .2s ease',
    borderRadius: tool === 'rounded' && imgNat.w
      ? `${Math.min(radius, Math.floor(imgNat.w / 2), Math.floor(imgNat.h / 2)) * roundScale}px`
      : undefined,
  };

  const cropBoxStyle = () => {
    if (!imgNat.w || !active || tool !== 'transform' || crop.w < 1) return null;
    return {
      left: `${(crop.x / imgNat.w) * 100}%`,
      top: `${(crop.y / imgNat.h) * 100}%`,
      width: `${(crop.w / imgNat.w) * 100}%`,
      height: `${(crop.h / imgNat.h) * 100}%`,
    };
  };

  const formatBytes = (n) => {
    const b = Number(n) || 0;
    if (b >= 1024 * 1024 * 1024) return `${(b / (1024 ** 3)).toFixed(2)} GB`;
    if (b >= 1024 * 1024) return `${(b / (1024 * 1024)).toFixed(1)} MB`;
    if (b >= 1024) return `${(b / 1024).toFixed(0)} KB`;
    return `${b} B`;
  };

  const renderMetaBar = () => {
    if (!active || !imgNat.w) return null;
    const ext = (active.name || '').split('.').pop()?.toUpperCase() || '';
    const items = [`${imgNat.w}×${imgNat.h}`];
    if (active.size) items.push(formatBytes(active.size));
    if (ext && ext !== active.name.toUpperCase()) items.push(ext);
    if (rotate) items.push(`旋转 ${rotate}°`);
    return (
      <div className="img-meta-bar" title={active.name}>
        <span className="img-meta-name">{active.name}</span>
        {items.map((x) => (
          <span key={x} className="img-meta-chip">{x}</span>
        ))}
      </div>
    );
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

  // 当前激活结果对应的原图（AI 处理后可滑动对比）
  const aiCompareInfo = useMemo(() => {
    if (!active) return null;
    const hit = aiCompareMap.find((m) => m.key === active.key);
    return hit && hit.originalUrl ? { originalUrl: hit.originalUrl } : null;
  }, [active, aiCompareMap]);

  const compareActive = AI_TOOLS.includes(tool) && compareOn && !!aiCompareInfo && !busy;

  const renderBrushControls = ({ eraser = true } = {}) => (
    <>
      <div className="img-tools-field">
        <div className="img-tools-field-label"><span>画笔大小</span><b>{eraseSize}px</b></div>
        <Slider min={8} max={150} value={eraseSize}
          onChange={(v) => setEraseSize(Number(v))} />
      </div>
      <div className="img-tools-field">
        <div className="img-tools-field-label">
          <span>{tool === 'cutout' ? '补充笔画' : '掩膜笔画'}</span><b>{eraseStrokes.length} 笔</b>
        </div>
        <div className="img-tools-chip-row">
          {eraser && (
            <>
              <button type="button"
                className={`img-tools-chip${!eraseErase ? ' on' : ''}`}
                onClick={() => setEraseErase(false)}>涂抹</button>
              <button type="button"
                className={`img-tools-chip${eraseErase ? ' on' : ''}`}
                onClick={() => setEraseErase(true)}>橡皮擦</button>
            </>
          )}
          <button type="button" className="img-tools-chip" disabled={!eraseStrokes.length}
            onClick={() => setEraseStrokes((prev) => prev.slice(0, -1))}>
            <UndoOutlined /> 撤销
          </button>
          <button type="button" className="img-tools-chip" disabled={!eraseStrokes.length}
            onClick={() => setEraseStrokes([])}>
            <ClearOutlined /> 清除
          </button>
        </div>
      </div>
    </>
  );

  const renderEngineChips = () => (
    <div className="img-tools-field">
      <div className="img-tools-field-label"><span>修补算法</span></div>
      <div className="img-tools-chip-row">
        {cvLama && (
          <button type="button"
            className={`img-tools-chip${nowmAlgo === 'lama' ? ' on' : ''}`}
            onClick={() => setNowmAlgo('lama')}>AI 修补（最佳）</button>
        )}
        {cvShiftmap && (
          <button type="button"
            className={`img-tools-chip${nowmAlgo === 'shiftmap' ? ' on' : ''}`}
            onClick={() => setNowmAlgo('shiftmap')}>纹理修补</button>
        )}
        <button type="button"
          className={`img-tools-chip${nowmAlgo === 'telea' ? ' on' : ''}`}
          onClick={() => setNowmAlgo('telea')}>Telea（快）</button>
        <button type="button"
          className={`img-tools-chip${nowmAlgo === 'ns' ? ' on' : ''}`}
          onClick={() => setNowmAlgo('ns')}>Navier-Stokes</button>
      </div>
    </div>
  );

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
              <div className="img-tools-field-label"><span>数值</span><b>{resizeValue}{resizeMode === 'percent' ? '%' : 'px'}</b></div>
              <Slider
                min={1}
                max={resizeMode === 'percent' ? 200 : 4096}
                step={resizeMode === 'percent' ? 1 : 16}
                value={resizeValue}
                onChange={(v) => setResizeValue(v ?? 100)}
              />
            </div>
            <Checkbox checked={noUpscale} onChange={(e) => setNoUpscale(e.target.checked)}>不放大</Checkbox>
            <div className="img-tools-hint">按比例缩放整张图（改像素大小）；裁剪/旋转请用「变换」</div>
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
                <div className="img-tools-field-label">
                  <span>原图缩放</span>
                  <b>{wmScale}%</b>
                  {wmImgNat.w ? <i className="tag">{wmImgNat.w}×{wmImgNat.h}</i> : null}
                </div>
                <Slider min={10} max={300} value={wmScale} onChange={setWmScale} />
                <div className="img-tools-hint">100% = 水印文件原始分辨率；按自身像素缩放，不按主图比例</div>
              </div>
            )}
            <div className="img-tools-field">
              <div className="img-tools-field-label"><span>透明度</span><b>{wmOpacity}%</b></div>
              <Slider min={5} max={100} value={wmOpacity} onChange={setWmOpacity} />
            </div>
            {wmText.trim() && !wmImage && (
              <div className="img-tools-field">
                <div className="img-tools-field-label"><span>字号</span><b>{wmFontSize}px</b></div>
                <Slider min={8} max={200} value={wmFontSize} onChange={setWMFontSizeSafe} />
              </div>
            )}
            <div className="img-tools-hint">
              在预览上<b>拖动</b>水印改位置 · 拖右下角<b>缩放</b>大小
            </div>
          </>
        );
      case 'nowm':
        return (
          <>
            <h4>去水印</h4>
            <div className="img-tools-hint">
              在预览图上<b>拖拽框选</b>水印区域（可框多个），点「开始处理」用修补算法填掉水印。
              适合<b>小面积</b>水印；框选略大于水印笔画效果最佳。
            </div>
            {cvReady === false && (
              <div className="img-tools-hint" style={{
                padding: '8px 10px', borderRadius: 8,
                background: 'rgba(37,99,235,.08)', border: '1px dashed rgba(37,99,235,.4)',
              }}>
                去水印引擎（OpenCV，约 40MB）未安装。
                <Button size="small" type="primary" style={{ marginLeft: 8 }}
                  loading={installingCv} onClick={installCv}>
                  一键安装
                </Button>
              </div>
            )}
            {renderEngineChips()}
            <div className="img-tools-field">
              <div className="img-tools-field-label"><span>修补半径</span><b>{nowmRadius}px</b></div>
              <Slider min={2} max={20} value={nowmRadius} onChange={(v) => setNowmRadius(Number(v))} />
            </div>
            <div className="img-tools-field">
              <div className="img-tools-field-label">
                <span>已框选区域</span><b>{nowmAreas.length} 个</b>
              </div>
              <div className="img-tools-chip-row">
                <button type="button" className="img-tools-chip" disabled={!nowmAreas.length}
                  onClick={() => setNowmAreas((prev) => prev.slice(0, -1))}>
                  <UndoOutlined /> 撤销上一个
                </button>
                <button type="button" className="img-tools-chip" disabled={!nowmAreas.length}
                  onClick={() => setNowmAreas([])}>
                  <ClearOutlined /> 全部清除
                </button>
              </div>
            </div>
          </>
        );
      case 'cutout':
        return (
          <>
            <h4>人像抠图</h4>
            <div className="img-tools-hint">
              自动识别画面中的人物（<b>蓝色区域</b>），背景透明输出 PNG。
              AI 漏掉的部分用<b>画笔涂绿</b>追加；多涂了用「撤销 / 清除」重来。
              批量处理时逐张检测人物，笔画套用到所有同尺寸图片。
            </div>
            {cutoutAlphaState === 'loading' && (
              <div className="img-tools-hint">正在识别画面中的人物…</div>
            )}
            {cutoutAlphaState === 'fail' && (
              <div className="img-tools-hint">
                自动识别失败（人物不明显或模型未就绪），可直接用画笔涂抹要保留的区域。
              </div>
            )}
            {renderBrushControls({ eraser: false })}
          </>
        );
      case 'object':
        return (
          <>
            <h4>物体消除</h4>
            <div className="img-tools-hint">
              涂抹要消除的内容——<b>路人、杂物、电线、铁丝网、反光块、贴纸</b>——AI 重建背后的背景。
              批量处理时掩膜会套用到<b>所有同尺寸图片</b>的相同位置。
            </div>
            {renderEngineChips()}
            {renderBrushControls()}
          </>
        );
      case 'restore':
        return (
          <>
            <h4>旧照修复</h4>
            <div className="img-tools-hint">
              <b>无需涂抹</b>：自动检测照片上的划痕、折痕、污渍、霉点并 AI 重建，
              再对整张照片做 AI 去噪清晰化。批量处理时每张图各自检测损伤。
            </div>
            {renderEngineChips()}
            <div className="img-tools-field">
              <div className="img-tools-field-label">
                <span>损伤灵敏度</span><b>{restoreSens}</b>
              </div>
              <Slider min={12} max={50} value={restoreSens}
                onChange={(v) => setRestoreSens(Number(v))} />
              <div className="img-tools-hint">
                越高抓得越多（可能误修纹理），越低只修明显划痕；修过头就调低。
              </div>
            </div>
          </>
        );
      case 'transform':
        return (
          <>
            <div className="img-tools-field">
              <div className="img-tools-field-label">裁剪比例</div>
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
              <div className="img-tools-field-label">
                <span>区域（原图像素）</span>
                <b>{Math.round(crop.w)}×{Math.round(crop.h)}</b>
              </div>
              <div className="img-tools-hint">
                x={Math.round(crop.x)} y={Math.round(crop.y)}
                {imgNat.w ? ` · 源 ${imgNat.w}×${imgNat.h}` : ''} · 在预览上拖拽调整
              </div>
            </div>
            <Space.Compact style={{ width: '100%' }}>
              <Button size="small" style={{ width: '33%' }} icon={<RotateLeftOutlined />} onClick={() => nudgeRotate(-90)}>左转</Button>
              <Button size="small" style={{ width: '33%' }} icon={<RotateRightOutlined />} onClick={() => nudgeRotate(90)}>右转</Button>
              <Button
                size="small"
                style={{ width: '34%' }}
                onClick={() => { setRotate(0); setFlip(null); resetCrop(); }}
              >
                复位
              </Button>
            </Space.Compact>
            <div className="img-tools-field">
              <div className="img-tools-field-label"><span>角度</span><b>{rotate}°</b></div>
              <Slider min={0} max={359} value={rotate} onChange={setRotate} />
            </div>
            <div className="img-tools-field">
              <div className="img-tools-field-label">翻转</div>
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
                    onClick={() => setFlip((cur) => (cur === o.v ? null : o.v))}
                  >
                    {o.l}
                  </button>
                ))}
              </div>
            </div>
            <div className="img-tools-hint">
              裁剪/旋转/翻转（不改缩放）· 与「修改尺寸」分工不同 · Enter 处理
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
            <div className="img-tools-field">
              <div className="img-tools-field-label"><span>上边距</span><b>{padT}px</b></div>
              <Slider min={0} max={400} step={4} value={padT} onChange={(v) => setPadT(v ?? 0)} />
            </div>
            <div className="img-tools-field">
              <div className="img-tools-field-label"><span>下边距</span><b>{padB}px</b></div>
              <Slider min={0} max={400} step={4} value={padB} onChange={(v) => setPadB(v ?? 0)} />
            </div>
            <div className="img-tools-field">
              <div className="img-tools-field-label"><span>左边距</span><b>{padL}px</b></div>
              <Slider min={0} max={400} step={4} value={padL} onChange={(v) => setPadL(v ?? 0)} />
            </div>
            <div className="img-tools-field">
              <div className="img-tools-field-label"><span>右边距</span><b>{padR}px</b></div>
              <Slider min={0} max={400} step={4} value={padR} onChange={(v) => setPadR(v ?? 0)} />
            </div>
            <ColorField label="背景色" value={padBg} onChange={setPadBg} />
            <div className="img-tools-hint">
              原图不缩放 · 输出 {imgNat.w ? imgNat.w + padL + padR : '?'}×{imgNat.h ? imgNat.h + padT + padB : '?'}px · 四边直接补外边距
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
                <ColorField label="背景色" value={mergeBg} onChange={setMergeBg} />
              </>
            )}
            {tool === 'merge_gif' && (
              <div className="img-tools-field">
                <div className="img-tools-field-label"><span>帧间隔</span><b>{mergeDelay}ms</b></div>
                <Slider min={40} max={1000} step={10} value={mergeDelay} onChange={setMergeDelay} />
              </div>
            )}
            <div className="img-tools-hint">按列表顺序合并为 1 个输出；等比对齐到公共边（横拼等高、竖拼等宽）。</div>
          </>
        );
      default:
        return null;
    }
  };

  return (
    <div className="img-tools-screen">
      {busy && (
        <div className="img-busy-overlay" role="status" aria-live="polite">
          <div className="img-busy-card">
            <div className="img-busy-ring" aria-hidden="true">
              <i /><i /><i />
            </div>
            <div className="img-busy-label">{busyLabel}</div>
            <div className="img-busy-sub">
              {busyLabel.startsWith('保存') || busyLabel === '已保存'
                ? '正在写入目标目录…'
                : busyLabel === '处理完成'
                  ? '已完成'
                  : busyLabel === '失败'
                    ? '处理失败'
                    : '正在处理图片，请稍候…'}
            </div>
            <div className="img-busy-bar"><span /></div>
          </div>
        </div>
      )}
      <div className="img-tools-main">
        {/* 全屏预览 */}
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
          <div
            ref={stageRef}
            className={`img-tools-preview-stage${dragOver ? ' drag-over' : ''}`}
          >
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
            ) : isMerge && mergeLayout ? (
              <>
                <div
                  className="img-tools-merge-preview"
                  style={{
                    width: `${Math.round(mergeLayout.canvasW * mergeLayout.scale)}px`,
                    height: `${Math.round(mergeLayout.canvasH * mergeLayout.scale)}px`,
                    background: mergeLayout.bg,
                    padding: 0,
                    position: 'relative',
                    overflow: 'hidden',
                  }}
                >
                  {items.map((it, i) => {
                    const cell = mergeLayout.cells[i];
                    const nat = mergeNats[it.key];
                    if (!cell || !nat) return null;
                    return (
                      <React.Fragment key={it.key}>
                        {tool === 'merge_gif' && cell.frameH != null && (
                          <div
                            className="img-tools-merge-frame"
                            style={{
                              position: 'absolute',
                              left: 0,
                              top: `${cell.frameY * mergeLayout.scale}px`,
                              width: `${cell.frameW * mergeLayout.scale}px`,
                              height: `${cell.frameH * mergeLayout.scale}px`,
                              background: mergeLayout.bg,
                              boxSizing: 'border-box',
                              borderTop: i > 0 ? '1px solid var(--border)' : undefined,
                            }}
                          />
                        )}
                        <div
                          className="img-tools-merge-cell"
                          style={{
                            position: 'absolute',
                            left: `${cell.x * mergeLayout.scale}px`,
                            top: `${cell.y * mergeLayout.scale}px`,
                            width: `${cell.w * mergeLayout.scale}px`,
                            height: `${cell.h * mergeLayout.scale}px`,
                          }}
                        >
                          <img
                            src={it.url}
                            alt={it.name}
                            draggable={false}
                            style={{ width: '100%', height: '100%', display: 'block' }}
                          />
                          {tool !== 'merge_image' && (
                            <span className="img-tools-merge-badge">
                              {tool === 'merge_pdf' ? `页 ${i + 1}/${items.length}` : `帧 ${i + 1}/${items.length}`}
                            </span>
                          )}
                        </div>
                      </React.Fragment>
                    );
                  })}
                </div>
                <div className="img-tools-merge-note">
                  {mergeLayout.isImageMerge
                    ? `输出 ${mergeLayout.canvasW}×${mergeLayout.canvasH}px · ${items.length} 张`
                    : tool === 'merge_gif'
                      ? `每帧 ${mergeLayout.cells[0]?.frameW || 0}×${mergeLayout.cells[0]?.frameH || 0}px · ${items.length} 帧`
                      : `${items.length} 页 · 按序示意`}
                </div>
                <div className="img-tools-float" role="toolbar" aria-label="预览快捷操作">
                  <button type="button" title="开始处理 (Enter)" onClick={runCurrent}>
                    <PlayCircleOutlined />
                  </button>
                </div>
              </>
            ) : (
              <>
                {tool === 'pad' ? (
                  (() => {
                    // 显示比例：整画布（原图+四边距）缩到 stage
                    const outW = (imgNat.w || 0) + padL + padR;
                    const outH = (imgNat.h || 0) + padT + padB;
                    const availW = stageBox.w || 720;
                    const availH = stageBox.h || 520;
                    const s = outW && outH ? Math.min(availW / outW, availH / outH, 1) : 1;
                    return (
                      <div
                        className="img-tools-pad-frame"
                        style={{
                          width: outW ? `${Math.round(outW * s)}px` : undefined,
                          height: outH ? `${Math.round(outH * s)}px` : undefined,
                          maxWidth: '100%',
                          maxHeight: '100%',
                          background: padBg,
                          boxSizing: 'border-box',
                          padding: `${Math.round(padT * s)}px ${Math.round(padR * s)}px ${Math.round(padB * s)}px ${Math.round(padL * s)}px`,
                        }}
                      >
                        <img
                          ref={imgRef}
                          src={active.url}
                          alt={active.name}
                          draggable={false}
                          style={{ width: '100%', height: '100%', objectFit: 'fill', display: 'block' }}
                          onLoad={(e) => {
                            setImgNat({ w: e.target.naturalWidth, h: e.target.naturalHeight });
                          }}
                        />
                      </div>
                    );
                  })()
                ) : compareActive && aiCompareInfo ? (
                  <div className="img-ai-compare-wrap">
                    <input type="range" min={0} max={100} value={aiComparePos}
                      onChange={(e) => setAiComparePos(Number(e.target.value))} />
                    <div className="img-ai-compare"
                      style={{
                        width: singleFit.w ? `${singleFit.w}px` : undefined,
                        height: singleFit.h ? `${singleFit.h}px` : undefined,
                        maxWidth: '100%', maxHeight: '100%',
                      }}>
                      <img src={active.url} alt="处理结果" draggable={false} />
                      <img src={aiCompareInfo.originalUrl} alt="原图" draggable={false}
                        style={{
                          clipPath: `inset(0 ${100 - aiComparePos}% 0 0)`,
                        }} />
                      <div className="img-ai-divider" style={{ left: `${aiComparePos}%` }} />
                    </div>
                  </div>
                ) : (
                  <div
                    className="img-tools-canvas-wrap"
                    style={{
                      width: singleFit.w ? `${singleFit.w}px` : undefined,
                      height: singleFit.h ? `${singleFit.h}px` : undefined,
                      maxWidth: '100%',
                      maxHeight: '100%',
                    }}
                  >
                    <div
                      ref={layerRef}
                      className="img-tools-transform-layer"
                      style={{
                        ...(tool === 'transform' ? previewStyle : {}),
                        width: singleFit.w ? `${singleFit.w}px` : undefined,
                        height: singleFit.h ? `${singleFit.h}px` : undefined,
                      }}
                      onMouseDown={tool === 'transform' ? beginDrag('new')
                        : tool === 'nowm' ? beginNowmDrag : undefined}
                      style={{ position: 'relative', cursor: tool === 'nowm' ? 'crosshair' : undefined,
                        ...(tool === 'transform' ? previewStyle : {}),
                        width: singleFit.w ? `${singleFit.w}px` : undefined,
                        height: singleFit.h ? `${singleFit.h}px` : undefined,
                      }}
                    >
                      <img
                        ref={imgRef}
                        src={active.url}
                        alt={active.name}
                        draggable={false}
                        style={{
                          width: singleFit.w ? `${singleFit.w}px` : undefined,
                          height: singleFit.h ? `${singleFit.h}px` : undefined,
                          maxWidth: '100%',
                          maxHeight: '100%',
                          objectFit: 'contain',
                          ...(tool === 'rounded' ? { borderRadius: previewStyle.borderRadius } : {}),
                        }}
                        onLoad={(e) => {
                          const el = e.target;
                          setImgNat({ w: el.naturalWidth, h: el.naturalHeight });
                          if (el.naturalWidth) setRoundScale(el.clientWidth / el.naturalWidth);
                        }}
                      />
                      {tool === 'nowm' && imgNat.w > 0 && singleFit.w > 0 && (() => {
                        const k = singleFit.w / imgNat.w;
                        const box = (r, cls) => (
                          <div key={cls === 'drag' ? 'drag' : `${r.x}-${r.y}-${r.w}-${r.h}`}
                            className={`img-nowm-box ${cls}`}
                            style={{
                              left: r.x * k, top: r.y * k,
                              width: Math.max(2, r.w * k), height: Math.max(2, r.h * k),
                            }} />
                        );
                        return (
                          <>
                            {nowmAreas.map((r) => box(r, ''))}
                            {nowmDrag && box(nowmDrag, 'drag')}
                          </>
                        );
                      })()}
                      {isBrushTool && imgNat.w > 0 && singleFit.w > 0 && (() => {
                        const k = singleFit.w / imgNat.w;   // 原图 px → 显示 px
                        return (
                          <>
                            {tool === 'cutout' && cutoutAlpha && (
                              <img
                                src={cutoutAlpha}
                                alt=""
                                draggable={false}
                                style={{
                                  position: 'absolute', left: 0, top: 0,
                                  width: `${singleFit.w}px`, height: `${singleFit.h}px`,
                                  pointerEvents: 'none',
                                }}
                              />
                            )}
                            <canvas
                              ref={eraseCanvasRef}
                              width={imgNat.w}
                              height={imgNat.h}
                              style={{
                                position: 'absolute', left: 0, top: 0,
                                width: `${singleFit.w}px`, height: `${singleFit.h}px`,
                                cursor: busy ? 'wait' : 'none',
                                touchAction: 'none',
                              }}
                              onPointerDown={beginErasePaint}
                              onPointerMove={moveErasePaint}
                              onPointerUp={endErasePaint}
                              onPointerLeave={endErasePaint}
                            />
                            <div ref={brushCircleRef} className="img-brush-circle"
                              style={{ width: Math.max(6, eraseSize * k),
                                       height: Math.max(6, eraseSize * k),
                                       display: 'none' }} />
                          </>
                        );
                      })()}
                      {tool === 'watermark' && (wmText.trim() || wmImage) && (
                        <div
                          className="img-wm-overlay"
                          style={{ left: `${wmX}%`, top: `${wmY}%` }}
                          onMouseDown={beginWmDrag('move')}
                          title="拖动移动"
                        >
                          {wmText.trim() && (
                            <span
                              className="wm-text"
                              style={{
                                opacity: Math.max(0.2, wmOpacity / 100),
                                fontSize: `${Math.max(12, Math.round(wmFontSize * ((singleFit.w || imgNat.w || 1) / Math.max(imgNat.w || 1, 1))))}px`,
                              }}
                            >
                              {wmText}
                            </span>
                          )}
                          {wmImage && (
                            <img
                              className="wm-img"
                              src={wmImage.url || (wmImage.data ? `data:image/png;base64,${wmImage.data}` : undefined)}
                              alt=""
                              style={
                                wmImgNat.w && imgNat.w && singleFit.w
                                  ? {
                                    width: `${Math.max(4, Math.round(wmImgNat.w * (wmScale / 100) * (singleFit.w / imgNat.w)))}px`,
                                    height: 'auto',
                                  }
                                  : { width: `${wmScale}%`, maxWidth: '80%' }
                              }
                            />
                          )}
                          <span
                            className="wm-resize"
                            onMouseDown={beginWmDrag('resize')}
                            title="拖动缩放"
                          />
                        </div>
                      )}
                      {tool === 'transform' && cropBoxStyle() && (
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
                  </div>
                )}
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
                    className={tool === 'transform' && flip === 'horizontal' ? 'on' : ''}
                    onClick={() => quickFlip('horizontal')}
                  >
                    <SwapOutlined />
                  </button>
                  <button
                    type="button"
                    title="变换"
                    className={tool === 'transform' ? 'on' : ''}
                    onClick={() => setTool('transform')}
                  >
                    <ScissorOutlined />
                  </button>
                  <button type="button" title="开始处理 (Enter)" onClick={runCurrent}>
                    <PlayCircleOutlined />
                  </button>
                </div>
              </>
            )}
            {renderMetaBar()}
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
                {it.status === 'ok' && (
                  <span className="badge ok" title="已完成" aria-label="已完成">
                    <CheckOutlined />
                  </span>
                )}
                {it.status === 'fail' && <span className="badge fail" title="失败">!</span>}
              </button>
            ))}
          </div>
        </section>

        {/* 底部参数坞 */}
        <aside className="img-tools-dock">
          <div className="img-tools-dock-top">
            <div className="title">
              <span className="ico"><PictureOutlined /></span>
              图片处理
            </div>
            <span className="count">{items.length}/{MAX_FILES}</span>
            <div className="spacer" />
            <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => inputRef.current?.click()}>
              添加
            </Button>
            <Button size="small" icon={<ClearOutlined />} disabled={!items.length} onClick={clearAll}>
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
          </div>
          <div className="img-tools-toolbar" role="tablist" aria-label="工具">
            {TOOL_GROUPS.map((g) => (
              <React.Fragment key={g.title}>
                {g.title === '合并' && <span className="tool-sep" />}
                <div className="tool-group-label">{g.title}</div>
                {g.items.map((tb) => (
                  <button
                    key={tb.key}
                    type="button"
                    role="tab"
                    aria-selected={tool === tb.key}
                    className={`img-tool-tab${tool === tb.key ? ' active' : ''}`}
                    onClick={() => setTool(tb.key)}
                    title={tb.label}
                  >
                    {tb.icon}
                    <span>{tb.label}</span>
                  </button>
                ))}
              </React.Fragment>
            ))}
          </div>
          <div className="img-tools-dock-head">
            <span className="dock-tool">{toolMeta?.label}</span>
            {activePreset.length > 0 && renderPresets()}
            <div className="spacer" />
            {lastResult && (
              <span className="dock-done">
                完成 {lastResult.count}
                {lastResult.failed ? ` · 失败 ${lastResult.failed}` : ''}
                {lastResult.saved === false && (
                  <>
                    <span className="dock-unsaved">未保存</span>
                    <Button size="small" type="primary" loading={savingResults}
                      onClick={saveAiResults}>保存</Button>
                  </>
                )}
                {aiCompareMap.length > 0 && (
                  <Button size="small" onClick={() => setCompareOn((v) => !v)}>
                    {compareOn ? '关闭对比' : '对比原图'}
                  </Button>
                )}
                <Button size="small" type="link" onClick={resetStatuses}>继续</Button>
              </span>
            )}
            <span className="dock-status">
              {okCount > 0 && <Text type="success">{okCount} 成功 </Text>}
              {failCount > 0 && <Text type="danger">{failCount} 失败</Text>}
              {!okCount && !failCount && <Text type="secondary">{items.length} 张待处理</Text>}
            </span>
          </div>
          <div className="img-tools-dock-body">{renderParams()}</div>
          <div className="img-tools-dock-foot">
            <div className="img-tools-folder">
              <Input
                size="small"
                placeholder={dataDir ? `${dataDir}/images` : '默认数据目录/images'}
                value={targetDir}
                onChange={(e) => setTargetDir(e.target.value)}
                style={{ width: '100%' }}
                title={dataDir ? `数据目录：${dataDir}` : '默认保存到软件数据目录'}
              />
              <Button size="small" icon={<FolderOpenOutlined />} onClick={pickFolder} title="选择文件夹（留空则存数据目录）" />
            </div>
            <div className="dock-actions">
              <Button
                type="primary"
                block
                icon={busy ? <StopOutlined /> : <PlayCircleOutlined />}
                loading={busy}
                disabled={!items.length}
                onClick={runCurrent}
              >
                开始处理
              </Button>
            </div>
            <div className="dock-hint">保存到上方目录 · 完成后自动打开文件夹</div>
          </div>
        </aside>
      </div>
    </div>
  );
}
