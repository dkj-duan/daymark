import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { usePagePending } from '../components/PagePreparation.jsx';
import { App as AntApp, Button } from 'antd';
import {
  PictureOutlined, PlusOutlined, RedoOutlined, UndoOutlined,
} from '@ant-design/icons';
import { createMediaDraft } from '../features/media/createMediaDraft.js';
import { controlMediaTask, submitMediaTask, waitForMediaTask } from '../hooks/useMediaTaskPoll.js';
import { api } from '../lib/api.js';
import { stripInParam } from '../features/files/fmShared.jsx';
import PageHead from '../components/PageHead.jsx';
import SegTabs from '../components/SegTabs.jsx';
import HistoryPopover from '../features/media/HistoryPopover.jsx';
import '../styles/images.css';
import {
  AI_LABELS, AI_TOOLS, ACCEPT, MAX_FILES, PRESETS, TOOLS, TOOL_GROUPS,
} from './images/constants.jsx';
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
import useImageExport from './images/hooks/useImageExport.js';
import BusyOverlay from './images/components/BusyOverlay.jsx';
import ImageExportStatus from './images/components/ImageExportStatus.jsx';
import ImageStage from './images/components/ImageStage.jsx';
import ImageInspector from './images/components/ImageInspector.jsx';

const useDraft = createMediaDraft();
const draftUrl = '/api/images/draft';
const imageRef = (item) => ({ name: item.name, ref: item.ref });

function createSession() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, '0')).join('');
}

function originalItem(item) {
  return { ...item, origName: item.name, origRef: item.ref, origUrl: item.url,
    origThumbUrl: item.thumbUrl, origSize: item.size, origWidth: item.width, origHeight: item.height,
    key: item.ref, status: 'pending', error: '' };
}

/**
 * 图片处理：顶栏分类 + 子工具与历史条 + 左侧画布舞台 + 右侧专注参数坞。
 */
export default function ImagesPage({ initialIn, initialIns }) {
  const { message } = AntApp.useApp();
  const inputRef = useRef(null);
  const consumedInput = useRef(null);
  const imgRef = useRef(null);
  const layerRef = useRef(null);
  const stageRef = useRef(null);
  const [stageBox, setStageBox] = useState({ w: 0, h: 0 });
  const [mergeNats, setMergeNats] = useState({});
  const [roundScale, setRoundScale] = useState(1);

  const [tool, setTool] = useDraft('tool', 'compress');
  const [session, setSession] = useDraft('session', createSession);
  const [selectedKeys, setSelectedKeys] = useDraft('selectedKeys', []);
  const [applyScope, setApplyScope] = useDraft('applyScope', 'current');
  const [exportedRefs, setExportedRefs] = useDraft('exportedRefs', []);
  const imageExport = useImageExport(message, (refs) => {
    setExportedRefs((prev) => [...new Set([...prev, ...refs])]);
  });
  const [activeJob, setActiveJob] = useDraft('activeJob', '');
  const [cancelState, setCancelState] = useDraft('cancelState', '');
  const [items, setItems] = useDraft('items', []);
  const [activeKey, setActiveKey] = useDraft('activeKey', null);
  const stateRef = useRef({});
  const [busy, setBusy] = useDraft('busy', false);
  const [busyLabel, setBusyLabel] = useDraft('busyLabel', '处理中');
  const [importStatus, setImportStatus] = useDraft('importStatus', '');
  const [dragOver, setDragOver] = useState(false);
  const [targetDir, setTargetDir] = useState('');
  const [dataDir, setDataDir] = useState('');
  const [lastResult, setLastResult] = useDraft('lastResult', null);
  const [sample, setSample] = useState(null);

  // 拼豆效果
  const [perlerBeads, setPerlerBeads] = useDraft('perlerBeads', 58);
  const [perlerPalette, setPerlerPalette] = useDraft('perlerPalette', '48');
  const [perlerBoard, setPerlerBoard] = useDraft('perlerBoard', 'cream');
  const [perlerBeadPx, setPerlerBeadPx] = useDraft('perlerBeadPx', 24);
  const [perlerChart, setPerlerChart] = useDraft('perlerChart', false);
  const [perlerDither, setPerlerDither] = useDraft('perlerDither', false);
  const [perlerSat, setPerlerSat] = useDraft('perlerSat', 1.2);
  const [perlerMaxColors, setPerlerMaxColors] = useDraft('perlerMaxColors', 0);

  // 像素图
  const [pixelBlocks, setPixelBlocks] = useDraft('pixelBlocks', 128);
  const [pixelColors, setPixelColors] = useDraft('pixelColors', '32');
  const [pixelDither, setPixelDither] = useDraft('pixelDither', false);
  const [pixelGrid, setPixelGrid] = useDraft('pixelGrid', false);
  const [pixelCell, setPixelCell] = useDraft('pixelCell', 8);
  const [pixelSat, setPixelSat] = useDraft('pixelSat', 1.15);

  // 去水印与 AI 引擎可用性
  const [nowmAreas, setNowmAreas] = useDraft('nowmAreas', []);
  const [nowmAlgo, setNowmAlgo] = useDraft('nowmAlgo', 'lama');
  const [nowmRadius, setNowmRadius] = useDraft('nowmRadius', 4);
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

  // 旧照修复与滑动对比
  const [restoreSens, setRestoreSens] = useDraft('restoreSens', 28);
  const [restoreMode, setRestoreMode] = useDraft('restoreMode', 'standard');
  const [restoreFace, setRestoreFace] = useDraft('restoreFace', true);
  const [aiCompareMap, setAiCompareMap] = useDraft('aiCompareMap', []);
  const [compareOn, setCompareOn] = useDraft('compareOn', true);
  const [aiComparePos, setAiComparePos] = useDraft('aiComparePos', 50);

  // AI 消除 / 抠图画笔
  const [eraseStrokes, setEraseStrokes] = useDraft('eraseStrokes', []);
  const [eraseSize, setEraseSize] = useDraft('eraseSize', 40);
  const [eraseErase, setEraseErase] = useDraft('eraseErase', false);
  const eraseDrawRef = useRef(null);
  const eraseCanvasRef = useRef(null);
  const brushCircleRef = useRef(null);
  const [installingCv, setInstallingCv] = useState(false);
  const hasPicker = typeof window !== 'undefined' && !!window.pywebview?.api?.pick_folder;

  // 基础参数
  const [quality, setQuality] = useDraft('quality', 80);
  const [format, setFormat] = useDraft('format', 'keep');
  const [stripExif, setStripExif] = useDraft('stripExif', true);
  const [adjust, setAdjust] = useDraft('adjust', () => ({ ...DEFAULT_ADJUST }));
  const [previewZoom, setPreviewZoom] = useDraft('previewZoom', 1);
  const [resizeMode, setResizeMode] = useDraft('resizeMode', 'longest');
  const [resizeValue, setResizeValue] = useDraft('resizeValue', 1920);
  const [noUpscale, setNoUpscale] = useDraft('noUpscale', true);
  const [wmText, setWmText] = useDraft('wmText', '');
  const [wmPos] = useDraft('wmPos', 'bottom-right');
  const [wmX, setWmX] = useDraft('wmX', 62);
  const [wmY, setWmY] = useDraft('wmY', 72);
  const [wmOpacity, setWmOpacity] = useDraft('wmOpacity', 45);
  const [wmFontSize, setWmFontSize] = useDraft('wmFontSize', 32);
  const [wmImage, setWmImage] = useDraft('wmImage', null);
  const [wmImgNat, setWmImgNat] = useDraft('wmImgNat', { w: 0, h: 0 });
  const [wmScale, setWmScale] = useDraft('wmScale', 100);
  const [cropIdentity, setCropIdentity] = useDraft('cropIdentity', '');
  const [crop, setCrop] = useDraft('crop', { x: 0, y: 0, w: 0, h: 0 });
  const [cropRatio, setCropRatio] = useDraft('cropRatio', 'free');
  const [rotate, setRotate] = useDraft('rotate', 0);
  const [flip, setFlip] = useDraft('flip', null);
  const [radius, setRadius] = useDraft('radius', 16);
  const [padT, setPadT] = useDraft('padT', 40);
  const [padB, setPadB] = useDraft('padB', 40);
  const [padL, setPadL] = useDraft('padL', 40);
  const [padR, setPadR] = useDraft('padR', 40);
  const [padBg, setPadBg] = useDraft('padBg', '#ffffff');
  const [mergeDir, setMergeDir] = useDraft('mergeDir', 'vertical');
  const [mergeGap, setMergeGap] = useDraft('mergeGap', 8);
  const [mergeBg, setMergeBg] = useDraft('mergeBg', '#ffffff');
  const [mergeDelay, setMergeDelay] = useDraft('mergeDelay', 120);

  const active = useMemo(() => items.find((x) => x.key === activeKey) || items[0] || null, [items, activeKey]);
  const imgNat = useMemo(() => ({ w: active?.width || 0, h: active?.height || 0 }),
    [active?.width, active?.height]);
  const isMerge = tool.startsWith('merge_');
  const selected = items.filter((item) => selectedKeys.includes(item.key));
  const appliesFocused = ['nowm', 'object'].includes(tool) || (tool === 'cutout' && !!eraseStrokes.length);
  const scope = appliesFocused || items.length < 2 ? 'current' : applyScope;
  const current = active ? [active] : [];
  const targets = scope === 'all' ? items : scope === 'selected' ? selected : current;
  const saveScope = items.length < 2 ? 'current' : applyScope;
  const saveTargets = saveScope === 'all' ? items : saveScope === 'selected' ? selected : current;
  useEffect(() => {
    if (!active || isMerge) return undefined;
    const index = items.indexOf(active);
    const neighbours = [items[index - 1], items[index + 1]].filter(Boolean);
    if (!neighbours.length) return undefined;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      for (const item of neighbours) {
        const url = item.url.replace('&kind=animation', '');
        void fetch(url, { signal: controller.signal }).catch(() => {});
      }
    }, 350);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [active, items, isMerge]);
  const sampleKey = JSON.stringify([active?.ref, tool, format, quality, stripExif]);
  const displayedActive = sample?.key === sampleKey ? { ...active, url: sample.url } : active;
  const toggleSelected = (key) => {
    setSelectedKeys((prev) => prev.includes(key) ? prev.filter((id) => id !== key) : [...prev, key]);
    setApplyScope('selected');
  };
  const sendDraft = (action, data = {}) => api('POST', `${draftUrl}/${action}`, { session, ...data });
  const waitDraft = async (start, label) => {
    setCancelState('');
    setActiveJob(start.job_id);
    try {
      const task = await waitForMediaTask(`${draftUrl}/progress`, start.job_id, (state) => {
        setBusyLabel(state.status === 'queued' ? `${label} · 排队中` : `${label} ${state.percent}%`);
      });
      return task.result;
    } finally {
      setActiveJob('');
      setCancelState('');
    }
  };

  const cancelJob = async () => {
    if (!activeJob || cancelState) return;
    setCancelState('requesting');
    try {
      await controlMediaTask(activeJob, 'cancel');
      setCancelState((state) => state === 'requesting' ? 'requested' : state);
    } catch (error) {
      setCancelState('');
      message.error(error.message);
    }
  };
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

  const commitProcessedResults = useCallback((results, preItems, stepLabel, outcome) => {
    const nextCompare = buildCompareMap(results, preItems);
    const nextRes = {
      operation: 'apply',
      count: outcome.count,
      failed: outcome.failed,
    };
    const nextKey = results.some((item) => item.key === stateRef.current.activeKey)
      ? stateRef.current.activeKey : results[0]?.key || null;
    setItems(results);
    setActiveKey(nextKey);
    setAiCompareMap(nextCompare);
    setCompareOn(false);
    setLastResult(nextRes);
    commitHistory({
      items: results,
      activeKey: nextKey,
      eraseStrokes: [],
      nowmAreas: [],
      aiCompareMap: nextCompare,
      compareOn: false,
      lastResult: nextRes,
      label: stepLabel,
    });
  }, [commitHistory]);

  const runCurrent = () => {
    if (!isMerge && !targets.length) { message.info('请勾选要处理的图片'); return; }
    if (tool === 'pixelate' || tool === 'perler' || AI_TOOLS.includes(tool)) return runEffect(tool);
    return isMerge ? exportImages() : applyImages();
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
      ref: it.origRef || it.ref,
      thumbUrl: it.origThumbUrl || it.thumbUrl,
      width: it.origWidth || it.width,
      height: it.origHeight || it.height,
      url: it.origUrl || it.url,
      size: it.origSize || it.size,
      status: 'pending',
      error: '',
    }));
    setSelectedKeys([]);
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
    if (tool !== 'cutout' || !active?.ref || !cvCutout || busy || active.effect === 'cutout') {
      return undefined;
    }
    let alive = true;
    setCutoutAlphaState('loading');
    const t = setTimeout(() => {
      sendDraft('alpha', { ref: active.ref }).then(({ url }) => {
        if (!alive) return;
        const img = new Image();
        img.onload = () => {
          if (!alive) return;
          cutoutAlphaImgRef.current = img;
          setCutoutAlpha(url);
          setCutoutAlphaState('ok');
        };
        img.onerror = () => { if (alive) setCutoutAlphaState('fail'); };
        img.src = url;
      }).catch(() => { if (alive) setCutoutAlphaState('fail'); });
    }, 150);
    return () => { alive = false; clearTimeout(t); };
  }, [session, tool, active?.ref, active?.effect, cvCutout, busy]); // eslint-disable-line react-hooks/exhaustive-deps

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
  const runEffect = async (kind) => {
    if (busy || !targets.length) return;
    const needsCv = AI_TOOLS.includes(kind);
    if (needsCv && !cvReady) { message.warning('AI 引擎未就绪，请先安装'); return; }
    if (kind === 'nowm' && !nowmAreas.length) {
      message.warning('请先在预览图上拖拽框选水印区域'); return;
    }
    if (kind === 'object' && !eraseStrokes.length) {
      message.warning('请先在预览图上涂抹要处理的区域'); return;
    }
    if (kind === 'cutout' && !cvCutout) {
      message.warning('人像分割模型未就绪，请在右侧面板下载模型'); return;
    }
    const brush = eraseStrokes.filter((stroke) => stroke.points?.length);
    const params = {
      restore: { algo: nowmAlgo, auto: true, sensitivity: restoreSens, mode: restoreMode, face: restoreFace },
      nowm: { algo: nowmAlgo, radius: nowmRadius, tighten: true, areas: nowmAreas },
      object: { algo: nowmAlgo, radius: nowmRadius, areas: [], brush },
      cutout: { strokes: brush },
      pixelate: { blocks: pixelBlocks, colors: pixelColors, dither: pixelDither,
        grid: pixelGrid, cell: pixelCell, saturation: pixelSat },
      perler: { beads: perlerBeads, palette: perlerPalette, board: perlerBoard,
        bead_px: perlerBeadPx, chart: perlerChart, dither: perlerDither,
        saturation: perlerSat, max_colors: perlerMaxColors },
    };
    const label = TOOLS.find((entry) => entry.key === kind)?.label || '图片处理';
    const processing = AI_LABELS[kind] || `${label}生成中`;
    if (kind === 'perler' && perlerChart && items.length + targets.length > MAX_FILES) {
      message.warning(`拼豆图纸会额外添加 ${targets.length} 张，请先腾出队列空间`);
      return;
    }
    setBusy(true);
    setBusyLabel(processing);
    try {
      const start = await submitMediaTask(`${draftUrl}/effect`, {
        session, files: targets.map(imageRef), tool: kind, options: params[kind],
      });
      const result = await waitDraft(start, processing);
      const results = mapResultsToItems(result.results, items, kind);
      setNowmAreas([]);
      setEraseStrokes([]);
      commitProcessedResults(results, items, label, result);
      if (result.failed?.length) message.warning(`已应用 ${result.count} 张，失败 ${result.failed.length} 张：${result.failed[0].error}`);
      else message.success(`已应用「${label}」`);
    } catch (error) {
      reportOperationFailure('apply', error);
    } finally {
      setBusy(false);
      setBusyLabel('');
    }
  };

  /* ---------- AI 消除 / 抠图画笔 ---------- */
  const redrawEraseDisplay = (strokes) => {
    const cv = eraseCanvasRef.current;
    if (!cv) return;
    const ctx = cv.getContext('2d');
    const base = tool === 'cutout' ? cutoutAlphaImgRef.current : null;
    const sx = cv.width / imgNat.w;
    const sy = cv.height / imgNat.h;
    replayStrokes(ctx, strokes.map((stroke) => ({
      ...stroke,
      size: stroke.size * sx,
      points: stroke.points.map(([x, y]) => [x * sx, y * sy]),
    })), 'display', tool, base);
  };

  const erasePos = (e) => {
    const cv = eraseCanvasRef.current;
    if (!cv) return null;
    const r = cv.getBoundingClientRect();
    if (!r.width || !r.height) return null;
    return [Math.round((e.clientX - r.left) * imgNat.w / r.width),
      Math.round((e.clientY - r.top) * imgNat.h / r.height)];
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
    setMergeNats(Object.fromEntries(items.map((item) => [item.key, { w: item.width, h: item.height }])));
    return undefined;
  }, [items, isMerge]);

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
      if (imgNat.w) setRoundScale(el.clientWidth / imgNat.w);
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
  const resetDraft = useCallback(() => {
    setItems([]);
    setActiveKey(null);
    setLastResult(null);
    setAiCompareMap([]);
    setCompareOn(false);
    setEraseStrokes([]);
    setNowmAreas([]);
    setSelectedKeys([]);
    setApplyScope('current');
    setExportedRefs([]);
    setWmImage(null);
    setSession(createSession());
    resetHistory();
  }, [resetHistory, setItems, setActiveKey, setLastResult, setAiCompareMap, setCompareOn, setEraseStrokes,
    setNowmAreas, setSelectedKeys, setApplyScope, setExportedRefs, setWmImage, setSession]);

  const handleDraftError = (error) => {
    if (error.status === 410) resetDraft();
    message.error(error.message);
  };

  const reportOperationFailure = (operation, error) => {
    if (error.name === 'AbortError') {
      setLastResult({ operation, cancelled: true });
      message.info(error.message);
    } else {
      if (error.status !== 410) setLastResult({ operation, error: error.message });
      handleDraftError(error);
    }
  };

  useEffect(() => {
    if (!items.length) return undefined;
    let alive = true;
    const touch = () => api('POST', `${draftUrl}/touch`, { session }).catch((error) => {
      if (!alive || error.status !== 410) return;
      resetDraft();
      message.warning(error.message);
    });
    touch();
    const timer = setInterval(touch, 5 * 60_000);
    return () => { alive = false; clearInterval(timer); };
  }, [session, items.length > 0, message, resetDraft]);

  const importOne = async (file) => {
    const path = typeof file === 'string' ? file : file.path;
    if (path) {
      if (typeof file !== 'string') await api('POST', '/api/paths/allow', { path });
      return sendDraft('import', { path });
    }
    const query = new URLSearchParams({ session, name: file.name });
    const response = await fetch(`/api/images/draft-upload?${query}`, {
      method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: file,
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || '图片导入失败');
    return data;
  };

  const addFiles = async (files) => {
    if (busy) return;
    const all = Array.from(files || []);
    if (!all.length) return;
    setBusy(true);
    try {
      const batch = all.slice(0, Math.max(0, MAX_FILES - items.length));
      if (batch.length < all.length) message.warning(`最多保留 ${MAX_FILES} 张`);
      const next = [];
      for (const [index, file] of batch.entries()) {
        setImportStatus(`正在导入 ${index + 1}/${batch.length}`);
        try {
          const item = originalItem(await importOne(file));
          next.push(item);
          setItems((prev) => [...prev, item]);
          setActiveKey((prev) => prev || item.key);
        } catch (error) { message.error(error.message); }
      }
      if (next.length) {
        const merged = [...items, ...next];
        const key = stateRef.current.activeKey || merged[0].key;
        commitHistory({ ...stateRef.current, items: merged, activeKey: key, label: `导入 ${next.length} 张` });
      }
    } finally {
      setBusy(false);
      setImportStatus('');
    }
  };

  const pickFiles = async () => {
    const picker = window.pywebview?.api?.pick_note_files;
    if (!picker) { inputRef.current?.click(); return; }
    try {
      const paths = await picker();
      const files = Array.isArray(paths) ? paths : paths ? [paths] : [];
      for (const path of files) await api('POST', '/api/paths/allow', { path });
      await addFiles(files);
    } catch (error) {
      message.error(error.message);
    }
  };

  useEffect(() => {
    const paths = initialIns?.length ? initialIns : initialIn ? [initialIn] : [];
    if (!paths.length || busy) return;
    const signature = JSON.stringify(paths);
    if (signature === consumedInput.current) return;
    consumedInput.current = signature;
    stripInParam();
    void addFiles(paths);
  }, [initialIn, initialIns, busy]); // eslint-disable-line react-hooks/exhaustive-deps

  const removeItem = (key) => {
    if (busy) return;
    setSelectedKeys((prev) => prev.filter((id) => id !== key));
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

  const clearAll = async () => {
    if (busy) return;
    if (imageExport.task) { message.info('请等待后台导出结束后再清空草稿'); return; }
    try {
      await sendDraft('clear');
      resetDraft();
      imageExport.reset();
    } catch (error) {
      handleDraftError(error);
    }
  };

  useEffect(() => {
    const identity = `${active?.ref || ''}:${tool}`;
    if (identity === cropIdentity) return;
    setCropIdentity(identity);
    const ratio = getRatioValue(cropRatio);
    setCrop(ratio && active
      ? applyPresetToCrop(ratio, imgNat, null)
      : { x: 0, y: 0, w: imgNat.w, h: imgNat.h });
  }, [active?.key, active?.ref, tool]); // eslint-disable-line react-hooks/exhaustive-deps

  const toolOptions = () => buildProcessOptions({
    tool, isMerge, stripExif, format, quality,
    resizeMode, resizeValue, noUpscale,
    wmText, wmImage, wmPos, wmX, wmY, wmOpacity, wmFontSize, wmScale, imgNat,
    isPartialCrop: isPartialCrop(), crop, rotate, flip, adjust, radius,
    padT, padB, padL, padR, padBg,
    mergeDir, mergeGap, mergeBg, mergeDelay,
  });

  const exportImages = (delivery = 'folder', direct = false) => {
    if (busy || imageExport.task) return;
    const scope = isMerge ? items : saveTargets;
    if (!scope.length) { message.info('请先勾选要导出的图片'); return; }
    const operation = isMerge ? 'merge' : delivery === 'zip' ? 'zip' : 'save';
    return imageExport.start({
      session, files: scope.map(imageRef), options: isMerge || direct ? toolOptions() : {},
      apply_options: direct, tool, delivery, target_dir: (targetDir || '').trim(),
    }, operation, direct);
  };

  const applyImages = async (sampleOnly = false) => {
    const images = sampleOnly ? current : targets;
    if (busy || !images.length) return;
    const label = toolMeta?.label || '处理';
    setBusy(true);
    setBusyLabel(sampleOnly ? '正在生成压缩样图' : `正在应用「${label}」`);
    try {
      const payload = { files: images.map(imageRef), options: toolOptions(), delivery: 'preview',
        preview_refs: active ? [active.ref] : [] };
      if (imgNat.w && imgNat.h) payload.basis = [imgNat.w, imgNat.h];
      const result = await sendDraft('edit', payload);
      if (sampleOnly) {
        setSample({ key: sampleKey, url: result.results[0].url });
        return;
      }
      const versions = mapResultsToItems(result.results, items, tool);
      if (tool === 'adjust') setAdjust({ ...DEFAULT_ADJUST });
      if (tool === 'transform') { setRotate(0); setFlip(null); }
      commitProcessedResults(versions, items, label, result);
      if (result.failed?.length) message.warning(`已应用 ${result.count} 张，失败 ${result.failed.length} 张：${result.failed[0].error}`);
      else message.success(`已应用「${label}」`);
    } catch (error) {
      if (sampleOnly) handleDraftError(error);
      else reportOperationFailure('apply', error);
    } finally {
      setBusy(false);
      setBusyLabel('');
    }
  };

  const saveAiResults = (mode = 'folder') => exportImages(mode);
  const shortcutActions = useRef(null);
  shortcutActions.current = { apply: runCurrent, save: saveAiResults };

  const pickFolder = async () => {
    if (hasPicker) {
      const dir = await window.pywebview.api.pick_folder();
      if (dir) setTargetDir(dir);
      return;
    }
    message.info('浏览器模式请粘贴目标文件夹完整路径');
  };

  const onWmFile = async (file) => {
    if (!file || busy) return;
    setBusy(true);
    setBusyLabel('正在导入水印');
    try {
      const item = await importOne(file);
      setWmImage(item);
      setWmImgNat({ w: item.width, h: item.height });
    } catch (error) {
      handleDraftError(error);
    } finally {
      setBusy(false);
      setBusyLabel('');
    }
  };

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
      if (busy) return;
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
        if (items.length) shortcutActions.current.save();
        return;
      }
      if (e.key === 'Escape' && tool === 'transform') {
        resetCrop();
        return;
      }
      if (e.key === 'Enter' && items.length && !e.target?.closest?.('button, [role=button]')) {
        e.preventDefault();
        shortcutActions.current.apply();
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
  const unsavedCount = items.filter((item) => item.ref !== item.origRef && !exportedRefs.includes(item.ref)).length;
  const hasUnsaved = unsavedCount > 0;
  const activeModified = !!active && active.ref !== active.origRef;
  const activeExported = activeModified && exportedRefs.includes(active.ref);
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
              disabled={busy || !canRedoHist}
              onClick={redoHistory}
              title="重做 (Ctrl+Shift+Z)"
            >
              重做
            </Button>
            <Button type="primary" icon={<PlusOutlined />} onClick={pickFiles} disabled={busy}>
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
          onJump={(index) => { if (!busy) jumpHistory(index); }}
          onUndo={() => { if (!busy) undoHistory(); }}
          onRedo={() => { if (!busy) redoHistory(); }}
          onRestore={() => { if (!busy) restoreOriginals(); }}
        />
      </div>
      <ImageExportStatus {...imageExport} />
      {importStatus && <div className="img-sample-status" role="status">{importStatus}</div>}
      {displayedActive !== active && (
        <div className="img-sample-status">
          <span>当前图片的压缩样图</span>
          <Button size="small" type="link" onClick={() => setSample(null)}>返回工作图</Button>
        </div>
      )}
      <BusyOverlay busy={busy && !importStatus} busyLabel={busyLabel} cancelState={cancelState}
        onCancel={activeJob ? cancelJob : null} />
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
          onPickClick={pickFiles}
          active={displayedActive}
          items={items}
          setActiveKey={setActiveKey}
          selectedKeys={selectedKeys}
          toggleSelected={toggleSelected}
          allowSelection={!isMerge && !busy}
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
          hasModified={activeModified}
          activeExported={activeExported}
        />
        <ImageInspector
          toolMeta={toolMeta}
          lastResult={lastResult}
          itemsCount={items.length}
          activePreset={activePreset}
          applyPreset={applyPreset}
          paramsProps={paramsProps}
          busy={busy}
          isMerge={isMerge}
          runCurrent={runCurrent}
          savingResults={!!imageExport.task}
          hasUnsaved={hasUnsaved}
          saveAiResults={saveAiResults}
          unsavedCount={unsavedCount}
          selectedCount={selected.length}
          appliesFocused={appliesFocused}
          applyScope={scope}
          saveScope={saveScope}
          saveCount={saveTargets.length}
          previewSample={tool === 'compress' ? () => applyImages(true) : null}
          directExport={tool === 'compress' ? () => exportImages('folder', true) : null}
          setApplyScope={setApplyScope}
          targetsCount={targets.length}
          dataDir={dataDir}
          targetDir={targetDir}
          setTargetDir={setTargetDir}
          pickFolder={pickFolder}
        />
      </div>
    </div>
  );
}
