/* 文件预览渲染器：文件页浮层与独立预览窗共用。
   图片/音视频走 /api/files/raw 流；文本 / Office / zip 走 JSON 接口；
   docx / pptx 走前端渲染库（docx-preview / pptx-preview，动态 import、
   失败或超大自动回退到提取文本）；xlsx 走 /api/files/xlsx 单格网格（数据
   与对比页同一份提取）；PDF 走后端按页渲染 PNG（可选依赖 PyMuPDF，
   缺包时错误文案自带安装提示）。 */
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Spin } from 'antd';
import {
  CameraOutlined, CodeOutlined, ExpandOutlined, FolderFilled,
  InfoCircleOutlined, LeftOutlined, RightOutlined, RollbackOutlined,
  ShrinkOutlined,
} from '@ant-design/icons';
import TextPane from './TextPreview.jsx';
import SheetGrid from './SheetGrid.jsx';
import { usePreviewRequest } from './usePreviewRequest.js';
import { useSkeleton } from '../../lib/ui.jsx';
import { api } from '../../lib/api.js';
import { fmtBytes } from '../../pages/upload/constants.jsx';
import { fmIcon, fmKindLabel } from './fmShared.jsx';
import {
  CertPane, ChmPane, DxfPane, EmlPane, FontPane, IpynbPane, SqlitePane,
} from './PreviewRichPanes.jsx';
import {
  BinaryHexPane, DirSummaryPane, MediaProbeFallback, Model3DPane, ParquetPane,
} from './PreviewMediaExtra.jsx';

const rawUrl = (p) => `/api/files/raw?path=${encodeURIComponent(p)}`;

function PaneMsg({ children }) {
  return <div className="fm-pane-msg">{children}</div>;
}

/* ---------- 图片（浮层里支持滚轮缩放） ---------- */

const initialView = { scale: 1, x: 0, y: 0, angle: 0 };

const REDUCED_IMG_RE = /\.(tiff?|psd|tga|heic|heif|cr2|nef|arw|dng|orf|rw2|pef|raf)$/i;

function ImagePane({ file }) {
  const [view, setView] = useState(initialView);
  const [size, setSize] = useState(null);
  const [box, setBox] = useState({ width: 0, height: 0 });
  const [failed, setFailed] = useState(false);
  const [checker, setChecker] = useState(false);
  const [svgSource, setSvgSource] = useState(false);
  const [showExif, setShowExif] = useState(false);
  const [meta, setMeta] = useState(null);
  const viewport = useRef(null);
  const drag = useRef(null);
  const isSvg = /\.svg$/i.test(file.name);
  // 浏览器原生支持的常见格式直接走 /api/files/raw 流式解码（比后端 Pillow 重编码快得多）；
  // 对 TIFF/PSD/TGA/HEIC/HEIF/单反 RAW 及超 32MB 巨图走后端静态预览。
  const reduced = REDUCED_IMG_RE.test(file.name)
    || (file.size > 32 * 1024 * 1024 && /\.(jpe?g|png|bmp|webp)$/i.test(file.name));

  useEffect(() => {
    setShowExif(false);
    setSvgSource(false);
    setMeta(null);
    setFailed(false);
    setView(initialView);
    if (isSvg) return undefined;
    let alive = true;
    const ctrl = new AbortController();
    api('GET', `/api/files/image-meta?path=${encodeURIComponent(file.path)}`, undefined, { signal: ctrl.signal })
      .then((d) => { if (alive) setMeta(d); })
      .catch(() => {});
    return () => { alive = false; ctrl.abort(); };
  }, [file.path, isSvg]);

  const zoom = React.useCallback((factor, cx = 0, cy = 0) => {
    setView(old => {
      const scale = Math.min(5, Math.max(0.2, old.scale * factor));
      const k = scale / old.scale;
      return { ...old, scale, x: scale <= 1 ? 0 : cx - (cx - old.x) * k,
        y: scale <= 1 ? 0 : cy - (cy - old.y) * k };
    });
  }, []);

  useEffect(() => {
    const el = viewport.current;
    if (!el || failed || svgSource) return;
    const observer = new ResizeObserver(([entry]) => setBox(entry.contentRect));
    observer.observe(el);
    const wheel = e => {
      e.preventDefault();
      const rect = el.getBoundingClientRect();
      zoom(e.deltaY > 0 ? 0.9 : 1.1, e.clientX - rect.left - rect.width / 2,
        e.clientY - rect.top - rect.height / 2);
    };
    el.addEventListener('wheel', wheel, { passive: false });
    return () => { observer.disconnect(); el.removeEventListener('wheel', wheel); };
  }, [failed, svgSource, zoom]);

  const exif = meta?.exif || {};
  const exifItems = [
    exif.camera, exif.lens, exif.focal, exif.aperture, exif.shutter, exif.iso, exif.taken_at,
  ].filter(Boolean);
  const hasExif = exifItems.length > 0;

  if (failed && !svgSource) return <PaneMsg>图片过大或无法解码，请用默认程序打开</PaneMsg>;
  const { scale, x, y, angle } = view;
  const swapped = angle % 180 !== 0;
  const fit = size ? Math.min(1, box.width / (swapped ? size.height : size.width),
    box.height / (swapped ? size.width : size.height)) : 0;
  const actualScale = fit > 0 ? (1 / fit) : 1;
  const isActual = fit > 0 && Math.abs(scale * fit - 1) < 0.02;
  const extTag = String(file.ext || '').replace(/^\./, '').toUpperCase();
  const reset = () => setView(initialView);
  const toggleActual = () => {
    if (!fit) return;
    setView(old => (Math.abs(old.scale * fit - 1) < 0.02
      ? { ...initialView, angle: old.angle }
      : { ...initialView, angle: old.angle, scale: Math.min(5, Math.max(0.2, actualScale)) }));
  };
  return (
    <div className="fm-text-wrap">
      <div className="pv-tools">
        <small>
          {size ? `${size.width} × ${size.height}` : (meta?.width ? `${meta.width} × ${meta.height}` : '')}
          {extTag ? ` · ${extTag}` : ''}
          {meta?.mode ? ` · ${meta.mode}` : ''}
          {reduced ? ' · 转码预览' : ''}
        </small>
        <span className="fm-spacer" />
        {isSvg && (
          <button type="button" aria-pressed={svgSource} onClick={() => setSvgSource((v) => !v)}>
            <CodeOutlined /> {svgSource ? '查看图像' : '源码'}
          </button>
        )}
        {!svgSource && (
          <>
            {hasExif && (
              <button type="button" aria-pressed={showExif} onClick={() => setShowExif((v) => !v)}>
                <CameraOutlined /> EXIF
              </button>
            )}
            <button type="button" aria-pressed={checker} title="切换透明背景棋盘格" onClick={() => setChecker((v) => !v)}>棋盘</button>
            <button title="缩小" disabled={scale <= 0.2} onClick={() => zoom(0.8)}>−</button>
            <button onClick={reset} title="恢复适屏">{fit ? `${Math.round(scale * fit * 100)}%` : '适屏'}</button>
            <button title="放大" disabled={scale >= 5} onClick={() => zoom(1.25)}>＋</button>
            <button aria-pressed={isActual} title="切换原始 1:1 像素 / 适屏" onClick={toggleActual}>1:1</button>
            <button onClick={() => setView({ ...initialView, angle: (angle + 90) % 360 })}>旋转</button>
            <button onClick={reset}>复位</button>
          </>
        )}
      </div>
      {svgSource ? (
        <TextPane key={`${file.path}:svg`} file={file} />
      ) : (
        <div
          className={'fm-img-wrap' + (checker ? ' pv-checker' : '') + (scale * fit > fit + 0.01 || scale > 1 ? ' fm-img-pan' : '')}
          ref={viewport}
          onDoubleClick={toggleActual}
          onPointerDown={e => {
            if (e.button || scale <= 1) return;
            e.currentTarget.setPointerCapture(e.pointerId);
            drag.current = { x: e.clientX - x, y: e.clientY - y, id: e.pointerId };
          }}
          onPointerMove={e => {
            if (drag.current?.id !== e.pointerId) return;
            const dx = e.clientX - drag.current.x;
            const dy = e.clientY - drag.current.y;
            setView(prev => ({ ...prev, x: dx, y: dy }));
          }}
          onLostPointerCapture={() => { drag.current = null; }}>
          <img className="fm-img" src={rawUrl(file.path) + (reduced ? '&preview=image' : '')}
            alt={file.name} decoding="async" draggable={false}
            onLoad={({ currentTarget: img }) => setSize({ width: img.naturalWidth, height: img.naturalHeight })}
            style={{ transform: `translate(${x}px, ${y}px) rotate(${angle}deg) scale(${scale * fit})` }}
            onError={() => setFailed(true)} />
        </div>
      )}
      {showExif && hasExif && !svgSource && (
        <div className="pv-exif-bar">
          {exifItems.map((item, i) => <span key={i}>{item}</span>)}
          {exif.has_gps && <span>含 GPS 定位</span>}
        </div>
      )}
    </div>
  );
}

/* ---------- 音视频（含 FFmpeg 编码探测与多帧缩略图兜底） ---------- */

function MediaPane({ file, kind }) {
  const ref = useRef(null);
  const [failed, setFailed] = useState(false);
  const [showProbe, setShowProbe] = useState(false);
  const [playing, setPlaying] = useState(false);
  useEffect(() => {
    const onKey = (e) => {
      if (e.key !== ' ' || e.repeat) return;
      const t = e.target;
      const tag = String((t && t.tagName) || '').toLowerCase();
      if (tag === 'button' || tag === 'a' || tag === 'input' || tag === 'textarea'
          || tag === 'select' || (t && t.isContentEditable)) return;
      const el = ref.current;
      if (!el) return;
      e.preventDefault();
      if (el.paused) el.play().catch((err) => console.warn('媒体播放失败：', err));
      else el.pause();
    };
    document.addEventListener('keydown', onKey, true);
    return () => document.removeEventListener('keydown', onKey, true);
  }, []);

  if (failed) {
    return <MediaProbeFallback file={file} reason="当前浏览器无法原生解码该封装/编码" />;
  }
  if (showProbe) {
    return (
      <div className="fm-text-wrap">
        <div className="pv-tools">
          <small>FFmpeg 媒体流信息</small>
          <span className="fm-spacer" />
          <button type="button" onClick={() => setShowProbe(false)}>返回播放</button>
        </div>
        <MediaProbeFallback file={file} />
      </div>
    );
  }
  if (kind === 'audio') {
    const ext = String(file.ext || '').replace(/^\./, '').toUpperCase();
    return (
      <div className="fm-text-wrap">
        <div className="pv-tools">
          <small>{ext || '音频'} · {fmtBytes(file.size)}</small>
          <span className="fm-spacer" />
          <button type="button" onClick={() => setShowProbe(true)}><InfoCircleOutlined /> 编码信息</button>
        </div>
        <div className="pv-audio-card">
          <div className={`pv-audio-art${playing ? ' playing' : ''}`} aria-hidden="true">
            <span className="pv-audio-eq"><i /><i /><i /><i /></span>
          </div>
          <div className="pv-audio-meta">
            <strong title={file.name}>{file.name}</strong>
            <small>{[ext || '音频', fmtBytes(file.size), '空格播放 / 暂停'].filter(Boolean).join(' · ')}</small>
          </div>
          <audio
            ref={ref}
            className="fm-audio"
            src={rawUrl(file.path)}
            onPlay={() => setPlaying(true)}
            onPause={() => setPlaying(false)}
            onEnded={() => setPlaying(false)}
            onError={() => setFailed(true)}
            preload="metadata"
            controls
          />
        </div>
      </div>
    );
  }
  return (
    <div className="fm-text-wrap">
      <div className="pv-tools">
        <small>{String(file.ext || '').replace(/^\./, '').toUpperCase() || '视频'} · {fmtBytes(file.size)} · 空格播放/暂停</small>
        <span className="fm-spacer" />
        <button type="button" onClick={() => setShowProbe(true)}><InfoCircleOutlined /> 媒体信息 / 缩略图</button>
      </div>
      <div className="pv-video-stage">
        <video
          ref={ref}
          className="fm-media"
          src={rawUrl(file.path)}
          onError={() => setFailed(true)}
          preload="metadata"
          controls
        />
      </div>
    </div>
  );
}


/* ---------- docx / pptx：前端库原文渲染（失败自动回退提取文本） ---------- */

const DOCX_RENDER_MAX = 15 * 1024 * 1024;   // 超过就直出文本，别让渲染库卡住浮层
const PPTX_RENDER_MAX = 30 * 1024 * 1024;
const SHEET_OFFICE_EXTS = ['.xlsx', '.xls', '.ods'];
const RICH_OFFICE_EXTS = ['.docx', '.pptx', ...SHEET_OFFICE_EXTS];   // 有专属渲染器、不再走提取文本

/* 渲染库的原始报错多是英文（JSZip 的「is this a zip file」等）——给用户看人话 */
function friendlyDocError(e) {
  const msg = String((e && e.message) || e || '渲染失败');
  if (/zip file|central directory/i.test(msg)) return '文件不是有效的 Office 文档';
  if (/Cannot convert undefined or null|Cannot read properties of undefined/i.test(msg)) {
    return '文件结构异常（部分必需元素缺失或写法非常规）';
  }
  return msg;
}

/* pptx-preview 的手写 XML 解析器有两个脆点（2026-10-16 拿真实微信文件定位）：
   ① 空元素写成 `<tag attr>空白</tag>`（非自闭合）时，节点会退化成裸字符串、attrs 全丢，
      主题解析对 undefined 读 .val 直接崩——而库把异常静默吞掉，现象是「10 页的 PPT 全空白」；
   ② 有的生成器不写 `p:defaultTextStyle`，库读它时 Object.keys(undefined) 抛错。
   喂给库之前先归一化：纯空白内容的元素收成自闭合（`a:t` 除外——空格可能是真实文本），
   缺 defaultTextStyle 就补一段最小可用的。没改到任何东西就原样返回（好文件零开销）。 */
const PP_EMPTY_EL = /<([A-Za-z_][\w:.-]*)((?:[^<>"']|"[^"]*"|'[^']*')*?)>\s*<\/\1>/g;
const PP_DEFAULT_TEXT_STYLE = '<p:defaultTextStyle><a:lvl1pPr/></p:defaultTextStyle>';

async function sanitizePptx(buf) {
  try {
    const { default: JSZip } = await import('jszip');
    const zip = await JSZip.loadAsync(buf);
    let touched = 0;
    const jobs = [];
    zip.forEach((path, entry) => {
      if (entry.dir || !/\.(xml|rels)$/i.test(path)) return;
      jobs.push(entry.async('string').then((text) => {
        let fixed = text.replace(PP_EMPTY_EL, (m, tag, attrs) => {
          if (tag === 'a:t') return m;
          touched += 1;
          return `<${tag}${attrs}/>`;
        });
        if (path === 'ppt/presentation.xml' && !fixed.includes('p:defaultTextStyle')) {
          fixed = fixed.replace('</p:presentation>', PP_DEFAULT_TEXT_STYLE + '</p:presentation>');
          touched += 1;
        }
        if (fixed !== text) zip.file(path, fixed);
      }));
    });
    await Promise.all(jobs);
    if (!touched) return buf;
    return await zip.generateAsync({ type: 'arraybuffer', compression: 'STORE' });
  } catch {
    return buf;   // 归一化失败不拦路：原样喂给渲染库，行为与没有它时一致
  }
}

function OfficeFallback({ file, reason }) {
  return (
    <div className="fm-text-wrap">
      <div className="fm-prev-note">{reason}，已回退为提取文本预览</div>
      <TextPane key={file.path} file={file} />
    </div>
  );
}

function DocxPane({ file }) {
  const hostRef = useRef(null);
  const [state, setState] = useState({ loading: true, error: '' });
  const tooBig = Number(file.size || 0) > DOCX_RENDER_MAX;
  const showLoading = useSkeleton(state.loading, { delay: 200, minShow: 240 });

  useEffect(() => {
    if (tooBig) return undefined;
    let alive = true;
    const controller = new AbortController();
    const host = hostRef.current;
    if (host) host.innerHTML = '';   // 换文件先清上一份——动态 import / 取数期间别挂着旧内容
    setState({ loading: true, error: '' });
    (async () => {
      try {
        const { renderAsync } = await import('docx-preview');
        const res = await fetch(rawUrl(file.path) + '&preview=office', { signal: controller.signal });
        if (!res.ok) throw new Error(`取文件失败（HTTP ${res.status}）`);
        const buf = await res.arrayBuffer();
        if (!alive || !host) return;
        // 连续流式：跟随容器宽度、不分页——浮层里滚动阅读比重建 A4 纸页更顺；
        // docx-preview 0.4 对字符串不当 fetch（当 base64 解析报「不是 zip」），必须先取 ArrayBuffer
        await renderAsync(buf, host, host, {
          className: 'fm-docx-doc',
          inWrapper: true,
          ignoreWidth: true,
          ignoreHeight: true,
          breakPages: false,
          ignoreLastRenderedPageBreak: true,
        });
        if (alive) setState({ loading: false, error: '' });
      } catch (e) {
        if (alive) setState({ loading: false, error: friendlyDocError(e) });
      }
    })();
    return () => { alive = false; controller.abort(); };
  }, [file.path, tooBig]);

  if (tooBig) {
    return <OfficeFallback file={file}
      reason={`文件超过 ${Math.round(DOCX_RENDER_MAX / 1024 / 1024)}MB`} />;
  }
  if (state.error) return <OfficeFallback file={file} reason={`样式渲染失败（${state.error}）`} />;
  return (
    <div className="fm-office-wrap">
      <div className="fm-docx fm-scroll" ref={hostRef} />
      {showLoading ? (
        <div className="fm-office-loading"><Spin size="small" /> 渲染中…</div>
      ) : null}
    </div>
  );
}

function PptxPane({ file }) {
  const hostRef = useRef(null);
  const bufRef = useRef(null);
  const modRef = useRef(null);
  const widthRef = useRef(0);
  const [state, setState] = useState({ loading: true, error: '' });
  const tooBig = Number(file.size || 0) > PPTX_RENDER_MAX;
  const showLoading = useSkeleton(state.loading, { delay: 200, minShow: 240 });

  useEffect(() => {
    if (tooBig) return undefined;
    let alive = true;
    let timer = null;
    const controller = new AbortController();
    const host = hostRef.current;
    bufRef.current = null;
    widthRef.current = 0;
    if (host) host.innerHTML = '';   // 换文件先清上一份
    setState({ loading: true, error: '' });

    const renderSlides = async (targetW) => {
      if (!alive || !host || !bufRef.current || !modRef.current) return;
      const w = Math.max(320, Math.round(targetW - 16));
      if (widthRef.current && Math.abs(w - widthRef.current) < 60) return;
      widthRef.current = w;
      host.innerHTML = '';
      // list 模式：所有幻灯片按序堆叠、滚动阅读（slide 模式自带的翻页按钮样式不跟主题）。
      // 宽度预留纵向滚动条，避免多出横向滚动条。
      const viewer = modRef.current.init(host, { width: w, mode: 'list' });
      await viewer.preview(bufRef.current.slice(0));
    };

    const observer = host ? new ResizeObserver(([entry]) => {
      if (!bufRef.current) return;
      clearTimeout(timer);
      timer = setTimeout(() => {
        renderSlides(entry.contentRect.width).catch(() => {});
      }, 160);
    }) : null;
    if (host && observer) observer.observe(host);

    (async () => {
      try {
        const mod = await import('pptx-preview');
        const res = await fetch(rawUrl(file.path) + '&preview=office', { signal: controller.signal });
        if (!res.ok) throw new Error(`取文件失败（HTTP ${res.status}）`);
        const buf = await sanitizePptx(await res.arrayBuffer());
        if (!alive || !host) return;
        modRef.current = mod;
        bufRef.current = buf;
        await renderSlides(host.clientWidth || 960);
        if (alive) setState({ loading: false, error: '' });
      } catch (e) {
        if (alive) setState({ loading: false, error: friendlyDocError(e) });
      }
    })();
    return () => { alive = false; clearTimeout(timer); observer?.disconnect(); controller.abort(); };
  }, [file.path, tooBig]);

  if (tooBig) {
    return <OfficeFallback file={file}
      reason={`文件超过 ${Math.round(PPTX_RENDER_MAX / 1024 / 1024)}MB`} />;
  }
  if (state.error) return <OfficeFallback file={file} reason={`样式渲染失败（${state.error}）`} />;
  return (
    <div className="fm-office-wrap">
      <div className="fm-pptx fm-scroll" ref={hostRef} />
      {showLoading ? (
        <div className="fm-office-loading"><Spin size="small" /> 渲染中…</div>
      ) : null}
    </div>
  );
}

/* ---------- xlsx / xls / ods / CSV / TSV：复用共享 SheetGrid ---------- */

function TablePane({ file, xlsx = false }) {
  const [source, setSource] = useState(false);
  const { data, error } = usePreviewRequest(xlsx ? 'xlsx' : 'table', file.path);
  if (!data && !error) return <PaneMsg><Spin size="small" /> 读取表格…</PaneMsg>;
  if (xlsx) return error ? <PaneMsg>{error}</PaneMsg> : <SheetGrid data={data} />;
  return <div className="fm-text-wrap">
    <div className="pv-tools">
      <button aria-pressed={!source} onClick={() => setSource(false)}>表格</button>
      <button aria-pressed={source} onClick={() => setSource(true)}>原文</button>
      {!source && data && <small>{data.sheets[0].cols} 列 · {data.encoding.toUpperCase()}</small>}
    </div>
    {source ? <TextPane file={file} /> : error ? <PaneMsg>{error}</PaneMsg> : <SheetGrid data={data} />}
  </div>;
}

/* ---------- PDF / 电子书 / 漫画：整页适屏 + 适宽切换 + 滚轮缩放拖拽 + 旋转 + 动态高清 ---------- */

const PDF_INIT_VIEW = { scale: 1, x: 0, y: 0, angle: 0 };

function PdfPane({ file }) {
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(0);
  const [fitMode, setFitMode] = useState('page');   // 'page' 整页完整展示 | 'width' 适宽纵向滚动
  const [view, setView] = useState(PDF_INIT_VIEW);
  const [nat, setNat] = useState(null);             // 当前渲染图自然像素 { width, height, res }
  const [box, setBox] = useState({ width: 0, height: 0 });
  const [resolution, setResolution] = useState(1.5);
  const [url, setUrl] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const showLoading = useSkeleton(loading && !url, { delay: 160, minShow: 180 });
  const stageRef = useRef(null);
  const dragRef = useRef(null);
  const prevUrlRef = useRef('');

  // 换文件重置页码与视图
  useEffect(() => {
    setPage(1);
    setPages(0);
    setFitMode('page');
    setView(PDF_INIT_VIEW);
    setNat(null);
    setResolution(1.5);
    setUrl('');
    setError('');
    setLoading(true);
  }, [file.path]);

  // 翻页时恢复到该页初始视角，保留适屏/适宽偏好与旋转角度
  useEffect(() => {
    setView((old) => ({ ...PDF_INIT_VIEW, angle: old.angle }));
    setResolution(1.5);
  }, [page]);

  // 放大时自动防抖提升后端渲染 DPI（最高 3.8x），不清空旧图、零闪烁
  useEffect(() => {
    const need = fitMode === 'width'
      ? (view.scale > 1.5 ? 3.5 : 2.0)
      : (view.scale >= 2.6 ? 3.8 : view.scale >= 1.45 ? 2.6 : 1.5);
    if (need === resolution) return undefined;
    const timer = setTimeout(() => setResolution(need), 260);
    return () => clearTimeout(timer);
  }, [fitMode, view.scale, resolution]);

  useEffect(() => {
    let alive = true;
    const controller = new AbortController();
    setLoading(true);
    setError('');
    fetch(`/api/files/pdf-page?path=${encodeURIComponent(file.path)}&page=${page}&zoom=${resolution}`, { signal: controller.signal })
      .then(async (res) => {
        if (!res.ok) {
          const d = await res.json().catch(() => ({}));
          throw new Error(d.error || `HTTP ${res.status}`);
        }
        const blob = await res.blob();
        if (!alive) return undefined;
        const nextUrl = URL.createObjectURL(blob);
        const oldUrl = prevUrlRef.current;
        prevUrlRef.current = nextUrl;
        setPages(Number(res.headers.get('X-Pdf-Pages')) || 0);
        setUrl(nextUrl);
        setLoading(false);
        if (oldUrl) URL.revokeObjectURL(oldUrl);
        return undefined;
      })
      .catch((e) => {
        if (alive && !controller.signal.aborted) {
          setError(e.message);
          setLoading(false);
        }
      });
    return () => { alive = false; controller.abort(); };
  }, [file.path, page, resolution]);

  useEffect(() => () => {
    if (prevUrlRef.current) {
      URL.revokeObjectURL(prevUrlRef.current);
      prevUrlRef.current = '';
    }
  }, []);

  const zoomAt = React.useCallback((factor, cx = 0, cy = 0) => {
    setFitMode('page');
    setView((old) => {
      const scale = Math.min(6, Math.max(0.35, old.scale * factor));
      const k = scale / old.scale;
      return {
        ...old,
        scale,
        x: scale <= 1.01 ? 0 : cx - (cx - old.x) * k,
        y: scale <= 1.01 ? 0 : cy - (cy - old.y) * k,
      };
    });
  }, []);

  useEffect(() => {
    const el = stageRef.current;
    if (!el || error) return undefined;
    const observer = new ResizeObserver(([entry]) => {
      setBox({ width: entry.contentRect.width, height: entry.contentRect.height });
    });
    observer.observe(el);
    const onWheel = (e) => {
      // 整页画布模式：滚轮直接缩放；适宽阅读模式：Ctrl+滚轮切入缩放，普通滚轮自然上下翻读
      if (fitMode === 'width' && !e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      const rect = el.getBoundingClientRect();
      const cx = e.clientX - rect.left - rect.width / 2;
      const cy = e.clientY - rect.top - rect.height / 2;
      zoomAt(e.deltaY > 0 ? 0.88 : 1.14, cx, cy);
    };
    el.addEventListener('wheel', onWheel, { passive: false });
    return () => {
      observer.disconnect();
      el.removeEventListener('wheel', onWheel);
    };
  }, [error, fitMode, zoomAt]);

  if (error) return <PaneMsg>{error}</PaneMsg>;

  const { scale, x, y, angle } = view;
  const swapped = angle % 180 !== 0;
  const padW = Math.max(80, box.width - 20);
  const padH = Math.max(80, box.height - 20);
  const effW = nat ? (swapped ? nat.height : nat.width) : 0;
  const effH = nat ? (swapped ? nat.width : nat.height) : 0;
  const fitPageScale = (effW > 0 && effH > 0) ? Math.min(padW / effW, padH / effH) : 1;
  const renderScale = fitPageScale * scale;
  const canPan = fitMode === 'page' && scale > 1.02;

  const resetToPage = () => {
    setFitMode('page');
    setView((old) => ({ ...PDF_INIT_VIEW, angle: old.angle }));
  };
  const switchToWidth = () => {
    setFitMode('width');
    setView((old) => ({ ...PDF_INIT_VIEW, angle: old.angle }));
  };
  const handleDoubleClick = (e) => {
    if (fitMode === 'width') {
      resetToPage();
      return;
    }
    if (scale > 1.15) {
      resetToPage();
      return;
    }
    const el = stageRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const cx = e.clientX - rect.left - rect.width / 2;
    const cy = e.clientY - rect.top - rect.height / 2;
    zoomAt(2.2 / scale, cx, cy);
  };

  return (
    <div className="fm-pdf">
      <div className="pv-tools fm-pdf-bar">
        <button type="button" disabled={page <= 1}
          onClick={() => setPage((p) => Math.max(1, p - 1))} title="上一页"><LeftOutlined /></button>
        <input className="pv-page-input" key={page} aria-label="跳转页码" type="number" min={1}
          max={pages || 1} defaultValue={page} disabled={!pages}
          onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); e.currentTarget.blur(); } }}
          onBlur={e => {
            const target = Math.min(pages, Math.max(1, parseInt(e.target.value, 10) || page));
            e.target.value = target; setPage(target);
          }} />
        <span className="fm-pdf-page">/ {pages || '…'}</span>
        <button type="button" disabled={!pages || page >= pages}
          onClick={() => setPage((p) => Math.min(pages, p + 1))} title="下一页"><RightOutlined /></button>
        <small className="fm-pdf-hint">
          {fitMode === 'width' ? '适宽滚动' : (scale > 1.02 ? '拖拽平移 · 双击复原' : '滚轮缩放 · 双击放大')}
        </small>
        <span className="fm-spacer" />
        <button type="button" aria-pressed={fitMode === 'page' && Math.abs(scale - 1) < 0.03}
          title="整页完整展示（适应窗口宽高）" onClick={resetToPage}>整页</button>
        <button type="button" aria-pressed={fitMode === 'width'}
          title="按窗口宽度铺满（适合长文档纵向滚动）" onClick={switchToWidth}>适宽</button>
        <button type="button" title="缩小" disabled={scale <= 0.36}
          onClick={() => zoomAt(0.8)}>−</button>
        <button type="button" title="重置缩放" onClick={resetToPage}>
          {Math.round(scale * 100)}%
        </button>
        <button type="button" title="放大" disabled={scale >= 6}
          onClick={() => zoomAt(1.25)}>＋</button>
        <button type="button" title="顺时针旋转 90°"
          onClick={() => setView((old) => ({ ...PDF_INIT_VIEW, angle: (old.angle + 90) % 360 }))}>旋转</button>
      </div>
      <div
        ref={stageRef}
        className={fitMode === 'width'
          ? 'fm-pdf-view fm-pdf-scroll fm-scroll'
          : `fm-pdf-view fm-pdf-canvas${canPan ? ' can-pan' : ''}`}
        onDoubleClick={handleDoubleClick}
        onPointerDown={(e) => {
          if (e.button || !canPan) return;
          e.currentTarget.setPointerCapture(e.pointerId);
          dragRef.current = { x: e.clientX - x, y: e.clientY - y, id: e.pointerId };
        }}
        onPointerMove={(e) => {
          if (dragRef.current?.id !== e.pointerId) return;
          setView((prev) => ({
            ...prev,
            x: e.clientX - dragRef.current.x,
            y: e.clientY - dragRef.current.y,
          }));
        }}
        onLostPointerCapture={() => { dragRef.current = null; }}
      >
        {showLoading || !url ? (
          <PaneMsg><Spin size="small" /> 渲染中…</PaneMsg>
        ) : fitMode === 'width' ? (
          <img
            className="fm-pdf-img is-width"
            src={url}
            alt={`${file.name} 第 ${page} 页`}
            draggable={false}
            onLoad={({ currentTarget: img }) => {
              setNat({ width: img.naturalWidth, height: img.naturalHeight, res: resolution });
            }}
            style={angle % 360 !== 0 ? { transform: `rotate(${angle}deg)` } : undefined}
          />
        ) : (
          <img
            className="fm-pdf-img is-canvas"
            src={url}
            alt={`${file.name} 第 ${page} 页`}
            draggable={false}
            onLoad={({ currentTarget: img }) => {
              setNat({ width: img.naturalWidth, height: img.naturalHeight, res: resolution });
            }}
            style={{
              opacity: nat ? 1 : 0,
              transform: `translate(${x}px, ${y}px) rotate(${angle}deg) scale(${renderScale})`,
            }}
          />
        )}
      </div>
    </div>
  );
}

/* ---------- 压缩包虚拟目录浏览器 + 全插件内置预览 ---------- */

function buildArchiveTree(entries) {
  const dirs = new Map();
  const ensureDir = (dirPath) => {
    let node = dirs.get(dirPath);
    if (!node) {
      node = { folders: new Map(), files: [], fileCount: 0, totalSize: 0 };
      dirs.set(dirPath, node);
    }
    return node;
  };
  ensureDir('');

  const addFolderChain = (dirPath) => {
    const parts = dirPath.split('/').filter(Boolean);
    let cur = '';
    for (const seg of parts) {
      const parentNode = ensureDir(cur);
      const next = cur ? `${cur}/${seg}` : seg;
      if (!parentNode.folders.has(seg)) {
        parentNode.folders.set(seg, { name: seg, path: next });
      }
      ensureDir(next);
      cur = next;
    }
  };

  for (const item of entries || []) {
    const raw = String(item.name || '').replace(/\\/g, '/').replace(/^\/+/, '');
    if (!raw) continue;
    if (item.is_dir || raw.endsWith('/')) {
      addFolderChain(raw.replace(/\/+$/, ''));
      continue;
    }
    const slash = raw.lastIndexOf('/');
    const parentPath = slash >= 0 ? raw.slice(0, slash) : '';
    const base = slash >= 0 ? raw.slice(slash + 1) : raw;
    if (parentPath) addFolderChain(parentPath);
    const sz = Number(item.size || 0);
    const parentNode = ensureDir(parentPath);
    parentNode.files.push({
      ...item,
      base,
      fullPath: raw,
      parentPath,
      ext: (base.match(/\.[^.]+$/)?.[0] || '').toLowerCase(),
    });
    // 向上累计各层目录的文件数与体积
    let walk = parentPath;
    while (true) {
      const n = dirs.get(walk);
      if (n) {
        n.fileCount += 1;
        n.totalSize += sz;
      }
      if (!walk) break;
      const idx = walk.lastIndexOf('/');
      walk = idx >= 0 ? walk.slice(0, idx) : '';
    }
  }
  return dirs;
}

function ArchivePane({ file, nestedDepth = 0 }) {
  const { data, error } = usePreviewRequest('archive', file.path);
  const [query, setQuery] = useState('');
  const [cwd, setCwd] = useState('');
  const [page, setPage] = useState(0);
  const [selected, setSelected] = useState('');
  const [peekWide, setPeekWide] = useState(false);
  const [staged, setStaged] = useState({ loading: false, file: null, error: '' });

  const tree = useMemo(() => buildArchiveTree(data?.entries || []), [data?.entries]);

  // 换压缩包时重置；如果根目录仅包了一层壳文件夹（SDK/源码包常见），自动进入该层省一次点击
  useEffect(() => {
    setQuery('');
    setPage(0);
    setSelected('');
    setPeekWide(false);
    setStaged({ loading: false, file: null, error: '' });
    const root = tree.get('');
    if (root && root.files.length === 0 && root.folders.size === 1) {
      const only = [...root.folders.values()][0];
      setCwd(only.path);
    } else {
      setCwd('');
    }
  }, [file.path, tree]);

  useEffect(() => {
    if (!selected) return undefined;
    if (nestedDepth >= 3) {
      setStaged({ loading: false, file: null, error: '嵌套压缩包层级过深，请先解压后查看' });
      return undefined;
    }
    let alive = true;
    const ctrl = new AbortController();
    setStaged({ loading: true, file: null, error: '' });
    const url = `/api/files/archive-stage?path=${encodeURIComponent(file.path)}&entry=${encodeURIComponent(selected)}`;
    api('GET', url, undefined, { signal: ctrl.signal }).then((info) => {
      if (alive) setStaged({ loading: false, file: info, error: '' });
    }).catch((err) => {
      if (alive && !ctrl.signal.aborted) setStaged({ loading: false, file: null, error: err.message });
    });
    return () => { alive = false; ctrl.abort(); };
  }, [file.path, selected, nestedDepth]);

  const term = query.trim().toLowerCase();
  const canPeek = Boolean(data?.can_peek);

  const visibleRows = useMemo(() => {
    if (!data) return [];
    if (term) {
      // 搜索态：全包递归匹配，显示文件名 + 相对目录
      const out = [];
      for (const item of data.entries || []) {
        const norm = String(item.name || '').replace(/\\/g, '/').replace(/^\/+/, '');
        if (!norm || !norm.toLowerCase().includes(term)) continue;
        const isDir = Boolean(item.is_dir || norm.endsWith('/'));
        const clean = norm.replace(/\/+$/, '');
        const slash = clean.lastIndexOf('/');
        const base = slash >= 0 ? clean.slice(slash + 1) : clean;
        const parentPath = slash >= 0 ? clean.slice(0, slash) : '';
        out.push({
          isDir,
          base,
          fullPath: clean,
          parentPath,
          size: item.size,
          kind: isDir ? 'dir' : (item.kind || 'unknown'),
          ext: isDir ? '' : (base.match(/\.[^.]+$/)?.[0] || '').toLowerCase(),
        });
      }
      out.sort((a, b) => (a.isDir === b.isDir ? a.base.localeCompare(b.base, 'zh-CN') : (a.isDir ? -1 : 1)));
      return out;
    }
    // 目录浏览态：当前层子文件夹 + 文件
    const node = tree.get(cwd) || tree.get('');
    if (!node) return [];
    const folderRows = [...node.folders.values()]
      .sort((a, b) => a.name.localeCompare(b.name, 'zh-CN'))
      .map((f) => {
        const sub = tree.get(f.path);
        return {
          isDir: true,
          base: f.name,
          fullPath: f.path,
          parentPath: cwd,
          fileCount: sub?.fileCount || 0,
          size: sub?.totalSize || 0,
          kind: 'dir',
          ext: '',
        };
      });
    const fileRows = [...node.files]
      .sort((a, b) => a.base.localeCompare(b.base, 'zh-CN'))
      .map((f) => ({
        isDir: false,
        base: f.base,
        fullPath: f.fullPath,
        parentPath: f.parentPath,
        size: f.size,
        kind: f.kind || 'unknown',
        ext: f.ext || '',
      }));
    return [...folderRows, ...fileRows];
  }, [data, term, tree, cwd]);

  if (!data) return <PaneMsg>{error || '正在读取目录…'}</PaneMsg>;

  const pages = Math.ceil(visibleRows.length / 100);
  const crumbs = cwd ? cwd.split('/').filter(Boolean) : [];
  const goUp = () => {
    if (!cwd) return;
    const idx = cwd.lastIndexOf('/');
    setCwd(idx >= 0 ? cwd.slice(0, idx) : '');
    setPage(0);
  };
  const enterFolder = (folderPath) => {
    setCwd(folderPath);
    setQuery('');
    setPage(0);
  };

  return (
    <div className={`fm-zip${selected ? ' has-peek' : ''}${peekWide && selected ? ' is-peek-wide' : ''}`}>
      <div className="pv-tools">
        <label className="pv-find"><input placeholder="全包搜索文件名或路径" value={query}
          onChange={e => { setQuery(e.target.value); setPage(0); }} /></label>
        <small>
          {data.format} · {term ? `命中 ${visibleRows.length} 项` : `当前 ${visibleRows.length} 项`} / 共 {data.total.toLocaleString()} 项
          {data.truncated ? '（部分）' : ''}
        </small>
        <span className="fm-spacer" />
        {selected && (
          <>
            <button type="button" onClick={() => setPeekWide((v) => !v)} title={peekWide ? '还原分栏' : '全宽预览此文件'}>
              {peekWide ? <ShrinkOutlined /> : <ExpandOutlined />} {peekWide ? '分栏' : '全宽'}
            </button>
            <button type="button" onClick={() => { setSelected(''); setPeekWide(false); }}>关闭内览</button>
          </>
        )}
        {pages > 1 && <>
          <button disabled={!page} onClick={() => setPage(page - 1)} title="上一页"><LeftOutlined /></button>
          <small>{page + 1} / {pages}</small>
          <button disabled={page + 1 >= pages} onClick={() => setPage(page + 1)} title="下一页"><RightOutlined /></button>
        </>}
      </div>

      {!term && (
        <div className="pv-zip-crumbs">
          <button type="button" className={!cwd ? 'on' : ''} onClick={() => { setCwd(''); setPage(0); }}>
            根目录
          </button>
          {crumbs.map((seg, idx) => {
            const target = crumbs.slice(0, idx + 1).join('/');
            const isLast = idx === crumbs.length - 1;
            return (
              <React.Fragment key={target}>
                <span className="pv-zip-sep">/</span>
                <button type="button" className={isLast ? 'on' : ''} onClick={() => { setCwd(target); setPage(0); }} title={target}>
                  {seg}
                </button>
              </React.Fragment>
            );
          })}
        </div>
      )}

      <div className="pv-zip-split">
        <div className="fm-scroll fm-zip-list" key={`${cwd}|${page}|${term}`}>
          {!term && cwd && (
            <div className="fm-zip-row clickable is-up" onClick={goUp}>
              <span className="fm-zip-ico"><RollbackOutlined /></span>
              <span className="fm-zip-name">返回上级目录</span>
              <span className="fm-zip-size">..</span>
            </div>
          )}
          {visibleRows.slice(page * 100, page * 100 + 100).map((entry) => {
            const extClean = entry.ext.replace(/^\./, '');
            const [ico, tone] = entry.isDir ? [<FolderFilled />, 'dir'] : fmIcon(entry.kind, extClean);
            const clickable = entry.isDir || canPeek;
            const active = !entry.isDir && selected === entry.fullPath;
            return (
              <div
                className={`fm-zip-row${clickable ? ' clickable' : ''}${active ? ' on' : ''}`}
                key={`${entry.isDir ? 'd:' : 'f:'}${entry.fullPath}`}
                onClick={entry.isDir
                  ? () => enterFolder(entry.fullPath)
                  : (canPeek ? () => setSelected(entry.fullPath) : undefined)}
              >
                <span className={`fm-zip-ico fm-t-${tone}`}>{ico}</span>
                <div className="fm-zip-main">
                  <span className="fm-zip-name" title={entry.fullPath}>{entry.base}</span>
                  {term && entry.parentPath && (
                    <span className="fm-zip-sub" title={entry.parentPath}>{entry.parentPath}</span>
                  )}
                </div>
                <span className="fm-zip-size">
                  {entry.isDir
                    ? (entry.fileCount != null ? `${entry.fileCount} 项` : '文件夹')
                    : fmtBytes(entry.size)}
                </span>
                {entry.isDir && <RightOutlined className="fm-zip-chev" />}
              </div>
            );
          })}
          {!visibleRows.length && <div className="pv-empty">{term ? '没有匹配的文件' : '空文件夹'}</div>}
        </div>
        {selected && (
          <div className="pv-zip-peek">
            <div className="pv-zip-peek-head">
              <strong title={selected}>{selected.split('/').pop()}</strong>
              <small title={selected}>
                {staged.file ? `${fmKindLabel(staged.file.kind, staged.file.ext)} · ${fmtBytes(staged.file.size)}` : selected}
              </small>
            </div>
            <div className="pv-zip-peek-body">
              {staged.loading ? (
                <PaneMsg><Spin size="small" /> 正在提取并加载预览…</PaneMsg>
              ) : staged.error ? (
                <PaneMsg>{staged.error}</PaneMsg>
              ) : staged.file ? (
                <FmPreview key={staged.file.path} file={staged.file} nestedDepth={nestedDepth + 1} />
              ) : null}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

/* ---------- 顶层分发 ---------- */

export default function FmPreview({ file, nestedDepth = 0 }) {
  if (!file) {
    return <PaneMsg>选中文件后在这里预览</PaneMsg>;
  }
  const kind = file.kind;
  // ext 两种口径都来：浏览条目带点（.docx），搜索结果不带点（docx）——统一成带点比较
  const ext = `.${String(file.ext || '').replace(/^\./, '').toLowerCase()}`;
  return (
    <div className="fm-prev fm-prev-large">
      <div className="fm-prev-body">
        {kind === 'image' && <ImagePane file={file} />}
        {kind === 'video' && <MediaPane key={file.path} file={file} kind="video" />}
        {kind === 'audio' && <MediaPane key={file.path} file={file} kind="audio" />}
        {kind === 'office' && ext === '.docx' && <DocxPane file={file} />}
        {kind === 'office' && ext === '.pptx' && <PptxPane file={file} />}
        {kind === 'office' && SHEET_OFFICE_EXTS.includes(ext) && <TablePane file={file} xlsx />}
        {(kind === 'text' || kind === 'markdown'
          || (kind === 'office' && !RICH_OFFICE_EXTS.includes(ext)))
          && <TextPane key={file.path} file={file} />}
        {kind === 'table' && <TablePane file={file} />}
        {kind === 'pdf' && <PdfPane file={file} />}
        {kind === 'sqlite' && <SqlitePane key={file.path} file={file} />}
        {kind === 'font' && <FontPane key={file.path} file={file} />}
        {kind === 'cert' && <CertPane key={file.path} file={file} />}
        {kind === 'email' && <EmlPane key={file.path} file={file} />}
        {kind === 'notebook' && <IpynbPane key={file.path} file={file} />}
        {kind === 'cad' && <DxfPane key={file.path} file={file} />}
        {kind === 'model3d' && <Model3DPane key={file.path} file={file} />}
        {kind === 'parquet' && <ParquetPane key={file.path} file={file} />}
        {kind === 'chm' && <ChmPane key={file.path} file={file} />}
        {(kind === 'archive' || kind === 'zip') && <ArchivePane file={file} nestedDepth={nestedDepth} />}
        {kind === 'dir' && <DirSummaryPane key={file.path} file={file} />}
        {kind === 'unknown' && <BinaryHexPane key={file.path} file={file} />}
      </div>
    </div>
  );
}
