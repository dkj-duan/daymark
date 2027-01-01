import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { usePagePending } from '../components/PagePreparation.jsx';
import { App as AntApp, Button } from 'antd';
import {
  PictureOutlined, PlusOutlined, RedoOutlined, UndoOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { revealSavedPath } from '../lib/downloads.js';
import { stripInParam } from '../features/files/fmShared.jsx';
import PageHead from '../components/PageHead.jsx';
import SegTabs from '../components/SegTabs.jsx';
import HistoryPopover from '../features/media/HistoryPopover.jsx';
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
import {
  DEFAULT_ADJUST,
  buildAdjustCssFilter,
  buildCompareMap,
  buildPreviewTransform,
  buildProcessOptions,
  computeMergeLayout,
  computeSingleFit,
  mapResultsToItems,
} from './images/utils/processUtils.js';
import useImageHistory from './images/hooks/useImageHistory.js';
import BusyOverlay from './images/components/BusyOverlay.jsx';
import ImageStage from './images/components/ImageStage.jsx';
import ImageInspector from './images/components/ImageInspector.jsx';

/**
 * 图片处理：顶栏分类 + 子工具与历史条 + 左侧画布舞台 + 右侧专注参数坞。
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
  const stateRef = useRef({});
  const [busy, setBusy] = useState(false);
  const [busyLabel, setBusyLabel] = useState('处理中');
  const [dragOver, setDragOver] = useState(false);
  const [targetDir, setTargetDir] = useState('');
  const [dataDir, setDataDir] = useState('');
  const [lastResult, setLastResult] = useState(null);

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

  // 去水印与 AI 引擎可用性
  const [nowmAreas, setNowmAreas] = useState([]);
  const [nowmAlgo, setNowmAlgo] = useState('lama');
  const [nowmRadius, setNowmRadius] = useState(4);
  const [nowmDrag, setNowmDrag] = useState(null);
  const nowmDragRef = useRef(null);
  const [preferencesReady, setPreferencesReady] = useState(false);
  const [cvReady, setCvReady] = useState(null);
  usePagePending(!preferencesReady || (AI_TOOLS.includes(tool) && cvReady === null));
  const [cvShiftmap, setCvShiftmap] = useState(false);
  const [cvLama, setCvLama] = useState(false);
  const [cvCutout, setCvCutout] = useState(false);
  const [cvColorize, setCvColorize] = useState(true);
  const [cvEnhance, setCvEnhance] = useState(true);
  const [cvFace, setCvFace] = useState(true);

  // 抠图预览叠加层
  const [cutoutAlpha, setCutoutAlpha] = useState('');
  const [cutoutAlphaState, setCutoutAlphaState] = useState('idle');
  const cutoutAlphaImgRef = useRef(null);
  const [savingResults, setSavingResults] = useState(false);

  // 旧照修复与滑动对比
  const [restoreSens, setRestoreSens] = useState(28);
  const [restoreMode, setRestoreMode] = useState('standard');
  const [restoreFace, setRestoreFace] = useState(true);
  const [aiCompareMap, setAiCompareMap] = useState([]);
  const [compareOn, setCompareOn] = useState(true);
  const [aiComparePos, setAiComparePos] = useState(50);

  // AI 消除 / 抠图画笔
  const [eraseStrokes, setEraseStrokes] = useState([]);
  const [eraseSize, setEraseSize] = useState(40);
  const [eraseErase, setEraseErase] = useState(false);
  const eraseDrawRef = useRef(null);
  const eraseCanvasRef = useRef(null);
  const brushCircleRef = useRef(null);
  const [installingCv, setInstallingCv] = useState(false);
  const hasPicker = typeof window !== 'undefined' && !!window.pywebview?.api?.pick_folder;

  // 基础参数
  const [quality, setQuality] = useState(80);
  const [format, setFormat] = useState('keep');
  const [stripExif, setStripExif] = useState(true);
  const [adjust, setAdjust] = useState(() => ({ ...DEFAULT_ADJUST }));
  const [previewZoom, setPreviewZoom] = useState(1);
  const [resizeMode, setResizeMode] = useState('longest');
  const [resizeValue, setResizeValue] = useState(1920);
  const [noUpscale, setNoUpscale] = useState(true);
  const [wmText, setWmText] = useState('');
  const [wmPos] = useState('bottom-right');
  const [wmX, setWmX] = useState(62);
  const [wmY, setWmY] = useState(72);
  const [wmOpacity, setWmOpacity] = useState(45);
  const [wmFontSize, setWmFontSize] = useState(32);
  const [wmImage, setWmImage] = useState(null);
  const [wmImgNat, setWmImgNat] = useState({ w: 0, h: 0 });
  const [wmScale, setWmScale] = useState(100);
  const [crop, setCrop] = useState({ x: 0, y: 0, w: 0, h: 0 });
  const [cropRatio, setCropRatio] = useState('free');
  const [imgNat, setImgNat] = useState({ w: 0, h: 0 });
  const [rotate, setRotate] = useState(0);
  const [flip, setFlip] = useState(null);
  const [radius, setRadius] = useState(16);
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
  const isBrushTool = tool === 'object' || tool === 'cutout';

  stateRef.current = {
    items, activeKey, eraseStrokes, nowmAreas, aiCompareMap, lastResult, compareOn,
  };

  const applySnap = useCallback((snap) => {
    setItems(snap.items || []);
    setActiveKey(snap.activeKey ?? (snap.items?.[0]?.key || null));
    setEraseStrokes(snap.eraseStrokes || []);
    setNowmAreas(snap.nowmAreas || []);
    setAiCompareMap(snap.aiCompareMap || []);
    setLastResult(snap.lastResult ?? null);
    setCompareOn(!!snap.compareOn);
  }, []);

  const {
    histRef, histStack, histIdx, canUndoHist, canRedoHist,
    commitHistory, jumpHistory, undoHistory, redoHistory, resetHistory,
  } = useImageHistory(stateRef, applySnap);

  const commitProcessedResults = useCallback((results, preItems, stepLabel, failedCount = 0) => {
    const nextCompare = buildCompareMap(results, preItems);
    const nextRes = {
      count: results.length,
      path: null,
      failed: failedCount,
      saved: false,
      stepLabel,
    };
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
      label: stepLabel,
    });
  }, [commitHistory]);

  /* ---------- 像素图 / 拼豆 ---------- */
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
      const results = mapResultsToItems(d.results, items, 'pixelate', true);
      commitProcessedResults(results, items, '像素图', 0);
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
      const results = mapResultsToItems(d.results, items, 'perler', true);
      commitProcessedResults(results, items, '拼豆效果', 0);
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

  const runCurrent = () => {
    if (tool === 'pixelate') return runPixelate();
    if (tool === 'perler') return runPerler();
    if (AI_TOOLS.includes(tool)) return runAi(tool);
    if (isMerge) return runProcess('folder');
    return runProcess('preview');
  };

  /* ---------- 输出目录记忆 ---------- */
  useEffect(() => {
    const remembered = (() => {
      try { return localStorage.getItem('vigil_images_outdir') || ''; } catch { return ''; }
    })();
    if (remembered) setTargetDir(remembered);
    api('GET', '/api/settings')
      .then((d) => {
        const saved = d?.images?.output_dir;
        if (saved && !remembered) setTargetDir(saved);
        return api('GET', '/api/data-dir');
      })
      .then((dd) => {
        const base = dd?.data_dir || '';
        if (base) {
          setDataDir(base);
          setTargetDir((prev) => prev || `${base}/images`);
        }
      })
      .catch(() => { /* 稍后手动填 */ })
      .finally(() => setPreferencesReady(true));
  }, []);

  useEffect(() => {
    const dir = (targetDir || '').trim();
    if (!dir) return undefined;
    try { localStorage.setItem('vigil_images_outdir', dir); } catch { /* ignore */ }
    const t = setTimeout(() => {
      api('POST', '/api/settings', { images: { output_dir: dir } }).catch(() => { /* ignore */ });
    }, 400);
    return () => clearTimeout(t);
  }, [targetDir]);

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

  /* ---------- AI 增强探测与抠图预览 ---------- */
  useEffect(() => {
    if (!AI_TOOLS.includes(tool)) return undefined;
    let alive = true;
    const syncCv = (d, first = false) => {
      if (!alive) return;
      if (first) {
        setCvReady(!!d?.available);
        setCvShiftmap(!!d?.shiftmap);
      }
      setCvLama(!!d?.lama);
      setCvCutout(!!d?.cutout);
      setCvColorize(d?.colorize !== false);
      setCvEnhance(d?.enhance !== false);
      setCvFace(d?.face !== false);
      if (d?.lama && !first) {
        setNowmAlgo((a) => (a === 'telea' || a === 'ns' ? 'lama' : a));
      } else if (!d?.lama) {
        setNowmAlgo((a) => (a === 'lama' ? (d?.shiftmap ? 'shiftmap' : 'telea') : a));
      }
    };
    api('GET', '/api/images/cv')
      .then((d) => syncCv(d, true))
      .catch(() => { if (alive) setCvReady(false); });
    const onRefresh = () => {
      api('GET', '/api/images/cv').then((d) => syncCv(d, false)).catch(() => {});
    };
    window.addEventListener('vigil-cv-refresh', onRefresh);
    return () => {
      alive = false;
      window.removeEventListener('vigil-cv-refresh', onRefresh);
    };
  }, [tool]);

  useEffect(() => {
    setNowmAreas([]);
    setNowmDrag(null);
    setEraseStrokes([]);
    setEraseErase(false);
    setCutoutAlpha('');
    setCutoutAlphaState('idle');
    cutoutAlphaImgRef.current = null;
    if (['transform', 'nowm', 'object', 'cutout', 'watermark'].includes(tool)) {
      setPreviewZoom(1);
    }
  }, [activeKey, tool]);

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
        const url = d?.alpha_png ? await tintAlphaPng(d.alpha_png).catch(() => '') : '';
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

  /* ---------- AI 任务执行与结果保存 ---------- */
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
      message.warning('人像分割模型未就绪，请在右侧面板点击「下载模型」安装（约 168 MB）');
      return;
    }
    const preItems = items;
    const options = isAuto
      ? {
        algo: nowmAlgo, auto: true, sensitivity: restoreSens,
        mode: restoreMode || 'standard', face: restoreFace !== false,
      }
      : {
        algo: nowmAlgo, radius: nowmRadius, tighten: isNowm,
        areas: isNowm ? nowmAreas : [{ type: 'stroke', png: exportEraseMaskPng() }],
      };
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
      const results = mapResultsToItems(d.results, preItems, kind, true);
      const stepLabel = TOOLS.find((t) => t.key === kind)?.label || 'AI 处理';
      setNowmAreas([]);
      setEraseStrokes([]);
      setCutoutAlpha('');
      setCutoutAlphaState('idle');
      cutoutAlphaImgRef.current = null;
      commitProcessedResults(results, preItems, stepLabel, d.failed?.length || 0);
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

  /* ---------- AI 消除 / 抠图画笔 ---------- */
  const redrawEraseDisplay = (strokes) => {
    const cv = eraseCanvasRef.current;
    if (!cv) return;
    const ctx = cv.getContext('2d');
    const base = tool === 'cutout' ? cutoutAlphaImgRef.current : null;
    replayStrokes(ctx, strokes, 'display', tool, base);
  };

  const exportEraseMaskPng = () => {
    const cv = eraseCanvasRef.current;
    if (!cv) return '';
    const off = document.createElement('canvas');
    off.width = cv.width;
    off.height = cv.height;
    const ctx = off.getContext('2d');
    replayStrokes(ctx, [...eraseStrokes, ...(eraseDrawRef.current ? [eraseDrawRef.current] : [])], 'mask', tool);
    return off.toDataURL('image/png').split(',')[1] || '';
  };

  const erasePos = (e) => {
    const cv = eraseCanvasRef.current;
    if (!cv) return null;
    const r = cv.getBoundingClientRect();
    if (!r.width || !r.height) return null;
    const k = cv.width / r.width;
    return [Math.round((e.clientX - r.left) * k), Math.round((e.clientY - r.top) * k)];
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

  /* ---------- 尺寸探测与布局计算 ---------- */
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

  const mergeLayout = useMemo(
    () => computeMergeLayout({ isMerge, tool, items, mergeNats, mergeDir, mergeGap, mergeBg, stageBox }),
    [isMerge, tool, items, mergeNats, mergeDir, mergeGap, mergeBg, stageBox],
  );

  useEffect(() => {
    const el = stageRef.current;
    if (!el) return undefined;
    const sync = () => {
      const cs = window.getComputedStyle(el);
      const padX = (parseFloat(cs.paddingLeft) || 0) + (parseFloat(cs.paddingRight) || 0);
      const padY = (parseFloat(cs.paddingTop) || 0) + (parseFloat(cs.paddingBottom) || 0);
      const w = Math.max(80, el.clientWidth - padX);
      const h = Math.max(80, el.clientHeight - padY);
      setStageBox((prev) => (Math.abs(prev.w - w) < 1 && Math.abs(prev.h - h) < 1 ? prev : { w, h }));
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

  const isPartialCrop = useCallback(() => {
    if (crop.w < 1 || crop.h < 1 || !imgNat.w) return false;
    return !(crop.x <= 0 && crop.y <= 0 && crop.w >= imgNat.w && crop.h >= imgNat.h);
  }, [crop, imgNat.w, imgNat.h]);

  const singleFit = useMemo(
    () => computeSingleFit(stageBox, imgNat, rotate, tool),
    [stageBox, imgNat, rotate, tool],
  );

  useEffect(() => {
    if (!isBrushTool) return;
    redrawEraseDisplay([...eraseStrokes, ...(eraseDrawRef.current ? [eraseDrawRef.current] : [])]);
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

  /* ---------- 文件入列 / 交棒 / 移除 ---------- */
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
  }, [initialIn, initialIns]); // eslint-disable-line react-hooks/exhaustive-deps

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
    resetHistory();
  };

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

  /* ---------- 通用处理提交 ---------- */
  const markResults = useCallback((failedList) => {
    const failByName = new Map();
    (failedList || []).forEach((f) => {
      if (!failByName.has(f.name)) failByName.set(f.name, f.error || '处理失败');
    });
    setItems((prev) => {
      if (failByName.size === 0) return prev.map((it) => ({ ...it, status: 'ok', error: '' }));
      return prev.map((it) => (failByName.has(it.name)
        ? { ...it, status: 'fail', error: failByName.get(it.name) }
        : { ...it, status: 'ok', error: '' }));
    });
  }, []);

  const runProcess = async (delivery = 'preview') => {
    if (!items.length) { message.warning('请先添加图片'); return; }
    const mode = delivery === 'zip' ? 'zip' : (delivery === 'folder' ? 'folder' : 'preview');
    const stepLabel = toolMeta?.label || '处理';
    const preItems = items;
    setBusy(true);
    setBusyLabel(mode === 'preview' ? `应用「${stepLabel}」中…` : (mode === 'folder' ? '保存中…' : '处理中…'));
    if (mode !== 'preview') setLastResult(null);
    setItems((prev) => prev.map((it) => ({ ...it, status: 'pending', error: '' })));
    try {
      const body = {
        files: preItems.map((it) => ({ name: it.name, data: it.data })),
        options: buildProcessOptions({
          tool, isMerge, stripExif, format, quality,
          resizeMode, resizeValue, noUpscale,
          wmText, wmImage, wmPos, wmX, wmY, wmOpacity, wmFontSize, wmScale, imgNat,
          isPartialCrop: isPartialCrop(), crop, rotate, flip, adjust, radius,
          padT, padB, padL, padR, padBg,
          mergeDir, mergeGap, mergeBg, mergeDelay,
        }),
        delivery: mode,
      };
      if (mode === 'folder') {
        const dir = (targetDir || '').trim();
        if (dir) body.target_dir = dir;
      }
      const d = await api('POST', '/api/images/process', body);
      if (mode === 'preview' && Array.isArray(d.results)) {
        const results = mapResultsToItems(d.results, preItems, tool, false);
        if (tool === 'adjust') setAdjust({ ...DEFAULT_ADJUST });
        else if (tool === 'transform') { setRotate(0); setFlip(null); }
        commitProcessedResults(results, preItems, stepLabel, d.failed?.length || 0);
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
      setWmScale(100);
      const probe = new Image();
      probe.onload = () => setWmImgNat({ w: probe.naturalWidth, h: probe.naturalHeight });
      probe.src = url;
    } catch (e) {
      message.error(e.message);
    }
  };

  /* ---------- 水印 / 去水印 / 裁剪拖拽 ---------- */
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
    setRotate((r) => (((Number(r) + delta) % 360) + 360) % 360);
    if (tool !== 'transform') setTool('transform');
  };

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
    return {
      x: Math.max(0, Math.min(imgNat.w, ((ix + lw / 2) / lw) * imgNat.w)),
      y: Math.max(0, Math.min(imgNat.h, ((iy + lh / 2) / lh) * imgNat.h)),
    };
  };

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
        if (cur && cur.w >= 4 && cur.h >= 4) setNowmAreas((prev) => [...prev, cur]);
        return null;
      });
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  };

  const beginDrag = (mode) => (e) => {
    e.stopPropagation();
    e.preventDefault();
    if (tool !== 'transform' || !imgNat.w) return;
    const p = stagePoint(e);
    if (!p) return;
    cropDrag.current = { mode, startX: p.x, startY: p.y, origin: { ...crop } };
    if (mode === 'new') setCrop({ x: p.x, y: p.y, w: 1, h: 1 });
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

  const resetCrop = useCallback(() => {
    const ratio = getRatioValue(cropRatio);
    setCrop(ratio
      ? applyPresetToCrop(ratio, imgNat, null)
      : { x: 0, y: 0, w: imgNat.w, h: imgNat.h });
  }, [cropRatio, imgNat]);

  const setRatio = (key) => {
    setCropRatio(key);
    const ratio = getRatioValue(key);
    if (imgNat.w) {
      setCrop(ratio
        ? applyPresetToCrop(ratio, imgNat, null)
        : { x: 0, y: 0, w: imgNat.w, h: imgNat.h });
    }
  };

  /* ---------- 快捷键与剪贴板粘贴 ---------- */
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
    if (tool === 'transform') resetCrop();
  }, [isBrushTool, eraseStrokes, tool, nowmAreas, histRef, undoHistory, resetCrop]);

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

  /* ---------- 派生视图数据 ---------- */
  const adjustCssFilter = useMemo(() => buildAdjustCssFilter(tool, adjust), [tool, adjust]);
  const canZoomTool = ['compress', 'format', 'resize', 'adjust', 'rounded', 'pad', 'perler', 'pixelate'].includes(tool);
  const previewTransform = useMemo(() => buildPreviewTransform(tool, rotate, flip), [tool, rotate, flip]);

  const previewStyle = {
    transform: previewTransform || 'none',
    transformOrigin: 'center center',
    transition: 'transform .2s ease',
    borderRadius: tool === 'rounded' && imgNat.w
      ? `${Math.min(radius, Math.floor(imgNat.w / 2), Math.floor(imgNat.h / 2)) * roundScale}px`
      : undefined,
  };

  const cropBoxStyle = useMemo(() => {
    if (!imgNat.w || !active || tool !== 'transform' || crop.w < 1) return null;
    return {
      left: `${(crop.x / imgNat.w) * 100}%`,
      top: `${(crop.y / imgNat.h) * 100}%`,
      width: `${(crop.w / imgNat.w) * 100}%`,
      height: `${(crop.h / imgNat.h) * 100}%`,
    };
  }, [imgNat.w, imgNat.h, active, tool, crop.x, crop.y, crop.w, crop.h]);

  const aiCompareInfo = useMemo(() => {
    if (!active) return null;
    const hit = aiCompareMap.find((m) => m.key === active.key);
    if (hit?.originalUrl) return { originalUrl: hit.originalUrl };
    if (active.origUrl && active.origUrl !== active.url) return { originalUrl: active.origUrl };
    return null;
  }, [active, aiCompareMap]);

  const compareActive = !isMerge && compareOn && !!aiCompareInfo && !busy;
  const activeGroup = useMemo(
    () => TOOL_GROUPS.find((g) => g.items.some((t) => t.key === tool)) || TOOL_GROUPS[0],
    [tool],
  );
  const hasUnsaved = lastResult?.saved === false;
  const hasModified = useMemo(
    () => items.some((it) => it.origUrl && it.origUrl !== it.url),
    [items],
  );

  const paramsProps = {
    tool, toolMeta, active,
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
    cutoutAlphaState, cvCutout,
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
            <Button
              size="small"
              icon={<UndoOutlined />}
              disabled={!canUndoHist && !(isBrushTool ? eraseStrokes.length : nowmAreas.length)}
              onClick={undoLast}
              title="撤销 (Ctrl+Z)"
            >
              撤销
            </Button>
            <Button
              size="small"
              icon={<RedoOutlined />}
              disabled={!canRedoHist}
              onClick={redoHistory}
              title="重做 (Ctrl+Shift+Z)"
            >
              重做
            </Button>
            <Button type="primary" icon={<PlusOutlined />} onClick={() => inputRef.current?.click()}>
              添加图片
            </Button>
          </>
        )}
      />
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
        <HistoryPopover
          mode="steps"
          steps={histStack}
          activeIdx={histIdx}
          canUndo={canUndoHist}
          canRedo={canRedoHist}
          hasModified={hasModified}
          onJump={jumpHistory}
          onUndo={undoHistory}
          onRedo={redoHistory}
          onRestore={restoreOriginals}
        />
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
        <ImageStage
          stageRef={stageRef}
          layerRef={layerRef}
          imgRef={imgRef}
          eraseCanvasRef={eraseCanvasRef}
          brushCircleRef={brushCircleRef}
          dragOver={dragOver}
          setDragOver={setDragOver}
          addFiles={addFiles}
          onPickClick={() => inputRef.current?.click()}
          active={active}
          items={items}
          setActiveKey={setActiveKey}
          removeItem={removeItem}
          clearAll={clearAll}
          tool={tool}
          isMerge={isMerge}
          isBrushTool={isBrushTool}
          mergeLayout={mergeLayout}
          mergeNats={mergeNats}
          runCurrent={runCurrent}
          stageBox={stageBox}
          imgNat={imgNat}
          setImgNat={setImgNat}
          setRoundScale={setRoundScale}
          padT={padT}
          padR={padR}
          padB={padB}
          padL={padL}
          padBg={padBg}
          compareActive={compareActive}
          aiCompareInfo={aiCompareInfo}
          aiComparePos={aiComparePos}
          setAiComparePos={setAiComparePos}
          compareOn={compareOn}
          setCompareOn={setCompareOn}
          singleFit={singleFit}
          canZoomTool={canZoomTool}
          previewZoom={previewZoom}
          setPreviewZoom={setPreviewZoom}
          previewStyle={previewStyle}
          adjustCssFilter={adjustCssFilter}
          beginDrag={beginDrag}
          beginNowmDrag={beginNowmDrag}
          nowmAreas={nowmAreas}
          setNowmAreas={setNowmAreas}
          nowmDrag={nowmDrag}
          busy={busy}
          beginErasePaint={beginErasePaint}
          moveErasePaint={moveErasePaint}
          endErasePaint={endErasePaint}
          eraseSize={eraseSize}
          eraseStrokes={eraseStrokes}
          setEraseStrokes={setEraseStrokes}
          wmText={wmText}
          wmImage={wmImage}
          wmX={wmX}
          wmY={wmY}
          wmOpacity={wmOpacity}
          wmFontSize={wmFontSize}
          wmScale={wmScale}
          wmImgNat={wmImgNat}
          beginWmDrag={beginWmDrag}
          crop={crop}
          cropBoxStyle={cropBoxStyle}
          rotate={rotate}
          hasModified={hasModified}
          hasUnsaved={hasUnsaved}
        />
        <ImageInspector
          toolMeta={toolMeta}
          lastResult={lastResult}
          okCount={okCount}
          failCount={failCount}
          itemsCount={items.length}
          activePreset={activePreset}
          applyPreset={applyPreset}
          paramsProps={paramsProps}
          busy={busy}
          isMerge={isMerge}
          runCurrent={runCurrent}
          savingResults={savingResults}
          hasUnsaved={hasUnsaved}
          saveAiResults={saveAiResults}
          dataDir={dataDir}
          targetDir={targetDir}
          setTargetDir={setTargetDir}
          pickFolder={pickFolder}
        />
      </div>
    </div>
  );
}
