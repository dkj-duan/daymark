import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Button, Input, Typography,
} from 'antd';
import {
  ClearOutlined,
  FolderOpenOutlined, PictureOutlined,
  PlayCircleOutlined, RedoOutlined, RollbackOutlined,
  SaveOutlined, PlusOutlined, StopOutlined, CheckOutlined, UndoOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { revealSavedPath } from '../lib/downloads.js';
import { stripInParam } from '../features/files/fmShared.jsx';
import ImageCompare from '../components/ImageCompare.jsx';
import PageHead from '../components/PageHead.jsx';
import SegTabs from '../components/SegTabs.jsx';
import '../styles/images.css';
import {
  AI_LABELS, AI_TOOLS, ACCEPT, MAX_FILES, PRESETS, TOOLS, TOOL_GROUPS,
} from './images/constants.jsx';
import {
  base64ToBlob, downloadBlob, fileToBase64, tintAlphaPng,
} from './images/utils/fileUtils.js';
import {
  applyCorner, applyMove, applyPresetToCrop, constrainByRatio, getRatioValue,
} from './images/utils/cropUtils.js';
import { replayStrokes } from './images/utils/brushUtils.js';
import BusyOverlay from './images/components/BusyOverlay.jsx';
import MetaBar from './images/components/MetaBar.jsx';
import PresetsBar from './images/components/PresetsBar.jsx';
import ParamsPanel from './images/params/index.jsx';

const { Text } = Typography;

/**
 * 图片处理：顶栏预设 + 左工具 + 中大预览（悬浮快捷）+ 右参数 + 底操作
 */
export default function ImagesPage({ initialIn, initialIns }) {
  const { message } = AntApp.useApp();
  const inputRef = useRef(null);
  const imgRef = useRef(null);
  const layerRef = useRef(null);
  const stageRef = useRef(null);
  const [stageBox, setStageBox] = useState({ w: 0, h: 0 });
  const [mergeNats, setMergeNats] = useState({});
  const [roundScale, setRoundScale] = useState(1);

  const [tool, setTool] = useState('compress');
  const [items, setItems] = useState([]);
  const [activeKey, setActiveKey] = useState(null);
  /* 操作历史：图片列表 + 笔画/框选 + AI 结果，支持整体撤回/重做 */
  const histRef = useRef({ stack: [], idx: -1 });
  const [histTick, setHistTick] = useState(0); // 触发按钮可用态刷新
  const stateRef = useRef({});
  const [busy, setBusy] = useState(false);
  const [busyLabel, setBusyLabel] = useState('处理中');
  const [dragOver, setDragOver] = useState(false);
  const [targetDir, setTargetDir] = useState('');
  const [dataDir, setDataDir] = useState('');
  const [lastResult, setLastResult] = useState(null); // { count, path?, failed }
  // 拼豆效果
  const [perlerBeads, setPerlerBeads] = useState(58);
  const [perlerPalette, setPerlerPalette] = useState('48');
  const [perlerBoard, setPerlerBoard] = useState('cream');
  const [perlerBeadPx, setPerlerBeadPx] = useState(24);
  const [perlerChart, setPerlerChart] = useState(false);
  const [perlerDither, setPerlerDither] = useState(false);
  const [perlerSat, setPerlerSat] = useState(1.2);
  const [perlerMaxColors, setPerlerMaxColors] = useState(0);
  // 像素图
  const [pixelBlocks, setPixelBlocks] = useState(128);
  const [pixelColors, setPixelColors] = useState('32');
  const [pixelDither, setPixelDither] = useState(false);
  const [pixelGrid, setPixelGrid] = useState(false);
  const [pixelCell, setPixelCell] = useState(8);
  const [pixelSat, setPixelSat] = useState(1.15);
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
  const [cvColorize, setCvColorize] = useState(true);
  const [cvEnhance, setCvEnhance] = useState(true);
  const [cvFace, setCvFace] = useState(true);
  // 抠图预览：自动识别掩膜的着色叠加层与识别状态
  const [cutoutAlpha, setCutoutAlpha] = useState('');
  const [cutoutAlphaState, setCutoutAlphaState] = useState('idle'); // idle|loading|ok|fail
  // AI 蒙版打进笔画画布（同一层才能被橡皮挖穿）；URL 只作就绪信号
  const cutoutAlphaImgRef = useRef(null);
  const [savingResults, setSavingResults] = useState(false);
  // 旧照修复：损伤灵敏度；AI 处理后与原图滑动对比
  const [restoreSens, setRestoreSens] = useState(28);
  const [restoreMode, setRestoreMode] = useState('standard');
  const [restoreFace, setRestoreFace] = useState(true);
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

  /* 像素图：处理与保存分离（同拼豆流） */
  const runPixelate = async () => {
    if (!items.length) { message.warning('请先添加图片'); return; }
    setBusy(true);
    setBusyLabel('像素图生成中…');
    try {
      const d = await api('POST', '/api/images/pixelate', {
        files: items.map((it) => ({ name: it.name, data: it.data })),
        options: {
          blocks: pixelBlocks, colors: pixelColors, dither: pixelDither,
          grid: pixelGrid, cell: pixelCell, saturation: pixelSat,
        },
      });
      const results = (d.results || []).map((r, i) => {
        const prev = items[i] || items[0];
        return {
          key: `pixelate-${Date.now()}-${i}`,
          name: r.name,
          data: r.data,
          size: r.size || prev?.size || 0,
          url: `data:image/png;base64,${r.data}`,
          origName: prev?.origName || prev?.name || r.name,
          origData: prev?.origData || prev?.data || r.data,
          origUrl: prev?.origUrl || prev?.url || '',
          origSize: prev?.origSize || prev?.size || 0,
          status: 'ok', error: '',
        };
      });
      const nextRes = { count: results.length, path: null, failed: 0, saved: false, stepLabel: '像素图' };
      const nextCompare = results.map((r, i) => ({
        key: r.key, originalUrl: r.origUrl || items[i]?.url || '',
      }));
      setItems(results);
      setActiveKey(results[0]?.key || null);
      setAiCompareMap(nextCompare);
      setCompareOn(false);
      setLastResult(nextRes);
      commitHistory({
        items: results,
        activeKey: results[0]?.key || null,
        eraseStrokes: [],
        nowmAreas: [],
        aiCompareMap: nextCompare,
        compareOn: false,
        lastResult: nextRes,
        label: '像素图',
      });
      const m = d.results?.[0]?.meta;
      if (m?.bw) {
        message.success(`已应用像素图（${m.bw}×${m.bh}），可继续叠加处理或点「保存」`);
      }
    } catch (e) {
      message.error(e.message);
    } finally {
      setBusy(false);
      setBusyLabel('');
    }
  };

  /* 拼豆效果：处理与保存分离——结果先在页面预览，点「保存」写入目录 */
  const runPerler = async () => {
    if (!items.length) { message.warning('请先添加图片'); return; }
    setBusy(true);
    setBusyLabel('拼豆生成中…');
    try {
      const d = await api('POST', '/api/images/perler', {
        files: items.map((it) => ({ name: it.name, data: it.data })),
        options: {
          beads: perlerBeads, palette: perlerPalette, board: perlerBoard,
          bead_px: perlerBeadPx, chart: perlerChart, dither: perlerDither,
          saturation: perlerSat, max_colors: perlerMaxColors,
        },
      });
      const results = (d.results || []).map((r, i) => {
        const prev = items[i] || items[0];
        return {
          key: `perler-${Date.now()}-${i}`,
          name: r.name,
          data: r.data,
          size: r.size || prev?.size || 0,
          url: `data:image/png;base64,${r.data}`,
          origName: prev?.origName || prev?.name || r.name,
          origData: prev?.origData || prev?.data || r.data,
          origUrl: prev?.origUrl || prev?.url || '',
          origSize: prev?.origSize || prev?.size || 0,
          status: 'ok', error: '',
        };
      });
      const nextRes = { count: results.length, path: null, failed: 0, saved: false, stepLabel: '拼豆效果' };
      const nextCompare = results.map((r, i) => ({
        key: r.key, originalUrl: r.origUrl || items[i]?.url || '',
      }));
      setItems(results);
      setActiveKey(results[0]?.key || null);
      setAiCompareMap(nextCompare);
      setCompareOn(false);
      setLastResult(nextRes);
      commitHistory({
        items: results,
        activeKey: results[0]?.key || null,
        eraseStrokes: [],
        nowmAreas: [],
        aiCompareMap: nextCompare,
        compareOn: false,
        lastResult: nextRes,
        label: '拼豆效果',
      });
      const m = d.results?.[0]?.meta;
      if (m?.gw) {
        message.success(`已应用拼豆（${m.gw}×${m.gh} 珠 · ${m.colors} 色`
          + `${perlerChart ? ' · 含图纸' : ''}），可继续处理或点「保存」`);
      } else {
        message.success(`已应用 ${results.length} 张，可继续处理或点「保存」`);
      }
    } catch (e) {
      message.error(e.message);
    } finally {
      setBusy(false);
      setBusyLabel('');
    }
  };

  // 统一入口：合并直接落盘；所有单图编辑工具统一走「应用到画布」（可链式叠加、可撤回、可对比、最后统一保存）
  const runCurrent = () => {
    if (tool === 'pixelate') return runPixelate();
    if (tool === 'perler') return runPerler();
    if (AI_TOOLS.includes(tool)) return runAi(tool);
    if (isMerge) return runProcess('folder');
    return runProcess('preview');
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
  const [adjust, setAdjust] = useState({
    brightness: 1,
    contrast: 1,
    saturation: 1,
    sharpness: 1,
    blur: 0,
    grayscale: false,
    sepia: false,
    invert: false,
  });
  const [previewZoom, setPreviewZoom] = useState(1);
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
  const [mergeDir, setMergeDir] = useState('vertical');
  const [mergeGap, setMergeGap] = useState(8);
  const [mergeBg, setMergeBg] = useState('#ffffff');
  const [mergeDelay, setMergeDelay] = useState(120);

  const active = useMemo(() => items.find((x) => x.key === activeKey) || items[0] || null, [items, activeKey]);
  const isMerge = tool.startsWith('merge_');
  const isBrushTool = tool === 'object' || tool === 'cutout'; // 共用画笔涂抹机制

  // 始终持有最新工作区，供历史快照在异步回调里安全读取
  stateRef.current = {
    items, activeKey, eraseStrokes, nowmAreas, aiCompareMap, lastResult, compareOn,
  };

  /* 将当前工作区快照压入历史（图片 + 笔画 + AI 结果 + 步骤名） */
  const commitHistory = useCallback((snap) => {
    const next = { ...(snap || stateRef.current) };
    if (!next.label) next.label = '操作';
    const h = histRef.current;
    h.stack = h.stack.slice(0, h.idx + 1);
    h.stack.push(next);
    if (h.stack.length > 24) {
      // 保留索引 0（最初状态），只裁剪最老的中间步
      h.stack.splice(1, h.stack.length - 24);
    }
    h.idx = h.stack.length - 1;
    setHistTick((t) => t + 1);
  }, []);

  /* 初始空历史 */
  useEffect(() => {
    if (histRef.current.idx < 0) {
      histRef.current.stack = [{
        items: [], activeKey: null, eraseStrokes: [], nowmAreas: [],
        aiCompareMap: [], lastResult: null, compareOn: false, label: '空画布',
      }];
      histRef.current.idx = 0;
      setHistTick((t) => t + 1);
    }
  }, []);

  const applySnap = (snap) => {
    setItems(snap.items || []);
    setActiveKey(snap.activeKey ?? (snap.items?.[0]?.key || null));
    setEraseStrokes(snap.eraseStrokes || []);
    setNowmAreas(snap.nowmAreas || []);
    setAiCompareMap(snap.aiCompareMap || []);
    setLastResult(snap.lastResult ?? null);
    setCompareOn(!!snap.compareOn);
  };

  const jumpHistory = (idx) => {
    const h = histRef.current;
    if (idx < 0 || idx >= h.stack.length) return;
    h.idx = idx;
    applySnap(h.stack[idx]);
    setHistTick((t) => t + 1);
  };

  const canUndoHist = histRef.current.idx > 0;
  const canRedoHist = histRef.current.idx >= 0
    && histRef.current.idx < histRef.current.stack.length - 1;

  const undoHistory = () => {
    const h = histRef.current;
    if (h.idx <= 0) return false;
    h.idx -= 1;
    applySnap(h.stack[h.idx]);
    setHistTick((t) => t + 1);
    return true;
  };

  const redoHistory = () => {
    const h = histRef.current;
    if (h.idx < 0 || h.idx >= h.stack.length - 1) return false;
    h.idx += 1;
    applySnap(h.stack[h.idx]);
    setHistTick((t) => t + 1);
    return true;
  };

  const restoreOriginals = () => {
    if (!items.length) return;
    const restored = items.map((it) => ({
      ...it,
      key: `orig-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      name: it.origName || it.name,
      data: it.origData || it.data,
      url: it.origUrl || it.url,
      size: it.origSize || it.size,
      status: 'pending',
      error: '',
    }));
    setItems(restored);
    setActiveKey(restored[0]?.key || null);
    setAiCompareMap([]);
    setCompareOn(false);
    setEraseStrokes([]);
    setNowmAreas([]);
    setLastResult(null);
    commitHistory({
      items: restored,
      activeKey: restored[0]?.key || null,
      eraseStrokes: [],
      nowmAreas: [],
      aiCompareMap: [],
      compareOn: false,
      lastResult: null,
      label: '回到原图',
    });
    message.success('已恢复为最初原图');
  };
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
    if (a.perlerBeads != null) setPerlerBeads(a.perlerBeads);
    if (a.perlerPalette != null) setPerlerPalette(a.perlerPalette);
    if (a.perlerBoard != null) setPerlerBoard(a.perlerBoard);
    if (a.perlerBeadPx != null) setPerlerBeadPx(a.perlerBeadPx);
    if (a.perlerDither != null) setPerlerDither(a.perlerDither);
    if (a.perlerSat != null) setPerlerSat(a.perlerSat);
    if (a.perlerMaxColors != null) setPerlerMaxColors(a.perlerMaxColors);
    if (a.perlerChart != null) setPerlerChart(a.perlerChart);
    if (a.pixelBlocks != null) setPixelBlocks(a.pixelBlocks);
    if (a.pixelColors != null) setPixelColors(a.pixelColors);
    if (a.pixelDither != null) setPixelDither(a.pixelDither);
    if (a.pixelGrid != null) setPixelGrid(a.pixelGrid);
    if (a.pixelCell != null) setPixelCell(a.pixelCell);
    if (a.pixelSat != null) setPixelSat(a.pixelSat);
    if (a.adjust) setAdjust({ ...a.adjust });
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
      setCvColorize(d?.colorize !== false);
      setCvEnhance(d?.enhance !== false);
      setCvFace(d?.face !== false);
      if (!d?.lama) setNowmAlgo((a) => (a === 'lama' ? (d?.shiftmap ? 'shiftmap' : 'telea') : a));
    }).catch(() => { if (alive) setCvReady(false); });
    const onRefresh = () => {
      api('GET', '/api/images/cv').then((d) => {
        setCvColorize(d?.colorize !== false);
        setCvEnhance(d?.enhance !== false);
      }).catch(() => {});
    };
    window.addEventListener('vigil-cv-refresh', onRefresh);
    return () => {
      alive = false;
      window.removeEventListener('vigil-cv-refresh', onRefresh);
    };
  }, [tool]);

  useEffect(() => {
    setNowmAreas([]); setNowmDrag(null); setEraseStrokes([]);
    setEraseErase(false); // 橡皮模式不带进下一个工具
    setCutoutAlpha('');
    setCutoutAlphaState('idle');
    cutoutAlphaImgRef.current = null;
    if (['transform', 'nowm', 'object', 'cutout', 'watermark'].includes(tool)) {
      setPreviewZoom(1);
    }
  }, [activeKey, tool]);

  // 抠图：进入工具或换图后自动跑一次人像分割，绿色叠加显示识别区域（与画笔同色）。
  // 结果图（cutout- 前缀 key）不再二次识别。识别区画进笔画画布，橡皮才能直接擦掉。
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
        if (!alive || !url) {
          if (alive) {
            cutoutAlphaImgRef.current = null;
            setCutoutAlpha('');
            setCutoutAlphaState('fail');
          }
          return;
        }
        const im = new Image();
        im.onload = () => {
          if (!alive) return;
          cutoutAlphaImgRef.current = im;
          setCutoutAlpha(url);
          setCutoutAlphaState('ok');
        };
        im.onerror = () => {
          if (!alive) return;
          cutoutAlphaImgRef.current = null;
          setCutoutAlpha('');
          setCutoutAlphaState('fail');
        };
        im.src = url;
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
      ? { algo: nowmAlgo, auto: true, sensitivity: restoreSens,
          mode: restoreMode || 'standard', face: restoreFace !== false }
      : { algo: nowmAlgo, radius: nowmRadius, tighten: isNowm,
          areas: isNowm ? nowmAreas : [{ type: 'stroke', png: exportEraseMaskPng() }] };
    // 抠图：笔画按顺序叠在 AI 识别区上——补充并入、橡皮（erase）减去
    const cutoutOptions = {
      strokes: eraseStrokes
        .filter((s) => s.points?.length)
        .map((s) => ({ points: s.points, size: s.size, erase: !!s.erase })),
    };
    setBusy(true);
    setBusyLabel(AI_LABELS[kind] || 'AI 处理中…');
    try {
      const endpoint = isCutout ? '/api/images/cutout' : '/api/images/remove-watermark';
      const start = await api('POST', endpoint, {
        files: items.map((it) => ({ name: it.name, data: it.data })),
        options: isCutout ? cutoutOptions : options,
      });
      if (!start.job_id) throw new Error('任务启动失败');
      /* 重推理在后端是 job（LaMa/U²-Net 一批要跑几十秒）：600ms 轮询进度，
         busyLabel 带百分比；轮询抖动继续，终态 error 才失败 */
      const baseLabel = AI_LABELS[kind] || 'AI 处理中…';
      let d = null;
      let jobErr = '';
      for (let i = 0; i < 1500; i += 1) {
        // eslint-disable-next-line no-await-in-loop
        await new Promise((r) => { setTimeout(r, 600); });
        try {
          // eslint-disable-next-line no-await-in-loop
          const p = await api('GET', `/api/images/result?job_id=${encodeURIComponent(start.job_id)}`);
          if (p.status === 'error') { jobErr = p.error || '处理失败'; break; }
          if (p.status === 'done' && p.result) { d = p.result; break; }
          if (p.percent) setBusyLabel(`${baseLabel} ${Math.min(99, p.percent)}%`);
        } catch { /* 轮询抖动继续 */ }
      }
      if (!d) throw new Error(jobErr || '任务超时或结果丢失（后端可能重启过）');
      const results = (d.results || []).map((r, i) => {
        const prev = preItems[i] || preItems[0];
        return {
          key: `${kind}-${Date.now()}-${i}`,
          name: r.name,
          data: r.data,
          size: r.size || prev?.size || 0,
          url: `data:image/png;base64,${r.data}`,
          origName: prev?.origName || prev?.name || r.name,
          origData: prev?.origData || prev?.data || r.data,
          origUrl: prev?.origUrl || prev?.url || '',
          origSize: prev?.origSize || prev?.size || 0,
          status: 'ok', error: '',
        };
      });
      const stepLabel = TOOLS.find((t) => t.key === kind)?.label || 'AI 处理';
      const nextCompare = results.map((r, i) => ({
        key: r.key, originalUrl: r.origUrl || preItems[i]?.url || '',
      }));
      const nextRes = {
        count: d.count, path: null, failed: d.failed?.length || 0, saved: false, stepLabel,
      };
      setItems(results);
      setActiveKey(results[0]?.key || null);
      setNowmAreas([]);
      setEraseStrokes([]);
      setCutoutAlpha('');
      setCutoutAlphaState('idle');
      cutoutAlphaImgRef.current = null;
      setAiCompareMap(nextCompare);
      setCompareOn(false);
      setLastResult(nextRes);
      commitHistory({
        items: results,
        activeKey: results[0]?.key || null,
        eraseStrokes: [],
        nowmAreas: [],
        aiCompareMap: nextCompare,
        compareOn: false,
        lastResult: nextRes,
        label: stepLabel,
      });
      if (d.failed?.length) {
        message.warning(`${d.count} 张已处理，${d.failed.length} 张失败：${d.failed[0].error}`);
      } else {
        message.success(`已应用「${stepLabel}」，可继续叠加或点「保存」`);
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
      await revealSavedPath(d.path, message);
    } catch (e) {
      message.error(e.message);
    } finally {
      setSavingResults(false);
    }
  };

  /* ---------- AI 消除 / 抠图画笔：画笔涂抹掩膜 ---------- */
  const redrawEraseDisplay = (strokes) => {
    const cv = eraseCanvasRef.current;
    if (!cv) return;
    const ctx = cv.getContext('2d');
    // 抠图：AI 识别区打底画进同一画布，橡皮 destination-out 才能挖穿它
    const base = tool === 'cutout' ? cutoutAlphaImgRef.current : null;
    replayStrokes(ctx, strokes, 'display', tool, base);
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
      ? [eraseDrawRef.current] : [])], 'mask', tool);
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
    queueMicrotask(() => commitHistory({
      ...stateRef.current,
      eraseStrokes: [...stateRef.current.eraseStrokes, s],
    }));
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

  // 掩膜画布显示尺寸/笔画/AI 识别区变化时重放（图切换、窗口缩放后 CSS
  // 尺寸变了但画布分辨率不变，内容不丢，只需重绘对齐）。
  // 必须在 singleFit 声明之后：依赖数组每次渲染都会求值，放在它前面就是
  // TDZ 崩溃（"Cannot access before initialization" 实测教训）。
  useEffect(() => {
    if (!isBrushTool) return;
    redrawEraseDisplay([...eraseStrokes, ...(eraseDrawRef.current
      ? [eraseDrawRef.current] : [])]);
  }, [isBrushTool, eraseStrokes, cutoutAlpha, singleFit.w, singleFit.h, imgNat.w]);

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
        const url = URL.createObjectURL(file);
        next.push({
          key, name: file.name, size: file.size, data, url,
          origName: file.name, origData: data, origUrl: url, origSize: file.size,
          status: 'pending', error: '',
        });
      } catch { /* skip */ }
    }
    if (next.length) {
      const merged = [...stateRef.current.items, ...next].slice(0, MAX_FILES);
      const nextKey = activeKey || merged[0]?.key || null;
      setItems(merged);
      if (!activeKey && nextKey) setActiveKey(nextKey);
      setLastResult(null);
      setEraseStrokes([]);
      setNowmAreas([]);
      commitHistory({
        items: merged,
        activeKey: nextKey,
        eraseStrokes: [],
        nowmAreas: [],
        aiCompareMap: [],
        compareOn: false,
        lastResult: null,
        label: merged.length === next.length ? '导入原图' : `添加 ${next.length} 张`,
      });
    }
  }, [items.length, message, activeKey, commitHistory]);

  /* 文件管理「发去图片处理」交棒：?in=<路径>（可多条，多选发送）→ 拉字节转 File，整批入列 */
  useEffect(() => {
    const ins = (initialIns && initialIns.length) ? initialIns : (initialIn ? [initialIn] : []);
    if (!ins.length) return undefined;
    let alive = true;
    (async () => {
      const files = [];
      try {
        for (const p of ins) {
          const res = await fetch(`/api/files/raw?path=${encodeURIComponent(p)}`);
          if (!res.ok) {
            const d = await res.json().catch(() => ({}));
            throw new Error(d.error || '读取文件失败');
          }
          const blob = await res.blob();
          const name = String(p).split(/[\\/]/).pop() || 'image';
          files.push(new File([blob], name, { type: blob.type || 'image/png' }));
        }
        if (alive && files.length) await addFiles(files);
      } catch (e) {
        message.error(e.message);
      } finally {
        if (alive) stripInParam();
      }
    })();
    return () => { alive = false; };
  }, [initialIn, initialIns]);  // eslint-disable-line react-hooks/exhaustive-deps

  const removeItem = (key) => {
    const rest = stateRef.current.items.filter((x) => x.key !== key);
    const nextKey = activeKey === key ? (rest[0]?.key || null) : activeKey;
    setItems(rest);
    setActiveKey(nextKey);
    commitHistory({
      ...stateRef.current,
      items: rest,
      activeKey: nextKey,
      label: '移除图片',
    });
  };

  const clearAll = () => {
    setItems([]);
    setActiveKey(null);
    setLastResult(null);
    setAiCompareMap([]);
    setCompareOn(false);
    setEraseStrokes([]);
    setNowmAreas([]);
    histRef.current.stack = [{
      items: [], activeKey: null, eraseStrokes: [], nowmAreas: [],
      aiCompareMap: [], lastResult: null, compareOn: false, label: '空画布',
    }];
    histRef.current.idx = 0;
    setHistTick((t) => t + 1);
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
      const ratio = getRatioValue(cropRatio);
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
    if (tool === 'adjust') {
      options.adjust = { ...adjust };
      options.format = format;
      options.quality = quality;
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

  const runProcess = async (delivery = 'preview') => {
    if (!items.length) {
      message.warning('请先添加图片');
      return;
    }
    const mode = delivery === 'zip' ? 'zip' : (delivery === 'folder' ? 'folder' : 'preview');
    const stepLabel = toolMeta?.label || '处理';
    const preItems = items;
    setBusy(true);
    setBusyLabel(mode === 'preview' ? `应用「${stepLabel}」中…` : (mode === 'folder' ? '保存中…' : '处理中…'));
    if (mode !== 'preview') setLastResult(null);
    setItems((prev) => prev.map((it) => ({ ...it, status: 'pending', error: '' })));
    try {
      const files = preItems.map((it) => ({ name: it.name, data: it.data }));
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
      if (mode === 'preview' && Array.isArray(d.results)) {
        const mimeOf = (name) => {
          const ext = String(name || '').split('.').pop()?.toLowerCase();
          if (ext === 'jpg' || ext === 'jpeg') return 'image/jpeg';
          if (ext === 'webp') return 'image/webp';
          if (ext === 'gif') return 'image/gif';
          return 'image/png';
        };
        const results = d.results.map((r, i) => {
          const prev = preItems[i] || preItems[0];
          return {
            key: `${tool}-${Date.now()}-${i}`,
            name: r.name,
            data: r.data,
            size: r.size || prev?.size || 0,
            url: `data:${mimeOf(r.name)};base64,${r.data}`,
            origName: prev?.origName || prev?.name || r.name,
            origData: prev?.origData || prev?.data || r.data,
            origUrl: prev?.origUrl || prev?.url || '',
            origSize: prev?.origSize || prev?.size || 0,
            status: 'ok',
            error: '',
          };
        });
        const nextCompare = results.map((r, i) => ({
          key: r.key,
          originalUrl: r.origUrl || preItems[i]?.url || '',
        }));
        const nextRes = {
          count: d.count,
          path: null,
          failed: d.failed?.length || 0,
          saved: false,
          stepLabel,
        };
        setItems(results);
        setActiveKey(results[0]?.key || null);
        setAiCompareMap(nextCompare);
        setCompareOn(false);
        setLastResult(nextRes);
        // 避免刚应用完「调色/旋转/翻转/水印」后预览层再叠加一次造成双倍视觉效果
        if (tool === 'adjust') {
          setAdjust({
            brightness: 1, contrast: 1, saturation: 1, sharpness: 1,
            blur: 0, grayscale: false, sepia: false, invert: false,
          });
        } else if (tool === 'transform') {
          setRotate(0);
          setFlip(null);
        }
        commitHistory({
          items: results,
          activeKey: results[0]?.key || null,
          eraseStrokes: [],
          nowmAreas: [],
          aiCompareMap: nextCompare,
          compareOn: false,
          lastResult: nextRes,
          label: stepLabel,
        });
        if (d.failed?.length) {
          message.warning(`已应用 ${d.count} 张，${d.failed.length} 张失败：${d.failed[0].error}`);
        } else {
          message.success(`已应用「${stepLabel}」，可继续处理或点「保存」`);
        }
        setBusyLabel('已应用');
        return;
      }
      markResults(d.failed);
      setLastResult({
        count: d.count,
        path: d.path || null,
        failed: d.failed?.length || 0,
        filename: d.filename || null,
        saved: mode === 'folder' ? true : undefined,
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
      if (mode === 'folder') await revealSavedPath(d.path, message);
      setBusyLabel(mode === 'folder' ? '已保存' : '处理完成');
    } catch (e) {
      message.error(e.message);
      setBusyLabel('失败');
      setItems((prev) => prev.map((it) => ({ ...it, status: 'fail', error: e.message })));
    } finally {
      setTimeout(() => setBusy(false), 320);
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
      const ratio = getRatioValue(cropRatio);
      if (d.mode === 'new') {
        setCrop(constrainByRatio(d.startX, d.startY, q.x, q.y, imgNat, ratio));
      } else if (d.mode === 'move') {
        setCrop(applyMove(d.origin, q, d.startX, d.startY, imgNat));
      } else {
        setCrop(applyCorner(d.mode, d.origin, q, d.startX, d.startY, imgNat, ratio));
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
    const ratio = getRatioValue(cropRatio);
    setCrop(ratio
      ? applyPresetToCrop(ratio, imgNat, null)
      : { x: 0, y: 0, w: imgNat.w, h: imgNat.h });
  };

  const setRatio = (key) => {
    setCropRatio(key);
    const ratio = getRatioValue(key);
    if (imgNat.w) {
      setCrop(ratio
        ? applyPresetToCrop(ratio, imgNat, null)
        : { x: 0, y: 0, w: imgNat.w, h: imgNat.h });
    }
  };

  const centerCrop = () => {
    const ratio = getRatioValue(cropRatio);
    if (!imgNat.w) return;
    setCrop(applyPresetToCrop(ratio || (crop.w / Math.max(crop.h, 1)), imgNat, crop));
  };

  /* 撤销：先撤未提交的笔画/框选，再回退上一步工作区快照（完全符合常规图像编辑器直觉） */
  const undoLast = useCallback(() => {
    if (isBrushTool && eraseStrokes.length) {
      setEraseStrokes((prev) => prev.slice(0, -1));
      return;
    }
    if (tool === 'nowm' && nowmAreas.length) {
      setNowmAreas((prev) => prev.slice(0, -1));
      return;
    }
    if (histRef.current.idx > 0) {
      undoHistory();
      return;
    }
    if (tool === 'transform') {
      resetCrop();
    }
  }, [isBrushTool, eraseStrokes, tool, nowmAreas, resetCrop]);

  // keyboard: undo / redo / save / crop nudge / reset / apply
  useEffect(() => {
    const onKey = (e) => {
      const tag = (e.target && e.target.tagName) || '';
      if (tag === 'INPUT' || tag === 'TEXTAREA' || e.target?.isContentEditable) return;
      const mod = e.ctrlKey || e.metaKey;
      if (mod && (e.key === 'z' || e.key === 'Z')) {
        e.preventDefault();
        if (e.shiftKey) redoHistory();
        else undoLast();
        return;
      }
      if (mod && (e.key === 'y' || e.key === 'Y')) {
        e.preventDefault();
        redoHistory();
        return;
      }
      if (mod && (e.key === 's' || e.key === 'S')) {
        e.preventDefault();
        if (items.length && !savingResults) saveAiResults();
        return;
      }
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

  // Ctrl+V 粘贴剪贴板图片直接入列（截图即处理）
  useEffect(() => {
    const onPaste = (e) => {
      const tag = (e.target && e.target.tagName) || '';
      if (tag === 'INPUT' || tag === 'TEXTAREA' || e.target?.isContentEditable) return;
      const list = Array.from(e.clipboardData?.items || []);
      const imgs = list.filter((it) => it.kind === 'file' && it.type.startsWith('image/'));
      if (!imgs.length) return;
      const files = imgs.map((it, idx) => {
        const blob = it.getAsFile();
        if (!blob) return null;
        const ext = (blob.type.split('/')[1] || 'png').replace('jpeg', 'jpg');
        return new File([blob], `clipboard-${Date.now()}-${idx + 1}.${ext}`, { type: blob.type });
      }).filter(Boolean);
      if (files.length) {
        e.preventDefault();
        addFiles(files);
        message.success(`已粘贴 ${files.length} 张图片`);
      }
    };
    window.addEventListener('paste', onPaste);
    return () => window.removeEventListener('paste', onPaste);
  }, [addFiles, message]);

  const adjustCssFilter = useMemo(() => {
    if (tool !== 'adjust') return '';
    const parts = [];
    if (Math.abs(adjust.brightness - 1) > 0.005) parts.push(`brightness(${adjust.brightness})`);
    if (Math.abs(adjust.contrast - 1) > 0.005) parts.push(`contrast(${adjust.contrast})`);
    if (Math.abs(adjust.saturation - 1) > 0.005) parts.push(`saturate(${adjust.saturation})`);
    if (adjust.blur > 0.05) parts.push(`blur(${adjust.blur}px)`);
    if (adjust.grayscale) parts.push('grayscale(1)');
    if (adjust.sepia) parts.push('sepia(0.85)');
    if (adjust.invert) parts.push('invert(1)');
    return parts.join(' ');
  }, [tool, adjust]);

  const canZoomTool = ['compress', 'format', 'resize', 'adjust', 'rounded', 'pad', 'perler', 'pixelate'].includes(tool);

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

  // 当前激活结果对应的初始原图（任意单图工具处理后均支持滑动对比原图）
  const aiCompareInfo = useMemo(() => {
    if (!active) return null;
    const hit = aiCompareMap.find((m) => m.key === active.key);
    if (hit?.originalUrl) return { originalUrl: hit.originalUrl };
    if (active.origUrl && active.origUrl !== active.url) {
      return { originalUrl: active.origUrl };
    }
    return null;
  }, [active, aiCompareMap]);

  const compareActive = !isMerge && compareOn && !!aiCompareInfo && !busy;
  const activeGroup = useMemo(
    () => TOOL_GROUPS.find((g) => g.items.some((t) => t.key === tool)) || TOOL_GROUPS[0],
    [tool],
  );
  const histStack = histRef.current.stack;
  const histIdx = histRef.current.idx;
  const hasUnsaved = lastResult?.saved === false;
  const hasModified = useMemo(
    () => items.some((it) => it.origUrl && it.origUrl !== it.url),
    [items],
  );
  void histTick;

  const paramsProps = {
    tool,
    toolMeta,
    active,
    quality, setQuality,
    format, setFormat,
    stripExif, setStripExif,
    adjust, setAdjust,
    resizeMode, setResizeMode,
    resizeValue, setResizeValue,
    noUpscale, setNoUpscale,
    imgNat,
    wmText, setWmText,
    wmImage, setWmImage,
    wmScale, setWmScale,
    wmImgNat,
    wmOpacity, setWmOpacity,
    wmFontSize, setWMFontSizeSafe,
    onWmFile,
    cvReady, installingCv, installCv,
    cvLama, cvShiftmap, nowmAlgo, setNowmAlgo,
    nowmRadius, setNowmRadius,
    nowmAreas, setNowmAreas,
    cutoutAlphaState,
    eraseSize, setEraseSize,
    eraseStrokes, setEraseStrokes,
    eraseErase, setEraseErase,
    restoreSens, setRestoreSens,
    restoreMode, setRestoreMode,
    restoreFace, setRestoreFace,
    perlerBeads, setPerlerBeads,
    perlerPalette, setPerlerPalette,
    perlerBoard, setPerlerBoard,
    perlerBeadPx, setPerlerBeadPx,
    perlerChart, setPerlerChart,
    perlerDither, setPerlerDither,
    perlerSat, setPerlerSat,
    perlerMaxColors, setPerlerMaxColors,
    pixelBlocks, setPixelBlocks,
    pixelColors, setPixelColors,
    pixelDither, setPixelDither,
    pixelGrid, setPixelGrid,
    pixelCell, setPixelCell,
    pixelSat, setPixelSat,
    colorizeOn: cvColorize,
    enhanceOn: cvEnhance,
    faceOn: cvFace,
    cropRatio, setRatio,
    crop,
    rotate, setRotate,
    flip, setFlip,
    nudgeRotate, resetCrop,
    radius, setRadius,
    padT, setPadT, padB, setPadB,
    padL, setPadL, padR, setPadR,
    padBg, setPadBg,
    mergeDir, setMergeDir,
    mergeGap, setMergeGap,
    mergeBg, setMergeBg,
    mergeDelay, setMergeDelay,
  };

  return (
    <div className="img-tools-screen img-v2">
      <PageHead
        icon={<PictureOutlined />}
        title="图片处理"
        sub="非破坏式链式处理 · 本地执行 · 应用后可撤回、对比原图再统一保存"
        tools={(
          <SegTabs
            size="sm"
            items={TOOL_GROUPS.map((g) => ({ value: g.title, label: g.title }))}
            value={activeGroup.title}
            onChange={(grpTitle) => {
              const g = TOOL_GROUPS.find((x) => x.title === grpTitle);
              if (g?.items?.[0]) setTool(g.items[0].key);
            }}
            ariaLabel="图片工具分类"
          />
        )}
        acts={(
          <>
            <Button size="small" icon={<UndoOutlined />}
              disabled={!canUndoHist && !(isBrushTool ? eraseStrokes.length : nowmAreas.length)}
              onClick={undoLast} title="撤销 (Ctrl+Z)">
              撤销
            </Button>
            <Button size="small" icon={<RedoOutlined />}
              disabled={!canRedoHist}
              onClick={redoHistory} title="重做 (Ctrl+Shift+Z)">
              重做
            </Button>
            <Button type="primary" icon={<PlusOutlined />} onClick={() => inputRef.current?.click()}>
              添加图片
            </Button>
          </>
        )}
      />
      {/* 子工具条 + 处理历史步骤条：工具切换与参数调节彻底分离 */}
      <div className="img-subbar">
        <div className="img-subtools" role="tablist" aria-label="子工具">
          {activeGroup.items.map((tb) => (
            <button
              key={tb.key}
              type="button"
              role="tab"
              aria-selected={tool === tb.key}
              className={`img-subtool${tool === tb.key ? ' active' : ''}${
                activeGroup.title === 'AI 增强' ? ' is-ai' : ''
              }`}
              onClick={() => setTool(tb.key)}
            >
              {tb.icon}
              <span>{tb.label}</span>
            </button>
          ))}
        </div>
        {histStack.length > 1 && (
          <div className="img-history-bar" aria-label="处理步骤历史">
            <span className="lab">历史</span>
            {histStack.slice(1).map((step, i) => {
              const realIdx = i + 1;
              return (
                <button
                  key={`${realIdx}-${step.label}`}
                  type="button"
                  className={`img-hist-chip${realIdx === histIdx ? ' on' : ''}${
                    realIdx > histIdx ? ' future' : ''
                  }`}
                  onClick={() => jumpHistory(realIdx)}
                  title={`跳到第 ${realIdx} 步：${step.label}`}
                >
                  {step.label}
                </button>
              );
            })}
            {hasModified && (
              <button
                type="button"
                className="img-hist-reset"
                onClick={restoreOriginals}
                title="恢复为最初导入的原图（可 Ctrl+Z 撤回）"
              >
                <RollbackOutlined /> 原图
              </button>
            )}
          </div>
        )}
      </div>
      <BusyOverlay busy={busy} busyLabel={busyLabel} />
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
      <div className="img-workbench">
        {/* 左侧主舞台：纯净 Flex 纵向三段（画布视口 → 元信息条 → 缩略图条），无绝对定位挤压 */}
        <section
          className="img-stage-col"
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
                <div className="sub">PNG / JPEG / WebP / GIF · 最多 {MAX_FILES} 张 · 支持 Ctrl+V 粘贴</div>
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
                  <div className="img-ai-compare-shell">
                    <ImageCompare
                      leftUrl={aiCompareInfo.originalUrl}
                      rightUrl={active.url}
                      pos={aiComparePos}
                      onPosChange={setAiComparePos}
                      leftAlt="原图"
                      rightAlt="处理结果"
                      style={{
                        width: singleFit.w ? `${singleFit.w}px` : undefined,
                        height: singleFit.h ? `${singleFit.h}px` : undefined,
                        maxWidth: '100%', maxHeight: '100%',
                      }}
                    />
                    <div className="img-compare-chip" role="toolbar">
                      <button type="button" className="on">对比</button>
                      <button type="button" onClick={() => setCompareOn(false)}>看结果</button>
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
                      transform: canZoomTool && Math.abs(previewZoom - 1) > 0.01 ? `scale(${previewZoom})` : undefined,
                      transformOrigin: 'center center',
                      transition: 'transform 160ms var(--ease-out)',
                    }}
                  >
                    <div
                      ref={layerRef}
                      className="img-tools-transform-layer"
                      onMouseDown={tool === 'transform' ? beginDrag('new')
                        : tool === 'nowm' ? beginNowmDrag : undefined}
                      style={{
                        position: 'relative',
                        cursor: tool === 'nowm' ? 'crosshair' : undefined,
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
                          filter: adjustCssFilter || undefined,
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
                            {/* AI 识别区画在 eraseCanvas 底层（见 redrawEraseDisplay），
                                不再单独叠 img——同层橡皮才能直接擦掉识别区 */}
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
              </>
            )}
            {active && !isMerge && (canZoomTool || aiCompareInfo) && (
              <div className="img-stage-floatbar" role="toolbar" aria-label="画布工具">
                {canZoomTool && !compareActive && (
                  <div className="img-zoom-bar">
                    <button type="button" onClick={() => setPreviewZoom((z) => Math.max(0.5, +(z - 0.25).toFixed(2)))} title="缩小">−</button>
                    <span>{Math.round(previewZoom * 100)}%</span>
                    <button type="button" onClick={() => setPreviewZoom((z) => Math.min(3, +(z + 0.25).toFixed(2)))} title="放大">＋</button>
                    {Math.abs(previewZoom - 1) > 0.01 && (
                      <button type="button" className="fit" onClick={() => setPreviewZoom(1)} title="适应窗口">适应</button>
                    )}
                  </div>
                )}
                {aiCompareInfo && (
                  <button
                    type="button"
                    className={`img-compare-toggle${compareOn ? ' on' : ''}`}
                    onClick={() => setCompareOn((v) => !v)}
                    title="拖动对比最初原图与当前结果"
                  >
                    {compareOn ? '返回结果图' : '对比原图'}
                  </button>
                )}
              </div>
            )}
          </div>

          {active && (
            <div className="img-meta-strip">
              <MetaBar active={active} imgNat={imgNat} rotate={rotate} />
              {hasModified && (
                <span className="img-dirty-pill">
                  {hasUnsaved ? '有未保存修改' : '已保存当前版本'}
                </span>
              )}
            </div>
          )}

          {items.length > 0 && (
            <div className="img-tools-thumbs">
              <div className="img-quick-acts" role="toolbar" aria-label="队列操作">
                <span className="cnt">{items.length}/{MAX_FILES}</span>
                {(isBrushTool || tool === 'nowm') && (
                  <button
                    type="button"
                    title={isBrushTool ? '清除全部笔画' : '清除全部框选'}
                    disabled={!(isBrushTool ? eraseStrokes.length : nowmAreas.length)}
                    onClick={() => {
                      if (isBrushTool) setEraseStrokes([]);
                      else setNowmAreas([]);
                    }}
                  >
                    <ClearOutlined />
                  </button>
                )}
                <button
                  type="button"
                  title="清空全部图片"
                  onClick={clearAll}
                >
                  清空
                </button>
              </div>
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
                    <span className="badge ok" title="已应用" aria-label="已应用">
                      <CheckOutlined />
                    </span>
                  )}
                  {it.status === 'fail' && <span className="badge fail" title="失败">!</span>}
                </button>
              ))}
            </div>
          )}
        </section>

        {/* 右侧专注参数坞：不再塞满工具按钮，整列留给参数调节 + 统一「应用 / 保存」操作 */}
        <aside className="img-inspector">
          <div className="img-tools-dock-head">
            <span className="dock-tool">{toolMeta?.label}</span>
            <div className="spacer" />
            <span className="dock-status">
              {lastResult
                ? (
                  <>
                    <b>{lastResult.stepLabel || '已完成'}</b>
                    {lastResult.failed ? <em className="fail"> · 失败 {lastResult.failed}</em> : null}
                    {lastResult.saved === false && <em className="unsaved">未保存</em>}
                    {lastResult.saved === true && <em className="saved">已保存</em>}
                  </>
                )
                : (
                  <>
                    {okCount > 0 && <span className="ok">{okCount} 已应用</span>}
                    {failCount > 0 && <span className="fail">{failCount} 失败</span>}
                    {!okCount && !failCount && <span className="muted">{items.length} 张待处理</span>}
                  </>
                )}
            </span>
          </div>
          {activePreset.length > 0 && (
            <div className="img-presets-row">
              <PresetsBar activePreset={activePreset} applyPreset={applyPreset} />
            </div>
          )}
          <div className="img-tools-dock-body"><ParamsPanel {...paramsProps} /></div>
          <div className="img-tools-dock-foot">
            <div className="dock-actions">
              <Button
                type="primary"
                block
                icon={busy ? <StopOutlined /> : <PlayCircleOutlined />}
                loading={busy}
                disabled={!items.length}
                onClick={runCurrent}
              >
                {isMerge ? '合并并保存' : `应用「${toolMeta?.label || '效果'}」`}
              </Button>
              {!isMerge && (
                <div className="img-save-row">
                  <Button
                    block
                    icon={<SaveOutlined />}
                    loading={savingResults}
                    disabled={!items.length}
                    type={hasUnsaved ? 'default' : 'default'}
                    className={hasUnsaved ? 'img-btn-unsaved' : ''}
                    onClick={saveAiResults}
                    title="保存当前画布全部图片到下方目录 (Ctrl+S)"
                  >
                    {hasUnsaved ? '保存修改到目录' : '保存到目录'}
                  </Button>
                </div>
              )}
            </div>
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
            <div className="dock-hint">
              {isMerge
                ? '合并后直接写入上方目录并打开文件夹'
                : 'Enter 应用到画布（可多步叠加）· Ctrl+Z 撤回 · Ctrl+S 保存'}
            </div>
          </div>
        </aside>
      </div>
    </div>
  );
}
