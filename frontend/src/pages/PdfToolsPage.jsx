import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { usePagePending } from '../components/PagePreparation.jsx';
import {
  App as AntApp, Button, Input, Progress, Space, Tag, Tooltip,
} from 'antd';
import {
  ArrowDownOutlined, ArrowUpOutlined, ClearOutlined, ExportOutlined,
  FileAddOutlined, FilePdfOutlined, FolderOpenOutlined, LockOutlined,
  PictureOutlined, PlayCircleOutlined, StopOutlined, SwapOutlined, WarningOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { revealSavedPath } from '../lib/downloads.js';
import { allowUserPath } from '../lib/util.js';
import { mediaTaskError, useMediaTaskPoll } from '../hooks/useMediaTaskPoll.js';
import PageHead from '../components/PageHead.jsx';
import SegTabs from '../components/SegTabs.jsx';
import { clearPdfInbox, loadPdfInbox, stripInParam } from '../features/files/fmShared.jsx';
import {
  baseName, fileUrl, fmtBytes, GROUP_OF_TOOL, MULTI_FILE_TOOLS,
  TOOL_GROUPS, TOOL_HINTS, TOOL_LABEL,
} from './pdf/constants.js';
import ParamPanels from './pdf/ParamPanels.jsx';
import PagesEditor from './pdf/PagesEditor.jsx';
import ResultView from './pdf/ResultView.jsx';
import WatermarkOverlay from './pdf/WatermarkOverlay.jsx';
import '../styles/pdfs.css';

const DEFAULT_OPTS = {
  // merge
  normalizeSize: 'keep',
  addBookmarks: true,
  // split
  splitMode: 'range',
  splitStep: 2,
  splitGroups: '1-2; 3-4',
  // crop
  cropMode: 'auto',
  cropMargin: 4,
  cropTop: 0,
  cropRight: 0,
  cropBottom: 0,
  cropLeft: 0,
  // compress
  compressLevel: 'balanced',
  compressDpi: 110,
  compressQuality: 70,
  compressGray: false,
  compressSubset: true,
  compressStripMeta: false,
  // to-images
  dpi: 150,
  imgFmt: 'png',
  imgQuality: 90,
  imgZip: false,
  // images -> pdf
  pageSize: 'a4',
  imgOrient: 'auto',
  imgMargin: 8,
  imgFit: 'contain',
  // to-ppt
  pptDpi: 180,
  // to-excel
  excelMode: 'per-table',
  excelStrategy: 'lines',
  // text / ocr
  textExport: 'none',
  ocrFallback: false,
  ocrMode: 'searchable',
  ocrDpi: 180,
  ocrExport: 'txt',
  // watermark
  wmKind: 'text',
  wmText: '内部资料 · 严禁外传',
  wmSize: 36,
  wmColor: '#64748b',
  wmOpacity: 0.22,
  wmAngle: -30,
  wmLayout: 'tile',
  wmOverlay: true,
  wmImagePath: '',
  wmScale: 0.25,
  // pagenum
  pnTemplate: '第 {page} / {total} 页',
  pnHeader: '',
  pnPos: 'bottom-center',
  pnColor: '#475569',
  pnSize: 10,
  pnMargin: 12,
  pnStart: 1,
  pnSkipFirst: false,
  // stamp
  stampImagePath: '',
  stampTarget: 'last',
  stampPage: 1,
  stampX: 0.8,
  stampY: 0.82,
  stampWidth: 0.22,
  stampOpacity: 0.92,
  // redact
  redactPatterns: ['phone', 'idcard'],
  redactKeywords: '',
  redactFill: '#000000',
  // metadata
  metaClearAll: false,
  metaScrubAnnots: false,
  metaTitle: '',
  metaAuthor: '',
  metaSubject: '',
  metaKeywords: '',
  // protect / unlock
  userPwd: '',
  userPwdConfirm: '',
  ownerPwd: '',
  allowPrint: true,
  allowCopy: true,
  allowAnnot: false,
  unlockPwd: '',
};

const INSTALL_SPECS = {
  word: { flag: 'word', text: '转 Word 需要 pdf2docx 组件（约 20MB，国内镜像，装完无需重启）', btn: '安装转 Word 组件' },
  ppt: { flag: 'ppt', text: '转 PPT 需要 python-pptx 组件（体积很小，装完无需重启）', btn: '安装转 PPT 组件' },
  ocr: { flag: 'ocr', text: 'OCR 识别需要 rapidocr-onnxruntime 组件（本地离线模型，装完无需重启）', btn: '安装 OCR 组件' },
  excel: { flag: 'excel', text: '转 Excel 需要 openpyxl 组件（体积很小，装完无需重启）', btn: '安装转 Excel 组件' },
};

const REQ_COMPONENT = {
  'to-word': 'word',
  'to-ppt': 'ppt',
  ocr: 'ocr',
  'to-excel': 'excel',
};

/** 带实时进度的 XHR 流式上传至 /api/pdfs/upload（支持最大 500MB PDF）。 */
function uploadPdfAsset(file, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `/api/pdfs/upload?name=${encodeURIComponent(file.name)}`);
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) {
        onProgress(Math.round((e.loaded / e.total) * 100));
      }
    };
    xhr.onload = () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText || '{}'); } catch {}
      if (xhr.status >= 200 && xhr.status < 300 && data.path) resolve(data);
      else reject(new Error(data.error || `导入失败（HTTP ${xhr.status}）`));
    };
    xhr.onerror = () => reject(new Error('网络中断，上传失败'));
    xhr.send(file);
  });
}

/** 工具箱 · PDF 工具集（5 组 20 工具）：整理 / 转换 / 压缩提取 / 标识 / 安全属性。 */
export default function PdfToolsPage({ initialIn, initialIns }) {
  const { message } = AntApp.useApp();
  const [preferencesReady, setPreferencesReady] = useState(false);
  const [status, setStatus] = useState(null);
  usePagePending(!status || !preferencesReady);
  const [installingTool, setInstallingTool] = useState('');
  const [tool, setTool] = useState('merge');
  const [paths, setPaths] = useState([]);
  const [mergeRanges, setMergeRanges] = useState({});
  const [mergeInfoMap, setMergeInfoMap] = useState({});
  const [rangesByTool, setRangesByTool] = useState({});
  const [opts, setOpts] = useState(DEFAULT_OPTS);
  const [running, setRunning] = useState(false);
  const [percent, setPercent] = useState(0);
  const [uploadPct, setUploadPct] = useState(null);
  const [result, setResult] = useState(null);
  const [mediaJobId, setMediaJobId] = useState('');
  const [pdfInfo, setPdfInfo] = useState(null);
  const [previewReady, setPreviewReady] = useState(false);

  // 页级编辑 + 撤销/重做栈（原子状态避免 StrictMode 错乱）
  const [editorState, setEditorState] = useState({ pages: null, past: [], future: [] });
  const editPages = editorState.pages;
  const history = editorState;
  const [thumbsLoading, setThumbsLoading] = useState(false);
  const [thumbsErr, setThumbsErr] = useState('');

  const [savedMap, setSavedMap] = useState({});
  const [savingAll, setSavingAll] = useState(false);
  const [targetDir, setTargetDir] = useState('');
  const [dataDir, setDataDir] = useState('');
  const [dragOver, setDragOver] = useState(false);
  const [dropRowIdx, setDropRowIdx] = useState(null);

  const dragRowRef = useRef(null);
  const inputRef = useRef(null);
  const wmInputRef = useRef(null);
  const stampInputRef = useRef(null);
  const pollMedia = useMediaTaskPoll();

  const isMulti = MULTI_FILE_TOOLS.has(tool);
  const isImagesTool = tool === 'images';
  const activeGroupKey = GROUP_OF_TOOL[tool] || 'edit';
  const activeGroup = TOOL_GROUPS.find((g) => g.key === activeGroupKey) || TOOL_GROUPS[0];
  const firstPath = paths[0] || '';
  const currentRanges = rangesByTool[tool] || '';

  const setCurrentRanges = useCallback((val) => {
    setRangesByTool((prev) => ({ ...prev, [tool]: val }));
  }, [tool]);

  const segItems = useMemo(() => TOOL_GROUPS.map((g) => ({
    value: g.key,
    label: g.label,
    badge: g.tools.length,
  })), []);

  const mergeTotals = useMemo(() => {
    if (tool !== 'merge') return null;
    let pages = 0;
    let size = 0;
    paths.forEach((p) => {
      const info = mergeInfoMap[p];
      if (info) {
        pages += info.pages || 0;
        size += info.size || 0;
      }
    });
    return { pages, size };
  }, [tool, paths, mergeInfoMap]);

  const switchTool = useCallback((nextTool) => {
    setTool(nextTool);
    setResult(null);
    if (nextTool !== 'pages') {
      setEditorState({ pages: null, past: [], future: [] });
    }
    const nextIsImg = nextTool === 'images';
    setPaths((prev) => {
      if (nextIsImg) return prev.filter((p) => /\.(jpe?g|png|bmp|gif|tiff?|webp)$/i.test(p));
      const pdfs = prev.filter((p) => /\.pdf$/i.test(p));
      return MULTI_FILE_TOOLS.has(nextTool) ? pdfs : pdfs.slice(0, 1);
    });
  }, []);

  const switchGroup = useCallback((groupKey) => {
    const g = TOOL_GROUPS.find((x) => x.key === groupKey);
    if (!g) return;
    if (!g.tools.includes(tool)) switchTool(g.tools[0]);
  }, [tool, switchTool]);

  /* 结果接力：直接把产物 PDF 送到下一步工具继续处理 */
  const handleChainTo = useCallback((outPath, nextTool) => {
    setPaths([outPath]);
    setResult(null);
    setSavedMap({});
    setMergeRanges({});
    setTool(nextTool);
    if (nextTool !== 'pages') setEditorState({ pages: null, past: [], future: [] });
    message.success(`已将结果载入「${TOOL_LABEL[nextTool] || nextTool}」`);
  }, [message]);

  /* 保存位置初始化与防抖持久化 */
  useEffect(() => {
    const remembered = (() => {
      try { return localStorage.getItem('vigil_pdfs_outdir') || ''; } catch { return ''; }
    })();
    if (remembered) setTargetDir(remembered);
    api('GET', '/api/settings')
      .then((d) => {
        const saved = d?.pdfs?.output_dir;
        if (saved && !remembered) setTargetDir(saved);
        return api('GET', '/api/data-dir');
      })
      .then((dd) => {
        const base = dd?.data_dir || '';
        if (base) {
          setDataDir(base);
          setTargetDir((prev) => prev || `${base}/pdfs`);
        }
      })
      .catch(() => {})
      .finally(() => setPreferencesReady(true));
  }, []);

  useEffect(() => {
    const dir = (targetDir || '').trim();
    if (!dir) return undefined;
    try { localStorage.setItem('vigil_pdfs_outdir', dir); } catch {}
    const t = setTimeout(() => {
      api('POST', '/api/settings', { pdfs: { output_dir: dir } }).catch(() => {});
    }, 400);
    return () => clearTimeout(t);
  }, [targetDir]);

  useEffect(() => {
    api('GET', '/api/pdfs/status').then(setStatus).catch(() => setStatus({ available: false }));
  }, []);

  /* 文件页「发去 PDF 工具」交棒 */
  useEffect(() => {
    const inbox = loadPdfInbox();
    const ins = (initialIns && initialIns.length) ? initialIns : (initialIn ? [initialIn] : []);
    const all = [...inbox, ...ins];
    if (!all.length) return undefined;
    const pdfCount = all.filter((p) => /\.pdf$/i.test(p)).length;
    if (pdfCount === 0) {
      setTool('images');
      setPaths((prev) => {
        const merged = [...prev];
        all.forEach((p) => { if (!merged.includes(p)) merged.push(p); });
        return merged;
      });
    } else {
      const pdfs = all.filter((p) => /\.pdf$/i.test(p));
      setPaths((prev) => {
        const existingPdfs = prev.filter((p) => /\.pdf$/i.test(p));
        const merged = [...existingPdfs];
        pdfs.forEach((p) => { if (!merged.includes(p)) merged.push(p); });
        setTool(merged.length === 1 ? 'compress' : 'merge');
        return merged;
      });
    }
    setResult(null);
    if (inbox.length) clearPdfInbox();
    if (ins.length) stripInParam();
    return undefined;
  }, [initialIn, initialIns]);

  /* 探测当前主 PDF 元信息 + 登记预览路径白名单 + 预填 metadata 字段 */
  useEffect(() => {
    if (!firstPath || isImagesTool || !/\.pdf$/i.test(firstPath)) {
      setPdfInfo(null);
      setPreviewReady(false);
      return undefined;
    }
    let alive = true;
    setPreviewReady(false);
    Promise.all([
      api('POST', '/api/pdfs/inspect', { src: firstPath }).catch(() => null),
      allowUserPath(firstPath).catch(() => false),
    ]).then(([info, allowed]) => {
      if (!alive) return;
      setPdfInfo(info);
      setPreviewReady(allowed !== false);
      if (info && !info.encrypted) {
        setOpts((prev) => ({
          ...prev,
          metaTitle: info.title || '',
          metaAuthor: info.author || '',
          metaSubject: info.subject || '',
          metaKeywords: info.keywords || '',
        }));
      }
    });
    return () => { alive = false; };
  }, [firstPath, isImagesTool]);

  /* 合并模式：增量探测列表里各 PDF 的页数/体积用于汇总显示 */
  useEffect(() => {
    if (tool !== 'merge' || !paths.length) return;
    paths.forEach((p) => {
      if (mergeInfoMap[p] || !/\.pdf$/i.test(p)) return;
      api('POST', '/api/pdfs/inspect', { src: p })
        .then((info) => {
          if (info) setMergeInfoMap((prev) => ({ ...prev, [p]: info }));
        })
        .catch(() => {});
    });
  }, [tool, paths, mergeInfoMap]);

  /* 登记图片缩略图/水印图/签章图预览白名单 */
  useEffect(() => {
    if (isImagesTool && paths.length) {
      paths.forEach((p) => { allowUserPath(p).catch(() => {}); });
    }
  }, [isImagesTool, paths]);

  useEffect(() => {
    if (opts.wmImagePath) allowUserPath(opts.wmImagePath).catch(() => {});
  }, [opts.wmImagePath]);

  useEffect(() => {
    if (opts.stampImagePath) allowUserPath(opts.stampImagePath).catch(() => {});
  }, [opts.stampImagePath]);

  /* 页级编辑缩略图：仅依赖 tool 与 firstPath */
  const loadThumbs = useCallback(() => {
    if (!firstPath) return undefined;
    let alive = true;
    setThumbsLoading(true);
    setThumbsErr('');
    api('POST', '/api/pdfs/thumbs', { src: firstPath })
      .then((d) => {
        if (!alive) return;
        const pages = (d.pages || []).map((p) => ({
          page: p.page, thumb: p.path, rotate: 0, blank: false, uid: `p-${p.page}`,
        }));
        setEditorState({ pages, past: [], future: [] });
      })
      .catch((e) => { if (alive) setThumbsErr(e.message || '缩略图加载失败'); })
      .finally(() => { if (alive) setThumbsLoading(false); });
    return () => { alive = false; };
  }, [firstPath]);

  useEffect(() => {
    if (tool !== 'pages' || !firstPath) {
      setEditorState({ pages: null, past: [], future: [] });
      setThumbsErr('');
      return undefined;
    }
    return loadThumbs();
  }, [tool, firstPath, loadThumbs]);

  const commitEditPages = useCallback((nextPages) => {
    setEditorState((s) => ({
      pages: nextPages,
      past: s.pages ? [...s.past.slice(-29), s.pages] : s.past,
      future: [],
    }));
  }, []);

  const undoPages = useCallback(() => {
    setEditorState((s) => {
      if (!s.past.length) return s;
      const prev = s.past[s.past.length - 1];
      return {
        pages: prev,
        past: s.past.slice(0, -1),
        future: s.pages ? [s.pages, ...s.future.slice(0, 29)] : s.future,
      };
    });
  }, []);

  const redoPages = useCallback(() => {
    setEditorState((s) => {
      if (!s.future.length) return s;
      const next = s.future[0];
      return {
        pages: next,
        past: s.pages ? [...s.past.slice(-29), s.pages] : s.past,
        future: s.future.slice(1),
      };
    });
  }, []);

  const addPaths = (list) => {
    const clean = list.map((p) => String(p || '').trim()).filter(Boolean);
    if (!clean.length) return;
    if (!isMulti) {
      setPaths([clean[0]]);
      setResult(null);
      return;
    }
    setPaths((prev) => {
      const next = [...prev];
      let dup = 0;
      for (const s of clean) {
        if (next.some((x) => x.toLowerCase() === s.toLowerCase())) { dup += 1; continue; }
        next.push(s);
      }
      if (dup) message.warning(`${dup} 个文件已在列表里`);
      return next;
    });
    setResult(null);
  };

  const uploadDropped = async (files, target = 'main') => {
    const expectImage = target === 'wm' || target === 'stamp' || isImagesTool;
    const okRe = expectImage ? /\.(jpe?g|png|bmp|gif|tiff?|webp)$/i : /\.pdf$/i;
    const got = [];
    setUploadPct(0);
    try {
      for (let i = 0; i < files.length; i += 1) {
        const f = files[i];
        if (!okRe.test(f.name || '')) {
          message.warning(`仅支持${expectImage ? '图片' : 'PDF'}：${f.name}`);
          continue;
        }
        const d = await uploadPdfAsset(f, (p) => {
          setUploadPct(Math.round(((i + p / 100) / files.length) * 100));
        });
        got.push(d.path);
      }
    } catch (e) {
      message.error(e.message);
    } finally {
      setUploadPct(null);
    }
    if (target === 'wm' && got[0]) {
      setOpts((prev) => ({ ...prev, wmImagePath: got[0] }));
    } else if (target === 'stamp' && got[0]) {
      setOpts((prev) => ({ ...prev, stampImagePath: got[0] }));
    } else if (got.length) {
      addPaths(got);
    }
  };

  const pickFiles = async () => {
    const apiObj = window.pywebview?.api;
    const bridge = isImagesTool ? apiObj?.pick_image_files : apiObj?.pick_pdf_files;
    if (bridge) {
      const picked = await bridge();
      if (picked?.length) addPaths(picked);
      return;
    }
    inputRef.current?.click();
  };

  const pickWmImage = async () => {
    const apiObj = window.pywebview?.api;
    if (apiObj?.pick_image_files) {
      const picked = await apiObj.pick_image_files();
      if (picked?.[0]) setOpts((prev) => ({ ...prev, wmImagePath: picked[0] }));
      return;
    }
    wmInputRef.current?.click();
  };

  const pickStampImage = async () => {
    const apiObj = window.pywebview?.api;
    if (apiObj?.pick_image_files) {
      const picked = await apiObj.pick_image_files();
      if (picked?.[0]) setOpts((prev) => ({ ...prev, stampImagePath: picked[0] }));
      return;
    }
    stampInputRef.current?.click();
  };

  const pickOutDir = async () => {
    const apiObj = window.pywebview?.api;
    if (apiObj?.pick_folder) {
      const dir = await apiObj.pick_folder(targetDir || '');
      if (dir) setTargetDir(dir);
      return;
    }
    message.info('浏览器模式请粘贴输出目录绝对路径');
  };

  const install = async (target = 'base') => {
    setInstallingTool(target);
    try {
      const r = await api('POST', '/api/pdfs/install', { target });
      if (r.ok) {
        message.success(r.message || '安装成功');
        setStatus(await api('GET', '/api/pdfs/status'));
      } else {
        message.error(r.message || '安装失败');
      }
    } catch (e) {
      message.error(e.message);
    } finally {
      setInstallingTool('');
    }
  };

  const removeAt = (i) => {
    const removed = paths[i];
    setPaths((prev) => prev.filter((_, k) => k !== i));
    if (removed) {
      setMergeRanges((prev) => {
        if (!(removed in prev)) return prev;
        const next = { ...prev };
        delete next[removed];
        return next;
      });
    }
    setResult(null);
  };

  const move = (i, d) => setPaths((prev) => {
    const next = [...prev];
    const j = i + d;
    if (j < 0 || j >= next.length) return prev;
    [next[i], next[j]] = [next[j], next[i]];
    return next;
  });

  const reorderRows = (from, to) => setPaths((prev) => {
    if (from == null || to == null || from === to) return prev;
    const next = [...prev];
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved);
    return next;
  });

  const buildOptions = () => {
    switch (tool) {
      case 'merge':
        return { normalize_size: opts.normalizeSize, add_bookmarks: opts.addBookmarks, ranges_map: mergeRanges };
      case 'split':
        return { mode: opts.splitMode, ranges: opts.splitMode === 'groups' ? opts.splitGroups : currentRanges, step: opts.splitStep };
      case 'pages':
        return { pages: (editPages || []).map((p) => (p.blank ? { blank: true } : { page: p.page - 1, rotate: p.rotate })) };
      case 'crop':
        return {
          mode: opts.cropMode,
          margin_mm: opts.cropMargin,
          top_mm: opts.cropTop,
          right_mm: opts.cropRight,
          bottom_mm: opts.cropBottom,
          left_mm: opts.cropLeft,
          ranges: currentRanges,
        };
      case 'compress':
        return {
          level: opts.compressLevel,
          image_dpi: opts.compressDpi,
          image_quality: opts.compressQuality,
          grayscale: opts.compressGray,
          subset_fonts: opts.compressSubset,
          strip_metadata: opts.compressStripMeta,
        };
      case 'to-images':
        return { dpi: opts.dpi, format: opts.imgFmt, quality: opts.imgQuality, ranges: currentRanges, zip: opts.imgZip };
      case 'images':
        return { dpi: opts.dpi, page_size: opts.pageSize, orientation: opts.imgOrient, margin_mm: opts.imgMargin, fit: opts.imgFit };
      case 'to-word':
        return { ranges: currentRanges };
      case 'to-ppt':
        return { dpi: opts.pptDpi, ranges: currentRanges };
      case 'to-excel':
        return { sheet_mode: opts.excelMode, strategy: opts.excelStrategy, ranges: currentRanges };
      case 'to-md':
        return { ranges: currentRanges, ocr_fallback: opts.ocrFallback };
      case 'text':
        return { ranges: currentRanges, export_format: opts.textExport, ocr_fallback: opts.ocrFallback };
      case 'ocr':
        return { mode: opts.ocrMode, dpi: opts.ocrDpi, ranges: currentRanges, export_format: opts.ocrExport };
      case 'watermark':
        return {
          kind: opts.wmKind,
          text: opts.wmText,
          font_size: opts.wmSize,
          color: opts.wmColor,
          opacity: opts.wmOpacity,
          angle: opts.wmAngle,
          layout: opts.wmLayout,
          overlay: opts.wmOverlay,
          image_path: opts.wmImagePath,
          scale: opts.wmScale,
          ranges: currentRanges,
        };
      case 'pagenum':
        return {
          template: opts.pnTemplate,
          header_text: opts.pnHeader,
          position: opts.pnPos,
          color: opts.pnColor,
          font_size: opts.pnSize,
          margin_mm: opts.pnMargin,
          start_page: opts.pnStart,
          skip_first: opts.pnSkipFirst,
          ranges: currentRanges,
        };
      case 'stamp':
        return {
          image_path: opts.stampImagePath,
          target: opts.stampTarget === 'page' ? String(opts.stampPage || 1) : opts.stampTarget,
          pos_x: opts.stampX,
          pos_y: opts.stampY,
          width_pct: opts.stampWidth,
          opacity: opts.stampOpacity,
        };
      case 'redact':
        return {
          patterns: opts.redactPatterns,
          keywords: opts.redactKeywords,
          fill_color: opts.redactFill,
          ranges: currentRanges,
        };
      case 'metadata':
        return {
          clear_all: opts.metaClearAll,
          scrub_annots: opts.metaScrubAnnots,
          title: opts.metaTitle,
          author: opts.metaAuthor,
          subject: opts.metaSubject,
          keywords: opts.metaKeywords,
        };
      case 'protect':
        return {
          user_pwd: opts.userPwd,
          owner_pwd: opts.ownerPwd,
          allow_print: opts.allowPrint,
          allow_copy: opts.allowCopy,
          allow_annot: opts.allowAnnot,
        };
      case 'unlock':
        return { password: opts.unlockPwd };
      default:
        return {};
    }
  };

  const pollJob = async (id) => {
    const task = await pollMedia('/api/pdfs/progress', id, (p) => setPercent(p.percent || 0));
    if (task.status === 'cancelled') {
      setRunning(false);
      message.info('任务已取消');
      return;
    }
    if (task.status !== 'done') throw new Error(mediaTaskError(task));
    setResult(task.result || { files: [] });
    setRunning(false);
    setPercent(100);
    message.success('处理完成，预览满意后点「保存」');
  };

  const cancelJob = async () => {
    if (!mediaJobId) return;
    try {
      await api('POST', `/api/media-tasks/${mediaJobId}/cancel`, {});
      setRunning(false);
      message.info('已取消排队任务');
    } catch (e) {
      message.warning(e.message || '当前任务正在执行中，完成后可在任务详情查看');
    }
  };

  const run = async () => {
    if (!paths.length) {
      message.warning(isImagesTool ? '请先添加图片' : '请先添加 PDF 文件');
      return;
    }
    if (tool === 'merge' && paths.length < 2) { message.warning('合并至少需要两个 PDF'); return; }
    if (tool === 'protect') {
      if ((opts.userPwd || '').length < 4) { message.warning('打开密码至少 4 位'); return; }
      if (opts.userPwdConfirm && opts.userPwdConfirm !== opts.userPwd) {
        message.warning('两次输入的打开密码不一致'); return;
      }
    }
    if (tool === 'pages' && (!editPages || !editPages.length)) { message.warning('请至少保留一页'); return; }
    if (tool === 'watermark' && opts.wmKind === 'image' && !opts.wmImagePath) { message.warning('请先选择水印图片'); return; }
    if (tool === 'stamp' && !opts.stampImagePath) { message.warning('请先选择签章或签名图片'); return; }
    const reqComp = REQ_COMPONENT[tool];
    if (reqComp && !status?.[reqComp]) {
      message.warning(`当前工具需要安装对应组件，请先点上方「${INSTALL_SPECS[reqComp].btn}」`);
      return;
    }
    setRunning(true);
    setPercent(5);
    setSavedMap({});
    try {
      const d = await api('POST', '/api/pdfs/process', {
        tool, paths, options: buildOptions(),
      });
      if (d.job_id) {
        setMediaJobId(d.job_id);
        await pollJob(d.job_id);
      } else {
        setResult(d);
        setRunning(false);
        message.success('处理完成');
      }
    } catch (e) {
      if (e.name === 'AbortError') return;
      setRunning(false);
      message.error(e.message);
    }
  };

  const saveItems = async (items) => {
    setSavingAll(true);
    try {
      const d = await api('POST', '/api/pdfs/save', { items, target_dir: (targetDir || '').trim() });
      setSavedMap((prev) => {
        const next = { ...prev };
        d.saved.forEach((s, i) => { if (items[i]) next[items[i].path] = s.path; });
        return next;
      });
      message.success(`已保存 ${d.saved.length} 个文件 → ${d.path}`);
      await revealSavedPath(d.saved.length === 1 ? d.saved[0].path : d.path, message);
    } catch (e) {
      message.error(e.message || '保存失败');
    } finally {
      setSavingAll(false);
    }
  };

  const saveOne = (item) => {
    if (savedMap[item.path]) {
      const apiObj = window.pywebview?.api;
      if (apiObj?.open_path) apiObj.open_path(savedMap[item.path]);
      else message.info(`已保存：${savedMap[item.path]}`);
      return;
    }
    saveItems([item]);
  };

  const openSavedAt = (savedPath) => {
    const apiObj = window.pywebview?.api;
    if (apiObj?.open_path) apiObj.open_path(savedPath);
    else message.info(`已保存：${savedPath}`);
  };

  const openSaveDir = async () => {
    const apiObj = window.pywebview?.api;
    const dir = (targetDir || '').trim();
    if (apiObj?.open_path && dir) await apiObj.open_path(dir);
    else if (dir) message.info(`保存位置：${dir}`);
  };

  const copyText = async (text) => {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      message.success('已复制全部文字');
    } catch {
      message.warning('复制失败，请手动选中');
    }
  };

  const probed = status !== null;
  const ready = !!status?.available;
  const reqComp = REQ_COMPONENT[tool];
  const compMissing = reqComp && probed && ready && !status?.[reqComp];

  /* 右舞台内容 */
  const renderStageBody = () => {
    if (!paths.length) {
      return (
        <div key={`drop-${tool}`} className="pdfs-drop pdfs-anim-in" onClick={pickFiles}>
          {isImagesTool ? <PictureOutlined className="icon" /> : <FilePdfOutlined className="icon" />}
          <div className="t1">点击选择，或把{isImagesTool ? '图片' : ' PDF '}拖到这里</div>
          <div className="t2">
            {isImagesTool ? '单图最大 100MB · 支持 JPG/PNG/WEBP/TIFF · 自动校正方向' : '单文件最大 500MB · 一次最多 30 个'}
            {' · '}全程本地处理
          </div>
          <div className="pdfs-drop-hint">{TOOL_HINTS[tool]}</div>
        </div>
      );
    }

    if (tool === 'pages' && !result) {
      return (
        <div key="pages-editor" className="pdfs-stage-fill pdfs-anim-in">
          <PagesEditor
            editPages={editPages}
            loading={thumbsLoading}
            error={thumbsErr}
            onReset={loadThumbs}
            history={history}
            onCommit={commitEditPages}
            onUndo={undoPages}
            onRedo={redoPages}
          />
        </div>
      );
    }

    if (result) {
      return (
        <ResultView
          key={`res-${result.tool}-${(result.files || []).length}`}
          result={result}
          sourcePath={firstPath}
          savedMap={savedMap}
          savingAll={savingAll}
          targetDir={targetDir}
          onSaveItems={saveItems}
          onSaveOne={saveOne}
          onOpenSaved={openSavedAt}
          onOpenSaveDir={openSaveDir}
          onCopyText={copyText}
          onChainTo={handleChainTo}
        />
      );
    }

    if (isImagesTool) {
      return (
        <div key="img-stage" className="card pdfs-result pdfs-anim-in">
          <div className="pdfs-result-head">
            <span>待合成图片 · 共 {paths.length} 张</span>
            <span className="pdfs-hint">在右侧列表可拖拽调整顺序</span>
          </div>
          <div className="pdfs-result-body pdfs-scroll">
            <div className="pdfs-img-grid">
              {paths.map((p, idx) => (
                <div key={p} className="pdfs-img-cell">
                  <div className="pdfs-img-wrap">
                    <img src={fileUrl(p)} alt={baseName(p)} />
                    <span className="pdfs-img-badge">{idx + 1}</span>
                  </div>
                  <div className="pdfs-img-foot">
                    <span title={p}>{baseName(p)}</span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      );
    }

    return (
      <div key={`prev-${firstPath}`} className="card pdfs-result pdfs-anim-in">
        <div className="pdfs-meta-bar">
          <Space size={6} wrap>
            <FilePdfOutlined style={{ color: 'var(--primary)' }} />
            <span className="pdfs-meta-name" title={firstPath}>{baseName(firstPath)}</span>
            {pdfInfo?.pages > 0 && <Tag>{pdfInfo.pages} 页</Tag>}
            {pdfInfo?.width_mm > 0 && <Tag>{pdfInfo.width_mm} × {pdfInfo.height_mm} mm</Tag>}
            {pdfInfo?.size > 0 && <Tag>{fmtBytes(pdfInfo.size)}</Tag>}
            {pdfInfo?.toc_count > 0 && <Tag color="cyan">目录 {pdfInfo.toc_count}</Tag>}
            {pdfInfo?.annot_count > 0 && <Tag color="purple">批注 {pdfInfo.annot_count}</Tag>}
            {pdfInfo?.encrypted && <Tag color="red" icon={<LockOutlined />}>已加密</Tag>}
            {pdfInfo && !pdfInfo.encrypted && (
              pdfInfo.scanned_likely
                ? <Tag color="orange" icon={<WarningOutlined />}>疑似扫描件</Tag>
                : pdfInfo.has_text && <Tag color="green">含文字层</Tag>
            )}
          </Space>
          <Space size={6}>
            {pdfInfo?.scanned_likely && tool !== 'ocr' && (
              <Button size="small" type="link" onClick={() => switchTool('ocr')}>去 OCR 识别</Button>
            )}
            <Button size="small" icon={<SwapOutlined />} onClick={pickFiles}>
              {isMulti ? '追加文件' : '更换文件'}
            </Button>
          </Space>
        </div>

        {pdfInfo?.encrypted ? (
          <div className="pdfs-idle">
            <LockOutlined className="icon" />
            <div className="t1">该 PDF 已设置打开口令</div>
            <div className="t2">{tool === 'unlock' ? '请在右侧输入口令后点「开始处理」' : '请先切换到「解密」工具移除口令'}</div>
            {tool !== 'unlock' && (
              <Button size="small" type="primary" onClick={() => switchTool('unlock')}>前往解密</Button>
            )}
          </div>
        ) : previewReady ? (
          <div className="pdfs-preview-wrap">
            <iframe className="pdfs-preview" src={fileUrl(firstPath)} title="原文件预览" />
            <WatermarkOverlay tool={tool} opts={opts} />
          </div>
        ) : (
          <div className="pdfs-idle">
            <FilePdfOutlined className="icon" />
            <div className="t1">正在准备预览…</div>
            <div className="t2">也可直接点右侧「开始处理」</div>
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="page pdfs-screen">
      <PageHead
        icon={<FilePdfOutlined />}
        title="PDF 工具集"
        sub="整理 / 格式转换 / 压缩与 OCR / 水印页码与盖章 / 真脱敏与加解密 · 全程本地处理"
        stats={probed ? (
          <Tag color={ready ? 'blue' : 'red'}>
            {ready ? `PyMuPDF ${status.version || ''}` : '组件未安装'}
          </Tag>
        ) : <Tag color="default">检测中…</Tag>}
        tools={(
          <SegTabs
            items={segItems}
            value={activeGroupKey}
            onChange={switchGroup}
            size="sm"
            ariaLabel="PDF 工具分类"
          />
        )}
      />

      <div className="pdfs-subbar">
        <div className="pdfs-subbar-l">
          <span className="pdfs-hint">{TOOL_HINTS[tool]}</span>
          {activeGroupKey === 'convert' && (
            <Button size="small" type="link" icon={<ExportOutlined />} href="#/pdf2cad">
              PDF 转 CAD
            </Button>
          )}
        </div>
        <div className="pdfs-tools">
          {activeGroup.tools.map((key) => (
            <button
              key={key}
              type="button"
              className={`pdfs-tool${tool === key ? ' on' : ''}`}
              onClick={() => switchTool(key)}
            >
              {TOOL_LABEL[key] || key}
            </button>
          ))}
        </div>
      </div>

      {probed && !ready && (
        <div className="pdfs-install pdfs-anim-in">
          <span>{status.hint || '未安装 PyMuPDF'}</span>
          <Button size="small" type="primary" ghost loading={installingTool === 'base'} onClick={() => install('base')}>
            {installingTool === 'base' ? '安装中，约 1 分钟…' : '一键安装 PDF 支持'}
          </Button>
        </div>
      )}
      {compMissing && (
        <div className="pdfs-install pdfs-anim-in">
          <span>{INSTALL_SPECS[reqComp].text}</span>
          <Button size="small" type="primary" ghost loading={installingTool === reqComp} onClick={() => install(reqComp)}>
            {installingTool === reqComp ? '安装中…' : INSTALL_SPECS[reqComp].btn}
          </Button>
        </div>
      )}

      <div
        className={`pdfs-work${dragOver ? ' drag' : ''}`}
        onDragOver={(e) => {
          if (!e.dataTransfer.types.includes('Files')) return;
          e.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragOver(false);
          const files = Array.from(e.dataTransfer.files || []);
          if (files.length) uploadDropped(files);
        }}
      >
        <div className="pdfs-stage">
          {running && (
            <div className="pdfs-running pdfs-anim-in">
              <span className="pdfs-hint">{percent ? `处理中 ${percent}%` : '已排队'}</span>
              <Progress percent={percent} size="small" showInfo={false} className="pdfs-running-bar" />
              <Button size="small" danger type="text" icon={<StopOutlined />} onClick={cancelJob}>
                取消
              </Button>
              {mediaJobId && (
                <Button size="small" type="link" href={`#/media-tasks/${mediaJobId}`}>任务详情</Button>
              )}
            </div>
          )}
          {renderStageBody()}
        </div>

        <div className="pdfs-rail">
          <div className="card pdfs-rail-files">
            <div className="pdfs-files-head">
              <span>
                <FilePdfOutlined />
                {isMulti ? `文件列表（${paths.length}）` : '当前文件'}
                {mergeTotals && mergeTotals.pages > 0 && (
                  <span className="pdfs-hint"> · {mergeTotals.pages} 页 / {fmtBytes(mergeTotals.size)}</span>
                )}
              </span>
              <Space size={0}>
                <Button size="small" type="text" icon={<FileAddOutlined />} onClick={pickFiles}>
                  {isMulti ? '添加' : (paths.length ? '替换' : '选择')}
                </Button>
                <Button
                  size="small"
                  type="text"
                  danger
                  icon={<ClearOutlined />}
                  disabled={!paths.length}
                  onClick={() => { setPaths([]); setMergeRanges({}); setResult(null); }}
                  title="清空"
                />
              </Space>
            </div>
            {uploadPct != null && (
              <Progress percent={uploadPct} size="small" strokeColor="var(--primary)" style={{ marginBottom: 4 }} />
            )}
            {paths.length ? (
              <div className="pdfs-file-list pdfs-scroll">
                {paths.map((p, i) => {
                  const info = mergeInfoMap[p];
                  const isDropRow = dropRowIdx === i && dragRowRef.current !== null && dragRowRef.current !== i;
                  return (
                    <div
                      key={p}
                      className={`pdfs-file-item${isMulti ? ' can-order' : ''}${isDropRow ? ' drop-row' : ''}`}
                      draggable={isMulti}
                      onDragStart={(e) => {
                        dragRowRef.current = i;
                        e.dataTransfer.effectAllowed = 'move';
                      }}
                      onDragOver={(e) => {
                        if (dragRowRef.current == null) return;
                        e.preventDefault();
                        e.stopPropagation();
                        setDropRowIdx(i);
                      }}
                      onDragLeave={() => { if (dropRowIdx === i) setDropRowIdx(null); }}
                      onDrop={(e) => {
                        if (dragRowRef.current == null) return;
                        e.preventDefault();
                        e.stopPropagation();
                        const from = dragRowRef.current;
                        dragRowRef.current = null;
                        setDropRowIdx(null);
                        reorderRows(from, i);
                        setResult(null);
                      }}
                      onDragEnd={() => { dragRowRef.current = null; setDropRowIdx(null); }}
                    >
                      <div className="pdfs-file-row">
                        <span className="idx">{i + 1}</span>
                        <span className="name" title={p}>{baseName(p)}</span>
                        <Space size={0}>
                          {isMulti && (
                            <>
                              <Tooltip title="上移">
                                <Button size="small" type="text" icon={<ArrowUpOutlined />} disabled={i === 0} onClick={() => move(i, -1)} />
                              </Tooltip>
                              <Tooltip title="下移">
                                <Button size="small" type="text" icon={<ArrowDownOutlined />} disabled={i === paths.length - 1} onClick={() => move(i, 1)} />
                              </Tooltip>
                            </>
                          )}
                          <Tooltip title="移除">
                            <Button size="small" type="text" danger icon={<ClearOutlined />} onClick={() => removeAt(i)} />
                          </Tooltip>
                        </Space>
                      </div>
                      {tool === 'merge' && (
                        <div className="pdfs-merge-meta">
                          <Input
                            size="small"
                            className="pdfs-merge-range"
                            placeholder="页码范围（空=全部）"
                            value={mergeRanges[p] || ''}
                            onChange={(e) => setMergeRanges((prev) => ({ ...prev, [p]: e.target.value }))}
                          />
                          {info?.pages > 0 && (
                            <span className="pdfs-hint">{info.pages}页</span>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            ) : (
              <div className="pdfs-rail-empty">
                {isMulti ? '尚未添加文件，拖入左侧或点「添加」' : '尚未选择文件'}
              </div>
            )}
          </div>

          <div className="card pdfs-rail-params">
            <div className="pdfs-rail-card-head">参数设置</div>
            <div className="pdfs-params-body pdfs-scroll">
              <ParamPanels
                tool={tool}
                opts={opts}
                setOpt={setOpts}
                ranges={currentRanges}
                setRanges={setCurrentRanges}
                pdfInfo={pdfInfo}
                ocrReady={!!status?.ocr}
                onPickWmImage={pickWmImage}
                onPickStampImage={pickStampImage}
              />
            </div>
          </div>

          <div className="pdfs-savebox">
            <span className="pdfs-opt-label">保存位置</span>
            <div className="pdfs-savebox-row">
              <Input
                size="small"
                placeholder={dataDir ? `${dataDir}/pdfs` : '默认数据目录/pdfs'}
                value={targetDir}
                onChange={(e) => setTargetDir(e.target.value)}
                title={dataDir ? `数据目录：${dataDir}` : '默认保存到软件数据目录'}
              />
              <Button size="small" icon={<FolderOpenOutlined />} onClick={pickOutDir} title="选择文件夹" />
            </div>
            <div className="pdfs-hint">写入 保存位置/daymark-pdfs-日期/ 子文件夹</div>
          </div>

          <Button
            type="primary"
            size="large"
            block
            icon={<PlayCircleOutlined />}
            loading={running}
            disabled={!ready || !!compMissing}
            onClick={run}
          >
            开始处理
          </Button>
        </div>
      </div>

      <input
        ref={inputRef}
        type="file"
        accept={isImagesTool ? '.jpg,.jpeg,.png,.bmp,.gif,.tif,.tiff,.webp,image/*' : 'application/pdf,.pdf'}
        multiple={isMulti}
        hidden
        onChange={(e) => {
          const files = Array.from(e.target.files || []);
          e.target.value = '';
          if (files.length) uploadDropped(files);
        }}
      />
      <input
        ref={wmInputRef}
        type="file"
        accept=".jpg,.jpeg,.png,.bmp,.gif,.tif,.tiff,.webp,image/*"
        hidden
        onChange={(e) => {
          const files = Array.from(e.target.files || []);
          e.target.value = '';
          if (files.length) uploadDropped(files, 'wm');
        }}
      />
      <input
        ref={stampInputRef}
        type="file"
        accept=".jpg,.jpeg,.png,.bmp,.gif,.tif,.tiff,.webp,image/*"
        hidden
        onChange={(e) => {
          const files = Array.from(e.target.files || []);
          e.target.value = '';
          if (files.length) uploadDropped(files, 'stamp');
        }}
      />
    </div>
  );
}
